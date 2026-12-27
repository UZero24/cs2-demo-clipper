"""Exercise the recorder state machine with an isolated fake CSVG subprocess."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

@unittest.skipUnless(os.name == 'nt', 'Windows recorder integration')
class RecorderRetryIntegrationTests(unittest.TestCase):
    def run_capture(self, responses):
        import recorder
        from capture_settings import CaptureSettings
        settings=CaptureSettings(1920,1080,60,18,'eyes',60,1.0,.7,'radar',1,41,32)
        invocations=[]; messages=[]; outputs=[]; failure=None
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            def fake_popen(args, **kwargs):
                definition=json.loads(Path(args[-1]).read_text(encoding='utf-8'))
                invocations.append(definition)
                code, completed, reason=responses[len(invocations)-1]
                base=definition['settings']['baseFileName']
                count=len(definition['clips'])
                lines=[f'Clip 1/{count}: Player (recording) 8s: 52%']
                for n in range(completed if code else count):
                    (Path(kwargs['cwd'])/f'{base}_{n:03}.mp4').write_bytes(b'fake file; no game')
                    lines.extend([f'✓ Clip {n+1}/{count}: {base}_{n:03}.mp4']*2)
                if reason: lines.append(reason)
                lines.append(f'Completed: {completed}/{count} clips')
                class FakeProcess:
                    def __init__(self):
                        self.stdout=iter(lines); self.returncode=code
                    def __enter__(self):return self
                    def __exit__(self,*args):return False
                return FakeProcess()
            def finished(destination, clips, progress, advanced, montage, **kwargs):
                outputs.append((clips,kwargs))
            with patch.object(recorder,'game_directory',return_value=root), \
                 patch.object(recorder.subprocess,'run',return_value=SimpleNamespace(stdout=b'')), \
                 patch.object(recorder.subprocess,'Popen',side_effect=fake_popen), \
                 patch.object(recorder.tempfile,'gettempdir',return_value=str(root)):
                try:
                    recorder._capture(root/'fixture.dem',root/'out.mp4',1,'Player',
                                      [(10.,29.,'0',[(2.,'1'),(8.,'2'),(17.,'3')])],
                                      messages.append,finished,settings,True,False)
                except RuntimeError as error: failure=str(error)
            logs=list(root.glob('cs2-editor-capture-*.log'))
            self.assertEqual(1,len(logs));self.assertTrue(logs[0].stat().st_size)
        return invocations,messages,outputs,failure

    def test_timeout_resumes_only_pending_then_keeps_continuous_seams(self):
        inv,messages,out,failure=self.run_capture([(1,1,'WaitForEndTick timed out after 44.9s'),(0,0,'')])
        self.assertIsNone(failure)
        self.assertEqual(2,len(inv)); self.assertTrue(all(i['settings']['frameRate']==60 for i in inv))
        self.assertEqual(3,len(inv[0]['clips'])); self.assertEqual(3,len(inv[1]['clips']))
        self.assertEqual(1,len(out))
        clips,opts=out[0]
        self.assertEqual(4,len(clips)); self.assertAlmostEqual(19.,sum(c[2]-c[1] for c in clips))
        self.assertEqual({1,2,3},opts['continuous_seams'])
        self.assertTrue(any('52%' in m for m in messages))
        self.assertTrue(any('重试 1/1' in m for m in messages))

    def test_second_timeout_fails_without_third_launch(self):
        inv,_,out,failure=self.run_capture([(1,0,'WaitForEndTick timed out'),(1,0,'WaitForEndTick timed out')])
        self.assertEqual(2,len(inv));self.assertFalse(out);self.assertIn('30fps',failure)

    def test_encoder_failure_fails_without_restarting(self):
        inv,_,out,failure=self.run_capture([(1,1,'Image pipe encode failed: encoder exited while recording')])
        self.assertEqual(1,len(inv));self.assertFalse(out);self.assertIn('FFmpeg/NVENC',failure)
if __name__=='__main__':unittest.main()
