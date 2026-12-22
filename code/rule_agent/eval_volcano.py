# -*- coding: utf-8 -*-
"""用 g14-g17 神鹿(Volcano 8p 全胜)的真实操作窗口评估任意模型目录的树预测贴合度。"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, "/root/rw/handoff_20261130/repo_src/rw2")
sys.path.insert(0, "/root/rw/handoff_20261130/repo_src/rw2/engine_bridge/replay")

from engine_bridge.replay.parser import parse_replay  # noqa: E402
from engine_bridge.replay.normalize import normalize_commands  # noqa: E402
import build_state_samples_v2 as bs  # noqa: E402
import train_trees_v2 as tt  # noqa: E402
import build_volcano_samples as bv  # noqa: E402


def load_tree(d, name):
    return json.load(open(os.path.join(d, name + ".tree.json"), encoding="utf-8"))


def predict(tree, x):
    i = 0
    nd = tree["nodes"][0]
    while not nd.get("leaf"):
        f = tree["features"][nd["feat"]]
        i = nd["left"] if float(x.get(f, 0.0)) <= nd["thr"] else nd["right"]
        nd = tree["nodes"][i]
    return tree["classes"][nd["pred"]]


def build_state(s, prices, mapfeat):
    own = [bv.to_snap_unit(u) for u in s["units"] if u.get("player") == 1]
    enemy = bv.visible_enemies(own, [bv.to_snap_unit(u) for u in s["units"] if u.get("player") == 0])
    so = bs.summarize_units(own, prices)
    se = bs.summarize_units(enemy, prices)
    edist = None
    if own and enemy:
        cx = sum(u.get("x", 0.0) for u in own) / len(own)
        cy = sum(u.get("y", 0.0) for u in own) / len(own)
        edist = round(min(math.hypot(u.get("x", cx) - cx, u.get("y", cy) - cy) for u in enemy), 1)
    t = s["t"]
    row = {"t": t, "funds": s["credits"][1], "income": 19.0 + 8.0 * so["extractors"], "expense": 0.0,
           "own": so, "enemy": se, "ally": bs.summarize_units([], prices),
           "fog": {}, "fog_mean": min(0.33, 0.05 + 0.05 * (t / 60.0)), "ghosts_n": 0,
           "enemy_dist_min": edist, "n_teams": 2, "enemy_teams_defeated": 0, "self_defeated": False,
           "view_id": None}
    vec = tt.row_vector(row, {None: mapfeat})
    return {n: float(vec[i]) for i, n in enumerate(tt.FEATURE_NAMES)}, so


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model-dir", required=True)
    ap.add_argument("--games", default="g8,g9,g10,g11,g12,g13,g14,g15,g16,g17")
    args = ap.parse_args()
    prices = json.load(open(os.path.join(HERE, "models_v2", "prices.json"), encoding="utf-8"))
    mf = json.load(open(os.path.join(HERE, "models_v2", "map_features.json"), encoding="utf-8"))
    mapfeat = mf["[p8]Volcano (8p)"]
    trees = {n: load_tree(args.model_dir, n) for n in
             ("intent_tree", "choice_produce_tree", "choice_build_tree", "choice_upgrade_tree",
              "attack_target_tree", "opening_factory_tree", "opening_unit_tree")}
    keys = ("intent", "produce", "build", "upgrade", "opening_factory", "opening_unit")
    stats = {k: [0, 0] for k in keys}
    stats_te = {k: [0, 0] for k in keys}
    build_preds = {}
    for g in args.games.split(","):
        g = g.strip()
        rp = os.path.join(bv.ARCHIVE, g, "B04-B07-host-host.replay")
        wsp = os.path.join(bv.ARCHIVE, g, "host", "state-samples.jsonl")
        if not os.path.isfile(wsp):
            wsp = os.path.join(bv.ARCHIVE, g, "state-samples.jsonl")
        is_te = tt.is_test_replay(rp)
        rep = parse_replay(rp)
        raw = rep.get("commands") or []
        norm = normalize_commands(raw)
        cmds = []
        for i, nc in enumerate(norm):
            rc = raw[i] if i < len(raw) else {}
            if rc.get("team") != 1:
                continue
            a = nc.get("action_type")
            if a in (None, "unknown", "server"):
                continue
            cmds.append({"frame": rc.get("frame") or 0, "action_type": a, "args": nc.get("args") or {}})
        cmds.sort(key=lambda c: c["frame"])
        samples = bv.load_witness(wsp)
        first_fac = next((c["args"].get("build_unit_type") for c in cmds
                          if c["action_type"] == "build" and "factory" in (c["args"].get("build_unit_type") or "").lower()
                          and c["frame"] <= 7200), None) or "none"
        first_unit = next((c["args"].get("train_unit_type") for c in cmds
                           if c["action_type"] == "produce" and c["frame"] <= 7200), None) or "none"
        def hit(k, ok):
            stats[k][1] += 1
            stats[k][0] += int(ok)
            if is_te:
                stats_te[k][1] += 1
                stats_te[k][0] += int(ok)

        if samples:
            x0, _ = build_state(samples[0], prices, mapfeat)
            hit("opening_factory", predict(trees["opening_factory_tree"], x0) == first_fac)
            hit("opening_unit", predict(trees["opening_unit_tree"], x0) == first_unit)
        for i, s in enumerate(samples):
            end = samples[i + 1]["frame"] if i + 1 < len(samples) else s["frame"] + 300
            win = [c for c in cmds if s["frame"] <= c["frame"] < min(s["frame"] + 300, end)]
            if not win:
                continue
            x, _ = build_state(s, prices, mapfeat)
            first = next((c for c in win if tt.intent_of(c) not in tt.STRATEGIC_EXCLUDE), None)
            if first:
                act_intent = tt.intent_of(first)
                hit("intent", predict(trees["intent_tree"], x) == act_intent)
            for c in win:
                a = c["action_type"]
                if a == "produce":
                    hit("produce", predict(trees["choice_produce_tree"], x) == c["args"].get("train_unit_type"))
                elif a == "build":
                    hit("build", predict(trees["choice_build_tree"], x) == c["args"].get("build_unit_type"))
                elif a == "upgrade":
                    hit("upgrade", predict(trees["choice_upgrade_tree"], x) == c["args"].get("target_unit_type"))
        print("  game %s test=%s" % (g, is_te))
    print("model", args.model_dir)
    for k in keys:
        ok, n = stats[k]
        tok, tn = stats_te[k]
        print("  %-16s all %d/%d = %.3f | heldout %d/%d = %.3f" % (
            k, ok, n, ok / n if n else 0.0, tok, tn, tok / tn if tn else 0.0))


if __name__ == "__main__":
    main()
