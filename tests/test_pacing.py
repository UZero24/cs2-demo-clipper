import unittest
from pacing import build_pacing, slice_pacing, output_time

class PacingTests(unittest.TestCase):
    def test_preserves_approaches_and_changes_only_long_gaps(self):
        plan=build_pacing([(0,20)], [2,8,17], 'balanced')
        self.assertLess(output_time(plan,20),20)
        for t in [2,8]:
            self.assertAlmostEqual(output_time(plan,t+.4)-output_time(plan,t-.6),1)
        self.assertGreater(output_time(plan,17.4)-output_time(plan,17-.2),.6)
        self.assertAlmostEqual(sum((b-a)/r for a,b,r in slice_pacing(plan,0,8))+sum((b-a)/r for a,b,r in slice_pacing(plan,8,20)),output_time(plan,20))
    def test_off_and_short_gap(self):
        self.assertEqual(build_pacing([(0,3)], [1.5], 'off'),[(0,3,1)])
        self.assertEqual(build_pacing([(0,3)], [1.5], 'balanced'),[(0,3,1)])

    def test_audio_video_encode(self):
        import tempfile, subprocess, imageio_ffmpeg
        from pathlib import Path
        from app import encode_clips
        exe=imageio_ffmpeg.get_ffmpeg_exe()
        with tempfile.TemporaryDirectory() as d:
            src=Path(d)/'src.mp4'; dst=Path(d)/'out.mp4'
            subprocess.run([exe,'-f','lavfi','-i','testsrc2=s=160x120:r=30:d=20','-f','lavfi','-i','sine=frequency=440:duration=20','-c:v','libx264','-c:a','aac',str(src)],capture_output=True,check=True)
            plan=build_pacing([(0,20)],[2,8,17],'balanced')
            encode_clips(dst,[(str(src),0,20,None,[])],lambda _:None,broadcast=True,pacing_spans=[plan])
            duration=imageio_ffmpeg.count_frames_and_secs(dst)[1]
            self.assertAlmostEqual(duration,output_time(plan,20),delta=.12)
            raw=subprocess.run([exe,'-i',str(dst),'-vn','-ac','1','-ar','44100','-f','s16le','-'],capture_output=True,check=True).stdout
            import numpy as np
            samples=np.frombuffer(raw,dtype=np.int16)
            cursor=int(output_time(plan,4)*44100)
            part=samples[cursor:cursor+22050].astype(float)
            freq=np.argmax(np.abs(np.fft.rfft(part*np.hanning(len(part)))))*44100/len(part)
            self.assertAlmostEqual(freq,440,delta=5)
            self.assertAlmostEqual(len(samples)/44100,duration,delta=.12)

    def test_real_multikill_across_separate_capture_windows(self):
        from pacing import decisive_ticks
        windows=[(0,5),(10,15),(20,25)]
        events=[dict(tick=128,total_rounds_played=1),dict(tick=768,total_rounds_played=1),dict(tick=1408,total_rounds_played=1),dict(tick=1728,total_rounds_played=1)]
        self.assertEqual(decisive_ticks(events,windows),[1408])
        plan=build_pacing(windows,[2,12,22],'balanced',key_moments=[22])
        self.assertTrue(any(a<22<b and r<1 for a,b,r in plan))

    def test_silent_source_retime_and_preroll(self):
        import tempfile, subprocess, imageio_ffmpeg
        from pathlib import Path
        from app import encode_clips
        exe=imageio_ffmpeg.get_ffmpeg_exe()
        with tempfile.TemporaryDirectory() as d:
            src=Path(d)/'src.mp4'; dst=Path(d)/'out.mp4'
            subprocess.run([exe,'-f','lavfi','-i','testsrc2=s=160x120:r=30:d=10','-c:v','libx264',str(src)],capture_output=True,check=True)
            plan=[(0,2,1),(2,4,1.5),(4,7,1)]
            encode_clips(dst,[(str(src),2,9,None,[])],lambda _:None,broadcast=True,pacing_spans=[plan])
            self.assertAlmostEqual(imageio_ffmpeg.count_frames_and_secs(dst)[1],output_time(plan,7),delta=.1)
