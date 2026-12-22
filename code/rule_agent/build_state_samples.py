# -*- coding: utf-8 -*-
"""规则层分支：从服务器已采集全量数据抽“状态→动作”决策树样本。

数据源（服务器 /root/rw）：
  - out_reply_1/2/3、out5x/out5x2/out5x3（已解压目录）
  - rw_capture_20261201.tar.gz、server_capture_data.tar.gz、
    home_full_data.tar.gz、personal_capture_data.tar.gz（流式读，不解压）

每个视角目录：
  snapshots.ndjson（map/pedia/aiControl/snapshot 逐帧状态）
  capture_meta.json（replay 路径、team、tick 范围）
  quality.json / checksum.json（质量与校验）
  → 解析原 replay 命令，按 tick+team 对齐，输出：
    data/views_index.jsonl     每视角一行汇总（地图/配置/胜方/质量/样本数）
    data/state_actions.jsonl.gz 每样本一行：状态特征 + 下一动作标签
"""
from __future__ import annotations

import argparse
import glob
import gzip
import json
import os
import re
import sys
import tarfile
import time
from collections import Counter

ROOT = "/root/rw"
RW2 = "/root/rw/handoff_20261130/repo_src/rw2"
for p in (RW2, os.path.join(RW2, "engine_bridge", "replay")):
    if p not in sys.path:
        sys.path.insert(0, p)
try:
    from engine_bridge.replay.parser import parse_replay
    from engine_bridge.replay.normalize import normalize_commands
except Exception:  # 本地工作副本
    ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    sys.path.insert(0, os.path.join(ROOT, "rw2"))
    sys.path.insert(0, os.path.join(ROOT, "rw2", "engine_bridge", "replay"))
    from engine_bridge.replay.parser import parse_replay
    from engine_bridge.replay.normalize import normalize_commands

DATA_DIR = os.path.join(ROOT, "rule_agent", "data") if ROOT != "/root/rw" else "/root/rw/rule_agent/data"

LIVE_DIRS = ["out_reply_1", "out_reply_2", "out_reply_3", "out5x", "out5x2", "out5x3"]
ARCHIVES = ["rw_capture_20261201.tar.gz", "server_capture_data.tar.gz",
            "home_full_data.tar.gz", "personal_capture_data.tar.gz"]

WIN_TEAM_RE = re.compile(r"最后胜利的玩家队伍[:：]\s*\[([^\]]*)\]")
SURRENDER_RE = re.compile(r"'([^']+)' has surrendered")
NO_UNITS_RE = re.compile(r"'([^']+)' disconnected \(Had no units\)")
FAIL_RE = re.compile(r"玩家[:：]\s*(.+?)\s*失败了")

BUILDING_HINTS = ("commandCenter", "extractor", "Factory", "factory", "turret",
                  "Turret", "antiAir", "repair", "Repair", "Nuke", "nuke",
                  "fabricator", "supplyDepot", "wall", "fogRevealer", "turret")
BUILDER_TYPES = {"builder", "builderShip", "editorOrBuilder"}


def log(*a):
    print(*a, flush=True)


def load_json(path):
    with open(path, encoding="utf-8", errors="replace") as f:
        return json.load(f)


def is_building(u):
    if u.get("bld"):
        return True
    t = u.get("t") or ""
    return any(h in t for h in BUILDING_HINTS)


def summarize_units(units):
    c = Counter()
    buildings = builders = extractors = factories = army = 0
    damaged = 0
    for u in units or []:
        t = u.get("t") or "?"
        c[t] += 1
        if is_building(u):
            buildings += 1
            if "extractor" in t.lower():
                extractors += 1
            if "factory" in t.lower():
                factories += 1
        elif t in BUILDER_TYPES:
            builders += 1
        else:
            army += 1
        hp, mh = u.get("hp"), u.get("maxHp")
        if hp is not None and mh and hp < mh * 0.99:
            damaged += 1
    return {
        "total": len(units or []), "buildings": buildings, "builders": builders,
        "extractors": extractors, "factories": factories, "army": army,
        "damaged": damaged, "by_type": dict(c.most_common(12)),
    }


def map_features(map_msg):
    rows = map_msg.get("rows") or []
    legend = map_msg.get("legend") or {}
    counts = Counter()
    total = 0
    for row in rows:
        for ch in row:
            counts[ch] += 1
            total += 1
    def frac(pred):
        return round(sum(v for k, v in counts.items() if pred(k)) / total, 4) if total else 0.0
    legend_l = {k: (v or "").lower() for k, v in legend.items()}
    water = sum(v for k, v in counts.items() if "water" in legend_l.get(k, ""))
    lava = sum(v for k, v in counts.items() if "lava" in legend_l.get(k, ""))
    bridge = sum(v for k, v in counts.items() if "bridge" in legend_l.get(k, ""))
    cliff = sum(v for k, v in counts.items() if "cliff" in legend_l.get(k, ""))
    return {
        "map_path": map_msg.get("path"),
        "tiles_w": map_msg.get("tilesW"), "tiles_h": map_msg.get("tilesH"),
        "tile_w": map_msg.get("tileW"), "tile_h": map_msg.get("tileH"),
        "resources_n": len(map_msg.get("resources") or []),
        "land_pct": frac(lambda k: "land" in legend_l.get(k, "")),
        "water_pct": round(water / total, 4) if total else 0.0,
        "lava_pct": round(lava / total, 4) if total else 0.0,
        "bridge_pct": round(bridge / total, 4) if total else 0.0,
        "cliff_pct": round(cliff / total, 4) if total else 0.0,
    }


def parse_view_stream(lines, replay_path, team_hint=None, max_gap_ticks=90):
    """解析一个视角：返回 (meta, snapshots, map_msg)。lines 为 snapshots.ndjson 文本行。"""
    map_msg = None
    snaps = []
    for l in lines:
        if not l.strip():
            continue
        o = json.loads(l)
        t = o.get("type")
        if t == "map" and map_msg is None:
            map_msg = o
        elif t == "snapshot":
            snaps.append(o)
    return map_msg, snaps


def command_rows(rep):
    raw = rep.get("commands") or []
    try:
        norm = normalize_commands(raw)
    except Exception:
        norm = []
    out = []
    for i, nc in enumerate(norm):
        if i >= len(raw):
            break
        rc = raw[i]
        d = dict(nc)
        d["frame"] = rc.get("frame")
        d["team"] = rc.get("team")
        out.append(d)
    return out


def infer_winner(snaps, chat, teams_names):
    if snaps:
        last = snaps[-1]
        teams = last.get("teams") or []
        alive = [t for t in teams if not t.get("defeated") and not t.get("wipedOut")]
        if len(alive) == 1:
            return alive[0].get("id"), "last_snapshot_alive"
    name_to_team = {}
    for tid, names in (teams_names or {}).items():
        for n in names or []:
            name_to_team[n] = tid
    lost = set()
    ev = []
    for msg in chat or []:
        text = msg.get("b") or ""
        m = WIN_TEAM_RE.search(text)
        if m:
            ev.append(text)
            names = [n.strip() for n in re.split(r"[,，、]", m.group(1)) if n.strip()]
            tids = {name_to_team.get(n) for n in names} - {None}
            if len(tids) == 1:
                return next(iter(tids)), "chat_win_team"
        for rx in (SURRENDER_RE, NO_UNITS_RE, FAIL_RE):
            m = rx.search(text)
            if m:
                name = m.group(1).strip()
                ev.append(text)
                tid = name_to_team.get(name)
                if tid is not None:
                    lost.add(tid)
    if lost:
        remaining = set(name_to_team.values()) - lost
        if len(remaining) == 1:
            return next(iter(remaining)), "chat_fail_remaining"
    return None, "unknown"


def build_view(view_id, meta, quality, checksum, snapshot_lines, out_samples, replay_cache, max_gap_ticks=90):
    replay_path = meta.get("replay")
    if not replay_path or not os.path.isfile(replay_path):
        return {"view_id": view_id, "error": "replay_missing"}
    if replay_path not in replay_cache:
        if len(replay_cache) > 64:
            replay_cache.clear()
        try:
            rep = parse_replay(replay_path)
            replay_cache[replay_path] = rep
        except Exception as e:
            return {"view_id": view_id, "error": "replay_parse:%s" % e}
    rep = replay_cache[replay_path]
    map_msg, snaps = parse_view_stream(snapshot_lines, replay_path)
    if not snaps:
        return {"view_id": view_id, "error": "no_snapshots"}
    team_ids = meta.get("teams") or []
    team_id = meta.get("requested_team_id")
    if team_id is None and len(team_ids) == 1:
        team_id = team_ids[0]
    # teams 名字表（从快照最后一条取）
    teams_names = {}
    last = snaps[-1]
    for t in last.get("teams") or []:
        teams_names[t.get("id")] = [t.get("name")]
    winner_team, win_src = infer_winner(snaps, rep.get("chat") or [], teams_names)
    mf = map_features(map_msg or {})
    cmds = command_rows(rep)
    cmds = [c for c in cmds if c.get("team") == team_id]
    # 按 frame 排序；快照按 tick 排序
    snaps_sorted = sorted(snaps, key=lambda s: s.get("tick") or 0)
    cmds_sorted = sorted(cmds, key=lambda c: c.get("frame") or 0)
    j = 0
    n_samples = 0
    for c in cmds_sorted:
        fr = c.get("frame")
        if fr is None:
            continue
        while j + 1 < len(snaps_sorted) and (snaps_sorted[j + 1].get("tick") or 0) <= fr:
            j += 1
        if j >= len(snaps_sorted):
            break
        s = snaps_sorted[j]
        gap = fr - (s.get("tick") or 0)
        if gap < 0 or gap > max_gap_ticks:
            continue
        args = c.get("args") or {}
        act = c.get("action_type")
        if act in (None, "unknown", "server"):
            continue
        team = s.get("team") or {}
        own = summarize_units(s.get("own"))
        enemy = summarize_units(s.get("enemy"))
        ally = summarize_units(s.get("allies"))
        fog = s.get("fog") or {}
        fog_vals = [float(v) for v in fog.values() if isinstance(v, (int, float))]
        # 最近可见敌人距离
        edist = None
        try:
            if s.get("own") and s.get("enemy"):
                ox = [u.get("x") for u in s["own"] if u.get("x") is not None]
                oy = [u.get("y") for u in s["own"] if u.get("y") is not None]
                if ox and oy:
                    cx, cy = sum(ox) / len(ox), sum(oy) / len(oy)
                    d = min(((u.get("x", cx) - cx) ** 2 + (u.get("y", cy) - cy) ** 2) ** 0.5
                            for u in s["enemy"])
                    edist = round(d, 1)
        except Exception:
            edist = None
        teams_list = s.get("teams") or []
        row = {
            "view_id": view_id,
            "replay": replay_path,
            "map_name": (mf.get("map_path") or "").split("/")[-1].replace(".tmx", ""),
            "team_id": team_id,
            "tick": s.get("tick"),
            "t": round((s.get("timeMs") or 0) / 1000.0, 2),
            "gap_ticks": gap,
            "funds": team.get("funds"), "income": team.get("income"),
            "expense": team.get("expense"),
            "own": own, "enemy": enemy, "ally": ally,
            "fog": {k: round(float(v), 4) for k, v in fog.items() if isinstance(v, (int, float))},
            "fog_mean": round(sum(fog_vals) / len(fog_vals), 4) if fog_vals else None,
            "ghosts_n": len(s.get("ghosts") or []),
            "enemy_dist_min": edist,
            "n_teams": len(teams_list),
            "enemy_teams_defeated": sum(1 for t in teams_list if t.get("enemy") and (t.get("defeated") or t.get("wipedOut"))),
            "self_defeated": any(t.get("self") and (t.get("defeated") or t.get("wipedOut")) for t in teams_list),
            "winner_team": winner_team,
            "winner_src": win_src,
            "is_winner_team": (winner_team is not None and team_id == winner_team),
            "quality_ok": bool((quality or {}).get("ok")),
            "checksum_passed": bool((checksum or {}).get("passed", (checksum or {}).get("ok", False))),
            "action_type": act,
            "args": args,
            "raw_action": c.get("raw_action"),
            "frame": fr,
        }
        out_samples.write(json.dumps(row, ensure_ascii=False) + "\n")
        n_samples += 1
    return {
        "view_id": view_id, "replay": replay_path, "map": mf,
        "team_id": team_id, "winner_team": winner_team, "winner_src": win_src,
        "n_snapshots": len(snaps), "n_samples": n_samples,
        "quality_ok": bool((quality or {}).get("ok")),
        "checksum_passed": bool((checksum or {}).get("passed", (checksum or {}).get("ok", False))),
        "seconds": meta.get("seconds"), "truncated": meta.get("truncated"),
        "replay_done": meta.get("replay_done"),
    }


def iter_live_views(limit=None):
    n = 0
    for name in LIVE_DIRS:
        root = os.path.join(ROOT, name)
        if not os.path.isdir(root):
            continue
        for d in sorted(glob.glob(os.path.join(root, "*"))):
            if not os.path.isdir(d):
                continue
            snap = os.path.join(d, "snapshots.ndjson")
            meta_p = os.path.join(d, "capture_meta.json")
            if not (os.path.isfile(snap) and os.path.isfile(meta_p)):
                continue
            yield d, None
            n += 1
            if limit and n >= limit:
                return


def iter_archive_views(limit=None):
    n = 0
    for arc in ARCHIVES:
        path = os.path.join(ROOT, arc)
        if not os.path.isfile(path):
            continue
        try:
            tf = tarfile.open(path, "r|gz")
        except Exception as e:
            log("archive_open_fail", arc, e)
            continue
        cur_dir = None
        files = {}
        try:
            for m in tf:
                if not m.isfile():
                    continue
                base = os.path.basename(m.name)
                d = os.path.dirname(m.name)
                if cur_dir is not None and d != cur_dir:
                    if "capture_meta.json" in files and "snapshots.ndjson" in files:
                        yield cur_dir, files
                        n += 1
                        if limit and n >= limit:
                            return
                    files = {}
                cur_dir = d
                if base in ("capture_meta.json", "quality.json", "checksum.json", "snapshots.ndjson"):
                    try:
                        files[base] = tf.extractfile(m).read().decode("utf-8", errors="replace")
                    except Exception:
                        pass
            if cur_dir and "capture_meta.json" in files and "snapshots.ndjson" in files:
                yield cur_dir, files
                n += 1
        except Exception as e:
            log("archive_read_stop", arc, type(e).__name__, str(e)[:80])
        finally:
            try:
                tf.close()
            except Exception:
                pass


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out-dir", default=DATA_DIR)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--live-only", action="store_true")
    ap.add_argument("--archive-only", action="store_true")
    ap.add_argument("--max-gap-ticks", type=int, default=90)
    ap.add_argument("--shard-index", type=int, default=0)
    ap.add_argument("--shard-count", type=int, default=1)
    args = ap.parse_args()
    os.makedirs(args.out_dir, exist_ok=True)
    suffix = ("_s%d" % args.shard_index) if args.shard_count > 1 else ""
    views_path = os.path.join(args.out_dir, "views_index%s.jsonl" % suffix)
    samples_path = os.path.join(args.out_dir, "state_actions%s.jsonl.gz" % suffix)
    replay_cache = {}
    t0 = time.time()
    stats = Counter()
    view_counter = [0]
    with open(views_path, "a" if args.limit else "w", encoding="utf-8") as vf, \
            gzip.open(samples_path, "at" if args.limit else "wt", encoding="utf-8") as sf:
        def handle(view_id, files_dict):
            idx = view_counter[0]
            view_counter[0] += 1
            if args.shard_count > 1 and idx % args.shard_count != args.shard_index:
                return
            try:
                if files_dict is None:
                    meta = load_json(os.path.join(view_id, "capture_meta.json"))
                    quality = load_json(os.path.join(view_id, "quality.json")) if os.path.isfile(os.path.join(view_id, "quality.json")) else {}
                    checksum = load_json(os.path.join(view_id, "checksum.json")) if os.path.isfile(os.path.join(view_id, "checksum.json")) else {}
                    lines = open(os.path.join(view_id, "snapshots.ndjson"), encoding="utf-8", errors="replace").read().splitlines()
                else:
                    meta = json.loads(files_dict["capture_meta.json"])
                    quality = json.loads(files_dict.get("quality.json") or "{}")
                    checksum = json.loads(files_dict.get("checksum.json") or "{}")
                    lines = files_dict["snapshots.ndjson"].splitlines()
                res = build_view(view_id, meta, quality, checksum, lines, sf, replay_cache, args.max_gap_ticks)
                vf.write(json.dumps(res, ensure_ascii=False) + "\n")
                stats["views"] += 1
                if "error" in res:
                    stats["view_error"] += 1
                else:
                    stats["samples"] += res.get("n_samples", 0)
                    if res.get("winner_team") is not None:
                        stats["winner_known"] += 1
                    if res.get("quality_ok"):
                        stats["quality_ok"] += 1
                    if res.get("checksum_passed"):
                        stats["checksum_passed"] += 1
            except Exception as e:
                stats["view_exc"] += 1
                vf.write(json.dumps({"view_id": view_id, "error": "exc:%s" % e}, ensure_ascii=False) + "\n")

        if not args.archive_only:
            for view_id, _ in iter_live_views(args.limit):
                handle(view_id, None)
                if stats["views"] % 20 == 0:
                    log("progress", stats["views"], "samples", stats["samples"], "%.1fs" % (time.time() - t0))
                if args.limit and stats["views"] >= args.limit:
                    break
        if not args.live_only and (not args.limit or stats["views"] < args.limit):
            remain = args.limit - stats["views"] if args.limit else 0
            for view_id, files in iter_archive_views(remain):
                handle(view_id, files)
                if stats["views"] % 20 == 0:
                    log("progress", stats["views"], "samples", stats["samples"], "%.1fs" % (time.time() - t0))
                if args.limit and stats["views"] >= args.limit:
                    break
    log("DONE %.1fs stats=%s" % (time.time() - t0, dict(stats)))


if __name__ == "__main__":
    main()
