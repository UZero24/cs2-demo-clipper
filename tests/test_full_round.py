import unittest
try:
    import rounds
except ImportError:
    rounds=None

def r(tick,number,phase):
    return {'tick':tick,'round':number,'total_rounds_played': number if phase=='end' else number-1,'is_warmup_period':False}
def kill(tick,round_id):
    return {'tick':tick,'total_rounds_played':round_id,'attacker_identity':'1','user_identity':'opponent','attacker_team_num':2,'user_team_num':3}

class FullRoundTests(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(rounds)
        self.bounds=rounds.build_round_boundaries(
            [r(0,1,'start'),r(7000,2,'start'),r(14000,3,'start')],
            [r(6400,1,'end'),r(12800,2,'end')],
            [r(1200,1,'freeze'),r(7800,2,'freeze')],
            terminal_ticks=[])
        for row in self.bounds.values():row['players']=['1']
    def test_verified_boundaries_freeze_and_round_end_increment(self):
        self.assertEqual([0,1],sorted(self.bounds))
        self.assertEqual((7000,7800,12800,12864),tuple(self.bounds[1][k] for k in ('start_tick','freeze_tick','end_tick','capture_end_tick')))
    def test_full_round_recommends_most_kills_keeps_gaps_and_final_kill(self):
        events=[kill(1500,0),kill(7900,1),kill(12800,1)]
        plan=rounds.full_round_plan(events,'1',events,self.bounds)
        self.assertEqual(1,plan['selected_round'])
        self.assertEqual(1,plan['clips'])
        self.assertEqual(2,plan['events'])
        self.assertEqual([{'start':7800/64,'end':12864/64}],plan['segments'])
    def test_manual_zero_kill_round_is_still_a_real_clip(self):
        events=[kill(7900,1)]
        plan=rounds.full_round_plan(events,'1',events,self.bounds,requested=0)
        self.assertEqual((0,1,0),(plan['selected_round'],plan['clips'],plan['events']))
    def test_include_freeze_clamps_first_round_to_supported_tick(self):
        plan=rounds.full_round_plan([], '1', [],self.bounds,requested=0,include_freeze=True)
        self.assertEqual(96/64,plan['segments'][0]['start'])
        self.assertTrue(plan['round_info']['start_clamped'])
    def test_missing_freeze_cannot_be_assumed(self):
        bounds=rounds.build_round_boundaries([r(100,1,'start')],[r(400,1,'end')],[])
        bounds[0]['players']=['1']
        self.assertEqual(0,rounds.full_round_plan([],'1',[],bounds)['clips'])
        self.assertEqual(1,rounds.full_round_plan([],'1',[],bounds,include_freeze=True)['clips'])
    def test_absent_player_is_not_an_eligible_round(self):
        self.assertEqual(0,rounds.full_round_plan([],'not-present',[],self.bounds)['clips'])
    def test_death_after_start_disclosed(self):
        events=[{'tick':8000,'total_rounds_played':1,'user_identity':'1'}]
        plan=rounds.full_round_plan(events,'1',[],self.bounds,requested=1)
        self.assertTrue(plan['round_info']['player_died'])
    def test_unknown_postroll_no_fake_end_tick_or_counter(self):
        bounds=rounds.build_round_boundaries([r(100,1,'start')],[r(400,1,'end')],[r(200,1,'freeze')]);bounds[0]['players']=['1']
        events=[{'tick':400,'total_rounds_played':0,'attacker_identity':'1'}]
        plan=rounds.full_round_plan(events,'1',events,bounds)
        self.assertEqual(400/64,plan['segments'][0]['end'])
        self.assertTrue(plan['round_info']['end_limited'])
        self.assertEqual(0,plan['events'])
    def test_counter_and_internal_capture_share_exact_boundary(self):
        from app import counter_clips
        from capture_settings import capture_chunks, continuous_capture_seams
        events=[kill(7900,1),kill(12800,1)]
        plan=rounds.full_round_plan(events,'1',events,self.bounds,requested=1)
        windows=[(s['start'],s['end']) for s in plan['segments']]
        clips=counter_clips(windows,events,0,64,style='仅击杀',show_label=False)
        self.assertEqual('0',clips[0][2])
        self.assertEqual('2',clips[0][3][-1][1])
        for fps in (24,30,60):
            chunks=capture_chunks(clips,fps,continuous=True)
            self.assertGreater(len(chunks),1)
            self.assertAlmostEqual(plan['duration_seconds'],sum(e-s for s,e,_,_ in chunks))
            self.assertEqual(set(range(1,len(chunks))),continuous_capture_seams([(s,e) for s,e,_,_ in chunks]))

if __name__=='__main__':unittest.main()
