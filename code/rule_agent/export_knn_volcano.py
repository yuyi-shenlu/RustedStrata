# -*- coding: utf-8 -*-
"""把神鹿 Volcano 8p 真实操作窗口导出为 kNN 样本（models_volcano_uniq8/knn.json），
在线玩家用“找最像的人类局面，照她当时的选择做”代替小样本树。"""
from __future__ import annotations

import argparse
import gzip
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, "/root/rw/handoff_20261130/repo_src/rw2")
sys.path.insert(0, "/root/rw/handoff_20261130/repo_src/rw2/engine_bridge/replay")

import train_trees_v2 as tt  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--samples", default=os.path.join(HERE, "data", "volcano_uniq8", "state_actions_volcano.jsonl.gz"))
    ap.add_argument("--views", default=os.path.join(HERE, "data", "volcano_uniq8", "views_index_volcano.jsonl"))
    ap.add_argument("--out", default=os.path.join(HERE, "models_volcano_uniq8", "knn.json"))
    args = ap.parse_args()
    views = {}
    for l in open(args.views, encoding="utf-8"):
        v = json.loads(l)
        if v.get("view_id") and v.get("map"):
            views[v["view_id"]] = v["map"]
    tasks = {"produce": {"X": [], "y": []}, "build": {"X": [], "y": []},
             "upgrade": {"X": [], "y": []}, "attack_target": {"X": [], "y": []}}
    tt.COARSE_BUILD = True
    with gzip.open(args.samples, "rt", encoding="utf-8") as f:
        for l in f:
            r = json.loads(l)
            if not (r.get("view_id") or "").endswith("_r0"):
                continue
            act = r.get("action_type")
            if act in ("produce", "build", "upgrade"):
                tname = act
                lab = tt.choice_name(r)
            elif act in ("attack", "attackMove", "attack_move"):
                tc = r.get("target_class")
                if not tc or tc == "unknown":
                    continue
                tname = "attack_target"
                lab = tc
            else:
                continue
            vec = tt.row_vector(r, views)
            tasks[tname]["X"].append([round(float(v), 4) for v in vec])
            tasks[tname]["y"].append(lab)
    out = {"features": tt.FEATURE_NAMES, "tasks": tasks}
    json.dump(out, open(args.out, "w", encoding="utf-8"), ensure_ascii=False)
    for k, v in tasks.items():
        from collections import Counter
        print(k, len(v["y"]), dict(Counter(v["y"])))
    print("WROTE", args.out)


if __name__ == "__main__":
    main()
