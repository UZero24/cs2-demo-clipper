import unittest
from pathlib import Path
import tempfile
import app
import capture_settings as settings

class EsportsTests(unittest.TestCase):
    def test_kill_moments_preserve_exact_segment_alignment(self):
        self.assertTrue(hasattr(settings,'capture_kill_moments'))
        self.assertEqual([[1.,3.],[0.,2.]],settings.capture_kill_moments([(10.,15.),(15.,20.)],[704,832,960,1088,1280]))
    def test_emphasis_requires_real_kills_and_preserves_center(self):
        self.assertTrue(hasattr(app,'esports_emphasis'))
        self.assertEqual([],app.esports_emphasis(4,[]))
        filters=app.esports_emphasis(4,[1.0,2.5,5.0])
        self.assertIn('between(t,0.94,1.18)',filters[0])
        self.assertIn('between(t,2.44,2.68)',filters[0])
        self.assertNotIn('5.0',filters[0])
        self.assertNotIn('t=fill',''.join(filters))
    def test_counter_animates_only_at_actual_kill(self):
        with tempfile.TemporaryDirectory() as directory:
            p=Path(directory)/'count.ass'
            self.assertIn('emphasis', __import__('inspect').signature(app.write_counter).parameters)
            app.write_counter(p,4,'0',[(1,'1'),(2,'2')],emphasis=[2])
            lines=[x for x in p.read_text().splitlines() if x.startswith('Dialogue:')]
            self.assertNotIn('fscx112',lines[1])
            self.assertIn('fscx112',lines[2])
    def test_ffmpeg_movie_effect_only_near_event(self):
        import subprocess, sys
        from types import SimpleNamespace
        from unittest.mock import patch
        try:
            import imageio_ffmpeg
            ffmpeg=imageio_ffmpeg.get_ffmpeg_exe()
        except ImportError:
            import shutil
            ffmpeg=shutil.which('ffmpeg')
        if not ffmpeg:self.skipTest('FFmpeg unavailable')
        with tempfile.TemporaryDirectory() as folder:
            p=Path(folder);src=p/'source.mp4';plain=p/'plain.mp4';movie=p/'movie.mp4'
            def ff(*args):
                return subprocess.run([ffmpeg,'-hide_banner','-loglevel','error',*args],check=True,capture_output=True).stdout
            ff('-f','lavfi','-i','color=0x405eaa:s=320x180:r=30:d=3','-c:v','libx264',str(src))
            with patch.dict(sys.modules,{'imageio_ffmpeg':SimpleNamespace(get_ffmpeg_exe=lambda:ffmpeg)}):
                app.encode_clips(plain,[(str(src),0,3,None,[])],lambda _:None)
                app.encode_clips(movie,[(str(src),0,3,None,[])],lambda _:None,broadcast=True,emphasis_times=[[1.]])
            def pixels(file,when):
                return ff('-ss',str(when),'-i',str(file),'-frames:v','1','-an','-pix_fmt','rgb24','-f','rawvideo','-')
            def delta(when):
                a,b=pixels(plain,when),pixels(movie,when)
                self.assertEqual(len(a),len(b))
                return sum(abs(x-y) for x,y in zip(a,b))/len(a)
            self.assertLess(delta(.5),1.0)
            self.assertGreater(delta(1.0),2.0)
            self.assertLess(delta(1.5),1.0)

if __name__=='__main__':unittest.main()