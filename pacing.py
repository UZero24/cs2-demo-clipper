"""Deterministic event-aligned rate plan on the original demo timeline."""
def decisive_ticks(events, windows):
    groups={}
    for event in events:
        tick=event["tick"]
        if any(a<=tick/64<b for a,b in windows):
            groups.setdefault(event["total_rounds_played"],set()).add(tick)
    return sorted(max(group) for group in groups.values() if len(group)>=3)

def build_pacing(windows, moments, strength, *, key_moments=None):
    if strength not in ('off','balanced','strong'):
        raise ValueError('Unknown pacing strength')
    result=[]
    fast, slow = (1.42,.84) if strength=='balanced' else (1.65,.72)
    for start,end in windows:
        hits=sorted(set(t for t in moments if start<=t<end))
        changes=[]
        if strength!='off' and hits:
            for a,b in zip(hits,hits[1:]):
                left,right=a+.85,b-1.15
                if right-left>=1.5:
                    # Two short transition beats ease in/out of the faster passage.
                    ramp=.20
                    middle=(1+fast)/2
                    changes.extend([(left,left+ramp,middle),(left+ramp,right-ramp,fast),(right-ramp,right,middle)])
            decisive=([hits[-1]] if len(hits)>=3 else []) if key_moments is None else [t for t in key_moments if start<=t<end]
            for t in decisive:
                a,b=max(start,t-.12),min(end,t+.55)
                if b-a>=.35:
                    changes.append((a,b,slow))
        cursor=start
        for a,b,r in sorted(changes):
            if a>cursor: result.append((cursor,a,1))
            result.append((a,b,r))
            cursor=b
        if cursor<end: result.append((cursor,end,1))
    return result

def slice_pacing(plan,start,end):
    return [(max(a,start)-start,min(b,end)-start,r) for a,b,r in plan if a<end and b>start]

def output_time(spans,t):
    return sum(max(0,min(t,b)-a)/r for a,b,r in spans)

