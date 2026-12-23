# -*- coding: utf-8 -*-
"""联赛/规则层训练引擎 v2（2026-12-23 重点改进）：
  1. 样本权重：胜方样本 w=1.0，败方/平局样本按 --loser-weight 纳入（弱监督，不再丢一半数据）；
  2. 长尾类别重加权（class weight power）；按 match tag 分组切分，防同局泄漏；
  3. LightGBM 多分类 GBDT 替代单棵 CART + 验证集温度校准（输出可用于弃权门控）；
  4. 二分类 value/胜率头（从胜/负双方状态学习，输出 p_win，供 strategy 层做进攻闸门）。
导出格式与 player 运行时兼容（纯 Python 遍历，无需运行时依赖 lightgbm）：
  gbdt_v1     : {format, classes, features, n_classes, temperature, trees:[{f,t,l,r,v}]}
  gbdt_bin_v1 : {format, features, temperature, trees:[{f,t,l,r,v}]}
"""
from __future__ import annotations

import json
import math
import os
import random
import time
from pathlib import Path

import numpy as np

ATTACK_CLASSES = {"army", "builder", "turret", "extractor", "factory", "cc", "building"}

DEFAULT_PARAMS = {
    "num_leaves": 63, "max_depth": 7, "learning_rate": 0.05, "n_rounds": 150,
    "min_data_in_leaf": 30, "feature_fraction": 0.8, "bagging_fraction": 0.8,
    "bagging_freq": 1, "lambda_l2": 1.0, "num_threads": 4, "seed": 42,
    "val_frac": 0.15, "max_val": 4000,
}
# 各任务默认长尾重加权指数（0=不加权）；可按离线实验调整
TASK_CLASS_POWER = {"intent_tree": 0.0, "choice_produce_tree": 0.0, "choice_build_tree": 0.0,
                    "choice_upgrade_tree": 0.35, "attack_target_tree": 0.0}


def log(msg):
    print("[ml %s] %s" % (time.strftime("%m-%d %H:%M:%S"), msg), flush=True)


def _lgb():
    try:
        import lightgbm as lgb  # noqa: F401
        return lgb
    except Exception as e:
        raise RuntimeError("lightgbm 不可用: %r" % (e,))


# ---------------- 导出 / 推理 ----------------
def _flat_tree(node):
    f, t, l, r, v = [], [], [], [], []

    def rec(nd):
        idx = len(f)
        f.append(-1); t.append(0.0); l.append(-1); r.append(-1); v.append(0.0)
        if "split_feature" not in nd or nd.get("split_feature") is None:
            v[idx] = float(nd.get("leaf_value", 0.0))
            return idx
        f[idx] = int(nd["split_feature"]); t[idx] = float(nd["threshold"])
        l[idx] = rec(nd["left_child"]); r[idx] = rec(nd["right_child"])
        return idx

    rec(node)
    return {"f": f, "t": [round(x, 8) for x in t], "l": l, "r": r, "v": [round(x, 8) for x in v]}


def export_booster(booster):
    dm = booster.dump_model()
    return [_flat_tree(ti["tree_structure"]) for ti in dm["tree_info"]]


def eval_tree_flat(tp, vec):
    f, t, l, r, v = tp["f"], tp["t"], tp["l"], tp["r"], tp["v"]
    i = 0
    while f[i] >= 0:
        i = l[i] if vec[f[i]] <= t[i] else r[i]
    return v[i]


def sigmoid(x):
    if x >= 0:
        z = math.exp(-x)
        return 1.0 / (1.0 + z)
    z = math.exp(x)
    return z / (1.0 + z)


def softmax(raw, temp=1.0):
    z = [x / max(temp, 1e-3) for x in raw]
    m = max(z)
    e = [math.exp(x - m) for x in z]
    s = sum(e) or 1.0
    return [x / s for x in e]


def gbdt_probs(model, vec):
    C = int(model.get("n_classes") or len(model["classes"]))
    raw = [0.0] * C
    for k, tp in enumerate(model["trees"]):
        raw[k % C] += eval_tree_flat(tp, vec)
    return softmax(raw, float(model.get("temperature", 1.0)))


def gbdt_bin_prob(model, vec):
    raw = sum(eval_tree_flat(tp, vec) for tp in model["trees"])
    return sigmoid(raw / max(float(model.get("temperature", 1.0)), 1e-3))


# ---------------- 指标 / 校准 ----------------
def _nll_multiclass(probs, y):
    return float(-np.mean(np.log(np.clip(probs[np.arange(len(y)), y], 1e-7, 1.0))))


def _ece(probs, y, bins=10):
    conf = probs.max(axis=1)
    pred = probs.argmax(axis=1)
    acc = (pred == y).astype(np.float64)
    tot = len(y)
    e = 0.0
    for b in range(bins):
        lo, hi = b / bins, (b + 1) / bins
        m = (conf > lo) & (conf <= hi) if b else (conf >= lo) & (conf <= hi)
        if m.sum() == 0:
            continue
        e += abs(acc[m].mean() - conf[m].mean()) * m.sum() / tot
    return float(e)


def _nll_binary(p, y):
    p = np.clip(p, 1e-7, 1 - 1e-7)
    return float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p)))


def _auc(y, p):
    y = np.asarray(y, dtype=np.float64)
    p = np.asarray(p, dtype=np.float64)
    n_pos = (y == 1).sum()
    n_neg = (y == 0).sum()
    if n_pos == 0 or n_neg == 0:
        return None
    order = np.argsort(p, kind="mergesort")
    ranks = np.empty(len(p), dtype=np.float64)
    ranks[order] = np.arange(1, len(p) + 1, dtype=np.float64)
    # 处理平局（平均秩）
    sp = p[order]
    i = 0
    while i < len(sp):
        j = i
        while j + 1 < len(sp) and sp[j + 1] == sp[i]:
            j += 1
        if j > i:
            avg = (i + 1 + j + 1) / 2.0
            ranks[order[i:j + 1]] = avg
        i = j + 1
    return float((ranks[y == 1].sum() - n_pos * (n_pos + 1) / 2.0) / (n_pos * n_neg))


def fit_temperature_multi(raw, y):
    """raw: (n,C) 未缩放 logits；返回最优 T（最小化验证集 NLL）。"""
    best = (1e18, 1.0)
    for T in np.linspace(0.4, 4.0, 37):
        z = raw / T
        z = z - z.max(axis=1, keepdims=True)
        e = np.exp(z)
        probs = e / e.sum(axis=1, keepdims=True)
        nll = _nll_multiclass(probs, y)
        if nll < best[0]:
            best = (nll, float(T))
    return best[1]


def fit_temperature_bin(raw, y):
    best = (1e18, 1.0)
    for T in np.linspace(0.4, 4.0, 37):
        p = 1.0 / (1.0 + np.exp(-raw / T))
        nll = _nll_binary(p, y)
        if nll < best[0]:
            best = (nll, float(T))
    return best[1]


# ---------------- 训练 ----------------
def vec_of(x, names):
    arr = np.empty(len(names), dtype=np.float32)
    for j, n in enumerate(names):
        v = x.get(n)
        try:
            arr[j] = float(v) if v is not None else -1.0
        except Exception:
            arr[j] = -1.0
    return arr


def _matrix(rows, names):
    X = np.empty((len(rows), len(names)), dtype=np.float32)
    for i, r in enumerate(rows):
        x = r.get("x") or {}
        for j, n in enumerate(names):
            v = x.get(n)
            try:
                X[i, j] = float(v) if v is not None else -1.0
            except Exception:
                X[i, j] = -1.0
    return X


def group_split(rows, val_frac=0.15, seed=42, max_val=4000):
    """按 group（同一局 tag / replay）切分训练/验证，避免同局状态泄漏。"""
    groups = {}
    for i, r in enumerate(rows):
        groups.setdefault(r.get("group") or ("solo_%d" % i), []).append(i)
    keys = sorted(groups.keys())
    rnd = random.Random(seed)
    rnd.shuffle(keys)
    n_val_groups = max(1, int(round(len(keys) * val_frac))) if len(keys) > 1 else 0
    val_g, tr_g = set(keys[:n_val_groups]), set(keys[n_val_groups:])
    tr = [i for g in keys if g in tr_g for i in groups[g]]
    va = [i for g in keys if g in val_g for i in groups[g]]
    if len(va) > max_val:
        rnd.shuffle(va)
        va = va[:max_val]
    return tr, va


def _class_weights(y, power):
    if power <= 0:
        return np.ones(len(y), dtype=np.float64)
    cnt = np.bincount(y, minlength=int(y.max()) + 1).astype(np.float64)
    med = np.median([c for c in cnt if c > 0])
    w = np.array([(med / max(cnt[c], 1.0)) ** power if cnt[c] > 0 else 1.0 for c in range(len(cnt))])
    return w[y]


def train_gbdt_multiclass(rows, classes, names, params=None, class_power=0.0):
    """rows: [{x, y, w, group}]，y 为类别字符串。返回 (model_dict, metrics, probs_val)。"""
    lgb = _lgb()
    P = dict(DEFAULT_PARAMS)
    P.update(params or {})
    rows = [r for r in rows if r.get("y") is not None]
    if len(rows) < 40:
        return None, None, None
    cidx = {c: i for i, c in enumerate(classes)}
    tr_i, va_i = group_split(rows, P["val_frac"], P["seed"], P["max_val"])
    if not tr_i or not va_i:
        return None, None, None
    names_ = list(names)
    Xtr = _matrix([rows[i] for i in tr_i], names_)
    ytr = np.asarray([cidx[rows[i]["y"]] for i in tr_i], dtype=np.int32)
    wtr = np.asarray([float(rows[i].get("w", 1.0)) for i in tr_i], dtype=np.float64)
    wtr = wtr * _class_weights(ytr, class_power)
    Xva = _matrix([rows[i] for i in va_i], names_)
    yva = np.asarray([cidx[rows[i]["y"]] for i in va_i], dtype=np.int32)
    C = len(classes)
    p = {
        "objective": "multiclass", "num_class": C,
        "num_leaves": min(P["num_leaves"], max(7, len(tr_i) // 20)),
        "max_depth": P["max_depth"], "learning_rate": P["learning_rate"],
        "min_data_in_leaf": P["min_data_in_leaf"], "feature_fraction": P["feature_fraction"],
        "bagging_fraction": P["bagging_fraction"], "bagging_freq": P["bagging_freq"],
        "lambda_l2": P["lambda_l2"], "num_threads": P["num_threads"], "seed": P["seed"],
        "verbose": -1, "boost_from_average": False, "force_col_wise": True,
    }
    ds = lgb.Dataset(Xtr, label=ytr, weight=wtr, free_raw_data=True)
    b = lgb.train(p, ds, num_boost_round=P["n_rounds"])
    raw_va = b.predict(Xva, raw_score=True).reshape(len(va_i), C)
    probs_raw = softmax  # noqa
    z = raw_va - raw_va.max(axis=1, keepdims=True)
    pr = np.exp(z / 1.0)
    pr = pr / pr.sum(axis=1, keepdims=True)
    T = fit_temperature_multi(raw_va, yva)
    zt = raw_va / T
    zt = zt - zt.max(axis=1, keepdims=True)
    prt = np.exp(zt)
    prt = prt / prt.sum(axis=1, keepdims=True)
    acc = float((prt.argmax(axis=1) == yva).mean())
    metrics = {
        "n": len(rows), "n_train": len(tr_i), "n_val": len(va_i), "classes": C,
        "test_acc": round(acc, 4), "acc_raw": round(float((pr.argmax(axis=1) == yva).mean()), 4),
        "nll": round(_nll_multiclass(prt, yva), 4), "ece": round(_ece(prt, yva), 4),
        "temperature": round(T, 3), "class_power": class_power,
        "model": {"format": "gbdt_v1", "classes": list(classes), "features": names_, "n_classes": C,
                  "temperature": round(T, 4), "trees": export_booster(b)},
    }
    return metrics["model"], metrics, prt


def train_gbdt_binary(rows, names, params=None):
    """rows: [{x, y(0/1), w, group}] → value/胜率头。"""
    lgb = _lgb()
    P = dict(DEFAULT_PARAMS)
    P.update(params or {})
    rows = [r for r in rows if r.get("y") in (0, 1)]
    if len(rows) < 60:
        return None, None
    if min(sum(1 for r in rows if r["y"] == 1), sum(1 for r in rows if r["y"] == 0)) < 20:
        return None, None
    tr_i, va_i = group_split(rows, P["val_frac"], P["seed"], P["max_val"])
    if not tr_i or not va_i:
        return None, None
    names_ = list(names)
    Xtr = _matrix([rows[i] for i in tr_i], names_)
    ytr = np.asarray([int(rows[i]["y"]) for i in tr_i], dtype=np.int32)
    wtr = np.asarray([float(rows[i].get("w", 1.0)) for i in tr_i], dtype=np.float64)
    Xva = _matrix([rows[i] for i in va_i], names_)
    yva = np.asarray([int(rows[i]["y"]) for i in va_i], dtype=np.int32)
    p = {
        "objective": "binary", "num_leaves": min(P["num_leaves"], max(7, len(tr_i) // 20)),
        "max_depth": P["max_depth"], "learning_rate": P["learning_rate"],
        "min_data_in_leaf": P["min_data_in_leaf"], "feature_fraction": P["feature_fraction"],
        "bagging_fraction": P["bagging_fraction"], "bagging_freq": P["bagging_freq"],
        "lambda_l2": P["lambda_l2"], "num_threads": P["num_threads"], "seed": P["seed"],
        "verbose": -1, "boost_from_average": False, "force_col_wise": True,
    }
    ds = lgb.Dataset(Xtr, label=ytr, weight=wtr, free_raw_data=True)
    b = lgb.train(p, ds, num_boost_round=P["n_rounds"])
    raw_va = b.predict(Xva, raw_score=True).reshape(-1)
    T = fit_temperature_bin(raw_va, yva)
    p_raw = 1.0 / (1.0 + np.exp(-raw_va))
    p_cal = 1.0 / (1.0 + np.exp(-raw_va / T))
    _vg = set(str(rows[i].get("group")) for i in va_i)
    metrics = {
        "n": len(rows), "n_train": len(tr_i), "n_val": len(va_i), "n_val_groups": len(_vg),
        "auc": round(_auc(yva, p_cal) or 0.0, 4), "auc_raw": round(_auc(yva, p_raw) or 0.0, 4),
        "acc": round(float(((p_cal >= 0.5).astype(int) == yva).mean()), 4),
        "brier": round(float(np.mean((p_cal - yva) ** 2)), 4),
        "nll": round(_nll_binary(p_cal, yva), 4), "temperature": round(T, 3),
        "pos_rate": round(float(ytr.mean()), 3),
        "model": {"format": "gbdt_bin_v1", "features": names_, "temperature": round(T, 4),
                  "val_auc": round(_auc(yva, p_cal) or 0.0, 4),
                  "val_n": len(va_i), "val_groups": len(_vg), "n_games": len(set(str(r.get("group")) for r in rows)),
                  "trees": export_booster(b)},
    }
    return metrics["model"], metrics


# ---------------- 联赛训练适配 ----------------
def build_task_rows(rows, task):
    """rows: [{x,intent,cmd,choice,w,group}] → 训练样本 [{x,y,w,group}]。"""
    out = []
    for r in rows:
        if task == "intent":
            y = r.get("intent")
        elif task in ("produce", "build", "upgrade"):
            if r.get("cmd") != task:
                continue
            y = r.get("choice")
        else:
            if r.get("cmd") not in ("attack", "attack_move", "guard_attack"):
                continue
            y = r.get("choice")
            if y not in ATTACK_CLASSES:
                continue
        if not y:
            continue
        out.append({"x": r.get("x") or {}, "y": y, "w": float(r.get("w", 1.0)),
                    "group": r.get("group") or r.get("meta", {}).get("tag") or None})
    return out


def train_league_model(rows, out_dir, base_dir=None, names=None, params=None, value_rows=None,
                       old_fallback=None):
    """训练 5 棵树 + value_head，写出 *.tree.json 与 metrics.json。
    返回 metrics dict；单任务样本不足时按 old_fallback(task_name) 处理（复制旧树或跳过）。"""
    import shutil
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    rows = [r for r in rows if isinstance(r.get("x"), dict)]
    taskmap = {"intent_tree": "intent", "choice_produce_tree": "produce", "choice_build_tree": "build",
               "choice_upgrade_tree": "upgrade", "attack_target_tree": "attack"}
    metrics = {"engine": "gbdt_v2", "tasks": {}}
    for tname, task in taskmap.items():
        tr = build_task_rows(rows, task)
        classes = sorted(set(r["y"] for r in tr))
        model = None
        if len(tr) >= 80 and len(classes) >= 2:
            try:
                model, m, _ = train_gbdt_multiclass(tr, classes, names, params,
                                                    TASK_CLASS_POWER.get(tname, 0.0))
            except Exception as e:
                log("%s gbdt 失败，回退旧树: %r" % (tname, e))
                model = None
        if model is None:
            if old_fallback is not None and old_fallback(tname):
                metrics["tasks"][tname] = {"fallback": "old_tree"}
            else:
                metrics["tasks"][tname] = {"skipped": True, "n": len(tr)}
            continue
        (out_dir / (tname + ".tree.json")).write_text(json.dumps(model, ensure_ascii=False), encoding="utf-8")
        metrics["tasks"][tname] = {k: v for k, v in m.items() if k != "model"}
        log("  %s n=%d classes=%d acc=%.4f nll=%.4f ece=%.4f T=%.2f" % (
            tname, m["n"], m["classes"], m["test_acc"], m["nll"], m["ece"], m["temperature"]))
    # value / 胜率头（胜方 vs 败方状态监督）
    vrows = [r for r in (value_rows or []) if isinstance(r.get("x"), dict) and r.get("y") in (0, 1)]
    if len(vrows) >= 60:
        try:
            vmodel, vm = train_gbdt_binary(vrows, names, params)
        except Exception as e:
            log("value_head gbdt 失败: %r" % (e,))
            vmodel, vm = None, None
        if vmodel is not None:
            (out_dir / "value_head.tree.json").write_text(json.dumps(vmodel, ensure_ascii=False), encoding="utf-8")
            metrics["value_head"] = {k: v for k, v in vm.items() if k != "model"}
            log("  value_head n=%d pos=%.2f auc=%.4f acc=%.4f brier=%.4f T=%.2f" % (
                vm["n"], vm["pos_rate"], vm["auc"], vm["acc"], vm["brier"], vm["temperature"]))
    (out_dir / "metrics.json").write_text(json.dumps({"league": True, "engine": "gbdt_v2", **metrics},
                                                     ensure_ascii=False, indent=1), encoding="utf-8")
    return metrics
