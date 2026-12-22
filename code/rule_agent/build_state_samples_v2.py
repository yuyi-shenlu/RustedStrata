# -*- coding: utf-8 -*-
"""规则层分支 v2：从服务器已采集全量数据抽“状态→动作”样本（增强目标类型/兵力价值）。

相比 v1 的增量：
  1. attack/attackMove/guard/repair/reclaim/loadInto 的 target_unit_id 映射到目标单位类型与类别
     （builder/extractor/factory/turret/cc/army/building/unknown），并标注目标阵营；
  2. 动作发起者 actor_unit_ids[0] 也映射到类型/类别；
  3. by_type 保留全部单位类型（不再截断 top12）；
  4. 用 pedia 单价计算双方军队价值 own_value/enemy_value/ally_value；
  5. 快照级摘要按快照缓存，重复命令不再重复扫描单位列表（更快）。

输出目录默认 data/state_v2/，不动 v1 的 data/state_full/。
"""
from __future__ import annotations

import argparse
import glob
import gzip
import hashlib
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
TURRET_HINTS = ("turret", "antiair", "antiAir", "laser", "defence", "defense", "sam", "flak", "shield")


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


def unit_class(u):
    if not u:
        return "unknown"
    t = (u.get("t") or "").lower()
    if not t:
        return "unknown"
    if t in BUILDER_TYPES or "builder" in t:
        return "builder"
    if "extractor" in t:
        return "extractor"
    if "factory" in t:
        return "factory"
    if "commandcenter" in t:
        return "cc"
    if any(k in t for k in TURRET_HINTS):
        return "turret"
    if u.get("bld") or any(h.lower() in t for h in BUILDING_HINTS):
        return "building"
    return "army"


def summarize_units(units, price):
    c = Counter()
    buildings = builders = extractors = factories = army = 0
    damaged = 0
    value = 0.0
    for u in units or []:
        t = u.get("t") or "?"
        c[t] += 1
        cl = unit_class(u)
        if cl in ("extractor", "factory", "cc", "turret", "building"):
            buildings += 1
            if cl == "extractor":
                extractors += 1
            if cl == "factory":
                factories += 1
        elif cl == "builder":
            builders += 1
        else:
            army += 1
            value += float(price.get(t, 0) or 0)
        hp, mh = u.get("hp"), u.get("maxHp")
        if hp is not None and mh and hp < mh * 0.99:
            damaged += 1
    return {
        "total": len(units or []), "buildings": buildings, "builders": builders,
        "extractors": extractors, "factories": factories, "army": army,
        "damaged": damaged, "value": round(value, 1), "by_type": dict(c.most_common()),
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


def parse_view_stream(lines, replay_path=None, team_hint=None, max_gap_ticks=90):
    """解析一个视角：返回 (meta, snapshots, map_msg, price)。lines 为 snapshots.ndjson 文本行。"""
    map_msg = None
    snaps = []
    price = {}
    for l in lines:
        if not l.strip():
            continue
        o = json.loads(l)
        t = o.get("type")
        if t == "map" and map_msg is None:
            map_msg = o
        elif t == "pedia" and not price:
            for u in o.get("units") or []:
                nm = u.get("name")
                if nm is not None:
                    price[nm] = u.get("price") or 0
        elif t == "snapshot":
            snaps.append(o)
    return map_msg, snaps, price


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
    map_msg, snaps, price = parse_view_stream(snapshot_lines, replay_path)
    if not snaps:
        return {"view_id": view_id, "error": "no_snapshots"}
    team_ids = meta.get("teams") or []
    team_id = meta.get("requested_team_id")
    if team_id is None and len(team_ids) == 1:
        team_id = team_ids[0]
    teams_names = {}
    last = snaps[-1]
    for t in last.get("teams") or []:
        teams_names[t.get("id")] = [t.get("name")]
    winner_team, win_src = infer_winner(snaps, rep.get("chat") or [], teams_names)
    mf = map_features(map_msg or {})
    cmds = command_rows(rep)
    cmds = [c for c in cmds if c.get("team") == team_id]
    snaps_sorted = sorted(snaps, key=lambda s: s.get("tick") or 0)
    cmds_sorted = sorted(cmds, key=lambda c: c.get("frame") or 0)
    j = 0
    n_samples = 0
    # 快照级缓存：避免同一快照被多条命令重复扫描单位列表
    cache_j = -1
    cache = None

    def snap_info(idx):
        nonlocal cache_j, cache
        if idx == cache_j and cache is not None:
            return cache
        s = snaps_sorted[idx]
        team = s.get("team") or {}
        own_units = s.get("own") or []
        ally_units = s.get("allies") or []
        enemy_units = s.get("enemy") or []
        id_map = {}
        for u in enemy_units:
            id_map[u.get("id")] = (u, "enemy")
        for u in ally_units:
            id_map.setdefault(u.get("id"), (u, "ally"))
        for u in own_units:
            id_map.setdefault(u.get("id"), (u, "own"))
        cache = {
            "s": s, "team": team,
            "own": summarize_units(own_units, price),
            "enemy": summarize_units(enemy_units, price),
            "ally": summarize_units(ally_units, price),
            "id_map": id_map,
        }
        cache_j = idx
        return cache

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
        info = snap_info(j)
        team = info["team"]
        own, enemy, ally = info["own"], info["enemy"], info["ally"]
        id_map = info["id_map"]
        # 目标单位类型/类别/阵营
        target_type = target_class = target_side = None
        tid = args.get("target_unit_id")
        if tid is not None:
            hit = id_map.get(tid)
            if hit:
                tu, target_side = hit
                target_type = tu.get("t")
                target_class = unit_class(tu)
            else:
                target_side = "unknown"
                target_class = "unknown"
        # 发起者类型/类别
        actor_type = actor_class = None
        aids = args.get("actor_unit_ids") or []
        if aids:
            hit = id_map.get(aids[0])
            if hit:
                actor_type = hit[0].get("t")
                actor_class = unit_class(hit[0])
        fog = s.get("fog") or {}
        fog_vals = [float(v) for v in fog.values() if isinstance(v, (int, float))]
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
        # ---- 空间上下文特征（2026-12-22 新标签v1配套）----
        def _cxy(u):
            try:
                return float(u.get("x")), float(u.get("y"))
            except Exception:
                return None
        def _find_cc(us):
            for u in us or []:
                if unit_class(u) == "cc":
                    return _cxy(u)
            return None
        def _centroid(us):
            pts = [p for p in (_cxy(u) for u in (us or [])) if p]
            if not pts:
                return None
            return (sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts))
        def _dist(a, b):
            if not a or not b:
                return None
            return round(((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** 0.5, 1)
        def _min_d(pt, us, cls=None):
            if not pt:
                return None
            ds = []
            for u in us or []:
                if cls and unit_class(u) != cls:
                    continue
                p = _cxy(u)
                if p:
                    ds.append(((p[0] - pt[0]) ** 2 + (p[1] - pt[1]) ** 2) ** 0.5)
            return round(min(ds), 1) if ds else None
        own_raw = s.get("own") or []
        enemy_raw = s.get("enemy") or []
        hx = args.get("world") or {}
        tgt_pt = None
        if isinstance(hx, dict) and hx.get("x") is not None and hx.get("y") is not None:
            try:
                tgt_pt = (float(hx["x"]), float(hx["y"]))
            except Exception:
                tgt_pt = None
        if tgt_pt is None and tid is not None and id_map.get(tid):
            tgt_pt = _cxy(id_map[tid][0])
        if tgt_pt is None and aids and id_map.get(aids[0]):
            tgt_pt = _cxy(id_map[aids[0]][0])
        own_cc_pt = _find_cc(own_raw)
        enemy_cc_pt = _find_cc(enemy_raw)
        own_cen = _centroid([u for u in own_raw if unit_class(u) == "army"]) or _centroid(own_raw)
        sp = {
            "sp_squad": len(aids),
            "sp_target_x": tgt_pt[0] if tgt_pt else None,
            "sp_target_y": tgt_pt[1] if tgt_pt else None,
            "sp_d_own_cc": _dist(tgt_pt, own_cc_pt),
            "sp_d_enemy_cc": _dist(tgt_pt, enemy_cc_pt),
            "sp_dist_army_to_enemy_cc": _dist(own_cen, enemy_cc_pt),
            "sp_d_enemy_army": _min_d(tgt_pt, enemy_raw, cls="army"),
            "sp_d_enemy_turret": _min_d(tgt_pt, enemy_raw, cls="turret"),
            "sp_d_enemy_econ": min([d for d in (
                _min_d(tgt_pt, enemy_raw, cls="extractor"),
                _min_d(tgt_pt, enemy_raw, cls="factory"),
                _min_d(tgt_pt, enemy_raw, cls="builder"),
            ) if d is not None], default=None),
        }
        if sp["sp_d_own_cc"] is not None and sp["sp_d_enemy_cc"] is not None:
            sp["sp_enemy_half"] = 1 if sp["sp_d_enemy_cc"] < sp["sp_d_own_cc"] else 0
        else:
            sp["sp_enemy_half"] = None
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
            "target_type": target_type,
            "target_class": target_class,
            "target_side": target_side,
            "actor_type": actor_type,
            "actor_class": actor_class,
            "raw_action": c.get("raw_action"),
            "frame": fr,
        }
        row.update(sp)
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
    ap.add_argument("--out-dir", default=os.path.join(DATA_DIR, "state_v2"))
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
            # 分片按 view_id 哈希，避免采集目录持续增长时下标漂移导致重复/漏采
            if args.shard_count > 1:
                h = hashlib.md5(str(view_id).encode("utf-8")).digest()
                if (h[0] % args.shard_count) != args.shard_index:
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
