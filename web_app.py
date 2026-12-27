import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import secrets
import shutil
import tempfile
import threading
import webbrowser
from urllib.parse import quote

from app import ALL, COUNTERS, HIGHLIGHTS, MODES, WEAPONS, make_clips, counter_clips, preview_selection, read_demo, select_events
from capture_settings import CaptureSettings, SIZES
from recorder import RECORDER, record_demo
from rounds import read_round_boundaries
from ghost import MODE as GHOST_MODE, ghost_plan, hlae_ready, record_ghost, safe_player


def serve():
    token = secrets.token_urlsafe(24)
    prefix = "/" + token
    html = Path(__file__).with_name("editor.html").read_bytes()
    ghost_available = hlae_ready()
    lock = threading.Lock()
    state = {"events": [], "players": {}, "round_boundaries": {}, "busy": False, "message": "", "output": None, "filename": ""}

    with tempfile.TemporaryDirectory(prefix="cs2-editor-") as directory:
        folder = Path(directory)
        demo = folder / "match.dem"

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def send(self, data, content_type, status=200):
                self.send_response(status)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(data)

            def reply(self, data, status=200):
                self.send(json.dumps(data, ensure_ascii=False).encode(), "application/json; charset=utf-8", status)

            def do_GET(self):
                if self.path == prefix + "/":
                    self.send(html, "text/html; charset=utf-8")
                elif self.path in (prefix + "/boat-brand.webp", prefix + "/favicon.png"):
                    name=self.path.rsplit("/",1)[1]
                    self.send(Path(__file__).with_name(name).read_bytes(), "image/webp" if name.endswith(".webp") else "image/png")
                elif self.path == prefix + "/preview-frame.jpg":
                    self.send(Path(__file__).with_name("preview-frame.jpg").read_bytes(), "image/jpeg")
                elif self.path in (prefix + "/advanced.js", prefix + "/preview-queue.js"):
                    script = self.path.rsplit("/", 1)[1]
                    self.send(Path(__file__).with_name(script).read_bytes(), "text/javascript; charset=utf-8")
                elif self.path == prefix + "/status":
                    with lock:
                        self.reply({
                            "players": list(state["players"]), "ready": RECORDER.is_file(),
                            "busy": state["busy"], "message": state["message"],
                            "download": bool(state["output"]),
                            "highlights": HIGHLIGHTS, "sizes": SIZES, "modes": [*MODES,GHOST_MODE], "weapons": [ALL, *WEAPONS],
                            "ghost_ready": ghost_available,
                        })
                elif self.path == prefix + "/download":
                    with lock:
                        output = state["output"]
                        filename = state["filename"]
                    if not output:
                        self.send_error(404)
                        return
                    self.send_response(200)
                    self.send_header("Content-Type", "video/mp4")
                    self.send_header("Content-Length", str(output.stat().st_size))
                    self.send_header("Content-Disposition", f"attachment; filename=CS2-clips.mp4; filename*=UTF-8''{quote(filename, safe='')}")
                    self.end_headers()
                    with output.open("rb") as video:
                        shutil.copyfileobj(video, self.wfile)
                else:
                    self.send_error(404)

            def do_POST(self):
                if self.path not in (prefix + "/demo", prefix + "/preview", prefix + "/export"):
                    self.send_error(404)
                    return
                is_preview = self.path == prefix + "/preview"
                with lock:
                    if state["busy"]:
                        self.reply({"error": "正在处理，请稍候。"}, 409)
                        return
                    # A preview reads an immutable snapshot and never occupies
                    # the upload/export lock. Those operations remain exclusive.
                    events, players = state["events"], state["players"]
                    if not is_preview:
                        state["busy"] = True
                background = False
                try:
                    length = int(self.headers.get("Content-Length", 0))
                    if self.path.endswith("/demo"):
                        if not 0 < length <= 4 * 1024**3:
                            raise ValueError("请选择小于 4 GB 的 .dem 文件。")
                        pending = folder / "upload.dem"
                        try:
                            with pending.open("wb") as file:
                                while length:
                                    chunk = self.rfile.read(min(length, 1024**2))
                                    if not chunk:
                                        raise ValueError("文件读取中断，请重新选择。")
                                    file.write(chunk)
                                    length -= len(chunk)
                            events, players = read_demo(str(pending))
                            if not players:
                                raise ValueError("这份 Demo 中没有可剪辑的选手事件。")
                            try:
                                boundaries = read_round_boundaries(str(pending))
                            except Exception:
                                boundaries = {}  # Normal highlight mode remains usable when boundary metadata is unavailable.
                            pending.replace(demo)
                        finally:
                            pending.unlink(missing_ok=True)
                        state.update(events=events, players=players, round_boundaries=boundaries, output=None, message="")
                        self.reply({"players": list(players)})
                    else:
                        if not 0 < length <= 4096:
                            raise ValueError("剪辑选项无效。")
                        settings = json.loads(self.rfile.read(length))
                        player = players.get(settings.get("player"))
                        mode, weapon = settings.get("mode"), settings.get("weapon")
                        if player is None or mode not in (*MODES,GHOST_MODE) or weapon not in (ALL, *WEAPONS):
                            raise ValueError("请先选择 Demo、选手和剪辑模式。")
                        if mode == GHOST_MODE:
                            if not safe_player(player):
                                raise ValueError("幽灵回放需要实际选手 SteamID。")
                            _, kills = select_events(events, player, "全部击杀", ALL)
                            plan = ghost_plan(kills,state["round_boundaries"],settings.get("round"),settings.get("ghostTick"))
                            if is_preview:
                                self.reply(plan)
                                return
                            if not plan["clips"]:
                                raise ValueError(plan["reason"])
                            if not hlae_ready():
                                raise ValueError("HLAE 2.194.0 未就绪，请先安装作者官方便携版。")
                            if settings.get("ghostConsent") is not True:
                                raise ValueError("请明确确认仅对本地 Demo 离线录制。")
                            audio=settings.get("ghostAudio",False)
                            if not isinstance(audio,bool):
                                raise ValueError("音频选项无效。")
                            def update_ghost(message):
                                with lock:
                                    state["message"]=message
                            def render_ghost():
                                output=folder/(secrets.token_hex(8)+".mp4")
                                try:
                                    record_ghost(demo,output,player,plan["ghost_info"],update_ghost,ghost_audio=audio)
                                    name=settings["player"].rsplit(" [",1)[0]
                                    with lock:
                                        state.update(output=output,filename=f"{name}-{GHOST_MODE}.mp4",message="幽灵双轨已合成，可下载。")
                                except Exception as error:
                                    update_ghost(f"导出失败：{error}")
                                finally:
                                    with lock:
                                        state["busy"]=False
                            with lock:
                                state.update(message="正在准备离线幽灵回放…",output=None)
                            threading.Thread(target=render_ghost,daemon=True).start()
                            background=True
                            self.reply({"message":"正在准备离线幽灵回放…"})
                            return
                        advanced = CaptureSettings.from_request(settings.get("advanced"))
                        style = settings.get("counter", COUNTERS[0])
                        show_label = settings.get("showLabel", True)
                        if style not in COUNTERS or not isinstance(show_label, bool):
                            raise ValueError("统计显示选项无效。")
                        highlights = settings.get("highlights", list(HIGHLIGHTS))
                        if not isinstance(highlights, list) or any(
                            not isinstance(item, str) or item not in HIGHLIGHTS for item in highlights
                        ):
                            raise ValueError("高光类型无效。")
                        montage = mode == "单回合特剪"
                        full_round = mode == "完整回合"
                        include_freeze = settings.get("includeFreeze", False)
                        if not isinstance(include_freeze, bool):
                            raise ValueError("回合准备时间选项无效。")
                        transition = settings.get("transition", "original")
                        if transition not in ("original", "broadcast"):
                            raise ValueError("转场样式无效。")
                        rhythm = settings.get("rhythm", "off" if full_round else "balanced")
                        if rhythm not in ("off","balanced","strong"):
                            raise ValueError("Invalid rhythm")
                        if transition == "original":
                            rhythm="off"
                        if is_preview:
                            from pacing import build_pacing, slice_pacing, output_time, decisive_ticks
                            data=preview_selection(events, player, mode, weapon, highlights, settings.get("round"),
                                                   round_boundaries=state["round_boundaries"], include_freeze=include_freeze)
                            if rhythm!="off":
                                _, all_kills=select_events(events,player,"全部击杀",ALL)
                                windows=[(segment["start"],segment["end"]) for segment in data["segments"]]
                                pace=build_pacing(windows,[e["tick"]/64 for e in all_kills],rhythm,key_moments=[t/64 for t in decisive_ticks(all_kills,windows)])
                                for segment in data["segments"]:
                                    start,end=segment["start"],segment["end"]
                                    segment["output_duration"]=output_time(slice_pacing(pace,start,end),end-start)
                                data["duration_seconds"]=sum(segment["output_duration"] for segment in data["segments"])
                            self.reply(data)
                            return

                        plan = None
                        if full_round:
                            _, kills = select_events(events, player, "全部击杀", ALL)
                            plan = preview_selection(events, player, mode, weapon, highlights, settings.get("round"),
                                                     round_boundaries=state["round_boundaries"], include_freeze=include_freeze)
                            if not plan["clips"]:
                                raise ValueError(plan["reason"])
                            selected = []
                        else:
                            selected, kills = select_events(events, player, mode, weapon, highlights, settings.get("round"))
                        if not RECORDER.is_file():
                            raise ValueError("内置录制组件缺失，请从完整的工具目录启动。")
                        elif not selected and not full_round:
                            raise ValueError("当前筛选没有可剪辑的事件。")
                        else:
                            def update(message):
                                with lock:
                                    state["message"] = message

                            def render():
                                output = folder / (secrets.token_hex(8) + ".mp4")
                                try:
                                    deaths = [event for event in state["events"] if event.get("user_identity") == player]
                                    if full_round:
                                        windows=[(segment["start"], segment["end"]) for segment in plan["segments"]]
                                        clips=counter_clips(windows, kills, 0, 64, deaths=deaths, style=style, show_label=show_label)
                                    else:
                                        clips = make_clips(selected, kills, 0, 64, float("inf"),
                                                           deaths=deaths, style=style, show_label=show_label, montage=montage)
                                    name = settings["player"].rsplit(" [", 1)[0]
                                    capture_style = {"broadcast": transition == "broadcast"}
                                    if full_round:
                                        capture_style["full_round"] = True
                                    if rhythm != "off":
                                        capture_style["rhythm"] = rhythm
                                        from pacing import decisive_ticks
                                        keys=decisive_ticks(kills,[(a,b) for a,b,_,_ in clips])
                                        if keys:
                                            capture_style["key_ticks"] = keys
                                    if transition == "broadcast":
                                        capture_style["emphasis_ticks"] = sorted({event["tick"] for event in kills})
                                    record_demo(demo, output, player, name, clips, update, advanced, montage, **capture_style)
                                    with lock:
                                        state.update(output=output, filename=f"{name}-{mode}.mp4", message="视频已生成，可以下载。")
                                except Exception as error:
                                    update(f"导出失败：{error}")
                                finally:
                                    with lock:
                                        state["busy"] = False

                            with lock:
                                state.update(message="正在准备自动导出…", output=None)
                            threading.Thread(target=render, daemon=True).start()
                            background = True
                            self.reply({"message": "正在准备自动导出…"})
                except Exception as error:
                    self.reply({"error": str(error)}, 400)
                finally:
                    if not is_preview and not background:
                        with lock:
                            state["busy"] = False

        with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
            url = f"http://127.0.0.1:{server.server_port}{prefix}/"
            print(f"CS2 editor: {url}", flush=True)
            webbrowser.open(url)
            server.serve_forever()


if __name__ == "__main__":
    serve()
