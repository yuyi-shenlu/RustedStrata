# -*- coding: utf-8 -*-
"""把自测对局 witness 喂给指定模型，打印树在实战状态下的预测，检查中后期是否乱造 builder/炮塔。"""
from __future__ import annotations

import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, "/root/rw/handoff_20261130/repo_src/rw2")
sys.path.insert(0, "/root/rw/handoff_20261130/repo_src/rw2/engine_bridge/replay")

import build_state_samples_v2 as bs  # noqa: E402
import train_trees_v2 as tt  # noqa: E402
import build_volcano_samples as bv  # noqa: E402
import eval_volcano as ev  # noqa: E402
import math  # noqa: E402


def state_for(w, p, prices, mapfeat):
    own = [bv.to_snap_unit(u) for u in w["units"] if u.get("player") == p]
    en_all = [bv.to_snap_unit(u) for u in w["units"] if u.get("player") != p and u.get("player") in (0, 1)]
    en = bv.visible_enemies(own, en_all)
    so = bs.summarize_units(own, prices)
    se = bs.summarize_units(en, prices)
    t = w["frame"] / 30.0
    edist = None
    if own and en:
        cx = sum(u.get("x", 0.0) for u in own) / len(own)
        cy = sum(u.get("y", 0.0) for u in own) / len(own)
        edist = round(min(math.hypot(u.get("x", cx) - cx, u.get("y", cy) - cy) for u in en), 1)
    row = {"t": t, "funds": w["credits"][p], "income": 19.0 + 8.0 * so["extractors"], "expense": 0.0,
           "own": so, "enemy": se, "ally": bs.summarize_units([], prices),
           "fog": {}, "fog_mean": min(0.33, 0.05 + 0.05 * (t / 60.0)), "ghosts_n": 0,
           "enemy_dist_min": edist, "n_teams": 2, "enemy_teams_defeated": 0, "self_defeated": False,
           "view_id": None}
    vec = tt.row_vector(row, {None: mapfeat})
    return {n: float(vec[i]) for i, n in enumerate(tt.FEATURE_NAMES)}, so


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--match", required=True)
    ap.add_argument("--model-dir", required=True)
    ap.add_argument("--player", type=int, default=0)
    args = ap.parse_args()
    prices = json.load(open(os.path.join(HERE, "models_v2", "prices.json"), encoding="utf-8"))
    mf = json.load(open(os.path.join(HERE, "models_v2", "map_features.json"), encoding="utf-8"))
    mapfeat = mf["[p8]Volcano (8p)"]
    trees = {n: ev.load_tree(args.model_dir, n) for n in
             ("intent_tree", "choice_produce_tree", "choice_build_tree", "choice_upgrade_tree", "attack_target_tree")}
    for line in open(os.path.join(args.match, "host", "state-samples.jsonl"), encoding="utf-8"):
        o = json.loads(line)
        w = o.get("witness")
        if not w:
            continue
        x, so = state_for(w, args.player, prices, mapfeat)
        print("t=%3.0f funds=%5.0f bld=%d ext=%d fac=%d army=%d | intent=%s | produce=%s build=%s up=%s atk=%s" % (
            o["frame"] / 30.0, w["credits"][args.player], so["builders"], so["extractors"], so["factories"],
            so["army"], ev.predict(trees["intent_tree"], x), ev.predict(trees["choice_produce_tree"], x),
            ev.predict(trees["choice_build_tree"], x), ev.predict(trees["choice_upgrade_tree"], x),
            ev.predict(trees["attack_target_tree"], x)))


if __name__ == "__main__":
    main()
