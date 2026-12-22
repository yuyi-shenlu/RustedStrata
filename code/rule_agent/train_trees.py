# -*- coding: utf-8 -*-
"""规则层分支：流式读取全量采集样本并训练决策树（低内存版）。

边读 gzip 边算特征/抽样（每任务训练最多 12 万行、测试 3 万行），不再整份加载。
按 replay 哈希分组切分（同局不跨 train/test）。
输出到 models/：*.tree.json / *.rules.txt / *.metrics.json / metrics.json
"""
from __future__ import annotations

import argparse
import glob
import gzip
import hashlib
import json
import os
import random
import time
from collections import Counter, defaultdict

import numpy as np

ROOT = "/root/rw" if os.path.isdir("/root/rw/rule_agent") else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(ROOT, "rule_agent", "data", "state_full")
MODEL_DIR = os.path.join(ROOT, "rule_agent", "models")

UNIT_FEATURES = [
    "builder", "scout", "c_tank", "hoverTank", "mechGun", "mechMinigun",
    "c_interceptor", "heavyInterceptor", "gunShip", "lightGunship", "battleShip",
    "hovercraft", "tank", "dropship", "builderShip",
    "landFactory", "mechFactory", "seaFactory", "airFactory",
    "extractorT1", "extractorT2", "commandCenter", "c_turret_t1", "c_antiAirTurret",
    "repairBay", "fabricator",
]
BASE_FEATURES = [
    "t", "funds", "income", "expense",
    "own_total", "own_buildings", "own_builders", "own_extractors", "own_factories", "own_army", "own_damaged",
    "enemy_total", "enemy_buildings", "enemy_builders", "enemy_extractors", "enemy_factories", "enemy_army",
    "ally_total", "ally_buildings", "ally_army",
    "fog_mean", "ghosts_n", "enemy_dist_min",
    "n_teams", "enemy_teams_defeated", "self_defeated",
    "land_pct", "water_pct", "lava_pct", "bridge_pct", "cliff_pct",
    "tiles_w", "tiles_h", "resources_n",
]
FEATURE_NAMES = BASE_FEATURES + ["own_" + u for u in UNIT_FEATURES] + ["enemy_" + u for u in UNIT_FEATURES]
NF = len(FEATURE_NAMES)


def intent_of(row):
    act = row.get("action_type")
    args = row.get("args") or {}
    if act == "produce":
        return "生产"
    if act == "build":
        u = (args.get("build_unit_type") or "").lower()
        if "extractor" in u:
            return "开矿"
        if "factory" in u:
            return "建厂"
        if any(k in u for k in ("turret", "antiair", "laser", "defence", "repairbay")):
            return "建塔/防御"
        return "建造"
    if act == "upgrade":
        return "升级"
    if act in ("attack", "attackMove", "attack_move"):
        return "进攻"
    if act in ("patrol", "guard"):
        return "巡逻/守卫"
    if act == "move":
        return "移动"
    if act in ("repair", "reclaim"):
        return "维修/回收"
    if act in ("loadInto", "load_into", "loadUp", "load_up"):
        return "运输"
    return "其他"


def choice_name(row):
    args = row.get("args") or {}
    act = row.get("action_type")
    if act == "produce":
        return args.get("train_unit_type") or "?"
    if act == "build":
        return args.get("build_unit_type") or "?"
    if act == "upgrade":
        return args.get("target_unit_type") or "?"
    return "?"


def row_vector(row, mapinfo):
    m = mapinfo.get(row.get("view_id"), {})
    own = row.get("own") or {}
    enemy = row.get("enemy") or {}
    ally = row.get("ally") or {}
    ob = own.get("by_type") or {}
    eb = enemy.get("by_type") or {}
    fog = row.get("fog") or {}
    fog_mean = row.get("fog_mean")
    if fog_mean is None and fog:
        vals = [float(v) for v in fog.values() if isinstance(v, (int, float))]
        fog_mean = sum(vals) / len(vals) if vals else 0.0
    def g(d, k):
        v = d.get(k, 0)
        return float(v) if isinstance(v, (int, float)) else 0.0
    vals = [
        float(row.get("t") or 0.0), g(row, "funds"), g(row, "income"), g(row, "expense"),
        g(own, "total"), g(own, "buildings"), g(own, "builders"), g(own, "extractors"),
        g(own, "factories"), g(own, "army"), g(own, "damaged"),
        g(enemy, "total"), g(enemy, "buildings"), g(enemy, "builders"), g(enemy, "extractors"),
        g(enemy, "factories"), g(enemy, "army"),
        g(ally, "total"), g(ally, "buildings"), g(ally, "army"),
        float(fog_mean or 0.0), g(row, "ghosts_n"),
        float(row.get("enemy_dist_min") if row.get("enemy_dist_min") is not None else -1.0),
        g(row, "n_teams"), g(row, "enemy_teams_defeated"),
        1.0 if row.get("self_defeated") else 0.0,
        g(m, "land_pct"), g(m, "water_pct"), g(m, "lava_pct"), g(m, "bridge_pct"), g(m, "cliff_pct"),
        g(m, "tiles_w"), g(m, "tiles_h"), g(m, "resources_n"),
    ]
    for u in UNIT_FEATURES:
        vals.append(float(ob.get(u, 0) or 0))
    for u in UNIT_FEATURES:
        vals.append(float(eb.get(u, 0) or 0))
    return np.asarray(vals, dtype=np.float32)


class MultiCART:
    def __init__(self, n_classes, max_depth=5, min_leaf=40, min_gain=1e-4, n_quantiles=12):
        self.C = n_classes
        self.max_depth = max_depth
        self.min_leaf = min_leaf
        self.min_gain = min_gain
        self.n_quantiles = n_quantiles
        self.nodes = []

    def fit(self, X, y):
        self.X = np.ascontiguousarray(X, dtype=np.float32)
        self.y = y.astype(np.int32)
        self.nodes = []
        self._build(np.arange(len(y)), 0)
        return self

    def _gini(self, counts):
        n = counts.sum()
        if n <= 0:
            return 0.0
        p = counts / n
        return 1.0 - float((p * p).sum())

    def _leaf(self, counts, n):
        total = max(int(n), 1)
        probs = counts / total
        cls = int(np.argmax(counts))
        self.nodes.append({"leaf": True, "n": int(n), "counts": [int(c) for c in counts],
                           "probs": [round(float(p), 4) for p in probs], "pred": cls})
        return len(self.nodes) - 1

    def _build(self, idx, depth):
        y = self.y[idx]
        counts = np.bincount(y, minlength=self.C)
        n = len(idx)
        if depth >= self.max_depth or n < 2 * self.min_leaf or int((counts > 0).sum()) <= 1:
            return self._leaf(counts, n)
        parent_gini = self._gini(counts)
        best = None
        eye = np.eye(self.C, dtype=np.int32)[y]
        qs = np.linspace(0, 1, self.n_quantiles + 2)[1:-1]
        for f in range(self.X.shape[1]):
            col = self.X[idx, f]
            order = np.argsort(col, kind="mergesort")
            xs = col[order]
            if xs[0] == xs[-1]:
                continue
            cum = np.cumsum(eye[order], axis=0)
            for thr in np.unique(np.quantile(xs, qs)):
                k = int(np.searchsorted(xs, thr, side="right"))
                if k < self.min_leaf or n - k < self.min_leaf:
                    continue
                lc = cum[k - 1]
                rc = counts - lc
                gain = parent_gini - (k / n) * self._gini(lc) - ((n - k) / n) * self._gini(rc)
                if best is None or gain > best[0]:
                    best = (gain, f, float(thr))
        if best is None or best[0] < self.min_gain:
            return self._leaf(counts, n)
        gain, f, thr = best
        node_i = len(self.nodes)
        self.nodes.append({"leaf": False, "feat": f, "thr": thr, "gain": round(float(gain), 5), "n": int(n)})
        mask = self.X[idx, f] <= thr
        left = self._build(idx[mask], depth + 1)
        right = self._build(idx[~mask], depth + 1)
        self.nodes[node_i]["left"] = left
        self.nodes[node_i]["right"] = right
        return node_i

    def predict(self, X):
        out = np.zeros(len(X), dtype=np.int32)
        X = np.asarray(X, dtype=np.float32)
        for i in range(len(X)):
            ni = 0
            while not self.nodes[ni]["leaf"]:
                nd = self.nodes[ni]
                ni = nd["left"] if X[i, nd["feat"]] <= nd["thr"] else nd["right"]
            out[i] = self.nodes[ni]["pred"]
        return out

    def to_json(self, classes):
        return {"classes": classes, "features": FEATURE_NAMES, "nodes": self.nodes}

    def rules(self, classes, max_lines=500):
        lines = []
        def rec(ni, indent):
            nd = self.nodes[ni]
            if nd["leaf"]:
                p = nd["probs"][nd["pred"]]
                lines.append("%s→ %s (p=%.2f, n=%d)" % (indent, classes[nd["pred"]], p, nd["n"]))
                return
            fname = FEATURE_NAMES[nd["feat"]]
            lines.append("%sif %s <= %.4g:" % (indent, fname, nd["thr"]))
            rec(nd["left"], indent + "  ")
            lines.append("%selse (%s > %.4g):" % (indent, fname, nd["thr"]))
            rec(nd["right"], indent + "  ")
        rec(0, "")
        if len(lines) > max_lines:
            lines = lines[:max_lines] + ["... (%d more lines)" % (len(lines) - max_lines)]
        return "\n".join(lines)


def is_test_replay(replay, seed=42, mod=5):
    h = hashlib.md5((str(replay) + "|" + str(seed)).encode("utf-8")).digest()
    return (h[0] % mod) == 0


class Res:
    """定长蓄水池采样容器（X 向量 + 标签字符串）。"""
    def __init__(self, cap, rng):
        self.cap = cap
        self.X = np.zeros((cap, NF), dtype=np.float32)
        self.y = [None] * cap
        self.n = 0
        self.rng = rng

    def add(self, x, label):
        if self.n < self.cap:
            self.X[self.n] = x
            self.y[self.n] = label
            self.n += 1
        else:
            j = self.rng.randrange(self.n + 1)
            if j < self.cap:
                self.X[j] = x
                self.y[j] = label


def eval_tree(tree, X, y, classes):
    pred = tree.predict(X) if len(X) else np.array([], dtype=np.int32)
    acc = float((pred == y).mean()) if len(y) else 0.0
    per = {}
    for ci, cname in enumerate(classes):
        m = y == ci
        sup = int(m.sum())
        if sup:
            tp = int(((pred == ci) & m).sum())
            prec = tp / max(int((pred == ci).sum()), 1)
            rec = tp / sup
            per[cname] = {"support": sup, "precision": round(prec, 3), "recall": round(rec, 3)}
    return {"accuracy": round(acc, 4), "n": int(len(y)), "per_class": per}


def fit_task(name, tr, te, max_depth, min_leaf):
    labels = list(tr.y[:tr.n]) + list(te.y[:te.n])
    cnt = Counter(labels)
    classes = [c for c, _ in cnt.most_common()]
    cls_idx = {c: i for i, c in enumerate(classes)}
    ytr = np.array([cls_idx[c] for c in tr.y[:tr.n]], dtype=np.int32)
    yte = np.array([cls_idx[c] for c in te.y[:te.n]], dtype=np.int32)
    Xtr = tr.X[:tr.n]
    Xte = te.X[:te.n]
    t0 = time.time()
    tree = MultiCART(len(classes), max_depth=max_depth, min_leaf=min_leaf).fit(Xtr, ytr)
    res = {
        "name": name, "n_train": int(tr.n), "n_test": int(te.n),
        "classes": classes, "class_counts": dict(cnt.most_common()),
        "train": eval_tree(tree, Xtr, ytr, classes),
        "test": eval_tree(tree, Xte, yte, classes),
        "n_nodes": len(tree.nodes), "fit_seconds": round(time.time() - t0, 2),
    }
    os.makedirs(MODEL_DIR, exist_ok=True)
    json.dump(tree.to_json(classes), open(os.path.join(MODEL_DIR, name + ".tree.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    open(os.path.join(MODEL_DIR, name + ".rules.txt"), "w", encoding="utf-8").write(tree.rules(classes))
    json.dump(res, open(os.path.join(MODEL_DIR, name + ".metrics.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("[TREE]", name, "train", tr.n, "test", te.n, "classes", len(classes),
          "train_acc", res["train"]["accuracy"], "test_acc", res["test"]["accuracy"],
          "nodes", len(tree.nodes), "fit_s", res["fit_seconds"], flush=True)
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-dir", default=DATA_DIR)
    ap.add_argument("--max-train", type=int, default=120000)
    ap.add_argument("--max-test", type=int, default=30000)
    ap.add_argument("--max-depth", type=int, default=5)
    ap.add_argument("--min-leaf", type=int, default=40)
    ap.add_argument("--seed", type=int, default=42)
    args = ap.parse_args()
    rng = random.Random(args.seed)

    views = {}
    for vf in sorted(glob.glob(os.path.join(args.data_dir, "views_index_s*.jsonl"))) or sorted(glob.glob(os.path.join(args.data_dir, "views_index*.jsonl"))):
        for l in open(vf, encoding="utf-8"):
            try:
                v = json.loads(l)
                if v.get("view_id") and v.get("map"):
                    views[v["view_id"]] = v["map"]
            except Exception:
                pass
    files = sorted(glob.glob(os.path.join(args.data_dir, "state_actions_s*.jsonl.gz"))) or sorted(glob.glob(os.path.join(args.data_dir, "state_actions*.jsonl.gz")))
    print("files", len(files), "views_map", len(views), flush=True)

    tasks = {
        "intent": {"tr": Res(args.max_train, rng), "te": Res(args.max_test, rng)},
        "choice_produce": {"tr": Res(args.max_train, rng), "te": Res(args.max_test, rng)},
        "choice_build": {"tr": Res(args.max_train, rng), "te": Res(args.max_test, rng)},
        "choice_upgrade": {"tr": Res(args.max_train, rng), "te": Res(args.max_test, rng)},
    }
    opening = {}  # view_id -> dict(first_row, first_factory, first_unit, replay)
    n_rows = 0
    n_winner = 0
    t0 = time.time()
    for fp in files:
        with gzip.open(fp, "rt", encoding="utf-8", errors="replace") as f:
            for l in f:
                n_rows += 1
                if n_rows % 300000 == 0:
                    print("read", n_rows, "winner", n_winner, "%.0fs" % (time.time() - t0), flush=True)
                if '"is_winner_team": true' not in l:
                    continue
                try:
                    row = json.loads(l)
                except Exception:
                    continue
                if not (row.get("is_winner_team") and row.get("winner_team") is not None):
                    continue
                n_winner += 1
                x = row_vector(row, views)
                te_flag = is_test_replay(row.get("replay"), args.seed)
                bucket = tasks["intent"]["te" if te_flag else "tr"]
                bucket.add(x, intent_of(row))
                act = row.get("action_type")
                if act in ("produce", "build", "upgrade"):
                    tname = "choice_" + act
                    if tname in tasks:
                        tasks[tname]["te" if te_flag else "tr"].add(x, choice_name(row))
                t = row.get("t") or 0.0
                if t <= 120.0:
                    vid = row.get("view_id")
                    op = opening.get(vid)
                    if op is None:
                        opening[vid] = {"first": row, "tick": row.get("tick") or 0,
                                        "first_factory": "none", "first_unit": "none",
                                        "replay": row.get("replay")}
                        op = opening[vid]
                    elif (row.get("tick") or 0) < (op["tick"] or 0):
                        op["first"] = row
                        op["tick"] = row.get("tick") or 0
                    if row.get("action_type") == "build" and op["first_factory"] == "none":
                        u = (row.get("args") or {}).get("build_unit_type") or ""
                        if "factory" in u.lower():
                            op["first_factory"] = u
                    if row.get("action_type") == "produce" and op["first_unit"] == "none":
                        op["first_unit"] = (row.get("args") or {}).get("train_unit_type") or "none"
        print("done file", fp, "rows", n_rows, "winner", n_winner, "%.0fs" % (time.time() - t0), flush=True)

    results = []
    results.append(fit_task("intent_tree", tasks["intent"]["tr"], tasks["intent"]["te"], args.max_depth, args.min_leaf))
    for act in ("produce", "build", "upgrade"):
        tname = "choice_" + act
        if tasks[tname]["tr"].n >= 200:
            results.append(fit_task(tname + "_tree", tasks[tname]["tr"], tasks[tname]["te"], args.max_depth, args.min_leaf))

    # opening rows
    op_rows = [v for v in opening.values() if v.get("first") is not None]
    print("opening_views", len(op_rows), flush=True)
    if len(op_rows) >= 50:
        tr_f, te_f = Res(args.max_train, rng), Res(args.max_test, rng)
        tr_u, te_u = Res(args.max_train, rng), Res(args.max_test, rng)
        for v in op_rows:
            x = row_vector(v["first"], views)
            te_flag = is_test_replay(v.get("replay"), args.seed)
            tr_f_ = te_f if te_flag else tr_f
            tr_u_ = te_u if te_flag else tr_u
            tr_f_.add(x, v["first_factory"])
            tr_u_.add(x, v["first_unit"])
        results.append(fit_task("opening_factory_tree", tr_f, te_f, args.max_depth, 20))
        results.append(fit_task("opening_unit_tree", tr_u, te_u, args.max_depth, 20))

    json.dump(results, open(os.path.join(MODEL_DIR, "metrics.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("ALL DONE rows", n_rows, "winner_rows", n_winner, "opening_views", len(op_rows), flush=True)


if __name__ == "__main__":
    main()
