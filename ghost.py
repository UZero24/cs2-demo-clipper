"""Explicit local-only HLAE capture for paired ghost and original Demo views."""
from pathlib import Path
import hashlib
import json
import os
import re
import subprocess
import tempfile
import time

MODE = "\u5e7d\u7075\u56de\u653e"
FPS = 30
SIZE = (1280,720)
HLAE_MANIFEST = Path(__file__).with_name("hlae-2.194.0-executable-hashes.json")

def safe_player(player):
    return bool(re.fullmatch(r"7656119[0-9]{10}",str(player)))

def locate_hlae():
    default=Path.home()/"AppData/Local/Programs/CS2 Ghost Replay HLAE"
    return Path(os.environ.get("CS2_GHOST_HLAE_DIR",str(default))).resolve()

def hlae_ready(root=None):
    root=Path(root or locate_hlae())
    try:
        hashes=json.loads(HLAE_MANIFEST.read_text(encoding="utf-8"))
        installed={p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file() and p.suffix.lower() in (".exe",".dll")}
        return installed==set(hashes) and all(hashlib.sha256((root/name).read_bytes()).hexdigest()==digest
                                              for name,digest in hashes.items())
    except (OSError,ValueError):
        return False

def ghost_plan(kills,bounds,requested=None,requested_tick=None):
    empty={"events":0,"clips":0,"rounds":[],"selected_round":None,"duration_seconds":0,
           "segments":[],"ghost_events":[],"ghost_info":None,"reason":"\u6ca1\u6709\u53ef\u786e\u8ba4\u7684\u56de\u5408\u51fb\u6740\u7247\u6bb5\u3002"}
    available={}
    for r,b in bounds.items():
        if b.get("freeze_tick") is None: continue
        start=max(96,b["freeze_tick"]);end=b["capture_end_tick"]
        if end<=start:continue
        ticks=sorted({e["tick"] for e in kills if e.get("total_rounds_played")==r and start<=e["tick"]<end})
        if ticks: available[r]=(start,end,ticks)
    if not available:return empty
    chosen=requested if requested in available else max(available,key=lambda r:(len(available[r][2]),-r))
    first,last,ticks=available[chosen]
    tick=requested_tick if requested_tick in ticks else ticks[-1]
    start=max(first,tick-128);end=min(last,tick+128)
    if end-start<64:return empty
    seconds=(end-start)/64
    return {"events":len([t for t in ticks if start<=t<end]),"clips":2,"rounds":sorted(available),
            "selected_round":chosen,"duration_seconds":seconds*2,
            "segments":[{"start":start/64,"end":end/64,"output_duration":seconds} for _ in range(2)],
            "ghost_events":ticks,"ghost_info":{"tick":tick,"start_tick":start,"end_tick":end,"fps":FPS,"size":SIZE},
            "reason":""}

def validate_capture(take,expected):
    take=Path(take)
    streams=[sorted(p.name for p in (take/d).glob("*.tga")) for d in ("raw","world","viewmodel")]
    n=len(streams[0])
    if not n or abs(n-expected)>3 or any(s!=streams[0] for s in streams) or streams[0]!=[f"{i:05d}.tga" for i in range(n)]:
        raise ValueError("\u4e09\u8def\u5e27\u5e8f\u5217\u4e0d\u5b8c\u6574\u6216\u4e0d\u5bf9\u9f50\uff0c\u4e0d\u5408\u6210\u3002")
    if not (take/"audio.wav").is_file():
        raise ValueError("\u539f\u59cb\u56de\u653e\u97f3\u9891\u7f3a\u5931\u3002")
    return n

def make_script(demo,output,start,end):
    # Only operate when the actual selected local Demo is playing.
    template=r'''
"use strict";
{
 const expected=EXPECTED.toLowerCase().replace(/\\/g,'/');
 const folder=OUTPUT;
 const seek=SEEK,start=START,end=END;
 let state=0, stopAt=0;
 mirv.events.clientFrameStageNotify.on('clipper-local-ghost',(e)=>{
   if(e.isBefore || !mirv.isPlayingDemo())return;
   const demo=mirv.getDemoFilePath();
   if(!demo || demo.toLowerCase().replace(/\\/g,'/')!==expected)return;
   const tick=mirv.getDemoTick();
   if(tick===undefined)return;
   if(state===0 && tick>=96){
     state=1;
     mirv.exec('mirv_streams add normal raw; mirv_streams edit raw capture beforeUi; mirv_streams add world world; mirv_streams edit world actionFilter addEx "name=materials/decals/blood\\*" action=noDraw; mirv_streams add viewModelMatte viewmodel; mirv_streams record fps 30');
     mirv.exec('demo_gototick '+seek);
     mirv.exec('demo_resume');
     return;
   }
   if(state===1 && tick>=start && tick<start+12){
     state=2;
     mirv.exec('mirv_streams record name "'+folder+'/tick-'+tick+'"; mirv_streams record start');
     return;
   }
   if(state===1 && tick>=end){state=3;stopAt=Date.now();mirv.exec('demo_pause');return;}
   if(state===2 && tick>=end){state=3;stopAt=Date.now();mirv.exec('mirv_streams record end; demo_pause');return;}
   if(state===3 && Date.now()-stopAt>1500){state=4;mirv.exec('quit');}
 });
}
'''
    return template.replace("EXPECTED",json.dumps(str(Path(demo).resolve()))).replace("OUTPUT",json.dumps(str(Path(output).resolve()).replace("\\","/"))).replace("SEEK",str(max(96,start-56))).replace("START",str(start)).replace("END",str(end))

def _inspect_processes():
    # Only inspect named capture processes and Steam game executable paths, not other command lines.
    ps=r"""$ErrorActionPreference='Stop'; @(Get-CimInstance Win32_Process | Where-Object {$_.Name -in @('cs2.exe','csvg.exe','HLAE.exe') -or ($_.ExecutablePath -like '*\steamapps\common\*' -and $_.Name -notin @('wallpaper64.exe','wallpaper32.exe')) } | ForEach-Object { [pscustomobject]@{Name=$_.Name;PID=$_.ProcessId;CommandLine=$(if($_.Name -eq 'cs2.exe'){$_.CommandLine}else{''})} }) | ConvertTo-Json -Compress"""
    result=subprocess.run(["powershell.exe","-NoProfile","-NonInteractive","-Command",ps],capture_output=True,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0),timeout=15)
    if result.returncode:raise RuntimeError("\u65e0\u6cd5\u68c0\u67e5\u6e38\u620f\u72b6\u6001\uff0c\u505c\u6b62\u5e7d\u7075\u5f55\u5236\u3002")
    data=json.loads(result.stdout.decode("utf-8-sig",errors="replace") or "[]")
    return data if isinstance(data,list) else [data]

def _own_game(row,script):
    command=row.get("CommandLine") or ""
    return row.get("Name","").lower()=="cs2.exe" and str(script).lower() in command.lower() and "-insecure" in command and "sv_lan 1" in command and "-afxDisableSteamStorage" in command

def compose_capture(take,destination,expected,ghost_audio=False):
    import imageio_ffmpeg
    take=Path(take);destination=Path(destination).resolve()
    count=validate_capture(take,expected)
    duration=count/FPS
    exe=imageio_ffmpeg.get_ffmpeg_exe()
    font="Microsoft YaHei UI"
    # Sidecar labels on the actual timeline; no invented kill counter.
    labels=take/"ghost-labels.ass"
    def ass(t):
        cs=round(t*100);m,s=divmod(cs,6000)
        return f"0:{m:02d}:{s//100:02d}.{s%100:02d}"
    labels.write_text("[Script Info]\nScriptType: v4.00+\nPlayResX: 1280\nPlayResY: 720\n[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\nStyle: Default,"+font+",24,&H00FFFFFF,&H00FFFFFF,&H40000000,&H80000000,0,0,0,0,100,100,0,0,3,1,0,7,18,18,18,1\n[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"+f"Dialogue: 0,{ass(0)},{ass(duration)},Default,,0,0,0,,\u827a\u672f\u91cd\u73b0 \u00b7 \u9690\u53bb\u5176\u4ed6\u4eba\u7269\nDialogue: 0,{ass(duration)},{ass(duration*2)},Default,,0,0,0,,\u539f\u59cb Demo \u00b7 \u540c\u4e00\u955c\u5934\n",encoding="utf-8")
    args=[exe,"-hide_banner","-loglevel","error","-nostdin","-y"]
    for layer in ("world","viewmodel","raw"):
        args+=["-framerate",str(FPS),"-i",str(take/layer/"%05d.tga")]
    args+=["-i",str(take/"audio.wav"),"-f","lavfi","-i","anullsrc=channel_layout=stereo:sample_rate=44100"]
    audio=f"aformat=sample_rates=44100:channel_layouts=stereo,apad,atrim=duration={duration},asetpts=PTS-STARTPTS"
    if ghost_audio: ag=f"[3:a]asplit=2[ga0][ra0];[ga0]{audio}[ga];[ra0]{audio}[ra]"
    else: ag=f"[4:a]{audio}[ga];[3:a]{audio}[ra]"
    graph=f"[0:v][1:v]overlay=format=auto:shortest=1,format=yuv420p[g];[2:v]format=yuv420p[r];{ag};[g][ga][r][ra]concat=n=2:v=1:a=1[v0][a];[v0]subtitles=ghost-labels.ass[v]"
    args+=["-filter_complex",graph,"-map","[v]","-map","[a]","-c:v","libx264","-preset","fast","-crf","18","-r",str(FPS),"-c:a","aac","-b:a","192k","-movflags","+faststart",str(destination)]
    result=subprocess.run(args,cwd=take,capture_output=True,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
    if result.returncode:raise RuntimeError("\u5e7d\u7075\u89c6\u9891\u5408\u6210\u5931\u8d25\u3002")
    frames,_=imageio_ffmpeg.count_frames_and_secs(destination)
    if frames!=count*2:raise RuntimeError("\u6210\u7247\u5e27\u6570\u4e0e\u53cc\u8f68\u8ba1\u5212\u4e0d\u4e00\u81f4\u3002")
    return count

def record_ghost(demo,destination,player,info,progress,*,ghost_audio=False):
    import msvcrt
    from recorder import game_directory
    if not safe_player(player):raise ValueError("\u5e7d\u7075\u56de\u653e\u9700\u8981\u771f\u5b9e\u903b\u8f91\u9009\u624b SteamID\u3002")
    root=locate_hlae()
    if not hlae_ready(root):raise RuntimeError("HLAE 2.194.0 \u7f3a\u5931\u6216\u7248\u672c\u6821\u9a8c\u5931\u8d25\u3002")
    lock_path=Path(tempfile.gettempdir())/"cs2-editor-recording.lock"
    with lock_path.open("a+b") as lock:
        lock.seek(0)
        try:msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        except OSError as error:raise RuntimeError("\u5df2\u6709\u5176\u4ed6\u5f55\u5236\u4efb\u52a1\u3002") from error
        if _inspect_processes():raise RuntimeError("\u8bf7\u5148\u9000\u51fa CS2\u3001\u4efb\u4f55 Steam \u6e38\u620f\u6216\u5176\u4ed6\u5f55\u5236\u7ec4\u4ef6\u3002")
        with tempfile.TemporaryDirectory(prefix="cs2-ghost-",dir=Path(destination).resolve().parent) as d:
            work=Path(d); cfg=work/"config";cfg.mkdir(); output=work/"capture";output.mkdir()
            script=work/"offline_capture.js"
            start,end=int(info["start_tick"]),int(info["end_tick"])
            script.write_text(make_script(demo,output,start,end),encoding="utf-8")
            exe=game_directory()/"game/bin/win64/cs2.exe"
            cmdline=f'-steam -insecure +sv_lan 1 -console -sw -w {SIZE[0]} -h {SIZE[1]} -afxDisableSteamStorage +mirv_pov x{player} +mirv_script_load "{script}" +playdemo "{Path(demo).resolve()}"'
            args=[str(root/"HLAE.exe"),"-noConfig","-customLoader","-noGui","-autoStart","-hookDllPath",str(root/"x64/AfxHookSource2.dll"),"-programPath",str(exe),"-cmdLine",cmdline,"-addEnv",f"USRLOCALCSGO={cfg}"]
            progress("\u542f\u52a8\u72ec\u7acb\u79bb\u7ebf Demo \u591a\u8f68\u5f55\u5236\u2026")
            proc=subprocess.Popen(args,cwd=root)
            deadline=time.monotonic()+120
            seen=False
            try:
                while time.monotonic()<deadline:
                    rows=_inspect_processes()
                    own=[r for r in rows if _own_game(r,script)]
                    if own:seen=True
                    takes=list(output.glob("tick-*/take*"))
                    if takes:
                        n=len(list((takes[0]/"raw").glob("*.tga")))
                        progress(f"\u79bb\u7ebf\u591a\u8f68\u5f55\u5236 \u00b7 \u5df2\u6536\u96c6 {n} \u5e27")
                    if not own and (seen or takes):break
                    if proc.poll() not in (None,0) and not own:raise RuntimeError("HLAE \u542f\u52a8\u5931\u8d25\u3002")
                    time.sleep(1)
                else:raise RuntimeError("\u79bb\u7ebf\u4e09\u8f68\u5f55\u5236\u8d85\u65f6\u3002")
                if len(takes)!=1:raise RuntimeError("\u6ca1\u6709\u4ea7\u751f\u552f\u4e00\u6709\u6548\u7684\u5f55\u5236\u7ec4\u3002")
                actual=int(takes[0].parent.name.removeprefix("tick-"))
                if not start<=actual<start+12:raise RuntimeError("\u5b9e\u9645\u5f00\u59cb Tick \u4e0d\u5728\u9884\u8ba1\u533a\u95f4\u3002")
                progress("\u68c0\u67e5\u540c\u5e27\u5bf9\u9f50\u5e76\u5408\u6210\u5e7d\u7075\u53cc\u8f68\u2026")
                return compose_capture(takes[0],destination,round((end-start)/64*FPS),ghost_audio)
            finally:
                # Never taskkill another game. Confirm our unique script and offline markers.
                for row in _inspect_processes():
                    if _own_game(row,script):
                        pid=int(row["PID"])
                        subprocess.run(["taskkill","/PID",str(pid)],capture_output=True,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
                        time.sleep(1)
                        if any(r.get("PID")==pid and _own_game(r,script) for r in _inspect_processes()):
                            subprocess.run(["taskkill","/F","/PID",str(pid)],capture_output=True,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
                if proc.poll() is None:proc.terminate()

