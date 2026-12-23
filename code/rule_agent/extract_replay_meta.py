# -*- coding: utf-8 -*-
"""规则层分支 · 第 0 步：从本地回放提取开局决策树所需元数据。

输出每局一行 JSONL：
  - 地图：map_name / map_type / 宽高 / 来源路径
  - 对局配置：人数、队伍数、玩家数、起始单位配置、经济倍数、起始资金、雾模式
  - 胜方：从 chat 的 surrender / disconnected (Had no units) 推断；无证据则 unknown
  - 胜方开局命令序列（前 120s）：produce / build / upgrade 事件

用法：
  python extract_replay_meta.py --limit 12
  python extract_replay_meta.py --roots ... --out data/replay_index.jsonl
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from collections import Counter

ROOT = "/root/rw"
RW2 = "/root/rw/handoff_20261130/repo_src/rw2"
if RW2 not in sys.path:
    sys.path.insert(0, RW2)
PIPE = os.path.join(RW2, "pipeline")
if PIPE not in sys.path:
    sys.path.insert(0, PIPE)

from engine_bridge.replay.parser import parse_replay  # noqa: E402
import parse_gamesave_v2 as pg  # noqa: E402

DEFAULT_REPLAY_ROOTS = [
    "/root/rw/reply",
]
DEFAULT_MAP_ROOTS = [
    "/root/rw/assets",
    "/root/rw/b11_live/runtime/assets",
]

SURRENDER_RE = re.compile(r"'([^']+)' has surrendered")
NO_UNITS_RE = re.compile(r"'([^']+)' disconnected \(Had no units\)")
WIN_TEAM_RE = re.compile(r"最后胜利的玩家队伍[:：]\s*\[([^\]]*)\]")
FAIL_RE = re.compile(r"玩家[:：]\s*(.+?)\s*失败了")


def iter_replays(roots):
    seen = set()
    for root in roots:
        if not os.path.isdir(root):
            continue
        for dp, _dn, fn in os.walk(root):
            for name in fn:
                if not name.lower().endswith(".replay"):
                    continue
                path = os.path.join(dp, name)
                real = os.path.realpath(path)
                if real in seen:
                    continue
                seen.add(real)
                yield path


def infer_winner(chat, teams, playing_team_ids):
    """从 chat 的投降/无兵掉线推断胜方；返回 (winner_team, evidence)。"""
    name_to_team = {}
    for t in teams or []:
        for n in t.get("names") or []:
            name_to_team[n] = t.get("team_id")
    lost_teams = set()
    ev = []
    for msg in chat or []:
        text = msg.get("b") or ""
        m = WIN_TEAM_RE.search(text)
        if m:
            ev.append(text)
            names = [n.strip() for n in re.split(r"[,，、]", m.group(1)) if n.strip()]
            tids = {name_to_team.get(n) for n in names} - {None}
            if len(tids) == 1:
                return next(iter(tids)), ev
        for rx in (SURRENDER_RE, NO_UNITS_RE, FAIL_RE):
            m = rx.search(text)
            if m:
                name = m.group(1).strip()
                ev.append(text)
                tid = name_to_team.get(name)
                if tid is not None:
                    lost_teams.add(tid)
    playing = set(playing_team_ids or [t.get("team_id") for t in teams or []])
    remaining = playing - lost_teams
    if lost_teams and len(remaining) == 1:
        return next(iter(remaining)), ev
    if lost_teams and len(remaining) > 1:
        return None, ev + ["multiple_remaining"]
    return None, ev


def classify_cmd(c):
    """把回放命令归类成 produce / build / upgrade / other。"""
    au = c.get("au") or {}
    action = c.get("action")
    qt = au.get("queueType")
    ut = au.get("unitType")
    if isinstance(action, str) and action.startswith("u_"):
        return "produce", action
    if qt == 2 and ut:
        return "build", ut
    if qt in (4, 5, 6, 8, 9) and ut:
        return "upgrade", ut
    return None, None


def opening_events(commands, team_id, max_seconds=120.0, fps=30.0):
    out = []
    max_frame = int(max_seconds * fps)
    for c in commands or []:
        if c.get("team") != team_id:
            continue
        frame = c.get("frame", 0)
        if frame > max_frame:
            break
        kind, name = classify_cmd(c)
        if kind:
            au = c.get("au") or {}
            out.append({
                "frame": frame,
                "t": round(frame / fps, 2),
                "kind": kind,
                "name": name,
                "x": au.get("e"),
                "y": au.get("f"),
                "units": c.get("units") or [],
            })
    return out


def parse_one(path, map_roots, map_idx):
    rec = {"path": path, "ok": False, "errors": []}
    try:
        gs = pg.parse_game(path, map_roots, map_idx)
        rec["meta_ok"] = bool(gs.get("ok"))
        rec["replay"] = gs.get("replay")
        rec["map_name"] = gs.get("map_name")
        rec["map_path"] = gs.get("map_path")
        rec["map"] = gs.get("map")
        rec["game_setup"] = gs.get("game_setup")
        rec["players"] = {
            k: (gs.get("players") or {}).get(k)
            for k in ("local_player_slot", "team_count", "playing_team_count",
                      "player_count", "participant_count", "spectator_count",
                      "human_count", "ai_count", "teams")
        }
        rec["initial_units"] = gs.get("initial_units")
    except Exception as e:  # 解析失败保留原因，不中断批量
        rec["errors"].append("gamesave:%s" % e)

    try:
        rp = parse_replay(path)
        rec["frames"] = int(rp.get("meta", {}).get("frames") or 0)
        rec["duration_s"] = round(rec["frames"] / 30.0, 1)
        rec["chat"] = rp.get("chat") or []
        rec["n_commands"] = len(rp.get("commands") or [])
        teams = ((rec.get("players") or {}).get("teams") or [])
        playing = ((rec.get("initial_units") or {}).get("playing_team_ids") or [])
        winner, ev = infer_winner(rec["chat"], teams, playing)
        rec["winner_team"] = winner
        rec["winner_evidence"] = ev
        rec["winner"] = None
        if winner is not None:
            for t in teams:
                if t.get("team_id") == winner:
                    rec["winner"] = t
                    break
        if winner is not None:
            rec["opening_events"] = opening_events(rp.get("commands") or [], winner)
        rec["ok"] = rec.get("meta_ok", False) and not rec["errors"]
        del rec["chat"]
    except Exception as e:
        rec["errors"].append("replay:%s" % e)
    return rec


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--roots", nargs="*", default=DEFAULT_REPLAY_ROOTS)
    ap.add_argument("--out", default="/root/rw/rule_agent/data/replay_index.jsonl")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--sample", type=int, default=0, help="每隔 N 个取 1 个（0=不采样）")
    args = ap.parse_args()

    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    map_idx = pg.build_map_index(DEFAULT_MAP_ROOTS)
    paths = []
    for i, p in enumerate(iter_replays(args.roots)):
        if args.sample and i % args.sample != 0:
            continue
        paths.append(p)
        if args.limit and len(paths) >= args.limit:
            break
    print("replays=%d map_index=%d" % (len(paths), len(map_idx)), flush=True)

    t0 = time.time()
    stats = Counter()
    maps = Counter()
    with open(args.out, "w", encoding="utf-8") as f:
        for i, p in enumerate(paths, 1):
            rec = parse_one(p, DEFAULT_MAP_ROOTS, map_idx)
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            stats["ok" if rec.get("ok") else "fail"] += 1
            stats["winner_known" if rec.get("winner_team") is not None else "winner_unknown"] += 1
            maps[rec.get("map_name") or "?"] += 1
            if i % 10 == 0 or i == len(paths):
                print("progress %d/%d %.1fs ok=%d winner=%d" % (
                    i, len(paths), time.time() - t0, stats["ok"], stats["winner_known"]), flush=True)
    print("done %.1fs stats=%s" % (time.time() - t0, dict(stats)))
    print("top_maps=%s" % maps.most_common(12))


if __name__ == "__main__":
    main()
