import json
import msvcrt
import os
from pathlib import Path
import re
import subprocess
import tempfile
import uuid
import winreg

from capture_settings import (DEFAULT_CAPTURE_SIZE, DEFAULT_CAPTURE_FPS, capture_span,
                              capture_chunks, continuous_capture_seams, retry_capture, CaptureLogProgress, capture_kill_moments)

ROOT = Path(__file__).resolve().parent
RECORDER = ROOT / "runtime/csvg/csvg-0.10.1-win-x64/csvg.exe"


def game_directory():
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as key:
        steam = Path(winreg.QueryValueEx(key, "SteamPath")[0])
    libraries = [steam]
    registry = steam / "steamapps/libraryfolders.vdf"
    if registry.exists():
        libraries.extend(Path(item.replace("\\\\", "\\")) for item in
                         re.findall(r'"path"\s+"([^"]+)"', registry.read_text(encoding="utf-8-sig")))
    for library in libraries:
        game = library / "steamapps/common/Counter-Strike Global Offensive"
        if (game / "game/bin/win64/cs2.exe").is_file():
            return game
    raise RuntimeError("未找到 Steam 中安装的 CS2。")


def record_demo(demo, destination, player_id, player_name, clips, progress, advanced=None, montage=False, *, broadcast=False, emphasis_ticks=(), full_round=False, rhythm="off", key_ticks=()):
    from app import encode_clips

    if not RECORDER.is_file():
        raise RuntimeError("录制组件缺失，请从完整工具目录启动。")
    lock_path = Path(tempfile.gettempdir()) / "cs2-editor-recording.lock"
    with lock_path.open("a+b") as lock:
        lock.seek(0)
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as error:
            raise RuntimeError("已有剪辑窗口正在录制，请等待本次导出结束。") from error
        _capture(demo, destination, player_id, player_name, clips, progress, encode_clips, advanced, montage, broadcast, emphasis_ticks, full_round, rhythm, key_ticks)


def _capture(demo, destination, player_id, player_name, clips, progress, encode_clips, advanced, montage, broadcast, emphasis_ticks=(), full_round=False, rhythm="off", key_ticks=()):
    running = subprocess.run(["tasklist", "/FI", "IMAGENAME eq cs2.exe", "/FO", "CSV", "/NH"],
                             capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
    if b'"cs2.exe"' in running.stdout.lower():
        raise RuntimeError("CS2 正在运行。退出当前游戏后再点导出，工具会自动开启回放。")
    game = game_directory()
    ffmpeg = ROOT / "runtime/ffmpeg"
    with tempfile.TemporaryDirectory(dir=Path(destination).resolve().parent) as directory:
        root = Path(directory)
        settings = {"Cs2VideoGenerator": {"Cs2RootInstallationDirectory": str(game)},
                    "Capture": {"InEngine": {"FrameFormat": "Jpg", "JpegQuality": 95}},
                    "Ffmpeg": {"BinaryDirectory": str(ffmpeg)}}
        if advanced:
            settings["Capture"]["InEngine"].update({
                "AdditionalSetupCommands": advanced.setup_commands(),
                "JpegQuality": {16: 97, 18: 95, 23: 82}[advanced.crf],
            })
        (root / "appsettings.json").write_text(json.dumps(settings), encoding="utf-8")
        fps = advanced.fps if advanced else DEFAULT_CAPTURE_FPS
        pending = capture_chunks(clips, fps, continuous=full_round)
        sources = []
        source_bounds = []
        restarts = 0
        env = dict(os.environ, PATH=str(ffmpeg) + os.pathsep + os.environ["PATH"])
        log_path = Path(tempfile.gettempdir()) / f"cs2-editor-capture-{uuid.uuid4().hex[:12]}.log"
        batch = 0
        with log_path.open("x", encoding="utf-8") as log:
            while pending:
                base = f"sequence_{batch}"
                spans = [capture_span(start, end, first=index == 0)
                         for index, (start, end, _, _) in enumerate(pending)]
                definition = {
                    "settings": {"outputDirectory": directory, "baseFileName": base,
                                 "width": advanced.width if advanced else DEFAULT_CAPTURE_SIZE[0],
                                 "height": advanced.height if advanced else DEFAULT_CAPTURE_SIZE[1],
                                 "frameRate": advanced.fps if advanced else DEFAULT_CAPTURE_FPS, "concatenateClips": False},
                    "clips": [
                        {"demoFilePath": str(Path(demo).resolve()), "matchChecksum": Path(demo).stem,
                         "startTick": capture_tick, "endTick": end_tick,
                         "playerSteamId": int(player_id), "playerNameToSpectate": player_name}
                        for capture_tick, end_tick, _, _ in spans
                    ],
                }
                config = root / "clips.json"
                config.write_text(json.dumps(definition), encoding="utf-8")
                total = len(sources) + len(pending)
                progress(f"启动 CS2 · 已录制 {len(sources)}/{total} 段（{fps}fps）")
                tracker = CaptureLogProgress(base, len(pending))
                with subprocess.Popen(
                    [str(RECORDER), "generate", "--file", str(config)], cwd=root, env=env,
                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                    encoding="utf-8", errors="replace",
                ) as process:
                    for line in process.stdout:
                        log.write(line)
                        log.flush()
                        update = tracker.feed(line)
                        if update:
                            phase, index, percent = update
                            detail = f" · 当前 {percent}%" if percent is not None else ""
                            count = len(sources) + tracker.completed_prefix()
                            progress(f"{phase} · 录制段 {len(sources) + index}/{total} · 已完成 {count}/{total}{detail}")
                completed = len(pending) if process.returncode == 0 else tracker.completed_prefix()
                for index, (start, end, initial, updates) in enumerate(pending[:completed]):
                    recording = root / f"{base}_{index:03}.mp4"
                    if not recording.is_file() or recording.stat().st_size <= 0:
                        raise RuntimeError(f"录制片段缺失，详情见 {log_path}")
                    _, _, source_start, source_end = spans[index]
                    sources.append((str(recording), source_start, source_end, initial, updates))
                    source_bounds.append((start, end))
                pending = pending[completed:]
                if process.returncode:
                    failure = tracker.failure
                    parts = retry_capture(pending[0], failure, restarts) if pending else None
                    if parts is not None:
                        pending[:1] = parts
                        restarts += 1
                        log.write(f"Retry {restarts}: timeout, split first pending span.\n")
                        progress(f"回放超时 · 已保留 {len(sources)} 段 · 分段重试 1/1（不降低画质）")
                    elif failure == "encoder":
                        raise RuntimeError(f"录制编码器失败（FFmpeg/NVENC），已停止自动重试。建议手动选择 30fps 或更低分辨率后再试；日志：{log_path}")
                    elif failure == "timeout":
                        raise RuntimeError(f"CS2 回放超时，已达到重试上限或片段太短。建议手动选择 30fps 或更低分辨率后再试；日志：{log_path}")
                    else:
                        raise RuntimeError(f"CS2 录制失败，未自动反复启动游戏。详情见日志：{log_path}")
                batch += 1
        from pacing import build_pacing, slice_pacing
        plan = build_pacing([(clip[0],clip[1]) for clip in clips],[t/64 for t in emphasis_ticks],rhythm if broadcast else "off",key_moments=[t/64 for t in key_ticks])
        pace_kwargs = {"pacing_spans":[slice_pacing(plan,a,b) for a,b in source_bounds]} if rhythm != "off" else {}
        encode_clips(destination, sources, progress, advanced, montage, broadcast=broadcast,
                     continuous_seams=continuous_capture_seams(source_bounds),
                     emphasis_times=capture_kill_moments(source_bounds, emphasis_ticks), **pace_kwargs)
