# -*- coding: utf-8 -*-
"""规则层分支：在线增量更新 + 版本对照。

每轮做两件事：
  1. 扫描 out_reply_1/2/3、out5x* 等实时采集目录，把“还没抽过样本”的新视角
     增量抽成 state_actions_inc_<ts>.jsonl.gz + views_index_inc_<ts>.jsonl，
     并把 view_id 记入 processed_views.txt（只追加，不重复处理）；
  2. 用全部数据（初始分片 + 增量分片）重训决策树到 models_v2/v<ts>/，
     与上一版对比各树 test_acc，把对比写入 models_v2/history.json。

用法：
  python3 online_update.py --once            # 跑一轮
  python3 online_update.py --loop --interval 1800   # 每 30 分钟一轮
  python3 online_update.py --once --force-retrain   # 没新视角也重训
"""
from __future__ import annotations

import argparse
import gzip
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import build_state_samples_v2 as bs  # noqa: E402

DATA_DIR = os.path.join(HERE, "data", "state_v2")
MODEL_ROOT = os.path.join(HERE, "models_v2")
MANIFEST = os.path.join(DATA_DIR, "processed_views.txt")
HISTORY = os.path.join(MODEL_ROOT, "history.json")
LATEST = os.path.join(MODEL_ROOT, "latest.txt")


def load_done():
    if not os.path.isfile(MANIFEST):
        return set()
    return set(x.strip() for x in open(MANIFEST, encoding="utf-8") if x.strip())


def extract_new():
    done = load_done()
    new_views = []
    for d, _ in bs.iter_live_views():
        if d not in done:
            new_views.append(d)
    if not new_views:
        return 0, None
    ts = int(time.time())
    vpath = os.path.join(DATA_DIR, "views_index_inc_%d.jsonl" % ts)
    spath = os.path.join(DATA_DIR, "state_actions_inc_%d.jsonl.gz" % ts)
    replay_cache = {}
    n_ok = 0
    t0 = time.time()
    with open(vpath, "w", encoding="utf-8") as vf, gzip.open(spath, "wt", encoding="utf-8") as sf, \
            open(MANIFEST, "a", encoding="utf-8") as mf:
        for d in new_views:
            try:
                meta = bs.load_json(os.path.join(d, "capture_meta.json"))
                qp = os.path.join(d, "quality.json")
                cp = os.path.join(d, "checksum.json")
                quality = bs.load_json(qp) if os.path.isfile(qp) else {}
                checksum = bs.load_json(cp) if os.path.isfile(cp) else {}
                lines = open(os.path.join(d, "snapshots.ndjson"), encoding="utf-8", errors="replace").read().splitlines()
                res = bs.build_view(d, meta, quality, checksum, lines, sf, replay_cache, 90)
                vf.write(json.dumps(res, ensure_ascii=False) + "\n")
                n_ok += 1
            except Exception as e:
                vf.write(json.dumps({"view_id": d, "error": "exc:%s" % e}, ensure_ascii=False) + "\n")
            mf.write(d + "\n")
            mf.flush()
    print("[INC] new_views=%d ok=%d %.1fs -> %s" % (len(new_views), n_ok, time.time() - t0, os.path.basename(spath)), flush=True)
    return len(new_views), (vpath, spath)


def summarize_metrics(metrics):
    out = {}
    for m in metrics:
        out[m["name"]] = {
            "test_acc": m["test"]["accuracy"],
            "train_acc": m["train"]["accuracy"],
            "n_train": m["n_train"],
            "n_test": m["n_test"],
            "classes": len(m["classes"]),
        }
    return out


def load_history():
    if os.path.isfile(HISTORY):
        try:
            return json.load(open(HISTORY, encoding="utf-8"))
        except Exception:
            return []
    return []


def retrain(n_new):
    ts = time.strftime("%Y%m%d_%H%M%S")
    out_dir = os.path.join(MODEL_ROOT, "v" + ts)
    os.makedirs(out_dir, exist_ok=True)
    cmd = [sys.executable, os.path.join(HERE, "train_trees_v2.py"),
           "--data-dir", DATA_DIR, "--out-dir", out_dir,
           "--max-train", "120000", "--max-test", "30000",
           "--max-depth", "8", "--min-leaf", "25", "--coarse-build"]
    logp = os.path.join(out_dir, "train.log")
    t0 = time.time()
    with open(logp, "w", encoding="utf-8") as lf:
        rc = subprocess.call(cmd, stdout=lf, stderr=subprocess.STDOUT)
    print("[TRAIN] rc=%d %.0fs -> %s" % (rc, time.time() - t0, out_dir), flush=True)
    if rc != 0:
        return None
    metrics = json.load(open(os.path.join(out_dir, "metrics.json"), encoding="utf-8"))
    cur = summarize_metrics(metrics)
    hist = load_history()
    prev = hist[-1]["metrics"] if hist else {}
    delta = {}
    for k, v in cur.items():
        if k in prev:
            delta[k] = round(v["test_acc"] - prev[k]["test_acc"], 4)
    entry = {
        "version": "v" + ts,
        "ts": ts,
        "new_views": n_new,
        "total_views": sum(1 for _ in open(MANIFEST, encoding="utf-8")) if os.path.isfile(MANIFEST) else 0,
        "metrics": cur,
        "delta_vs_prev": delta,
        "out_dir": out_dir,
    }
    hist.append(entry)
    json.dump(hist, open(HISTORY, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    open(LATEST, "w", encoding="utf-8").write(out_dir + "\n")
    print("[COMPARE] vs prev:", json.dumps(delta, ensure_ascii=False), flush=True)
    print("[VERSION]", entry["version"], json.dumps(cur, ensure_ascii=False), flush=True)
    return entry


def run_once(force_retrain=False):
    n_new, _ = extract_new()
    if n_new == 0 and not force_retrain:
        print("[SKIP] no new views", flush=True)
        return None
    return retrain(n_new)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--loop", action="store_true")
    ap.add_argument("--interval", type=int, default=1800)
    ap.add_argument("--force-retrain", action="store_true")
    args = ap.parse_args()
    os.makedirs(MODEL_ROOT, exist_ok=True)
    if args.once or not args.loop:
        run_once(args.force_retrain)
        return
    while True:
        try:
            run_once(args.force_retrain)
        except Exception as e:
            print("[ERR]", type(e).__name__, e, flush=True)
        time.sleep(args.interval)


if __name__ == "__main__":
    main()
