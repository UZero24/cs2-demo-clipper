"""Quality regression tests for real clip selection and encode filters."""
import tempfile
import unittest
from pathlib import Path

from app import ALL, make_clips, select_events, broadcast_transition, write_counter
import capture_settings


def event(seconds, round_id):
    return {'tick': round(seconds * 64), 'total_rounds_played': round_id,
            'attacker_identity': 'player', 'user_identity': str(seconds),
            'attacker_team_num': 2, 'user_team_num': 3, 'weapon': 'ak47', 'headshot': True}


class ClipQualityTests(unittest.TestCase):
    def test_single_round_preserves_build_up_and_last_reaction(self):
        selected = [event(20, 1), event(25, 1), event(29, 1)]
        clips = make_clips(selected, selected, 0, 64, 100, style='不显示', montage=True)
        self.assertEqual([(16.5, 31.25)], [(start, end) for start, end, _, _ in clips])

    def test_large_same_round_gap_still_cuts(self):
        selected = [event(15, 1), event(45, 1)]
        clips = make_clips(selected, selected, 0, 64, 100, style='不显示', montage=True)
        self.assertEqual([(11.5, 16.5), (42.0, 47.25)], [(start, end) for start, end, _, _ in clips])

    def test_micro_gap_between_rounds_is_not_closed(self):
        selected = [event(15, 1), event(21.5, 2)]
        clips = make_clips(selected, selected, 0, 64, 100, style='不显示', montage=True)
        self.assertEqual(2, len(clips))

    def test_default_round_prefers_complete_higher_multikill(self):
        selected = [event(10, 1), event(20, 1), *[event(50 + i * 3, 2) for i in range(5)]]
        choice, _ = select_events(selected, 'player', '单回合特剪', ALL)
        self.assertEqual(5, len(choice))
        self.assertEqual({2}, {e['total_rounds_played'] for e in choice})
        explicit, _ = select_events(selected, 'player', '单回合特剪', ALL, round_id=1)
        self.assertEqual(2, len(explicit))

    def test_capture_lead_in_only_first_clip_preserves_planned_duration(self):
        self.assertTrue(hasattr(capture_settings, "capture_span"))
        capture_span = capture_settings.capture_span
        first = capture_span(20, 29, first=True)
        subsequent = capture_span(45, 54, first=False)
        self.assertEqual((1120, 1856, 2.5, 11.5), first)
        self.assertEqual((2880, 3456, 0.0, 9.0), subsequent)
        self.assertEqual((192, 384, 0.0, 3.0), capture_span(3, 6, first=False))

    def test_capture_quality_default_is_full_hd_30fps(self):
        self.assertEqual((1920, 1080), getattr(capture_settings, "DEFAULT_CAPTURE_SIZE", None))
        self.assertEqual(30, getattr(capture_settings, "DEFAULT_CAPTURE_FPS", None))

    def test_broadcast_transition_respects_center_of_frame(self):
        filters = broadcast_transition(4, enters=True, exits=True)
        self.assertTrue(filters)
        for f in filters:
            self.assertNotIn('w=iw:', f)
            self.assertNotIn('color=white@', f)
            self.assertIn('w=iw*0.04', f)

    def test_counter_has_readable_outline(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'counter.ass'
            write_counter(path, 2.0, '3', [], None)
            style = next(l for l in path.read_text().splitlines() if l.startswith('Style:')).split(',')
            self.assertGreater(float(style[16]), 0)


if __name__ == '__main__':
    unittest.main()
