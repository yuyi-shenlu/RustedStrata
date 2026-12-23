# -*- coding: utf-8 -*-
"""从 B11 实战归档（g10-g17，神鹿 P1 在 Volcano 8p 全胜）抽“神鹿操作”样本，补进规则树训练集。

根原则：胜方（尤其人类胜方）实际怎么操作就怎么学。
数据：/root/rw/b11_live/archive/g14..g17/{B04-B07-host-host.replay, host/state-samples.jsonl}
  - replay 命令 → P1(神鹿) 的 build/produce/upgrade/attack...
  - host state-samples witness（每 300 帧=5s）→ 当时双方单位、credits
输出：data/state_v2/state_actions_volcano.jsonl.gz + views_index_volcano.jsonl（按 --weight 复制多份提权）
"""
from __future__ import annotations

import argparse
import glob
import gzip
import json
import math
import os
import sys
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, "/root/rw/handoff_20261130/repo_src/rw2")
sys.path.insert(0, "/root/rw/handoff_20261130/repo_src/rw2/engine_bridge/replay")

from engine_bridge.replay.parser import parse_replay  # noqa: E402
from engine_bridge.replay.normalize import normalize_commands  # noqa: E402
import build_state_samples_v2 as bs  # noqa: E402
import train_trees_v2 as tt  # noqa: E402

ARCHIVE = "/root/rw/b11_live/archive"
GAMES = ["g8", "g9", "g10", "g11", "g12", "g13", "g14", "g15", "g16", "g17"]
MAP_NAME = "[p8]Volcano (8p)"


def to_snap_unit(u):
    return {"id": str(u.get("id")), "t": u.get("type"), "x": u.get("x"), "y": u.get("y"),
            "hp": u.get("hp"), "maxHp": u.get("maxHp") or u.get("hp") or 1.0, "bld": False}


def visible_enemies(own, enemies, radius=900.0):
    if not own:
        return []
    out = []
    for e in enemies:
        if any(math.hypot(e.get("x", 0) - o.get("x", 0), e.get("y", 0) - o.get("y", 0)) <= radius for o in own):
            out.append(e)
    return out


def load_witness(path):
    samples = []
    for l in open(path, encoding="utf-8"):
        try:
            o = json.loads(l)
        except Exception:
            continue
        w = o.get("witness") or {}
        if not w:
            continue
        samples.append({
            "frame": o.get("frame") or w.get("frame") or 0,
            "t": round((o.get("gameTimeMs") or 0) / 1000.0, 2),
            "credits": w.get("credits") or [0.0, 0.0],
            "units": [u for u in (w.get("units") or []) if u.get("player") in (0, 1) and not u.get("dead")],
        })
    samples.sort(key=lambda s: s["frame"])
    return samples


def build_rows_for_game(game, prices, mapfeat, weight, rows_out, views_out):
    rp = os.path.join(ARCHIVE, game, "B04-B07-host-host.replay")
    wsp = os.path.join(ARCHIVE, game, "host", "state-samples.jsonl")
    if not os.path.isfile(wsp):
        wsp = os.path.join(ARCHIVE, game, "state-samples.jsonl")
    if not (os.path.isfile(rp) and os.path.isfile(wsp)):
        print("skip", game)
        return 0
    rep = parse_replay(rp)
    raw = rep.get("commands") or []
    try:
        norm = normalize_commands(raw)
    except Exception:
        norm = []
    cmds = []
    for i, nc in enumerate(norm):
        rc = raw[i] if i < len(raw) else {}
        if rc.get("team") != 1:
            continue
        act = nc.get("action_type")
        if act in (None, "unknown", "server"):
            continue
        cmds.append({"frame": rc.get("frame") or 0, "action_type": act,
                     "args": nc.get("args") or {}, "raw_action": nc.get("raw_action")})
    cmds.sort(key=lambda c: c["frame"])
    samples = load_witness(wsp)
    if not samples:
        print("no witness", game)
        return 0
    # 每个 witness 窗口 [frame, frame+300)
    windows = []
    for i, s in enumerate(samples):
        nxt = samples[i + 1]["frame"] if i + 1 < len(samples) else s["frame"] + 300
        end = min(s["frame"] + 300, nxt if nxt > s["frame"] else s["frame"] + 300)
        own = [to_snap_unit(u) for u in s["units"] if u.get("player") == 1]
        enemy_all = [to_snap_unit(u) for u in s["units"] if u.get("player") == 0]
        enemy = visible_enemies(own, enemy_all)
        so = bs.summarize_units(own, prices)
        se = bs.summarize_units(enemy, prices)
        sa = bs.summarize_units([], prices)
        edist = None
        if own and enemy:
            cx = sum(u.get("x", 0.0) for u in own) / len(own)
            cy = sum(u.get("y", 0.0) for u in own) / len(own)
            edist = round(min(math.hypot(u.get("x", cx) - cx, u.get("y", cy) - cy) for u in enemy), 1)
        t = s["t"]
        state = {
            "t": t, "funds": s["credits"][1] if len(s["credits"]) > 1 else s["credits"][0],
            "income": 19.0 + 8.0 * so["extractors"], "expense": 0.0,
            "own": so, "enemy": se, "ally": sa,
            "fog": {}, "fog_mean": min(0.33, 0.05 + 0.05 * (t / 60.0)), "ghosts_n": 0,
            "enemy_dist_min": edist, "n_teams": 2, "enemy_teams_defeated": 0, "self_defeated": False,
        }
        id_map = {}
        for u in s["units"]:
            id_map[str(u.get("id"))] = u
        win_cmds = [c for c in cmds if s["frame"] <= c["frame"] < end]
        windows.append((s, state, win_cmds, id_map))
    # 构造每个窗口的样本：首条战略动作 + 其他 choice 动作
    per_view_rows = []
    for s, state, win_cmds, id_map in windows:
        if not win_cmds:
            continue
        strategic = [c for c in win_cmds if tt.intent_of(c) not in tt.STRATEGIC_EXCLUDE]
        if not strategic:
            continue
        first = strategic[0]
        extra = [c for c in win_cmds if c is not first and c.get("action_type") in ("produce", "build", "upgrade")]
        for idx, c in enumerate([first] + extra):
            act = c["action_type"]
            args = c.get("args") or {}
            tid = args.get("target_unit_id")
            target_type = target_class = target_side = None
            if tid is not None:
                tu = id_map.get(str(tid))
                if tu:
                    target_type = tu.get("type")
                    target_class = bs.unit_class(to_snap_unit(tu))
                    target_side = "enemy" if tu.get("player") == 0 else "own"
                else:
                    target_class = "unknown"
                    target_side = "unknown"
            actor_type = actor_class = None
            aids = args.get("actor_unit_ids") or []
            if aids:
                au = id_map.get(str(aids[0]))
                if au:
                    actor_type = au.get("type")
                    actor_class = bs.unit_class(to_snap_unit(au))
            row = dict(state)
            row.update({
                "view_id": None, "replay": rp, "map_name": MAP_NAME, "team_id": 1,
                "tick": s["frame"], "gap_ticks": 0,
                "winner_team": 1, "winner_src": "archive_local_defeat", "is_winner_team": True,
                "quality_ok": True, "checksum_passed": True,
                "action_type": act, "args": args,
                "target_type": target_type, "target_class": target_class, "target_side": target_side,
                "actor_type": actor_type, "actor_class": actor_class,
                "raw_action": c.get("raw_action"), "frame": c["frame"],
            })
            per_view_rows.append(row)
    # 复制提权：每个 rep 是一个独立 view_id
    n = 0
    for rep_k in range(weight):
        vid = "volcano_%s_p1_r%d" % (game, rep_k)
        for row in per_view_rows:
            r = dict(row)
            r["view_id"] = vid
            rows_out.write(json.dumps(r, ensure_ascii=False) + "\n")
            n += 1
        views_out.write(json.dumps({"view_id": vid, "map": mapfeat, "team_id": 1, "winner_team": 1,
                                    "winner_src": "archive_local_defeat", "n_samples": len(per_view_rows),
                                    "quality_ok": True, "checksum_passed": True}, ensure_ascii=False) + "\n")
    return n


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--weight", type=int, default=40)
    ap.add_argument("--out-dir", default=os.path.join(HERE, "data", "state_v2"))
    ap.add_argument("--games", default=",".join(GAMES))
    args = ap.parse_args()
    prices = json.load(open(os.path.join(HERE, "models_v2", "prices.json"), encoding="utf-8"))
    mf = json.load(open(os.path.join(HERE, "models_v2", "map_features.json"), encoding="utf-8"))
    mapfeat = mf.get(MAP_NAME) or mf.get("__avg__")
    spath = os.path.join(args.out_dir, "state_actions_volcano.jsonl.gz")
    vpath = os.path.join(args.out_dir, "views_index_volcano.jsonl")
    total = 0
    with gzip.open(spath, "wt", encoding="utf-8") as sf, open(vpath, "w", encoding="utf-8") as vf:
        for g in args.games.split(","):
            n = build_rows_for_game(g.strip(), prices, mapfeat, args.weight, sf, vf)
            print(g, "rows", n)
            total += n
    print("DONE total_rows", total, "->", spath, vpath)


if __name__ == "__main__":
    main()
