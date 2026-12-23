# -*- coding: utf-8 -*-
"""AlphaStar 第二阶段（联赛训练）思路的规则层决策树联赛（简化可常驻版）

角色：
  - main：主线，照人类/神鹿先验 + 联赛胜方样本持续重训
  - main_exploiter：主线克星，样本专门来自“击败 current main 的胜方”
  - league_exploiter：联赛克星，样本来自和整个联赛的对局
  - historical：历史快照（每次晋升/克星存档都进池，不删除）

调度（照 AlphaStar 第二阶段的比例思想）：
  - main 对局：约 35% 自我镜像；50% PFSP 对全联赛（对 main 胜率越高的对手权重越大）；15% 专挑“能赢 main 的强克星/老版本”，没有则镜像
  - 约 15% 的场次是 main_exploiter 对 main（专门找主线弱点）
  - 偶尔（有联赛克星时）让其和联赛成员打，收集全局盲点样本

学习（决策树用监督学习近似）：
  - 胜方动作样本（136 维特征 + 意图/选择/目标）写入对应样本池
  - 积累够后重训挑战者：5 棵树 + 沿用主力两棵开局树（保留人类先验）
  - 主线挑战者进评估梯子（和 main + 2 个其它联赛成员各打 1 局），胜多负少才晋升新 main
  - 克星挑战者和 main 打 2 局，至少赢 1 局才留任成正式克星

输出/状态：/root/rw/rule_agent/data/league/（members.json, results.jsonl, pool_*.jsonl, models/*）
日志：/root/rw/rule_agent/logs/league.log
"""
from __future__ import annotations

import argparse
import json
import os
import random
import shutil
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path("/root/rw/rule_agent")
PLAYER = ROOT / "player"
LEAGUE = ROOT / "data" / "league"
LMODELS = LEAGUE / "models"
OUT_ROOT = Path("/root/rw/b11_live/run_rule/league")
RUNNER = PLAYER / "run_rule_match.py"
PORT = 5330
RATE = 2.0
GAME_MS = 180000
WALL = 450
MIN_MAIN = 800
MIN_EXP = 400
MIN_LEAGUE = 400
MIN_TASK = 150
ATTACK_CLASSES = {"army", "builder", "turret", "extractor", "factory", "cc", "building"}
INTENT_OK = {"生产", "建造", "升级", "进攻", "偷矿", "巡逻/守卫", "维修/回收", "运输", "微操"}

sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(PLAYER))
_TT = None


def tt():
    global _TT
    if _TT is None:
        import train_trees_v3 as _t
        _TT = _t
    return _TT


def log(msg):
    print("[league %s] %s" % (time.strftime("%m-%d %H:%M:%S"), msg), flush=True)


def _safe_rm(p: Path):
    try:
        if p.exists():
            shutil.rmtree(p, ignore_errors=True)
    except Exception:
        pass


# ---------------- registry ----------------
def load_members():
    p = LEAGUE / "members.json"
    if p.is_file():
        return json.loads(p.read_text(encoding="utf-8"))
    return {"next": 0, "members": []}


def save_members(d):
    tmp = LEAGUE / "members.json.tmp"
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(LEAGUE / "members.json")


def _copy_model(src: Path, dst: Path):
    if dst.exists():
        shutil.rmtree(dst)
    dst.mkdir(parents=True, exist_ok=True)
    for f in src.glob("*"):
        if f.is_file() and f.suffix == ".json":
            shutil.copy2(f, dst / f.name)


def _add_member(reg, name, model_dir, kind):
    mid = reg["next"]
    reg["next"] += 1
    m = {"id": mid, "name": name, "dir": str(model_dir), "kind": kind,
         "created": time.strftime("%Y-%m-%d %H:%M:%S"),
         "matches": 0, "wins": 0, "losses": 0, "draws": 0}
    reg["members"].append(m)
    save_members(reg)
    return m


def ensure_seed():
    LEAGUE.mkdir(parents=True, exist_ok=True)
    LMODELS.mkdir(parents=True, exist_ok=True)
    OUT_ROOT.mkdir(parents=True, exist_ok=True)
    reg = load_members()
    if reg["members"]:
        return reg
    log("首次启动：初始化联赛成员（人类先验主线 + 历史快照）")
    for name, src, kind in [("main_v0", ROOT / "models_v4d_docs_v1", "main"),
                            ("hist_v3c", ROOT / "models_v3c_docs_v1", "historical"),
                            ("hist_knn", ROOT / "models_volcano_uniq10_raid", "historical")]:
        if src.is_dir():
            dst = LMODELS / name
            _copy_model(src, dst)
            _add_member(reg, name, dst, kind)
            log("  加入 %s (%s) <- %s" % (name, kind, src))
    return reg


def latest_member(reg, kind):
    xs = [m for m in reg["members"] if m["kind"] == kind]
    return xs[-1] if xs else None


# ---------------- match ----------------
def mine_counts(out_dir: Path):
    """终局双方存活矿（extractor*）数量——2026-12-23 起胜负判定标准：矿多者胜。
    读 host/join internal.json 的 finalWitness.units；玩家 0 对应 a(host)，玩家 1 对应 b(join)。"""
    for rel in ("host/internal.json", "join/internal.json"):
        ip = out_dir / rel
        if not ip.is_file():
            continue
        try:
            d = json.loads(ip.read_text(encoding="utf-8"))
            units = ((d.get("finalWitness") or {}).get("units") or [])
            if not units:
                continue
            cnt = {0: 0, 1: 0}
            for u in units:
                if u.get("dead"):
                    continue
                t = str(u.get("type", "")).lower()
                if "extractor" not in t:
                    continue
                try:
                    b = u.get("built")
                    if b is not None and float(b) < 0.99:
                        continue  # 未建成的矿不算“占矿”
                except Exception:
                    pass
                pl = u.get("player")
                if pl in (0, 1):
                    cnt[pl] += 1
            return [cnt[0], cnt[1]]
        except Exception:
            continue
    return None


def judge_by_mines(mines):
    """按矿数判胜：多者胜；相等/缺失返回 None（平或无法判定）。"""
    if not mines:
        return None
    if mines[0] > mines[1]:
        return "a"
    if mines[1] > mines[0]:
        return "b"
    return None


def play_match(dir_a, dir_b, tag, game_ms=None, wall=None):
    out = OUT_ROOT / tag
    _safe_rm(out)
    gms = GAME_MS if game_ms is None else game_ms
    wsec = WALL if wall is None else wall
    cmd = [sys.executable, str(RUNNER), "--out-dir", str(out), "--port", str(PORT),
           "--game-ms", str(gms), "--wall", str(wsec), "--rate", str(RATE),
           "--model0", dir_a, "--model1", dir_b, "--sample-log"]
    t0 = time.time()
    rc = 1
    try:
        r = subprocess.run(cmd, cwd=str(PLAYER), capture_output=True, text=True, timeout=wsec + 150)
        rc = r.returncode
        if rc != 0:
            log("match rc=%s err=%s" % (rc, (r.stderr or "")[-200:]))
    except Exception as e:
        log("match exception: %r" % (e,))
    winner = natural = None
    sp = out / "match_summary.json"
    if sp.is_file():
        try:
            d = json.loads(sp.read_text(encoding="utf-8"))
            natural = (d.get("host") or {}).get("naturalResult")
        except Exception as e:
            log("read summary fail: %r" % (e,))
    # 2026-12-23 起：胜负统一以终局占矿数量为标准（矿多者胜；矿数相等算平；
    # 只有拿不到终局 witness 时才退回自然胜负）
    mines = mine_counts(out)
    points = None
    if mines is not None:
        winner = judge_by_mines(mines)
    elif natural == "LOCAL_NATIVE_VICTORY":
        winner = "a"
    elif natural == "LOCAL_NATIVE_DEFEAT":
        winner = "b"
    elif natural == "ONGOING":
        # 兜底：没有 witness 的 ONGOING 旧路径（按存活单位数）
        try:
            ip = out / "host" / "internal.json"
            if ip.is_file():
                d2 = json.loads(ip.read_text(encoding="utf-8"))
                units = ((d2.get("finalWitness") or {}).get("units") or [])
                cnt = {0: 0, 1: 0}
                for u in units:
                    if u.get("dead"):
                        continue
                    pl = u.get("player")
                    if pl in (0, 1):
                        cnt[pl] += 1
                points = [cnt[0], cnt[1]]
                if abs(cnt[0] - cnt[1]) >= 1:
                    winner = "a" if cnt[0] > cnt[1] else "b"
        except Exception as e:
            log("points fallback fail: %r" % (e,))
    return {"winner": winner, "natural": natural, "mines": mines, "points": points, "out": str(out),
            "sec": round(time.time() - t0, 1), "rc": rc}


def read_samples(out_dir: Path, side_idx: int, keep_all=False):
    p = out_dir / ("agent%d_out" % side_idx) / "league_samples.jsonl"
    rows = []
    if not p.is_file():
        return rows
    for l in p.read_text(encoding="utf-8", errors="ignore").splitlines():
        if not l.strip():
            continue
        try:
            r = json.loads(l)
        except Exception:
            continue
        x, intent, cmd, choice, st = r.get("x"), r.get("intent"), r.get("cmd"), r.get("choice"), r.get("state")
        if not isinstance(x, dict):
            continue
        if not keep_all:
            if st == "OPENING":
                continue
            if intent not in INTENT_OK:
                continue
        rows.append({"x": x, "intent": intent, "cmd": cmd, "choice": choice, "state": st, "t": r.get("t")})
    return rows


def append_pool(pool_name, rows, meta, w=1.0):
    """写入样本池。w=样本权重（胜方 1.0 / 败方 loser_weight / 平局 draw_weight），group=局 tag（分组切分用）。"""
    if not rows:
        return 0
    p = LEAGUE / (pool_name + ".jsonl")
    with open(p, "a", encoding="utf-8") as f:
        for r in rows:
            r = {k: r[k] for k in ("x", "intent", "cmd", "choice") if k in r}
            r["w"] = float(w)
            r["group"] = meta.get("tag")
            r["meta"] = meta
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    return len(rows)


def _subsample(rows, cap=250, seed=0):
    if len(rows) <= cap:
        return rows
    return random.Random(seed).sample(rows, cap)


def append_value_rows(out_dir: Path, winner, tag, cap=250):
    """value/胜率头监督：同一局里胜方每个状态 y=1、败方每个状态 y=0（按 tag 分组，抽样限流）。
    平局/镜像局不标注（镜像局胜负被出生点槽位主导，会污染价值函数）。返回写入行数。"""
    if winner not in ("a", "b"):
        return 0
    p = LEAGUE / "pool_value.jsonl"
    seed_ = sum(ord(c) for c in str(tag))
    n = 0
    with open(p, "a", encoding="utf-8") as f:
        for side in (0, 1):
            rows = _subsample(read_samples(out_dir, side, keep_all=True), cap, seed_ + side)
            y = 1 if ((side == 0) == (winner == "a")) else 0
            for r in rows:
                f.write(json.dumps({"x": r["x"], "y": y, "w": 1.0, "group": tag}, ensure_ascii=False) + "\n")
                n += 1
    return n


def load_value_rows(limit=40000):
    p = LEAGUE / "pool_value.jsonl"
    if not p.is_file():
        return []
    lines = p.read_text(encoding="utf-8", errors="ignore").splitlines()
    if len(lines) > limit:
        lines = lines[-limit:]
    out = []
    for l in lines:
        try:
            r = json.loads(l)
        except Exception:
            continue
        if isinstance(r.get("x"), dict) and r.get("y") in (0, 1):
            out.append(r)
    return out


def pool_count(pool_name):
    p = LEAGUE / (pool_name + ".jsonl")
    if not p.is_file():
        return 0
    with open(p, "rb") as f:
        return sum(1 for _ in f)


def load_pool(pool_name, limit=45000):
    p = LEAGUE / (pool_name + ".jsonl")
    if not p.is_file():
        return []
    lines = p.read_text(encoding="utf-8", errors="ignore").splitlines()
    if len(lines) > limit:
        lines = lines[-limit:]
    out = []
    for l in lines:
        try:
            out.append(json.loads(l))
        except Exception:
            pass
    return out


# ---------------- training ----------------
def _vec(x, names):
    vals = []
    for n in names:
        v = x.get(n)
        try:
            vals.append(float(v) if v is not None else -1.0)
        except Exception:
            vals.append(-1.0)
    return vals


def _train_task(X, labels, depth=5, min_leaf=40, max_train=60000):
    classes = sorted(set(labels))
    cidx = {c: i for i, c in enumerate(classes)}
    y = np.asarray([cidx[l] for l in labels], dtype=np.int32)
    n = len(y)
    if n < MIN_TASK or len(classes) < 2:
        return None
    rnd = random.Random(42)
    order = list(range(n))
    rnd.shuffle(order)
    n_te = max(1, int(0.15 * n))
    te = order[:n_te]
    tr = order[n_te:][:max_train]
    cart = tt().MultiCART(len(classes), max_depth=depth, min_leaf=min_leaf)
    cart.fit(np.asarray([X[i] for i in tr], dtype=np.float32), y[tr])
    acc = float((cart.predict(np.asarray([X[i] for i in te], dtype=np.float32)) == y[te]).mean())
    return {"classes": classes, "features": list(tt().FEATURE_NAMES), "nodes": cart.nodes}, n, len(classes), acc


def train_model(pool_rows, base_dir: Path, out_dir: Path, value_rows=None, args=None):
    """训练一个挑战者模型目录。
    默认引擎 gbdt（league_ml：LightGBM + 败方样本权重 + 长尾重加权 + 温度校准 + value 头）；
    engine=cart 或 gbdt 整体异常时回退旧 CART 路径（仅 w>=1 的胜方样本，保底可控）。"""
    names = list(tt().FEATURE_NAMES)
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    # 保留人类先验：开局两棵树沿用当前主线
    for t in ("opening_factory_tree", "opening_unit_tree"):
        src = base_dir / (t + ".tree.json")
        if src.is_file():
            shutil.copy2(src, out_dir / (t + ".tree.json"))

    def old_fallback(tname):
        src = base_dir / (tname + ".tree.json")
        if src.is_file():
            shutil.copy2(src, out_dir / (tname + ".tree.json"))
            return True
        return False

    engine = getattr(args, "engine", "gbdt") if args is not None else "gbdt"
    use_vh = (getattr(args, "value_head", 1) if args is not None else 1)
    if engine == "gbdt":
        try:
            import league_ml as _ML
        except Exception as e:
            _ML = None
            log("league_ml 导入失败，回退 CART: %r" % (e,))
        if _ML is not None:
            try:
                t0 = time.time()
                metrics = _ML.train_league_model(pool_rows, out_dir, base_dir=base_dir, names=names,
                                                 value_rows=(value_rows if use_vh else None),
                                                 old_fallback=old_fallback)
                metrics["train_sec"] = round(time.time() - t0, 1)
                (out_dir / "metrics.json").write_text(
                    json.dumps({"league": True, **metrics}, ensure_ascii=False, indent=1), encoding="utf-8")
                log("  gbdt 训练完成 %.1fs" % metrics["train_sec"])
                return metrics
            except Exception as e:
                log("gbdt 训练失败，整轮回退 CART: %r" % (e,))
                for f in out_dir.glob("*.tree.json"):
                    if f.name not in ("opening_factory_tree.tree.json", "opening_unit_tree.tree.json"):
                        f.unlink()

    # --- 旧 CART 路径（回退/对照；仅用胜方样本 w>=0.99） ---
    pool_rows = [r for r in pool_rows if float(r.get("w", 1.0)) >= 0.99]
    X_all = [_vec(r["x"], names) for r in pool_rows]
    tasks = {"intent_tree": "intent", "choice_produce_tree": "produce",
             "choice_build_tree": "build", "choice_upgrade_tree": "upgrade",
             "attack_target_tree": "attack"}
    metrics = {}
    for tname, task in tasks.items():
        if task == "intent":
            idx = [i for i, r in enumerate(pool_rows) if r.get("intent")]
            labels = [pool_rows[i]["intent"] for i in idx]
        elif task in ("produce", "build", "upgrade"):
            idx = [i for i, r in enumerate(pool_rows) if r.get("cmd") == task and r.get("choice")]
            labels = [pool_rows[i]["choice"] for i in idx]
        else:
            idx = [i for i, r in enumerate(pool_rows)
                   if r.get("cmd") in ("attack", "attack_move", "guard_attack")
                   and r.get("choice") in ATTACK_CLASSES]
            labels = [pool_rows[i]["choice"] for i in idx]
        res = _train_task([X_all[i] for i in idx], labels) if len(idx) >= MIN_TASK else None
        if res is None:
            old_fallback(tname)
            metrics[tname] = {"skipped": True, "n": len(idx)}
            continue
        tree, n, nc, acc = res
        (out_dir / (tname + ".tree.json")).write_text(json.dumps(tree, ensure_ascii=False), encoding="utf-8")
        metrics[tname] = {"n": n, "classes": nc, "test_acc": round(acc, 4)}
        log("  %s n=%d classes=%d test_acc=%.4f" % (tname, n, nc, acc))
    (out_dir / "metrics.json").write_text(json.dumps({"league": True, "engine": "cart", "tasks": metrics},
                                                     ensure_ascii=False, indent=1), encoding="utf-8")
    return metrics


# ---------------- PFSP / results ----------------
def _hist(reg):
    rp = LEAGUE / "results.jsonl"
    if not rp.is_file():
        return []
    out = []
    for line in rp.read_text(encoding="utf-8", errors="ignore").splitlines():
        try:
            out.append(json.loads(line))
        except Exception:
            pass
    return out


def winrate_vs(main_dir, opp_dir, hist):
    w = l = 0
    for r in hist:
        a, b = r.get("a_dir"), r.get("b_dir")
        if {a, b} != {main_dir, opp_dir}:
            continue
        if r.get("winner") == "a":
            w += 1 if a == main_dir else 0
            l += 1 if a != main_dir else 0
        elif r.get("winner") == "b":
            w += 1 if b == main_dir else 0
            l += 1 if b != main_dir else 0
    tot = w + l
    return (w / tot) if tot else None


def record_result(main, opp, res, tag, counted=True):
    rec = {"ts": time.strftime("%Y-%m-%d %H:%M:%S"), "tag": tag, "a_name": main["name"], "b_name": opp["name"],
           "a_dir": main["dir"], "b_dir": opp["dir"], "winner": res.get("winner"),
           "natural": res.get("natural"), "mines": res.get("mines"), "standard": "mines",
           "sec": res.get("sec"), "counted": counted}
    with open(LEAGUE / "results.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    if counted:
        if main.get("dir") == opp.get("dir"):
            main["matches"] += 1
            if res.get("winner") in ("a", "b"):
                main["wins"] += 1
            else:
                main["draws"] += 1
        else:
            for m in (main, opp):
                m["matches"] += 1
            if res.get("winner") == "a":
                main["wins"] += 1
                opp["losses"] += 1
            elif res.get("winner") == "b":
                opp["wins"] += 1
                main["losses"] += 1
            else:
                main["draws"] += 1
                opp["draws"] += 1


def save_reg(reg):
    save_members(reg)


def pick_main_opponent(reg, main):
    """AlphaStar 第二阶段比例: 35% 镜像 / 50% PFSP 全联赛 / 15% 强克星(能赢我的)"""
    others = [m for m in reg["members"] if m["dir"] != main["dir"]]
    r = random.random()
    if r < 0.35 or not others:
        return main, "selfplay"
    hist = _hist(reg)
    if r < 0.85:
        wts = []
        for m in others:
            wr = winrate_vs(main["dir"], m["dir"], hist)
            wts.append(1.0 if wr is None else (0.25 + (1.0 - wr) * 2.0))
        return random.choices(others, weights=wts, k=1)[0], "pfsp"
    strong = []
    for m in others:
        wr = winrate_vs(main["dir"], m["dir"], hist)  # main 对它的胜率
        if wr is not None and wr <= 0.5:  # “打不过的”：main 胜率 <=50%
            strong.append((wr, m))
    if not strong:
        return main, "selfplay_fallback"
    strong.sort(key=lambda x: x[0])  # 最克 main 的排前面
    return random.choice(strong[:3])[1], "anti_main_strong"


def find_free_tag(prefix):
    return "%s_%s_%d" % (prefix, time.strftime("%m%d%H%M%S"), random.randint(100, 999))


def main():
    global RATE, GAME_MS, WALL
    ap = argparse.ArgumentParser()
    ap.add_argument("--max-matches", type=int, default=0)
    ap.add_argument("--rate", type=float, default=RATE)
    ap.add_argument("--game-ms", type=int, default=GAME_MS)
    ap.add_argument("--wall", type=int, default=WALL)
    ap.add_argument("--min-main", type=int, default=MIN_MAIN)
    ap.add_argument("--min-exp", type=int, default=MIN_EXP)
    ap.add_argument("--min-league", type=int, default=MIN_LEAGUE)
    ap.add_argument("--cooldown", type=int, default=4)
    ap.add_argument("--ladder-ms", type=int, default=600000)
    ap.add_argument("--loser-weight", type=float, default=0.5,
                    help="败方样本入 pool_main 的权重（不再丢弃败方/平局样本）")
    ap.add_argument("--draw-weight", type=float, default=0.25,
                    help="平局样本入 pool_main 的权重")
    ap.add_argument("--engine", choices=("gbdt", "cart"), default="gbdt",
                    help="gbdt=LightGBM+校准+value头（默认）；cart=旧单棵CART回退")
    ap.add_argument("--value-head", type=int, default=1, help="1=训练 value/胜率头；0=不训练")
    args = ap.parse_args()
    RATE, GAME_MS, WALL = args.rate, args.game_ms, args.wall
    reg = ensure_seed()
    log("联赛启动：成员 %d 个，main=%s" % (len(reg["members"]), latest_member(reg, "main")["name"]))
    n_done = 0
    main_done = main_seen = exp_seen = lg_seen = 0
    exp_train_matches = lg_train_matches = 0
    main_train_last = exp_train_last = 0
    while True:
        main = latest_member(reg, "main")
        if main is None:
            main = reg["members"][0]
        exp = latest_member(reg, "main_exploiter")
        lg = latest_member(reg, "league_exploiter")
        # 选这一局干什么
        mode = "main"
        rr = random.random()
        if exp and rr < 0.15:
            mode = "exploiter"
        elif lg and rr < 0.22:
            mode = "league"
        if mode == "exploiter":
            tag = find_free_tag("exp")
            log("对局[主线克星] %s vs %s" % (main["name"], exp["name"]))
            res = play_match(exp["dir"], main["dir"], tag)  # a=exploiter, b=main
            record_result({"name": exp["name"], "dir": exp["dir"]},
                          {"name": main["name"], "dir": main["dir"]},
                          res, tag, counted=False)
            out = Path(res["out"])
            w = res["winner"]
            got = 0
            if w in ("a", "b"):
                win_side, lose_side = (0, 1) if w == "a" else (1, 0)
                win_rows = read_samples(out, win_side)
                lose_rows = read_samples(out, lose_side)
                if w == "a":
                    got = append_pool("pool_league", win_rows, {"tag": tag, "role": "exploiter"}, w=1.0)
                else:
                    got = append_pool("pool_exploit", win_rows, {"tag": tag, "role": "main_win"}, w=1.0)
                # 败方（含 main 自己的失误）低权重进主线池，value 头用双方状态标注
                append_pool("pool_main", lose_rows, {"tag": tag, "role": "loss_in_exp", "opp": exp["name"]},
                            w=args.loser_weight)
                append_value_rows(out, w, tag)
            else:
                rows = read_samples(out, 0) + read_samples(out, 1)
                got = append_pool("pool_main", rows, {"tag": tag, "role": "draw"}, w=args.draw_weight)
            log("  结果 winner=%s natural=%s mines=%s 样本+%d" % (w, res["natural"], res.get("mines"), got))
            exp_train_matches += 1
            _safe_rm(out)
        elif mode == "league":
            others = [m for m in reg["members"] if m["dir"] != lg["dir"]]
            opp = random.choice(others) if others else main
            tag = find_free_tag("lg")
            log("对局[联赛克星] %s vs %s" % (lg["name"], opp["name"]))
            res = play_match(lg["dir"], opp["dir"], tag)
            out = Path(res["out"])
            w = res["winner"]
            if w in ("a", "b"):
                win_side, lose_side = (0, 1) if w == "a" else (1, 0)
                got = append_pool("pool_league", read_samples(out, win_side),
                                  {"tag": tag, "role": "league"}, w=1.0)
                if lg["dir"] != opp["dir"]:
                    append_pool("pool_main", read_samples(out, lose_side),
                                {"tag": tag, "role": "loss_in_league", "opp": opp["name"]}, w=args.loser_weight)
                    append_value_rows(out, w, tag)
            else:
                got = 0
            log("  结果 winner=%s natural=%s mines=%s 样本+%d" % (w, res["natural"], res.get("mines"), got))
            lg_train_matches += 1
            _safe_rm(out)
        else:
            opp, why = pick_main_opponent(reg, main)
            tag = find_free_tag("m")
            log("对局[main:%s] %s vs %s" % (why, main["name"], opp["name"]))
            res = play_match(main["dir"], opp["dir"], tag)
            record_result(main, opp, res, tag, counted=True)
            save_reg(reg)
            log("  结果 winner=%s natural=%s mines=%s sec=%s" % (res["winner"], res["natural"], res.get("mines"), res["sec"]))
            out = Path(res["out"])
            got = 0
            w = res["winner"]
            if main["dir"] == opp["dir"]:
                # 镜像自对弈：双方动作都作为正样本回流主线（AlphaStar 的 self-play 35%）
                rows = read_samples(out, 0) + read_samples(out, 1)
                got = append_pool("pool_main", rows, {"tag": tag, "role": "selfplay"}, w=1.0)
            elif w in ("a", "b"):
                win_side, lose_side = (0, 1) if w == "a" else (1, 0)
                win_rows = read_samples(out, win_side)
                lose_rows = read_samples(out, lose_side)
                if w == "a":  # main 赢 → 胜方进 main 池
                    got = append_pool("pool_main", win_rows,
                                      {"tag": tag, "role": "main_win", "opp": opp["name"]}, w=1.0)
                else:  # 对手赢 → 胜方进 main 池 + exploiter 池（“什么打法能赢主线”）
                    got = append_pool("pool_main", win_rows,
                                      {"tag": tag, "role": "opp_win", "opp": opp["name"]}, w=1.0)
                    append_pool("pool_exploit", win_rows,
                                {"tag": tag, "role": "beat_main", "opp": opp["name"]}, w=1.0)
                append_pool("pool_main", lose_rows,
                            {"tag": tag, "role": ("main_loss" if w == "b" else "opp_loss"), "opp": opp["name"]},
                            w=args.loser_weight)
                append_value_rows(out, w, tag)
            else:  # 平局：双方低权重进 pool_main，不做 value 标注
                rows = read_samples(out, 0) + read_samples(out, 1)
                got = append_pool("pool_main", rows, {"tag": tag, "role": "draw"}, w=args.draw_weight)
            log("  样本+%d（败方权重 %.2f）" % (got, args.loser_weight))
            _safe_rm(out)
            main_done += 1
        n_done += 1

        # ------- 主线挑战者训练（PFSP 样本 + 胜方样本）-------
        if pool_count("pool_main") - main_seen >= args.min_main and main_done - main_train_last >= args.cooldown:
            main_seen = pool_count("pool_main")
            main_train_last = main_done
            cname = "candmain_%s" % time.strftime("%m%d%H%M")
            log("训练主线挑战者 %s（pool_main=%d）" % (cname, main_seen))
            try:
                cdir = LMODELS / cname
                train_model(load_pool("pool_main"), Path(main["dir"]), cdir, value_rows=load_value_rows(), args=args)
            except Exception as e:
                log("主线挑战者训练失败: %r" % (e,))
                cdir = None
            if cdir is not None and (cdir / "intent_tree.tree.json").is_file():
                # 评估梯子（测量修正版）：vs main + 2 个其它联赛成员；
                # 每个对手打 2 局且 P0/P1 各 1 局（双边对称），按总胜负数判晋升。
                others = [m for m in reg["members"] if m["dir"] != main["dir"]]
                random.shuffle(others)
                gauntlet = [main] + others[:2]
                wins = losses = 0
                mine_log = []
                lwall = max(120, int(args.ladder_ms / 1000.0 / max(RATE, 0.1)) + 90)
                for gi, gm in enumerate(gauntlet):
                    for side in (0, 1):
                        etag = find_free_tag("em")
                        if side == 0:  # 候选当 a(P0)
                            r = play_match(str(cdir), gm["dir"], etag, game_ms=args.ladder_ms, wall=lwall)
                            w = (r["winner"] == "a")
                            l = (r["winner"] == "b")
                        else:          # 候选当 b(P1)
                            r = play_match(gm["dir"], str(cdir), etag, game_ms=args.ladder_ms, wall=lwall)
                            w = (r["winner"] == "b")
                            l = (r["winner"] == "a")
                        wins += 1 if w else 0
                        losses += 1 if l else 0
                        mine_log.append("%s|%s|%s" % (gm["name"], ("P0" if side == 0 else "P1"), r.get("mines")))
                        _safe_rm(OUT_ROOT / etag)
                log("  评估梯子（双边对称 P0/P1 各半） %s：%d 胜 %d 负（对手 %s，%d ms/局）" % (cname, wins, losses, [g["name"] for g in gauntlet], args.ladder_ms))
                log("  梯子矿数(敌方视角 a,b)：%s" % "; ".join(mine_log))
                if wins > losses:
                    main["kind"] = "historical"
                    save_reg(reg)
                    nm = "models_league_%s" % cname
                    ndir = LMODELS / nm
                    _copy_model(cdir, ndir)
                    _add_member(reg, nm, ndir, "main")
                    log("  ★ 晋升新冠军 %s（旧冠军 %s 转入历史）" % (nm, main["name"]))
                    _safe_rm(cdir)
                else:
                    _add_member(reg, "models_%s" % cname, cdir, "historical")
                    log("  挑战者 %s 未通过（%d 胜 %d 负），存为历史成员" % (cname, wins, losses))
            main_done = 0
            main_train_last = 0

        # ------- 主线克星训练（来自“能赢 main 的胜方”样本）-------
        if pool_count("pool_exploit") - exp_seen >= args.min_exp and exp_train_matches - exp_train_last >= 2:
            exp_seen = pool_count("pool_exploit")
            exp_train_last = exp_train_matches
            ename = "candexp_%s" % time.strftime("%m%d%H%M")
            log("训练主线克星 %s（pool_exploit=%d）" % (ename, exp_seen))
            try:
                edir = LMODELS / ename
                train_model(load_pool("pool_exploit"), Path(main["dir"]), edir, value_rows=load_value_rows(), args=args)
                wins = 0
                for i in range(2):
                    etag = find_free_tag("ee")
                    r = play_match(str(edir), main["dir"], etag) if i == 0 else play_match(main["dir"], str(edir), etag)
                    wins += 1 if ((i == 0 and r["winner"] == "a") or (i == 1 and r["winner"] == "b")) else 0
                    _safe_rm(OUT_ROOT / etag)
                log("  克星 %s 对 main 2 局赢 %d 局" % (ename, wins))
                if wins >= 1:
                    old = latest_member(reg, "main_exploiter")
                    if old is not None:
                        old["kind"] = "historical"
                        save_reg(reg)
                    _add_member(reg, "models_%s" % ename, edir, "main_exploiter")
                    log("  ★ 新主线克星上任：%s" % ename)
                else:
                    _safe_rm(edir)
                    log("  克星未赢下任何一局，丢弃")
            except Exception as e:
                log("克星训练失败: %r" % (e,))
            exp_train_matches = 0
            exp_train_last = 0

        # ------- 联赛克星训练 -------
        if pool_count("pool_league") - lg_seen >= args.min_league and lg_train_matches >= 3:
            lg_seen = pool_count("pool_league")
            lg_train_matches = 0
            lname = "candlg_%s" % time.strftime("%m%d%H%M")
            log("训练联赛克星 %s（pool_league=%d）" % (lname, lg_seen))
            try:
                ldir = LMODELS / lname
                train_model(load_pool("pool_league"), Path(main["dir"]), ldir, value_rows=load_value_rows(), args=args)
                old = latest_member(reg, "league_exploiter")
                if old is not None:
                    old["kind"] = "historical"
                    save_reg(reg)
                _add_member(reg, "models_%s" % lname, ldir, "league_exploiter")
                log("  ★ 新联赛克星上任：%s" % lname)
            except Exception as e:
                log("联赛克星训练失败: %r" % (e,))

        if args.max_matches and n_done >= args.max_matches:
            log("达到 max_matches=%d，退出" % args.max_matches)
            break


if __name__ == "__main__":
    main()
