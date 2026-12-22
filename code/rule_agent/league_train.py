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
def play_match(dir_a, dir_b, tag):
    out = OUT_ROOT / tag
    _safe_rm(out)
    cmd = [sys.executable, str(RUNNER), "--out-dir", str(out), "--port", str(PORT),
           "--game-ms", str(GAME_MS), "--wall", str(WALL), "--rate", str(RATE),
           "--model0", dir_a, "--model1", dir_b, "--sample-log"]
    t0 = time.time()
    rc = 1
    try:
        r = subprocess.run(cmd, cwd=str(PLAYER), capture_output=True, text=True, timeout=WALL + 150)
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
            if natural == "LOCAL_NATIVE_VICTORY":
                winner = "a"
            elif natural == "LOCAL_NATIVE_DEFEAT":
                winner = "b"
        except Exception as e:
            log("read summary fail: %r" % (e,))
    # 预算内没分出胜负：按终局存活单位数（点数）判优；差太小算平
    points = None
    if winner is None:
        try:
            ip = out / "host" / "internal.json"
            if ip.is_file():
                d = json.loads(ip.read_text(encoding="utf-8"))
                units = ((d.get("finalWitness") or {}).get("units") or [])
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
    return {"winner": winner, "natural": natural, "points": points, "out": str(out),
            "sec": round(time.time() - t0, 1), "rc": rc}


def read_samples(out_dir: Path, side_idx: int):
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
        if not isinstance(x, dict) or st == "OPENING":
            continue
        if intent not in INTENT_OK:
            continue
        rows.append({"x": x, "intent": intent, "cmd": cmd, "choice": choice})
    return rows


def append_pool(pool_name, rows, meta):
    if not rows:
        return 0
    p = LEAGUE / (pool_name + ".jsonl")
    with open(p, "a", encoding="utf-8") as f:
        for r in rows:
            r["meta"] = meta
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    return len(rows)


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


def train_model(pool_rows, base_dir: Path, out_dir: Path):
    names = list(tt().FEATURE_NAMES)
    X_all = [_vec(r["x"], names) for r in pool_rows]
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    # 保留人类先验：开局两棵树沿用当前主线
    for t in ("opening_factory_tree", "opening_unit_tree"):
        src = base_dir / (t + ".tree.json")
        if src.is_file():
            shutil.copy2(src, out_dir / (t + ".tree.json"))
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
            src = base_dir / (tname + ".tree.json")
            if src.is_file():
                shutil.copy2(src, out_dir / (tname + ".tree.json"))
            metrics[tname] = {"skipped": True, "n": len(idx)}
            continue
        tree, n, nc, acc = res
        (out_dir / (tname + ".tree.json")).write_text(json.dumps(tree, ensure_ascii=False), encoding="utf-8")
        metrics[tname] = {"n": n, "classes": nc, "test_acc": round(acc, 4)}
        log("  %s n=%d classes=%d test_acc=%.4f" % (tname, n, nc, acc))
    (out_dir / "metrics.json").write_text(json.dumps({"league": True, "tasks": metrics}, ensure_ascii=False, indent=1),
                                          encoding="utf-8")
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
           "natural": res.get("natural"), "sec": res.get("sec"), "counted": counted}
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
            if res["winner"] == "a":
                got = append_pool("pool_league", read_samples(out, 0), {"tag": tag, "role": "exploiter"})
            elif res["winner"] == "b":
                got = append_pool("pool_exploit", read_samples(out, 1), {"tag": tag, "role": "main_win"})
            else:
                got = 0
            log("  结果 winner=%s natural=%s 样本+%d" % (res["winner"], res["natural"], got))
            exp_train_matches += 1
            _safe_rm(out)
        elif mode == "league":
            others = [m for m in reg["members"] if m["dir"] != lg["dir"]]
            opp = random.choice(others) if others else main
            tag = find_free_tag("lg")
            log("对局[联赛克星] %s vs %s" % (lg["name"], opp["name"]))
            res = play_match(lg["dir"], opp["dir"], tag)
            out = Path(res["out"])
            if res["winner"] == "a":
                got = append_pool("pool_league", read_samples(out, 0), {"tag": tag, "role": "league"})
            elif res["winner"] == "b":
                got = append_pool("pool_league", read_samples(out, 1), {"tag": tag, "role": "league"})
            else:
                got = 0
            log("  结果 winner=%s natural=%s 样本+%d" % (res["winner"], res["natural"], got))
            lg_train_matches += 1
            _safe_rm(out)
        else:
            opp, why = pick_main_opponent(reg, main)
            tag = find_free_tag("m")
            log("对局[main:%s] %s vs %s" % (why, main["name"], opp["name"]))
            res = play_match(main["dir"], opp["dir"], tag)
            record_result(main, opp, res, tag, counted=True)
            save_reg(reg)
            log("  结果 winner=%s natural=%s sec=%s" % (res["winner"], res["natural"], res["sec"]))
            out = Path(res["out"])
            got = 0
            if main["dir"] == opp["dir"]:
                # 镜像自对弈：无论输赢/平局，双方动作都作为正样本回流主线（AlphaStar 的 self-play 35%）
                rows = read_samples(out, 0) + read_samples(out, 1)
                got = append_pool("pool_main", rows, {"tag": tag, "role": "selfplay"})
            elif res["winner"] == "a":  # main 赢 → 进 main 池
                got = append_pool("pool_main", read_samples(out, 0), {"tag": tag, "role": "main_win", "opp": opp["name"]})
            elif res["winner"] == "b":  # 对手赢 → 进 exploiter 池（“什么打法能赢主线”）
                got = append_pool("pool_exploit", read_samples(out, 1), {"tag": tag, "role": "beat_main", "opp": opp["name"]})
            log("  胜方样本 +%d" % got)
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
                train_model(load_pool("pool_main"), Path(main["dir"]), cdir)
            except Exception as e:
                log("主线挑战者训练失败: %r" % (e,))
                cdir = None
            if cdir is not None and (cdir / "intent_tree.tree.json").is_file():
                # 评估梯子：vs main + 2 个其它联赛成员，各 1 局
                others = [m for m in reg["members"] if m["dir"] != main["dir"]]
                random.shuffle(others)
                gauntlet = [main] + others[:2]
                wins = losses = 0
                for gi, gm in enumerate(gauntlet):
                    etag = find_free_tag("em")
                    if gi % 2 == 0:
                        r = play_match(str(cdir), gm["dir"], etag)
                        w = (r["winner"] == "a")
                        l = (r["winner"] == "b")
                    else:
                        r = play_match(gm["dir"], str(cdir), etag)
                        w = (r["winner"] == "b")
                        l = (r["winner"] == "a")
                    wins += 1 if w else 0
                    losses += 1 if l else 0
                    _safe_rm(OUT_ROOT / etag)
                log("  评估梯子 %s：%d 胜 %d 负（对手 %s）" % (cname, wins, losses, [g["name"] for g in gauntlet]))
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
                train_model(load_pool("pool_exploit"), Path(main["dir"]), edir)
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
                train_model(load_pool("pool_league"), Path(main["dir"]), ldir)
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
