import unittest
import capture_settings as settings

class CaptureRetryTests(unittest.TestCase):
    def test_high_fps_long_clip_is_chunked_with_exact_events(self):
        self.assertTrue(hasattr(settings, "capture_chunks"))
        clip=(10.0, 29.0, "0", [(2,"1"),(8,"2"),(17,"3")])
        parts=settings.capture_chunks([clip],60)
        self.assertEqual([(10,18),(18,26),(26,29)],[(p[0],p[1]) for p in parts])
        self.assertEqual(("1",[(0.0,"2")]),(parts[1][2],parts[1][3]))
        self.assertEqual(("2",[(1.0,"3")]),(parts[2][2],parts[2][3]))
        self.assertEqual({1,2},settings.continuous_capture_seams([(p[0],p[1]) for p in parts]))
    def test_no_tiny_tail_for_just_over_the_limit(self):
        clip=(10.,18.125,"0",[])
        chunks=settings.capture_chunks([clip],60)
        self.assertEqual(2,len(chunks))
        self.assertTrue(all(3.0 <= b-a <= 8.0 for a,b,_,_ in chunks))
        self.assertAlmostEqual(8.125,sum(b-a for a,b,_,_ in chunks))
    def test_retry_only_one_timeout_and_never_encoder_failure(self):
        self.assertTrue(hasattr(settings,"retry_capture"))
        clip=(10.,20.,"0",[(5.,"1")])
        parts=settings.retry_capture(clip, "timeout", 0)
        self.assertEqual([(10,15),(15,20)],[(p[0],p[1]) for p in parts])
        self.assertIsNone(settings.retry_capture(clip, "timeout", 1))
        self.assertIsNone(settings.retry_capture(clip, "encoder", 0))
    def test_parser_uses_distinct_success_indexes_and_actual_percent(self):
        self.assertTrue(hasattr(settings,"CaptureLogProgress"))
        track=settings.CaptureLogProgress("sequence_2",3)
        self.assertEqual(("录制",1,52),track.feed("Clip 1/3:  Player (recording) 8s: 52%"))
        track.feed("✓ Clip 1/3: sequence_2_000.mp4 (8.0s)")
        track.feed("✓ Clip 1/3: sequence_2_000.mp4 (8.0s)")
        track.feed("Completed: 2/3 clips")
        track.feed("✗ Clip 2/3: Image pipe encode failed: csvg_001.mkv")
        self.assertEqual(1,track.completed_prefix())
        self.assertEqual("encoder",track.failure)
    def test_timeout_reported_and_non_prefix_success_not_counted(self):
        track=settings.CaptureLogProgress("sequence_0",2)
        track.feed("✓ Clip 2/2: sequence_0_001.mp4 (9s)")
        track.feed("Cs2EngineSession.PlayTickRange.WaitForEndTick timed out after 44.9s")
        self.assertEqual(0,track.completed_prefix())
        self.assertEqual("timeout",track.failure)
if __name__=="__main__": unittest.main()