"""Round boundaries from actual demo events, never inferred from kill windows."""
from collections import defaultdict

MIN_CAPTURE_TICK = 96
RESULT_PAD_TICKS = 64


def _valid(event):
    return event.get("is_warmup_period") == False and isinstance(event.get("tick"), int) and event["tick"] >= 0


def _round_number(event, end=False):
    try:
        if event.get("round") is not None:
            return int(event["round"]) - 1
        return int(event["total_rounds_played"]) - int(end)
    except (TypeError, ValueError, KeyError, OverflowError):
        return -1


def build_round_boundaries(starts, ends, freezes, *, terminal_ticks=()):
    start_pairs=sorted({(e["tick"],_round_number(e)) for e in starts if _valid(e) and _round_number(e)>=0})
    end_ticks=defaultdict(set)
    freeze_ticks=defaultdict(set)
    for e in ends:
        if _valid(e): end_ticks[_round_number(e,True)].add(e["tick"])
    for e in freezes:
        if _valid(e): freeze_ticks[_round_number(e)].add(e["tick"])
    candidates=defaultdict(list)
    for i,(start,round_id) in enumerate(start_pairs):
        next_start=start_pairs[i+1][0] if i+1<len(start_pairs) else None
        matching=sorted(t for t in end_ticks[round_id] if t>start and (next_start is None or t<=next_start))
        # Multiple distinct endings for a round are ambiguous; do not guess.
        if len(matching)!=1: continue
        end=matching[0]
        frozen=sorted(t for t in freeze_ticks[round_id] if start<=t<end)
        freeze=frozen[0] if len(frozen)==1 else None
        later=[t for t in terminal_ticks if t>end]
        if next_start is not None and next_start>end: later.append(next_start)
        capture_end=min(end+RESULT_PAD_TICKS,min(later)) if later else end
        candidates[round_id].append({"start_tick":start,"freeze_tick":freeze,"end_tick":end,
                                     "capture_end_tick":capture_end,"players":[]})
    # A duplicated round number with distinct starts (e.g. a restarted match)
    # is not a reliable unique choice. Exclude it rather than fabricate one.
    return {round_id:items[0] for round_id,items in candidates.items() if len(items)==1}


def read_round_boundaries(path):
    from demoparser2 import DemoParser
    parser=DemoParser(path)
    def events(name):
        return parser.parse_event(name,other=["total_rounds_played","is_warmup_period"]).to_dict("records")
    starts=events("round_start");ends=events("round_end")
    try: freezes=events("round_freeze_end")
    except Exception: freezes=[]
    try: terminal=[e["tick"] for e in events("cs_win_panel_match") if _valid(e)]
    except Exception: terminal=[]
    bounds=build_round_boundaries(starts,ends,freezes,terminal_ticks=terminal)
    probes={max(MIN_CAPTURE_TICK,row["freeze_tick"] if row["freeze_tick"] is not None else row["start_tick"]+1):round_id
            for round_id,row in bounds.items()}
    if probes:
        try:
            players=parser.parse_ticks(["team_num"],ticks=list(probes)).to_dict("records")
            for p in players:
                if p.get("team_num") not in (2,3) or p.get("tick") not in probes:continue
                identity=p.get("steamid") or p.get("name")
                if identity and str(identity)!="nan": bounds[probes[p["tick"]]]["players"].append(str(identity))
        except Exception:
            # The plan can still use actual participant kill/death events.
            pass
    return bounds


def full_round_plan(events,player,kills,bounds,requested=None,include_freeze=False):
    empty={"events":0,"clips":0,"rounds":[],"selected_round":None,"duration_seconds":0,
           "segments":[],"round_info":None,"reason":"没有可确认的完整回合或选手参赛记录。"}
    if not player or not bounds:return empty
    player_key=str(player)
    known=defaultdict(set)
    for event in events:
        r=event.get("total_rounds_played")
        for role in ("attacker_identity","user_identity"):
            if event.get(role) is not None:known[r].add(str(event[role]))
    available={}
    for round_id,b in bounds.items():
        if player_key not in set(map(str,b.get("players",[])))|known[round_id]:continue
        raw_start=b["start_tick"] if include_freeze else b["freeze_tick"]
        if raw_start is None:continue
        start=max(raw_start,MIN_CAPTURE_TICK)
        end=b["capture_end_tick"]
        if start>=b["end_tick"] or end<=start:continue
        count=sum(1 for e in kills if e.get("total_rounds_played")==round_id and start<=e["tick"]<end and e["tick"]<=b["end_tick"])
        available[round_id]=(start,end,count,b,raw_start)
    if not available:return empty
    chosen=requested if requested in available else max(available,key=lambda r:(available[r][2],-r))
    start,end,count,b,raw_start=available[chosen]
    died=any(str(e.get("user_identity"))==player_key and start<=e["tick"]<=b["end_tick"] for e in events)
    return {"events":count,"clips":1,"rounds":sorted(available),"selected_round":chosen,
            "duration_seconds":(end-start)/64,"segments":[{"start":start/64,"end":end/64}],
            "round_info":{"start_tick":b["start_tick"],"freeze_tick":b["freeze_tick"],"end_tick":b["end_tick"],
                          "capture_end_tick":end,"include_freeze":bool(include_freeze),
                          "start_clamped":start>raw_start,"player_died":died,"end_limited":end==b["end_tick"]},"reason":""}
