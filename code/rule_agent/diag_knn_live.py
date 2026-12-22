# -*- coding: utf-8 -*-
"""把自测对局 witness 喂给 112 维选兵 kNN，打印实战状态下选兵概率（查为什么不出高级兵）。"""
from __future__ import annotations

import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "player"))

import diag_volcano_live as dv  # noqa: E402
import rule_agent as ra  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--match", required=True)
    ap.add_argument("--player", type=int, default=0)
    ap.add_argument("--every", type=int, default=30)
    ap.add_argument("--model", default="/root/rw/rule_agent/models_volcano_uniq10/knn_produce_112.json")
    args = ap.parse_args()
    prices = json.load(open(os.path.join(HERE, "models_v2", "prices.json"), encoding="utf-8"))
    mf = json.load(open(os.path.join(HERE, "models_v2", "map_features.json"), encoding="utf-8"))
    mapfeat = mf["[p8]Volcano (8p)"]
    kd = json.load(open(args.model, encoding="utf-8"))
    tree = ra.KnnTree(kd, "produce")
    # 线上同款统计：单位快照用 "t" 字段，所以包一层，只把变体矿（extractorT3_xxx）归并到主类型
    _orig = dv.bs.summarize_units

    def _sum_wrap(units, price):
        r = _orig(units, price)
        c = {}
        for k, v in (r.get("by_type") or {}).items():
            kk = ra.feat_type(k)
            c[kk] = c.get(kk, 0) + v
        r["by_type"] = c
        return r

    dv.bs.summarize_units = _sum_wrap
    for line in open(os.path.join(args.match, "host", "state-samples.jsonl"), encoding="utf-8"):
        o = json.loads(line)
        w = o.get("witness")
        if not w:
            continue
        x, so = dv.state_for(w, args.player, prices, mapfeat)
        t = w["frame"] / 30.0
        if int(t) % args.every:
            continue
        probs = tree.predict_probs(x)
        bt = so["by_type"]
        print("t=%3.0f army=%2d funds=%5.0f mg=%2d mm=%2d p2=%d air=%d | %s" % (
            t, so["army"], x["funds"], bt.get("mechGun", 0), bt.get("mechMinigun", 0),
            bt.get("mechFactoryT2", 0), bt.get("airFactory", 0),
            " ".join("%s:%.2f" % (l, p) for l, p in probs[:5])))


if __name__ == "__main__":
    main()
