import unittest

from app import ALL, make_clips, select_events


def kill(tick, round_id, weapon="ak47", headshot=True):
    return {
        "tick": tick,
        "total_rounds_played": round_id,
        "attacker_identity": "selected",
        "attacker_name": "Selected",
        "attacker_team_num": 2,
        "user_identity": f"opponent-{tick}",
        "user_name": "Opponent",
        "user_team_num": 3,
        "weapon": weapon,
        "headshot": headshot,
    }


class ClipSelectionTests(unittest.TestCase):
    def setUp(self):
        self.events = [
            kill(640, 1),
            kill(832, 1, "awp", False),
            kill(1920, 3),
            kill(2240, 3, "awp", False),
            kill(3840, 5),
            kill(4032, 5, "awp", False),
        ]

    def test_single_round_respects_explicit_early_round(self):
        selected, kills = select_events(
            self.events, "selected", "单回合特剪", ALL, ["headshot"], 1
        )
        self.assertEqual([640, 832], [event["tick"] for event in selected])
        self.assertEqual(6, len(kills))

    def test_single_round_respects_explicit_middle_round(self):
        selected, _ = select_events(
            self.events, "selected", "单回合特剪", ALL, ["headshot"], 3
        )
        self.assertEqual([1920, 2240], [event["tick"] for event in selected])

    def test_single_round_default_is_first_available_round(self):
        for requested in (None, 0, 999):
            with self.subTest(requested=requested):
                selected, _ = select_events(
                    self.events, "selected", "单回合特剪", ALL, ["headshot"], requested
                )
                self.assertEqual([640, 832], [event["tick"] for event in selected])

    def test_single_round_filter_identifies_round_but_keeps_other_weapon_kills(self):
        selected, _ = select_events(
            self.events, "selected", "单回合特剪", "步枪", ["headshot"], 3
        )
        self.assertEqual([1920, 2240], [event["tick"] for event in selected])

    def test_preview_and_export_windows_merge_close_events(self):
        selected, kills = select_events(
            self.events, "selected", "全部击杀", ALL
        )
        clips = make_clips(selected, kills, 0, 64, float("inf"), style="不显示")
        self.assertEqual(
            [(5.0, 16.0), (25.0, 38.0), (55.0, 66.0)],
            [(start, end) for start, end, _, _ in clips],
        )

    def test_preview_summary_reports_union_duration_and_rounds(self):
        from app import preview_selection
        data = preview_selection(self.events, "selected", "单回合特剪", ALL, ["headshot"], 3)
        self.assertEqual(2, data["events"])
        self.assertEqual(2, data["clips"])
        self.assertEqual([1, 3, 5], data["rounds"])
        self.assertEqual(3, data["selected_round"])
        self.assertAlmostEqual(9.0, data["duration_seconds"])
        self.assertEqual(
            [{"start": 27.0, "end": 31.5}, {"start": 32.0, "end": 36.5}],
            data["segments"],
        )

    def test_preview_empty_conditions_zero_duration(self):
        from app import preview_selection
        data = preview_selection(self.events, "selected", "高光", ALL, [])
        self.assertEqual({"events": 0, "clips": 0, "rounds": [], "selected_round": None,
                          "duration_seconds": 0, "segments": []}, data)


if __name__ == "__main__":
    unittest.main()
