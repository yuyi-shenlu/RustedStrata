# -*- coding: utf-8 -*-
"""从 g8-g17 replay + state-samples 抽神鹿的 move 微操样本（retreat/advance/side）。

神鹿 g8-g17 的 replay 里 move 是最多的动作（28-142 次/局，占全部命令 44-63%），
但样本构建时 move 被当成“机动”排除了。这里把每条 move 按“目标点相对最近敌人变远/变近/侧移”
分成 retreat/advance/side，导出 kNN 用的 models_volcano_uniq10/knn_move.json。
"""
from __future__ import annotations

import argparse
import bisect
import collections
import json
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, "/root/rw/handoff_20261130/repo_src/rw2")
sys.path.insert(0, "/root/rw/handoff_20261130/repo_src/rw2/engine_bridge/replay")

import train_trees_v2 as tt  # noqa: E402
import build_state_samples_v2 as bs  # noqa: E402
from build_volcano_samples import load_witness, to_snap_unit, visible_enemies, MAP_NAME  # noqa: E402
from engine_bridge.replay.parser import parse_replay  # noqa: E402
from engine_bridge.replay.normalize import normalize_commands  # noqa: E402

ARCHIVE = "/root/rw/b11_live/archive"
GAMES = ["g8", "g9", "g10", "g11", "g12", "g13", "g14", "g15", "g16", "g17"]


def state_of(s, prices):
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
    return {
        "t": t, "funds": s["credits"][1] if len(s["credits"]) > 1 else s["credits"][0],
        "income": 19.0 + 8.0 * so["extractors"], "expense": 0.0,
        "own": so, "enemy": se, "ally": sa,
        "fog": {}, "fog_mean": min(0.33, 0.05 + 0.05 * (t / 60.0)), "ghosts_n": 0,
        "enemy_dist_min": edist, "n_teams": 2, "enemy_teams_defeated": 0, "self_defeated": False,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=os.path.join(HERE, "models_volcano_uniq10", "knn_move.json"))
    args = ap.parse_args()
    prices = json.load(open(os.path.join(HERE, "models_v2", "prices.json"), encoding="utf-8"))
    mf = json.load(open(os.path.join(HERE, "models_v2", "map_features.json"), encoding="utf-8"))
    mapfeat = mf.get(MAP_NAME) or mf.get("__avg__")
    X, y = [], []
    cls_all = collections.Counter()
    for g in GAMES:
        base = os.path.join(ARCHIVE, g)
        sp = os.path.join(base, "state-samples.jsonl")
        if not os.path.isfile(sp):
            sp = os.path.join(base, "host", "state-samples.jsonl")
        samples = load_witness(sp)
        frames = [s["frame"] for s in samples]
        rep = parse_replay(os.path.join(base, "B04-B07-host-host.replay"))
        raw = rep.get("commands") or []
        try:
            norm = normalize_commands(raw)
        except Exception:
            norm = []
        cnt = collections.Counter()
        for i, nc in enumerate(norm):
            rc = raw[i] if i < len(raw) else {}
            if rc.get("team") != 1 or nc.get("action_type") != "move":
                continue
            fr = rc.get("frame") or 0
            a = nc.get("args") or {}
            ids = [str(x) for x in (a.get("actor_unit_ids") or [])]
            gw = a.get("world") or {}
            gx, gy = gw.get("x"), gw.get("y")
            if gx is None:
                continue
            k = bisect.bisect_right(frames, fr) - 1
            if k < 0:
                continue
            s = samples[k]
            um = {str(u.get("id")): u for u in s["units"]}
            act = [um[x] for x in ids if x in um and um[x].get("player") == 1]
            if not act:
                continue
            px = sum(u.get("x", 0.0) for u in act) / len(act)
            py = sum(u.get("y", 0.0) for u in act) / len(act)
            ens = [u for u in s["units"] if u.get("player") == 0]
            if not ens:
                cnt["skip_no_enemy"] += 1
                continue
            e = min(ens, key=lambda u: math.hypot(u.get("x", 0.0) - px, u.get("y", 0.0) - py))
            dp = math.hypot(e.get("x", 0.0) - px, e.get("y", 0.0) - py)
            dg = math.hypot(e.get("x", 0.0) - gx, e.get("y", 0.0) - gy)
            if dg > dp + 80:
                lab = "retreat"
            elif dg < dp - 80:
                lab = "advance"
            else:
                lab = "side"
            row = state_of(s, prices)
            row["view_id"] = "move_" + g
            row["action_type"] = "move"
            vec = tt.row_vector(row, {"move_" + g: mapfeat})
            X.append([round(float(v), 4) for v in vec])
            y.append(lab)
            cnt[lab] += 1
            cls_all[lab] += 1
        print(g, "moves", sum(cnt.values()), dict(cnt))
    out = {"features": tt.FEATURE_NAMES, "tasks": {"move": {"X": X, "y": y}}}
    json.dump(out, open(args.out, "w", encoding="utf-8"), ensure_ascii=False)
    print("TOTAL", len(y), dict(cls_all), "->", args.out)


if __name__ == "__main__":
    main()
