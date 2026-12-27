"""Offline FFmpeg quality checks; no game process or real demo needed."""
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from app import encode_clips
from capture_settings import capture_span

try:
    import imageio_ffmpeg
    FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()
except ImportError:
    FFMPEG = shutil.which('ffmpeg')


@unittest.skipUnless(FFMPEG, 'FFmpeg required')
class EncoderQualityTests(unittest.TestCase):
    def run_ffmpeg(self, *args):
        return subprocess.run([FFMPEG, '-hide_banner', '-loglevel', 'error', '-nostdin', *args],
                              check=True, capture_output=True).stdout

    def pixel(self, path, when, x=80, y=60):
        raw = self.run_ffmpeg('-ss', str(when), '-i', str(path), '-frames:v', '1', '-an',
                              '-vf', f'crop=2:2:{x}:{y},format=rgb24', '-f', 'rawvideo', '-')
        self.assertEqual(12, len(raw))
        return raw[:3]

    def test_preroll_is_discarded_transitions_keep_center_and_audio(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            first, second, out = root/'first.mp4', root/'second.mp4', root/'output.mp4'
            self.run_ffmpeg('-f', 'lavfi', '-i', 'color=red:s=160x120:r=30:d=2.5',
                            '-f', 'lavfi', '-i', 'color=green:s=160x120:r=30:d=2',
                            '-f', 'lavfi', '-i', 'aevalsrc=0.99*sin(2*PI*440*t):d=4.5',
                            '-filter_complex', '[0:v][1:v]concat=n=2:v=1:a=0[v]', '-map', '[v]', '-map', '2:a',
                            '-c:v', 'libx264', '-c:a', 'aac', str(first))
            self.run_ffmpeg('-f', 'lavfi', '-i', 'color=blue:s=160x120:r=30:d=2',
                            '-f', 'lavfi', '-i', 'aevalsrc=0.99*sin(2*PI*440*t):d=2',
                            '-c:v', 'libx264', '-c:a', 'aac', str(second))
            _, _, start, end = capture_span(20, 22, first=True)
            with patch.dict(sys.modules, {'imageio_ffmpeg': SimpleNamespace(get_ffmpeg_exe=lambda: FFMPEG)}):
                encode_clips(out, [(str(first), start, end, None, []), (str(second), 0, 2, None, [])],
                             lambda _: None, montage=True, broadcast=True)
            # Center stays the first/second clip color all the way through
            # the transition. The red loading fixture must never appear.
            for when in (0.04, 1.90, 1.96):
                r, g, b = self.pixel(out, when)
                self.assertGreater(g, r + 60)
                self.assertGreater(g, b + 60)
            for when in (2.08, 2.15, 3.90):
                r, g, b = self.pixel(out, when)
                self.assertGreater(b, r + 100)
                self.assertGreater(b, g + 100)
            audio = self.run_ffmpeg('-i', str(out), '-map', '0:a:0', '-f', 's16le', '-')
            self.assertGreater(len(audio), 200000)
            samples = memoryview(audio).cast('h')
            self.assertLess(max(abs(value) for value in samples), 32767)

    def test_silent_source_can_still_export(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source, out = root/'silent.mp4', root/'result.mp4'
            self.run_ffmpeg('-f', 'lavfi', '-i', 'color=green:s=160x120:r=30:d=1', '-c:v', 'libx264', str(source))
            with patch.dict(sys.modules, {'imageio_ffmpeg': SimpleNamespace(get_ffmpeg_exe=lambda: FFMPEG)}):
                encode_clips(out, [(str(source), 0, 1, None, [])], lambda _: None, montage=True)
            self.assertTrue(out.is_file())
            self.assertGreater(self.pixel(out, 0.05)[1], 100)


if __name__ == '__main__':
    unittest.main()
