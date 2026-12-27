import unittest
from pathlib import Path
from ghost import ghost_plan, validate_capture, safe_player
from tempfile import TemporaryDirectory

class GhostTests(unittest.TestCase):
    def test_plan_selects_actual_round_and_tick(self):
        kills=[dict(tick=t,total_rounds_played=r) for t,r in [(300,1),(600,1),(700,1),(1500,2)]]
        bounds={1:dict(start_tick=100,freeze_tick=200,end_tick=800,capture_end_tick=864),2:dict(start_tick=1000,freeze_tick=1100,end_tick=1600,capture_end_tick=1664)}
        plan=ghost_plan(kills,bounds)
        self.assertEqual(plan['selected_round'],1)
        self.assertEqual(plan['ghost_info']['tick'],700)
        self.assertEqual(plan['segments'][0]['start'],plan['segments'][1]['start'])
        self.assertEqual(plan['segments'][0]['end'],plan['segments'][1]['end'])
        self.assertEqual(plan['ghost_events'],[300,600,700])
        self.assertEqual(ghost_plan(kills,bounds,2,1500)['ghost_info']['tick'],1500)
        self.assertFalse(ghost_plan(kills,{})['clips'])
    def test_safe_player_only_real_numeric_steamid(self):
        self.assertTrue(safe_player('76561198000000000'))
        self.assertFalse(safe_player('1;quit'))
        self.assertFalse(safe_player('bot'))
    def test_capture_rejects_missing_or_different_frames(self):
        with TemporaryDirectory() as d:
            take=Path(d)
            for name in ('raw','world','viewmodel'):
                (take/name).mkdir()
                for i in range(3): (take/name/f'{i:05d}.tga').write_bytes(b'data')
            (take/'audio.wav').write_bytes(b'audio')
            self.assertEqual(validate_capture(take,3),3)
            (take/'world'/'00001.tga').unlink()
            with self.assertRaises(ValueError): validate_capture(take,3)

    def test_missing_or_unverified_hlae_is_not_ready(self):
        from ghost import hlae_ready
        with TemporaryDirectory() as d:
            path=Path(d)
            self.assertFalse(hlae_ready(path))
            (path/'HLAE.exe').write_bytes(b'wrong binary')
            self.assertFalse(hlae_ready(path))

    def test_only_own_marked_offline_process_can_be_closed(self):
        from ghost import _own_game,make_script
        script=Path('C:/local/work/offline_capture.js')
        row={'Name':'cs2.exe','CommandLine':f'cs2.exe -insecure +sv_lan 1 -afxDisableSteamStorage +mirv_script_load "{script}"'}
        self.assertTrue(_own_game(row,script))
        self.assertFalse(_own_game({'Name':'cs2.exe','CommandLine':'cs2.exe +connect example.invalid'},script))
        self.assertFalse(_own_game({'Name':'cs2.exe','CommandLine':f'cs2.exe +mirv_script_load "{script}"'},script))
        js=make_script('C:/local/demo.dem','C:/local/output',1000,1256)
        self.assertIn('mirv.isPlayingDemo()',js)
        self.assertIn('mirv.getDemoFilePath()',js)
        self.assertIn('mirv_streams edit world actionFilter',js)
        self.assertNotIn('connect ',js)

    def test_real_encode_has_two_equal_halves_and_audio(self):
        import wave,struct,math
        from PIL import Image
        import imageio_ffmpeg
        from ghost import compose_capture
        with TemporaryDirectory() as d:
            root=Path(d);take=root/'take';take.mkdir()
            for layer,mode,color in [('raw','RGB',(20,30,40)),('world','RGB',(100,110,120)),('viewmodel','RGBA',(50,60,70,128))]:
                (take/layer).mkdir()
                for i in range(30):Image.new(mode,(160,90),color).save(take/layer/f'{i:05d}.tga')
            with wave.open(str(take/'audio.wav'),'wb') as f:
                f.setnchannels(1);f.setsampwidth(2);f.setframerate(44100)
                f.writeframes(b''.join(struct.pack('<h',int(1000*math.sin(2*math.pi*440*i/44100))) for i in range(44100)))
            dest=root/'out.mp4'
            self.assertEqual(compose_capture(take,dest,30),30)
            self.assertEqual(imageio_ffmpeg.count_frames_and_secs(dest)[0],60)

    def test_web_missing_component_blocks_export(self):
        import json,subprocess,sys,queue,threading
        from urllib.request import Request,urlopen
        from urllib.error import HTTPError
        code = r'''
import web_app
from pathlib import Path
web_app.read_demo=lambda _: ([dict(tick=640,total_rounds_played=1,attacker_identity='76561198000000000',attacker_team_num=2,user_identity='victim',user_team_num=3,weapon='ak47',headshot=True)],{'Player [1]':'76561198000000000'})
web_app.read_round_boundaries=lambda _: {1:dict(start_tick=100,freeze_tick=200,end_tick=800,capture_end_tick=864,players=['76561198000000000'])}
web_app.hlae_ready=lambda:False
web_app.RECORDER=Path('app.py')
web_app.webbrowser.open=lambda _:None
web_app.serve()
'''
        proc=subprocess.Popen([sys.executable,'-B','-c',code],cwd=Path(__file__).resolve().parents[1],stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True)
        lines=queue.Queue();reader=threading.Thread(target=lambda:lines.put(proc.stdout.readline()),daemon=True);reader.start()
        try:
            url=lines.get(timeout=10).strip().removeprefix('CS2 editor: ')
            def post(route,body):
                with urlopen(Request(url+route,data=body,method='POST'),timeout=10) as r:return json.load(r)
            with urlopen(url+'status',timeout=10) as r:state=json.load(r)
            self.assertTrue(state['ready']);self.assertFalse(state['ghost_ready'])
            post('demo',b'fixture')
            from ghost import MODE
            from app import ALL
            payload=json.dumps(dict(player='Player [1]',mode=MODE,weapon=ALL,ghostConsent=True)).encode()
            self.assertEqual(post('preview',payload)['clips'],2)
            with self.assertRaises(HTTPError) as cm:post('export',payload)
            self.assertEqual(cm.exception.code,400)
            self.assertIn('HLAE',json.load(cm.exception)['error'])
        finally:
            proc.terminate();proc.wait(timeout=5);reader.join(timeout=2);proc.stdout.close()
