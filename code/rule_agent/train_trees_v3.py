# -*- coding: utf-8 -*-
"""规则层分支 v2：流式训练“胜方操作”决策树。

相比 v1：
  1. 意图标签改为“战术意图”并按 5 秒时间窗聚合：每窗取第一条非 move 的战略动作作为标签
     （开矿/建厂/建塔/升级/生产/进攻/巡逻守卫/维修/运输），窗口内只有 move 的样本丢弃，
     解决 v1 里“移动”占 92% 无法当策略的问题；
  2. 特征新增双方军队价值、兵力/经济/建筑比、是否有侦察兵、是否混战（FFA）等；
  3. 新增 attack_target_tree：胜方进攻时打的是什么类别目标（builder/矿/厂/塔/基地/兵）；
  4. 选兵/建造/升级树、开局建厂/首兵树沿用，按 replay 哈希分组切分，蓄水池限流防 OOM。

输出到 models_v2/：*.tree.json / *.rules.txt / *.metrics.json / metrics.json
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
from collections import Counter

import numpy as np

ROOT = "/root/rw" if os.path.isdir("/root/rw/rule_agent") else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(ROOT, "rule_agent", "data", "state_v2")
MODEL_DIR = os.path.join(ROOT, "rule_agent", "models_v2")

UNIT_FEATURES = [
    "builder", "scout", "c_tank", "hoverTank", "mechGun", "mechMinigun",
    "c_interceptor", "heavyInterceptor", "gunShip", "lightGunship", "battleShip",
    "hovercraft", "tank", "dropship", "builderShip",
    "landFactory", "mechFactory", "seaFactory", "airFactory",
    "extractorT1", "extractorT2", "commandCenter", "c_turret_t1", "c_antiAirTurret",
    "repairBay", "fabricator",
]
EXTRA_UNIT_FEATURES = [
    "mechFactoryT2", "mechMinigun", "extractorT3", "c_turret_t2_flame",
    "plasmaTank", "amphibiousJet", "gunShip", "heavyInterceptor",
]
BASE_FEATURES = [
    "t", "funds", "income", "expense",
    "own_total", "own_buildings", "own_builders", "own_extractors", "own_factories", "own_army", "own_damaged",
    "enemy_total", "enemy_buildings", "enemy_builders", "enemy_extractors", "enemy_factories", "enemy_army",
    "ally_total", "ally_buildings", "ally_army",
    "own_value", "enemy_value", "ally_value",
    "army_ratio", "value_ratio", "building_ratio", "extractor_ratio", "factory_ratio",
    "has_scout", "ffa",
    "fog_mean", "ghosts_n", "enemy_dist_min",
    "n_teams", "enemy_teams_defeated", "self_defeated",
    "land_pct", "water_pct", "lava_pct", "bridge_pct", "cliff_pct",
    "tiles_w", "tiles_h", "resources_n",
]
SP_FEATURES = ["sp_enemy_cc_vis", "sp_d_cc", "sp_army_gap", "sp_army_to_own_cc",
               "sp_army_to_enemy_cc", "sp_enemy_army_to_own_cc", "sp_enemy_army_to_own_econ",
               "sp_army_cx", "sp_army_cy", "sp_army_spread", "sp_army_progress",
               "sp_d_army_en_army", "sp_d_army_en_builder", "sp_d_army_en_extractor",
               "sp_d_army_en_factory", "sp_d_army_en_turret", "sp_d_army_en_econ",
               "sp_d_army_own_econ", "sp_d_army_own_turret",
               "sp_n_en_extractor", "sp_n_en_factory", "sp_n_en_turret",
               "sp_en_turret_guards_econ", "sp_army_in_en_turret_range"]

FEATURE_NAMES = (BASE_FEATURES + ["own_" + u for u in UNIT_FEATURES] + ["enemy_" + u for u in UNIT_FEATURES]
                 + ["own_" + u for u in EXTRA_UNIT_FEATURES] + ["enemy_" + u for u in EXTRA_UNIT_FEATURES]
                 + SP_FEATURES)
NF = len(FEATURE_NAMES)

STRATEGIC_EXCLUDE = {"机动", "其他"}

# ---- 2026-12-22 v3：按经验文档的新标签 + 空间特征 ----
try:
    import labels_docs_v1 as LD
except Exception:
    LD = None

DOCS_EXCLUDE = {"其他", "主力机动/走位", "小股机动", "建造走位"}
TURRET_HINTS = ("turret", "antiair", "laser", "defence", "defense", "repairbay")


COARSE_BUILD = False


def intent_of(row):
    act = row.get("action_type")
    args = row.get("args") or {}
    if act == "produce":
        return "生产"
    if act == "build":
        if COARSE_BUILD:
            return "建造"
        u = (args.get("build_unit_type") or "").lower()
        if "extractor" in u:
            return "开矿/扩张"
        if "factory" in u:
            return "建厂"
        if any(k in u for k in TURRET_HINTS):
            return "建塔/防御"
        return "建造"
    if act == "upgrade":
        return "升级"
    if act in ("attack", "attackMove", "attack_move"):
        # 2026-12-22 用户拍板：攻击敌方矿(extractor) 单列为「偷矿」意图（照神鹿 g8-g17 17 次 attack extractor）
        if row.get("target_class") == "extractor":
            return "偷矿"
        return "进攻"
    if act in ("patrol", "guard"):
        return "巡逻/守卫"
    if act == "move":
        return "机动"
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

    own_army = g(own, "army")
    enemy_army = g(enemy, "army")
    own_val = g(own, "value")
    enemy_val = g(enemy, "value")
    own_b = g(own, "buildings")
    enemy_b = g(enemy, "buildings")
    own_e = g(own, "extractors")
    enemy_e = g(enemy, "extractors")
    own_f = g(own, "factories")
    enemy_f = g(enemy, "factories")
    n_teams = g(row, "n_teams")
    vals = [
        float(row.get("t") or 0.0), g(row, "funds"), g(row, "income"), g(row, "expense"),
        g(own, "total"), own_b, g(own, "builders"), own_e, own_f, own_army, g(own, "damaged"),
        g(enemy, "total"), enemy_b, g(enemy, "builders"), enemy_e, enemy_f, enemy_army,
        g(ally, "total"), g(ally, "buildings"), g(ally, "army"),
        own_val, enemy_val, g(ally, "value"),
        own_army / max(enemy_army, 1.0),
        own_val / max(enemy_val, 1.0),
        own_b / max(enemy_b, 1.0),
        own_e / max(enemy_e, 1.0),
        own_f / max(enemy_f, 1.0),
        1.0 if ob.get("scout", 0) else 0.0,
        1.0 if n_teams > 2 else 0.0,
        float(fog_mean or 0.0), g(row, "ghosts_n"),
        float(row.get("enemy_dist_min") if row.get("enemy_dist_min") is not None else -1.0),
        n_teams, g(row, "enemy_teams_defeated"),
        1.0 if row.get("self_defeated") else 0.0,
        g(m, "land_pct"), g(m, "water_pct"), g(m, "lava_pct"), g(m, "bridge_pct"), g(m, "cliff_pct"),
        g(m, "tiles_w"), g(m, "tiles_h"), g(m, "resources_n"),
    ]
    for u in UNIT_FEATURES:
        vals.append(float(ob.get(u, 0) or 0))
    for u in UNIT_FEATURES:
        vals.append(float(eb.get(u, 0) or 0))
    for u in EXTRA_UNIT_FEATURES:
        vals.append(float(ob.get(u, 0) or 0))
    for u in EXTRA_UNIT_FEATURES:
        vals.append(float(eb.get(u, 0) or 0))
    for k in SP_FEATURES:
        sv = row.get(k)
        vals.append(float(sv) if isinstance(sv, (int, float)) else -1.0)
    return np.asarray(vals, dtype=np.float32)


class MultiCART:
    def __init__(self, n_classes, max_depth=5, min_leaf=40, min_gain=1e-4, n_quantiles=12, class_weight=None):
        self.C = n_classes
        self.max_depth = max_depth
        self.min_leaf = min_leaf
        self.min_gain = min_gain
        self.n_quantiles = n_quantiles
        self.class_weight = class_weight  # 形状 (C,) 的类别权重；None 表示不均衡处理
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
        if self.class_weight is not None:
            cls = int(np.argmax(counts * self.class_weight))
        else:
            cls = int(np.argmax(counts))
        self.nodes.append({"leaf": True, "n": int(n), "counts": [int(c) for c in counts],
                           "probs": [round(float(p), 4) for p in probs], "pred": cls})
        return len(self.nodes) - 1

    def _build(self, idx, depth):
        y = self.y[idx]
        counts = np.bincount(y, minlength=self.C).astype(np.float64)
        wcounts = counts * self.class_weight if self.class_weight is not None else counts
        n = len(idx)
        if depth >= self.max_depth or n < 2 * self.min_leaf or int((counts > 0).sum()) <= 1:
            return self._leaf(counts, n)
        parent_gini = self._gini(wcounts)
        best = None
        eye = np.eye(self.C, dtype=np.float64)[y]
        if self.class_weight is not None:
            eye = eye * self.class_weight[y][:, None]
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
                rc = wcounts - lc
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


def fit_task(name, tr, te, max_depth, min_leaf, balanced_alpha=0.0):
    labels = list(tr.y[:tr.n]) + list(te.y[:te.n])
    cnt = Counter(labels)
    classes = [c for c, _ in cnt.most_common()]
    cls_idx = {c: i for i, c in enumerate(classes)}
    ytr = np.array([cls_idx[c] for c in tr.y[:tr.n]], dtype=np.int32)
    yte = np.array([cls_idx[c] for c in te.y[:te.n]], dtype=np.int32)
    Xtr = tr.X[:tr.n]
    Xte = te.X[:te.n]
    cw = None
    if balanced_alpha > 0:
        cc = np.bincount(ytr, minlength=len(classes)).astype(np.float64)
        cw = (len(ytr) / (len(classes) * np.maximum(cc, 1.0))) ** balanced_alpha
        cw = cw / cw.mean()
    t0 = time.time()
    tree = MultiCART(len(classes), max_depth=max_depth, min_leaf=min_leaf, class_weight=cw).fit(Xtr, ytr)
    res = {
        "name": name, "n_train": int(tr.n), "n_test": int(te.n),
        "classes": classes, "class_counts": dict(cnt.most_common()),
        "class_weights": ([round(float(x), 3) for x in cw] if cw is not None else None),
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
    global MODEL_DIR
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-dir", default=DATA_DIR)
    ap.add_argument("--out-dir", default=None)
    ap.add_argument("--max-train", type=int, default=120000)
    ap.add_argument("--max-test", type=int, default=30000)
    ap.add_argument("--max-depth", type=int, default=5)
    ap.add_argument("--min-leaf", type=int, default=40)
    ap.add_argument("--window", type=float, default=5.0)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--coarse-build", action="store_true")
    ap.add_argument("--balanced", type=float, default=0.0, help="意图树类别均衡权重指数（0=不启用，0.5=按1/sqrt频次）")
    ap.add_argument("--only-intent", action="store_true")
    ap.add_argument("--min-task-samples", type=int, default=200)
    ap.add_argument("--min-opening-views", type=int, default=50)
    ap.add_argument("--labels", default="docs_v1", choices=["v2", "docs_v1"])
    ap.add_argument("--usable-views", default="", help="只训练这些 view_id（usable_views_v1.json）")
    ap.add_argument("--extra-data-dir", action="append", default=[], help="额外并入的数据目录（如旧 state_v2），同 view_id 去重")
    args = ap.parse_args()
    MODEL_DIR = args.out_dir or MODEL_DIR
    global COARSE_BUILD
    COARSE_BUILD = args.coarse_build
    rng = random.Random(args.seed)

    views = {}
    for vf in sorted(glob.glob(os.path.join(args.data_dir, "views_index*.jsonl"))):
        for l in open(vf, encoding="utf-8"):
            try:
                v = json.loads(l)
                if v.get("view_id") and v.get("map"):
                    views[v["view_id"]] = v["map"]
            except Exception:
                pass
    usable_set = None
    if args.usable_views and os.path.isfile(args.usable_views):
        try:
            _u = json.load(open(args.usable_views, encoding="utf-8"))
            usable_set = set(x.get("view_id") for x in (_u.get("usable") or []) if x.get("view_id"))
        except Exception as e:
            print("usable load fail", e, flush=True)
    files = sorted(glob.glob(os.path.join(args.data_dir, "state_actions*.jsonl.gz")))
    n_main_files = len(files)
    for ed in (args.extra_data_dir or []):
        for vf in sorted(glob.glob(os.path.join(ed, "views_index*.jsonl"))):
            for l in open(vf, encoding="utf-8"):
                try:
                    v = json.loads(l)
                    if v.get("view_id") and v.get("map"):
                        views.setdefault(v["view_id"], v["map"])
                except Exception:
                    pass
        extra = sorted(glob.glob(os.path.join(ed, "state_actions*.jsonl.gz")))
        files += extra
        print("extra dir", ed, "gz files", len(extra), flush=True)
    print("files", len(files), "(main", n_main_files, ") views_map", len(views), "usable", (len(usable_set) if usable_set else None), flush=True)

    tasks = {
        "intent": {"tr": Res(args.max_train, rng), "te": Res(args.max_test, rng)},
        "choice_produce": {"tr": Res(args.max_train, rng), "te": Res(args.max_test, rng)},
        "choice_build": {"tr": Res(args.max_train, rng), "te": Res(args.max_test, rng)},
        "choice_upgrade": {"tr": Res(args.max_train, rng), "te": Res(args.max_test, rng)},
        "attack_target": {"tr": Res(args.max_train, rng), "te": Res(args.max_test, rng)},
    }
    opening = {}
    seen_vids = set()
    stats = Counter()
    t0 = time.time()

    def process_view(rows):
        if not rows:
            return
        wrows = [r for r in rows if r.get("is_winner_team") and r.get("winner_team") is not None]
        stats["rows"] += len(rows)
        if not wrows:
            return
        stats["winner_rows"] += len(wrows)
        wrows.sort(key=lambda r: r.get("tick") or 0)
        vid = wrows[0].get("view_id")
        if usable_set is not None and vid not in usable_set:
            return
        if vid in seen_vids:
            return
        seen_vids.add(vid)
        te_flag = is_test_replay(wrows[0].get("replay"), args.seed)
        # 1) 5 秒时间窗：每窗首行状态 + 第一条战略动作意图
        win_first = None
        win_key = None
        win_label = None
        vec_cache = {}

        def get_vec(r):
            k = id(r)
            v = vec_cache.get(k)
            if v is None:
                v = row_vector(r, views)
                vec_cache[k] = v
            return v

        def flush_window():
            nonlocal win_first, win_label
            if win_first is not None and win_label is not None:
                tasks["intent"]["te" if te_flag else "tr"].add(get_vec(win_first), win_label)
                stats["intent_samples"] += 1
            win_first = None
            win_label = None

        for r in wrows:
            t = r.get("t") or 0.0
            wk = int(t // args.window)
            if wk != win_key:
                flush_window()
                win_key = wk
                win_first = r
            if args.labels == "docs_v1" and LD is not None:
                it = LD.action_label(r)
                if win_label is None and it not in DOCS_EXCLUDE:
                    win_label = it
            else:
                it = intent_of(r)
                if win_label is None and it not in STRATEGIC_EXCLUDE:
                    win_label = it
            act = r.get("action_type")
            if act in ("produce", "build", "upgrade"):
                tname = "choice_" + act
                tasks[tname]["te" if te_flag else "tr"].add(get_vec(r), choice_name(r))
                stats[tname + "_samples"] += 1
            if act in ("attack", "attackMove", "attack_move"):
                tc = r.get("target_class")
                if tc and tc != "unknown":
                    tasks["attack_target"]["te" if te_flag else "tr"].add(get_vec(r), tc)
                    stats["attack_target_samples"] += 1
            # 开局
            if t <= 120.0:
                op = opening.get(vid)
                if op is None:
                    opening[vid] = {"first": r, "tick": r.get("tick") or 0,
                                    "first_factory": "none", "first_unit": "none",
                                    "replay": r.get("replay")}
                    op = opening[vid]
                elif (r.get("tick") or 0) < (op["tick"] or 0):
                    op["first"] = r
                    op["tick"] = r.get("tick") or 0
                if act == "build" and op["first_factory"] == "none":
                    u = (r.get("args") or {}).get("build_unit_type") or ""
                    if "factory" in u.lower():
                        op["first_factory"] = u
                if act == "produce" and op["first_unit"] == "none":
                    op["first_unit"] = (r.get("args") or {}).get("train_unit_type") or "none"
        flush_window()

    for fp in files:
        cur_vid = None
        cur_rows = []
        with gzip.open(fp, "rt", encoding="utf-8", errors="replace") as f:
            for l in f:
                try:
                    row = json.loads(l)
                except Exception:
                    continue
                vid = row.get("view_id")
                if vid != cur_vid:
                    if cur_rows:
                        process_view(cur_rows)
                    cur_vid = vid
                    cur_rows = []
                    stats["views"] += 1
                    if stats["views"] % 500 == 0:
                        print("views", stats["views"], "winner_rows", stats["winner_rows"],
                              "intent", stats["intent_samples"], "%.0fs" % (time.time() - t0), flush=True)
                cur_rows.append(row)
            if cur_rows:
                process_view(cur_rows)
        print("done file", fp, "views", stats["views"], "rows", stats["rows"], "%.0fs" % (time.time() - t0), flush=True)

    print("stats", dict(stats), flush=True)
    results = []
    results.append(fit_task("intent_tree", tasks["intent"]["tr"], tasks["intent"]["te"], args.max_depth, args.min_leaf,
                            balanced_alpha=args.balanced))
    if args.only_intent:
        json.dump(results, open(os.path.join(MODEL_DIR, "metrics_intent.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        print("ONLY_INTENT DONE", dict(stats), flush=True)
        return
    for act in ("produce", "build", "upgrade", "attack_target"):
        tname = "choice_" + act if act != "attack_target" else "attack_target"
        if tasks[tname]["tr"].n >= args.min_task_samples:
            results.append(fit_task(tname + "_tree", tasks[tname]["tr"], tasks[tname]["te"], args.max_depth, args.min_leaf))

    op_rows = [v for v in opening.values() if v.get("first") is not None]
    print("opening_views", len(op_rows), flush=True)
    if len(op_rows) >= args.min_opening_views:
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
    print("ALL DONE", dict(stats), "opening_views", len(op_rows), flush=True)


if __name__ == "__main__":
    main()
