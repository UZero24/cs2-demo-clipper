"""Exercise the actual local web export entry point using offline generated frames."""
import json
from pathlib import Path
import os
import queue
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from urllib.request import Request, urlopen

try:
    import imageio_ffmpeg
    FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()
except ImportError:
    import shutil
    FFMPEG = shutil.which('ffmpeg')

PROJECT = Path(__file__).resolve().parents[1]
SERVER = r'''
import os, sys
from pathlib import Path
from types import SimpleNamespace
from app import encode_clips
from capture_settings import capture_span

sys.modules['imageio_ffmpeg'] = SimpleNamespace(get_ffmpeg_exe=lambda: os.environ['CS2_FIXTURE_FFMPEG'])

def fake_record(demo, dest, player, name, clips, progress, advanced, montage, *, broadcast, emphasis_ticks=(), rhythm="off"):
    assert montage and broadcast and rhythm == "balanced"
    assert player == '1'
    assert emphasis_ticks == [640, 832]
    assert [(a,b) for a,b,_,_ in clips] == [(6.5, 15.25)]
    sources=[]
    for index,(a,b,initial,updates) in enumerate(clips):
        _,_,start,end=capture_span(a,b,first=index==0)
        sources.append((os.environ['CS2_FIXTURE_VIDEO'],start,end,initial,updates))
    encode_clips(dest,sources,progress,advanced,montage,broadcast=broadcast)

sys.modules['recorder'] = SimpleNamespace(RECORDER=Path('app.py'), record_demo=fake_record)
import web_app
web_app.read_demo=lambda _: ([{'tick': tick, 'total_rounds_played': 1,
    'attacker_identity': '1', 'attacker_team_num': 2, 'user_identity': str(tick),
    'user_team_num': 3, 'weapon': 'ak47', 'headshot': True} for tick in (640,832)],
    {'Selected [1]': '1'})
web_app.webbrowser.open=lambda _: None
web_app.serve()
'''


@unittest.skipUnless(FFMPEG, 'FFmpeg required')
class WebQualityExportTests(unittest.TestCase):
    def test_web_preview_export_download_matches_timeline(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory)/'capture.mp4'
            subprocess.run([FFMPEG,'-hide_banner','-loglevel','error','-f','lavfi','-i','color=green:s=160x120:r=30:d=12',
                            '-f','lavfi','-i','aevalsrc=0.2*sin(2*PI*440*t):d=12','-c:v','libx264','-c:a','aac',str(source)],check=True)
            env={**os.environ,'CS2_FIXTURE_FFMPEG':FFMPEG,'CS2_FIXTURE_VIDEO':str(source)}
            proc=subprocess.Popen([sys.executable,'-B','-c',SERVER],cwd=PROJECT,env=env,
                                  stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True)
            lines=queue.Queue()
            reader=threading.Thread(target=lambda: lines.put(proc.stdout.readline()),daemon=True)
            reader.start()
            try:
                started=lines.get(timeout=10).strip()
                self.assertTrue(started.startswith('CS2 editor: '),started)
                url=started.removeprefix('CS2 editor: ')
                def post(route,body):
                    with urlopen(Request(url+route,data=body,method='POST'),timeout=10) as request: return json.load(request)
                def get(route):
                    with urlopen(url+route,timeout=10) as response: return json.load(response)
                post('demo',b'synthetic parser fixture')
                payload=json.dumps({'player':'Selected [1]','mode':'单回合特剪','weapon':'全部枪械',
                    'highlights':['headshot'],'round':1,'advanced':None,'counter':'仅击杀',
                    'showLabel':False,'transition':'broadcast'}).encode()
                plan=post('preview',payload)
                self.assertEqual(8.75,plan['duration_seconds'])
                post('export',payload)
                for _ in range(120):
                    status=get('status')
                    if not status['busy']: break
                    time.sleep(0.2)
                self.assertTrue(status['download'],status)
                dest=Path(directory)/'download.mp4'
                with urlopen(url+'download',timeout=10) as response:
                    dest.write_bytes(response.read())
                    self.assertEqual('video/mp4',response.headers['Content-Type'])
                result=subprocess.run([FFMPEG,'-hide_banner','-loglevel','error','-i',str(dest),'-an','-vf','scale=1:1,format=rgb24','-f','rawvideo','-'],check=True,capture_output=True)
                frames=len(result.stdout)//3
                self.assertLessEqual(abs(frames/30-plan['duration_seconds']),0.11)
            finally:
                proc.terminate()
                try: proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill();proc.wait(timeout=5)
                reader.join(timeout=2)
                proc.stdout.close()

if __name__=='__main__': unittest.main()
