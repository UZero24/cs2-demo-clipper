"""Validated advanced capture settings shared by the web editor and encoder."""
from dataclasses import dataclass
import re

DEFAULT_CAPTURE_SIZE = (1920, 1080)
DEFAULT_CAPTURE_FPS = 30
CAPTURE_LEAD_IN_SECONDS = 2.5


def capture_span(start, end, *, first=False):
    """Warm up the first capture of a new CS2 run, then discard preroll.

    CSVG starts recording at the requested demo tick. A fresh game run can
    render the map loading overlay for its opening frames. Give it a little
    extra game time without changing the planned visible clip or counters.
    Avoid overlapping adjacent captures in the same run.
    """
    start_tick, end_tick = round(start * 64), round(end * 64)
    if first:
        capture_tick = max(min(start_tick, 96), start_tick - round(CAPTURE_LEAD_IN_SECONDS * 64))
    else:
        capture_tick = start_tick
    return capture_tick, end_tick, (start_tick - capture_tick) / 64, (end_tick - capture_tick) / 64


# CSVG v0.10.1 uses wall-clock playback timeout = game duration + 30s.
# A 60fps render can exceed it on a busy machine. Break long high-frame-rate
# captures inside a single invocation; keep the final edit continuous.
MAX_CAPTURE_RESTARTS = 1
HIGH_FPS_CHUNK_SECONDS = 8.0


def split_capture_clip(clip, middle):
    start, end, initial, updates = clip
    offset = middle - start
    before = [(t, text) for t, text in updates if t < offset]
    after = [(t - offset, text) for t, text in updates if t >= offset]
    return ((start, middle, initial, before),
            (middle, end, before[-1][1] if before else initial, after))


def capture_chunks(clips, fps, *, continuous=False):
    if fps < 60 and not continuous:
        return list(clips)
    limit = HIGH_FPS_CHUNK_SECONDS if fps >= 60 else 12.0 if fps >= 30 else 16.0
    result = []
    for clip in clips:
        while clip[1] - clip[0] > limit:
            remaining = clip[1] - clip[0]
            # Avoid creating a sub-second last clip if the span barely exceeds the cap.
            middle = round((clip[0] + clip[1]) * 32) / 64 if remaining <= limit + 2 else clip[0] + limit
            first, clip = split_capture_clip(clip, middle)
            result.append(first)
        result.append(clip)
    return result


def continuous_capture_seams(bounds):
    return {i for i in range(1, len(bounds)) if abs(bounds[i][0] - bounds[i - 1][1]) < 1 / 128}


def capture_kill_moments(bounds, kill_ticks):
    times = sorted(set(tick / 64 for tick in kill_ticks))
    return [[moment - start for moment in times if start <= moment < end] for start, end in bounds]


def retry_capture(clip, failure, restarts):
    if failure != "timeout" or restarts >= MAX_CAPTURE_RESTARTS or clip[1] - clip[0] < 4:
        return None
    return split_capture_clip(clip, round((clip[0] + clip[1]) * 32) / 64)


class CaptureLogProgress:
    """Parse the official CLI plain output without treating failed attempts as success."""
    def __init__(self, base, count):
        self.base, self.count = base, count
        self.success = set()
        self.failure = None

    def feed(self, line):
        line = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", line)
        lower = line.lower()
        if "image pipe encode failed" in lower or "encoder exited" in lower:
            self.failure = "encoder"
        elif "waitforendtick" in lower and "timed out" in lower and self.failure != "encoder":
            self.failure = "timeout"
        match = re.search(r"Clip\s+(\d+)/(\d+)", line, re.I)
        if not match or int(match[2]) != self.count:
            return None
        index = int(match[1])
        if not 1 <= index <= self.count:
            return None
        success = re.search(r"Clip\s+\d+/\d+:\s+" + re.escape(self.base) + r"_(\d+)\.mp4\b", line, re.I)
        if success and int(success[1]) == index - 1:
            self.success.add(index)
            return "已完成", index, 100
        labels = {"loading demo": "载入 Demo", "preparing capture": "准备录制", "recording": "录制", "finalizing": "封装片段"}
        for phase, label in labels.items():
            if "(" + phase + ")" in lower:
                percent = re.search(r"(\d{1,3})%", line)
                return label, index, min(100, int(percent[1])) if percent and phase == "recording" else None
        if " started:" in lower:
            return "准备录制", index, None
        return None

    def completed_prefix(self):
        completed = 0
        while completed + 1 in self.success:
            completed += 1
        return completed


SIZES = {
    "16:9": [(1280, 720), (1920, 1080), (2560, 1440)],
    "4:3": [(1024, 768), (1280, 960), (1440, 1080)],
    "16:10": [(1280, 800), (1680, 1050), (1920, 1200)],
}


@dataclass(frozen=True)
class CaptureSettings:
    width: int
    height: int
    fps: int
    crf: int
    camera: str
    fov: int
    radar: float
    zoom: float
    position: str
    x: float
    y: float
    fontSize: int

    @classmethod
    def from_request(cls, data):
        if data is None:
            return None
        if not isinstance(data, dict):
            raise ValueError("高级设置格式无效。")

        def choice(key, choices):
            value = data.get(key)
            if type(value) not in (str, int) or value not in choices:
                raise ValueError(f"不支持的高级设置：{key}")
            return value

        def number(key, low, high):
            value = data.get(key)
            if type(value) not in (int, float) or not low <= value <= high:
                raise ValueError(f"高级设置 {key} 超出范围。")
            return value

        ratio = choice("ratio", SIZES.keys())
        sizes = {f"{w}x{h}": (w, h) for w, h in SIZES[ratio]}
        width, height = sizes[choice("size", sizes.keys())]
        return cls(width, height, choice("fps", (24, 30, 60)), choice("crf", (16, 18, 23)),
                   choice("camera", ("eyes", "chase")), choice("fov", range(54, 69)),
                   number("radar", 0.8, 1.3), number("zoom", 0.25, 1),
                   choice("position", ("radar", "custom")), number("x", 0, 100), number("y", 0, 94), choice("fontSize", range(16, 73)))

    def setup_commands(self):
        commands = [f"cl_hud_radar_scale {self.radar:.2f}", "cl_radar_scale_dynamic 0",
                    f"cl_radar_scale {self.zoom:.2f}", f"spec_mode {3 if self.camera == 'chase' else 1}"]
        if self.camera == "eyes":
            commands.append(f"viewmodel_fov {self.fov:d}")
        return commands

    def subtitle_layout(self):
        if self.position == "radar":
            return 7, round(12 * self.height / 720), round((44 + 250 * self.radar) * self.height / 720)
        return (7 if self.x <= 50 else 9), round(self.width * self.x / 100), round(self.height * self.y / 100)
