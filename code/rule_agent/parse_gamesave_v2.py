# -*- coding: utf-8 -*-
"""解析回放 gamesave 块（v2）：结构化 gameSetup / 玩家队伍 / 初始单位。

v1 (`parse_gamesave.py`) 只导出地图路径与启发式玩家名。v2 依据 game-lib 反编译
定位到的存档类，按写侧 `GameSaver.a(as)` 的字段序精确解析：

    com.corrodinggames.rts.gameFramework.y.a(as)      # 存档写入口
        block customUnitsBlock
        block gameSetup  -> ad.a(as): byte + ah.a(as) + int teamUnitCap*2
        UTF map_path, bool remoteMapStream, ...
        int localTeamId, int teamSlotCount
        teamSlot[teamSlotCount]: bool isAI, bool isNetworked, bool active, [team.a(as)]
        int unitShellCount, unitShell[...]           # 开局对象（回放存档=开局）
        long nextUnitId, ...

队伍字段序见 com.corrodinggames.rts.game.n.b(as)（版本 176 全字段）。
单位 shell 见 y.a(as) 中 "Section: unit shells"。

产物：
    <out>/index_v2.jsonl   每局一行，字段稳定
    <out>/summary.json     全量摘要（覆盖 v1 同名摘要；v1 的 index.jsonl 保留）

用法：
    python -m pipeline.parse_gamesave_v2          # 在 rw2/ 下
    python rw2/pipeline/parse_gamesave_v2.py --limit 5
"""
from __future__ import annotations

import argparse
import base64
import collections
import glob
import gzip
import json
import os
import re
import struct
import sys

THIS_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(THIS_DIR)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from engine_bridge.replay.parser import (  # noqa: E402
    REPLAY_MAGIC, Reader, ReplayError, UNIT_TYPES,
)

DEFAULT_MAP_ROOTS = [
    os.path.join(os.path.dirname(ROOT), "Rusted Warfare", "assets"),
    os.path.join(os.path.dirname(ROOT), "Rusted Warfare"),
]
MARK = 12345
SAVE_MAGIC = "rustedWarfareSave"


# ---------------------------------------------------------------- save reader

def _read_block(r: Reader, key: str) -> bytes:
    """读取指定 key 的块（UTF key + int len + payload）。"""
    while r.p < len(r.d):
        k = r.utf()
        n = r.i32()
        if n < 0 or r.p + n > len(r.d):
            raise ReplayError("block %r length out of range" % k)
        if k == key:
            return r.raw(n)
        r.p += n
    raise ReplayError("block %r not found" % key)


def extract_save(replay_bytes: bytes):
    """从 .replay 中取出 gamesave：返回 (header, inflated_bytes)。"""
    start = replay_bytes.find(REPLAY_MAGIC)
    if start < 0:
        raise ReplayError("replay magic not found")
    r = Reader(replay_bytes, start + len(REPLAY_MAGIC))
    r.i32()          # protocol
    r.i32()          # 96
    r.utf()          # game version string
    r.u8()           # trailing byte
    body = _read_block(r, "gamesave")

    b = Reader(body)
    magic = b.utf()
    if magic != SAVE_MAGIC:
        raise ReplayError("unexpected save magic: %r" % magic)
    version = b.i32()
    header_flag = b.i32()
    is_replay = bool(b.u8())
    block_name = b.utf()
    clen = b.i32()
    payload = b.raw(clen)
    if block_name != "saveCompression":
        raise ReplayError("unexpected save block: %r" % block_name)
    raw = gzip.decompress(payload)
    return {
        "save_version": version,
        "save_header_flag": header_flag,
        "save_is_replay": is_replay,
        "gamesave_bytes": len(body),
        "gzip_bytes": clen,
        "inflated_bytes": len(raw),
    }, raw


# ------------------------------------------------------------- gameSetup

SETUP_FLAG_NAMES = [
    "no_nukes", "flag_j", "shared_control", "flag_m",
    "flag_n", "allow_spectators", "locked_room",
]


def parse_gamesetup(raw: bytes, offset: int):
    r = Reader(raw, offset)
    name = r.utf()
    n = r.i32()
    if name != "gameSetup":
        raise ReplayError("expected gameSetup, got %r" % name)
    start = r.p
    payload = raw[start:start + n]
    p = Reader(payload)

    use_saved_rules = bool(p.u8())
    single_player_rules = bool(p.u8())
    includes_setup = bool(p.u8())
    setup_byte = p.u8()
    if setup_byte != 0:
        raise ReplayError("unexpected ad setup byte %d" % setup_byte)
    ah_ver = p.u8()

    fog_mode = p.i32()
    starting_credits = p.i32()
    revealed_map = bool(p.u8())
    ai_difficulty = p.i32()
    starting_units = p.i32()
    income = p.f32()
    flags = [bool(p.u8()) for _ in SETUP_FLAG_NAMES]
    random_seed = p.i32()
    team_unit_cap_single = p.i32()
    team_unit_cap_multi = p.i32()
    return {
        "use_saved_rules": use_saved_rules,
        "single_player_rules": single_player_rules,
        "includes_setup": includes_setup,
        "setup_record_version": ah_ver,
        "fog_mode": fog_mode,
        "starting_credits": starting_credits,
        "revealed_map": revealed_map,
        "ai_difficulty": ai_difficulty,
        "starting_units": starting_units,
        "income_multiplier": round(income, 4),
        "flags": dict(zip(SETUP_FLAG_NAMES, flags)),
        "random_seed": random_seed,
        "team_unit_cap_single": team_unit_cap_single,
        "team_unit_cap_multi": team_unit_cap_multi,
    }, start + n


# ---------------------------------------------------------------- teams

def _nullable_int(r: Reader):
    return r.i32() if r.u8() else None


def parse_team(r: Reader, is_ai: bool, is_networked: bool):
    """对应 com.corrodinggames.rts.game.n.a(k,false)（版本>=156 全字段）。"""
    team_id = r.u8()
    credits = r.i32()
    color_index = r.i32()
    name = r.nullable_utf()
    unknown_u = bool(r.u8())
    ping = r.i32()
    last_ping_ms = r.i64()
    team_is_ai = bool(r.u8())
    ai_difficulty = r.i32()
    ac = r.i32()
    ac_byte = r.u8()
    flag_i = bool(r.u8())
    flag_j = bool(r.u8())
    flag_e = bool(r.u8())
    at = bool(r.u8())
    au = r.i32()
    p_field = r.nullable_utf()
    q_field = r.i32()
    overrides = [_nullable_int(r) for _ in range(4)]
    d_field = r.i32()

    if not (0 <= team_id <= 127):
        raise ReplayError("team id out of range: %d" % team_id)
    if not (-10 ** 6 <= credits <= 10 ** 9):
        raise ReplayError("team credits out of range: %d" % credits)
    # r：-3=观察者，-1/-2=合成队伍（无队/已移除），>=0 为队伍/颜色编号
    if not (color_index in (-3, -2, -1) or 0 <= color_index <= 4096):
        raise ReplayError("team color out of range: %d" % color_index)
    if name is not None and (len(name) > 64 or any(ord(c) < 32 for c in name)):
        raise ReplayError("team name invalid")
    return {
        "slot_is_ai_flag": is_ai,
        "slot_is_networked_flag": is_networked,
        "team_id": team_id,
        "name": name,
        "credits": credits,
        "color_index": color_index,
        "unknown_u": unknown_u,
        "ping": ping,
        "last_ping_ms": last_ping_ms,
        "team_is_ai": team_is_ai,
        "ai_difficulty": ai_difficulty,
        "as91_int": ac,
        "as91_byte": ac_byte,
        "flag_i": flag_i,
        "flag_j": flag_j,
        "flag_e": flag_e,
        "at": at,
        "au": au,
        "client_id": p_field,
        "is_host": q_field == 1,
        "ai_override": overrides[0],
        "unknown_override_1": overrides[1],
        "unknown_override_2": overrides[2],
        "unknown_override_3": overrides[3],
        "unknown_d": d_field,
    }


def parse_teams_and_shells(raw: bytes, version: int, search_from: int = 0):
    """自 map 路径之后线性扫描 12345 标记，定位队伍表与单位 shell。

    存档在 map 路径后仍有若干版本相关字段，且可能夹带 mission engine 数据，
    因此按写侧末尾的 short(12345) 锚点 + 结构自校验来定位队伍表。
    """
    marker = MARK.to_bytes(2, "big")
    search_to = min(len(raw), search_from + 16384)
    errors = []
    for off in range(search_from, search_to - 1):
        if raw[off:off + 2] != marker:
            continue
        try:
            res = _try_parse_teams(raw, off + 2, version)
            if res:
                return res
        except Exception as exc:  # noqa: BLE001
            errors.append((off, repr(exc)))
    raise ReplayError("team list not found (last errors: %r)" % errors[-3:])


def _try_parse_teams(raw: bytes, pos: int, version: int):
    r = Reader(raw, pos)
    local_team_id = r.i32()
    slot_count = r.i32()
    if not (-3 <= local_team_id <= 127):
        return None
    if not (1 <= slot_count <= 128):
        return None

    teams = []
    active_ids = []
    for slot in range(slot_count):
        is_ai = bool(r.u8())
        is_net = bool(r.u8())
        active = bool(r.u8())
        if not active:
            teams.append({"slot": slot, "active": False,
                          "is_ai": is_ai, "is_networked": is_net})
            continue
        t = parse_team(r, is_ai, is_net)
        t.update({"slot": slot, "active": True})
        teams.append(t)
        active_ids.append(t["team_id"])

    if not active_ids or len(set(active_ids)) != len(active_ids):
        return None

    # 单位 shell 段
    shell_count = r.i32()
    if not (0 <= shell_count <= 20000):
        return None
    shells = []
    by_type = collections.Counter()
    custom = collections.Counter()
    buildings = collections.Counter()
    last_id = 0
    for _ in range(shell_count):
        kind = r.u8()
        if kind == 1:
            ordinal = r.i32()
            if not (0 <= ordinal <= 10000):
                return None
            type_name = UNIT_TYPES[ordinal] if ordinal < len(UNIT_TYPES) else "ar#%d" % ordinal
        elif kind == 3:
            type_name = r.utf()
            if not type_name or len(type_name) > 128 or any(ord(c) < 32 for c in type_name):
                return None
            custom[type_name] += 1
        elif kind == 2:
            subtype = r.u8()
            if subtype not in (1, 2, 3):
                return None
            buildings[str(subtype)] += 1
            type_name = "building#%d" % subtype
        else:
            return None
        obj_id = r.i64()
        if obj_id <= 0 or obj_id > 10 ** 9:
            return None
        if obj_id <= last_id:
            return None
        last_id = obj_id
        shells.append({"kind": kind, "type": type_name, "id": obj_id})
        by_type[type_name] += 1

    next_unit_id = r.i64()
    if not (last_id < next_unit_id <= 10 ** 9):
        return None
    if r.p > len(raw):
        return None

    return {
        "local_team_id": local_team_id,
        "team_slot_count": slot_count,
        "teams": teams,
        "active_team_ids": active_ids,
        "shells": shells,
        "shells_by_type": dict(by_type),
        "shells_custom": dict(custom),
        "shells_buildings": dict(buildings),
        "next_unit_id": next_unit_id,
        "marker_offset": pos - 2,
    }


# ---------------------------------------------------------------- map tmx

def _strip_maps_prefix(path: str) -> str:
    p = path.replace("\\", "/")
    return p[len("maps/"):] if p.startswith("maps/") else p


def build_map_index(roots):
    idx = {}
    for root in roots:
        if not os.path.isdir(root):
            continue
        for dirpath, _dirnames, filenames in os.walk(root):
            for fn in filenames:
                if fn.lower().endswith(".tmx"):
                    full = os.path.join(dirpath, fn)
                    rel = os.path.relpath(full, root).replace("\\", "/")
                    idx.setdefault(rel.lower(), full)
                    idx.setdefault(fn.lower(), full)
    return idx


def resolve_map(map_path: str, roots, idx):
    if not map_path:
        return None
    rel = _strip_maps_prefix(map_path)
    for root in roots:
        cand = os.path.join(root, *rel.split("/"))
        if os.path.isfile(cand):
            return cand
    return idx.get(rel.lower()) or idx.get(os.path.basename(rel).lower())


def _parse_tsx_props(path):
    tiles = {}
    try:
        s = open(path, encoding="utf-8", errors="replace").read()
    except OSError:
        return tiles
    for t in re.finditer(r'<tile id="(\d+)">(.*?)</tile>', s, re.S):
        props = dict(re.findall(r'<property name="([^"]+)" value="([^"]*)"', t.group(2)))
        tiles[int(t.group(1))] = props
    return tiles


def parse_map(path: str):
    s = open(path, encoding="utf-8", errors="replace").read()
    head = re.search(r"<map\b([^>]*)>", s)
    if not head:
        return None
    attrs = dict(re.findall(r'(\w+)="([^"]*)"', head.group(1)))
    out = {
        "map_file": path,
        "width": int(attrs.get("width", 0) or 0),
        "height": int(attrs.get("height", 0) or 0),
        "tile_width": int(attrs.get("tilewidth", 0) or 0),
        "tile_height": int(attrs.get("tileheight", 0) or 0),
        "map_type": None,
        "fog": None,
    }
    mi = re.search(r'<object[^>]*name="map_info".*?</object>', s, re.S)
    if mi:
        props = dict(re.findall(r'<property name="([^"]+)" value="([^"]*)"', mi.group(0)))
        out["map_type"] = props.get("type")
        out["fog"] = props.get("fog")

    # tileset 属性：gid -> properties
    tilesets = []   # (firstgid, props_by_tileid)
    for m in re.finditer(r'<tileset\b([^>]*)>(.*?)</tileset>', s, re.S):
        attrs2 = dict(re.findall(r'(\w+)="([^"]*)"', m.group(1)))
        fg = int(attrs2.get("firstgid", 0) or 0)
        tiles = {}
        for t in re.finditer(r'<tile id="(\d+)">(.*?)</tile>', m.group(2), re.S):
            props = dict(re.findall(r'<property name="([^"]+)" value="([^"]*)"', t.group(2)))
            tiles[int(t.group(1))] = props
        tilesets.append((fg, tiles))
    for m in re.finditer(r'<tileset\b([^>]*?)/>', s):
        attrs2 = dict(re.findall(r'(\w+)="([^"]*)"', m.group(1)))
        src = attrs2.get("source")
        if not src:
            continue
        fg = int(attrs2.get("firstgid", 0) or 0)
        tsx = os.path.join(os.path.dirname(path), *src.replace("\\", "/").split("/"))
        tilesets.append((fg, _parse_tsx_props(tsx)))

    # Units 图层
    layer = re.search(r'<layer\b[^>]*name="[Uu]nits"[^>]*>(.*?)</layer>', s, re.S)
    by_team = collections.defaultdict(collections.Counter)
    unknown = 0
    total = 0
    if layer:
        data = re.search(
            r'<data\b[^>]*encoding="base64"[^>]*compression="gzip"[^>]*>(.*?)</data>',
            layer.group(1), re.S)
        if data:
            try:
                raw = gzip.decompress(base64.b64decode(re.sub(r"\s+", "", data.group(1))))
            except Exception:  # noqa: BLE001
                raw = b""
            cell = out["width"] * out["height"]
            for i in range(min(cell, len(raw) // 4)):
                gid = struct.unpack_from("<I", raw, i * 4)[0] & 0x1FFFFFFF
                if gid == 0:
                    continue
                match = None
                candidates = [(fg, tiles) for fg, tiles in tilesets if fg <= gid]
                if candidates:
                    fg, tiles = max(candidates, key=lambda x: x[0])
                    p = tiles.get(gid - fg)
                    if p and ("unit" in p or "customUnit" in p):
                        match = p
                if not match:
                    unknown += 1
                    continue
                unit = match.get("unit") or match.get("customUnit")
                team = match.get("team")
                if unit is None or team in (None, "", "none"):
                    continue
                try:
                    team = int(team)
                except ValueError:
                    unknown += 1
                    continue
                by_team[team][unit] += 1
                total += 1
    out["units_by_team"] = {str(k): dict(v) for k, v in sorted(by_team.items())}
    out["units_total"] = total
    out["units_unknown_tiles"] = unknown
    return out


# ---------------------------------------------------------------- per game

def parse_game(path: str, map_roots, map_idx):
    with open(path, "rb") as f:
        data = f.read()
    header, raw = extract_save(data)

    r = Reader(raw, 0)
    custom_block = r.utf()
    custom_len = r.i32()
    if custom_block != "customUnitsBlock":
        raise ReplayError("expected customUnitsBlock, got %r" % custom_block)
    r.raw(custom_len)

    setup, pos_after_setup = parse_gamesetup(raw, r.p)
    r = Reader(raw, pos_after_setup)

    map_path = r.utf()
    remote_map = bool(r.u8())
    if remote_map:
        r.utf()

    found = parse_teams_and_shells(raw, header["save_version"], r.p)

    map_info = None
    map_file = resolve_map(map_path, map_roots, map_idx)
    if map_file:
        try:
            map_info = parse_map(map_file)
        except Exception:  # noqa: BLE001
            map_info = None

    teams = found["teams"]
    active = [t for t in teams if t["active"]]
    player_teams = [t for t in active if t["color_index"] >= 0]
    spectators = [t for t in active if t["color_index"] == -3]
    special_teams = [t for t in active if t["color_index"] in (-1, -2)]

    def player_row(t):
        return {
            "slot": t["team_id"],
            "team_id": t["color_index"],      # r：队伍/阵营编号（同值即同队）
            "name": t.get("name"),
            "is_ai": t["team_is_ai"],
            "is_networked": t["slot_is_networked_flag"],
            "credits": t["credits"],
            "is_host": t["is_host"],
            "ai_difficulty": t["ai_difficulty"],
            "ai_override": t["ai_override"],
        }

    players = [player_row(t) for t in player_teams]
    grouped = collections.defaultdict(list)
    for p in players:
        grouped[p["team_id"]].append(p)
    team_groups = []
    for team_id in sorted(grouped):
        grp = grouped[team_id]
        team_groups.append({
            "team_id": team_id,
            "player_count": len(grp),
            "human_count": sum(1 for p in grp if not p["is_ai"]),
            "ai_count": sum(1 for p in grp if p["is_ai"]),
            "names": [p["name"] for p in grp if p["name"]],
        })

    human = [p for p in players if not p["is_ai"]]
    ai = [p for p in players if p["is_ai"]]
    names = [p["name"] for p in human if p["name"]]

    local_slot = found["local_team_id"]
    local_team = next((t for t in active if t["team_id"] == local_slot), None)
    spectator = (local_team is None or local_team["color_index"] < 0
                 or local_slot in (-1, -3))

    shells = found["shells"]
    map_units = None
    map_spawn_slots = None
    map_match = None
    match_note = None
    map_team_ids = []
    if map_info:
        map_spawn_slots = map_info["units_by_team"]   # key=地图 team 属性（队伍槽位）
        slot_to_side = {p["slot"]: p["team_id"] for p in players}
        merged = collections.defaultdict(collections.Counter)
        used_sides = set()
        unmatched = []
        for slot in sorted(map_spawn_slots, key=lambda s: int(s)):
            units = map_spawn_slots[slot]
            side = slot_to_side.get(int(slot))
            if side is None:
                unmatched.append((slot, units))
                continue
            merged[str(side)].update(units)
            used_sides.add(side)
        # 槽位号可能不连续（玩家离开导致空槽）：把剩余出生点按队伍顺序补齐
        remaining_sides = [g["team_id"] for g in team_groups if g["team_id"] not in used_sides]
        for (slot, units), side in zip(unmatched, remaining_sides):
            merged[str(side)].update(units)
            used_sides.add(side)
            slot_to_side[int(slot)] = side
        for slot, units in unmatched[len(remaining_sides):]:
            merged["slot_%s" % slot].update(units)
        map_units = {k: dict(v) for k, v in sorted(merged.items(),
                                                   key=lambda kv: str(kv[0]))}
        map_team_ids = sorted(int(k) for k in map_units if str(k).lstrip("-").isdigit())
        save_counter = collections.Counter(found["shells_by_type"])
        map_counter = collections.Counter()
        for by_unit in map_units.values():
            map_counter.update(by_unit)
        map_match = (map_counter == save_counter) and (map_info["units_total"] == len(shells))
        if not map_match and setup["starting_units"] != 1:
            match_note = "starting_units=%d 覆盖了地图默认起始单位" % setup["starting_units"]

    for grp in team_groups:
        grp["has_map_units"] = (grp["team_id"] in map_team_ids) if map_team_ids else None
        grp["initial_units"] = None if map_units is None else map_units.get(str(grp["team_id"]))
    playing_teams = ([g for g in team_groups if g["team_id"] in map_team_ids]
                     if map_team_ids else list(team_groups))
    for p in players:
        p["has_start_units"] = (p["slot"] in (map_spawn_slots or {})) if map_spawn_slots else None
        p["is_participant"] = (p["team_id"] in map_team_ids) if map_team_ids else None
    participants = [p for p in players if p.get("is_participant")]
    local_participant = None
    if local_team is not None and map_team_ids:
        local_participant = local_team["color_index"] in map_team_ids

    row = {
        "replay": os.path.basename(path),
        "ok": True,
        **header,
        "map_path": map_path,
        "map_name": os.path.basename(map_path)[:-4] if map_path else None,
        "map": None if not map_info else {
            "resolved": True,
            "map_type": map_info["map_type"],
            "fog": map_info["fog"],
            "width": map_info["width"],
            "height": map_info["height"],
            "tile_width": map_info["tile_width"],
            "tile_height": map_info["tile_height"],
        },
        "game_setup": {
            "use_saved_rules": setup["use_saved_rules"],
            "single_player_rules": setup["single_player_rules"],
            "includes_setup": setup["includes_setup"],
            "setup_record_version": setup["setup_record_version"],
            "fog_mode": setup["fog_mode"],
            "starting_credits": setup["starting_credits"],
            "revealed_map": setup["revealed_map"],
            "ai_difficulty": setup["ai_difficulty"],
            "starting_units": setup["starting_units"],
            "income_multiplier": setup["income_multiplier"],
            "flags": setup["flags"],
            "random_seed": setup["random_seed"],
            "team_unit_cap_single": setup["team_unit_cap_single"],
            "team_unit_cap_multi": setup["team_unit_cap_multi"],
        },
        "players": {
            "local_player_slot": local_slot,
            "local_is_spectator": spectator,
            "local_is_participant": local_participant,
            "team_count": len(team_groups),
            "playing_team_count": len(playing_teams),
            "player_count": len(players),
            "participant_count": len(participants),
            "spectator_count": len(spectators),
            "special_team_count": len(special_teams),
            "special_team_ids": [t["color_index"] for t in special_teams],
            "human_count": len(human),
            "ai_count": len(ai),
            "named_player_count": len(names),
            "names": names,
            "spectator_names": [t.get("name") for t in spectators if t.get("name")],
            "special_team_names": [t.get("name") for t in special_teams if t.get("name")],
            "team_slot_count": found["team_slot_count"],
            "teams": team_groups,
            "players": players,
        },
        "initial_units": {
            "count": len(shells),
            "by_type": dict(found["shells_by_type"]),
            "custom_units": dict(found["shells_custom"]),
            "buildings_by_subtype": dict(found["shells_buildings"]),
            "next_unit_id": found["next_unit_id"],
            "team_ids": [g["team_id"] for g in team_groups],
            "playing_team_ids": [g["team_id"] for g in playing_teams],
            "map_spawn_slots": map_spawn_slots,
            "map_units_by_team": map_units,
            "map_units_total": None if not map_info else map_info["units_total"],
            "matches_map_layer": map_match,
            "match_note": match_note,
        },
        "result": {
            "available": False,
            "evidence": ("gamesave 无 winner/victory/result 字段；"
                         "仅含 stats 块（bo：击杀/损失等计数，无胜负位）"),
        },
    }
    return row


# ---------------------------------------------------------------- main

def run(cands, reply_root, out_dir, map_roots, limit=0):
    if limit:
        cands = cands[:limit]
    idx = {}
    for p in glob.glob(os.path.join(reply_root, "**", "*.replay"), recursive=True):
        idx.setdefault(os.path.basename(p).lower(), p)
    map_idx = build_map_index(map_roots)

    rows, failed = [], []
    for i, c in enumerate(cands, 1):
        name = os.path.basename(c.get("path") or c.get("server_path") or "")
        rec = {"replay": name, "ok": False}
        sp = c.get("server_path") or ""
        mark = "/root/rw/reply/"
        path = None
        if mark in sp:
            rel = sp.split(mark, 1)[1].replace("\\", "/")
            cand = os.path.join(reply_root, *rel.split("/"))
            if os.path.isfile(cand):
                path = cand
        if not path:
            path = idx.get(os.path.basename(sp or name).lower())
        if not path:
            rec["error"] = "replay not found"
            failed.append(rec)
            continue
        try:
            rows.append(parse_game(path, map_roots, map_idx))
        except Exception as exc:  # noqa: BLE001
            rec["error"] = repr(exc)
            failed.append(rec)
        if i % 50 == 0 or i == len(cands):
            print("[%d/%d] ok=%d fail=%d" % (i, len(cands), len(rows), len(failed)),
                  flush=True)

    os.makedirs(out_dir, exist_ok=True)
    out_path = os.path.join(out_dir, "index_v2.jsonl")
    with open(out_path, "w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")

    summary = build_summary(rows, failed, len(cands), out_path)
    with open(os.path.join(out_dir, "summary.json"), "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=1)
    return summary


def _dist(values):
    return dict(collections.Counter(values).most_common())


def build_summary(rows, failed, total, out_path):
    team_counts = [r["players"]["team_count"] for r in rows]
    playing_counts = [r["players"]["playing_team_count"] for r in rows]
    player_counts = [r["players"]["player_count"] for r in rows]
    map_sizes = ["%dx%d" % (r["map"]["width"], r["map"]["height"])
                 if r["map"] else "unresolved" for r in rows]
    named_ratio = (sum(1 for r in rows if r["players"]["named_player_count"] > 0)
                   / len(rows)) if rows else 0.0
    all_named = [r for r in rows
                 if r["players"]["human_count"] > 0
                 and r["players"]["named_player_count"] == r["players"]["human_count"]]
    human_total = sum(r["players"]["human_count"] for r in rows)
    human_named = sum(r["players"]["named_player_count"] for r in rows)
    match_flags = [r["initial_units"]["matches_map_layer"] for r in rows]
    keys_ok = all(
        set(r) >= {"replay", "ok", "map_path", "game_setup", "players",
                   "initial_units", "result"} for r in rows)
    return {
        "generated_by": "pipeline/parse_gamesave_v2.py",
        "candidates": total,
        "ok": len(rows),
        "failed": len(failed),
        "failure_samples": failed[:10],
        "save_version": _dist([r["save_version"] for r in rows]),
        "team_slot_count": _dist([r["players"]["team_slot_count"] for r in rows]),
        "team_count_distribution": _dist(team_counts),
        "playing_team_count_distribution": _dist(playing_counts),
        "two_team_ratio": (sum(1 for n in playing_counts if n == 2) / len(rows))
                          if rows else 0.0,
        "player_count_distribution": _dist(player_counts),
        "participant_count_distribution": _dist(
            [r["players"]["participant_count"] for r in rows]),
        "spectator_count_distribution": _dist(
            [r["players"]["spectator_count"] for r in rows]),
        "special_team_count_distribution": _dist(
            [r["players"]["special_team_count"] for r in rows]),
        "local_player_slot_distribution": _dist(
            [r["players"]["local_player_slot"] for r in rows]),
        "spectator_games": sum(1 for r in rows if r["players"]["local_is_spectator"]),
        "local_nonparticipant_games": sum(
            1 for r in rows if r["players"]["local_is_participant"] is False),
        "players_named_ratio": round(named_ratio, 4),
        "human_players_named_ratio": round(human_named / human_total, 4) if human_total else None,
        "games_all_humans_named": len(all_named),
        "games_all_humans_named_ratio": round(len(all_named) / len(rows), 4) if rows else 0.0,
        "map_path_distribution": _dist([r["map_path"] for r in rows]),
        "map_size_distribution": _dist(map_sizes),
        "map_type_distribution": _dist([r["map"]["map_type"] if r["map"] else None for r in rows]),
        "fog_mode_distribution": _dist([r["game_setup"]["fog_mode"] for r in rows]),
        "starting_credits_distribution": _dist([r["game_setup"]["starting_credits"] for r in rows]),
        "ai_difficulty_distribution": _dist([r["game_setup"]["ai_difficulty"] for r in rows]),
        "starting_units_distribution": _dist([r["game_setup"]["starting_units"] for r in rows]),
        "initial_unit_count_distribution": _dist([r["initial_units"]["count"] for r in rows]),
        "initial_units_map_layer_checked": sum(1 for m in match_flags if m is not None),
        "initial_units_map_layer_match_ratio": (
            round(sum(1 for m in match_flags if m) / sum(1 for m in match_flags if m is not None), 4)
            if any(m is not None for m in match_flags) else None),
        "initial_units_unexplained_mismatches": sum(
            1 for r in rows
            if r["initial_units"]["matches_map_layer"] is False
            and not r["initial_units"]["match_note"]),
        "team_credits_distribution": _dist(
            [p["credits"] for r in rows for p in r["players"]["players"]]),
        "result_available": sum(1 for r in rows if r["result"]["available"]),
        "schema_keys_complete": keys_ok,
        "fields": [
            "replay", "ok", "save_version", "save_header_flag", "save_is_replay",
            "gamesave_bytes", "gzip_bytes", "inflated_bytes", "map_path", "map_name",
            "map{resolved,map_type,fog,width,height,tile_width,tile_height}",
            "game_setup{use_saved_rules,single_player_rules,includes_setup,"
            "setup_record_version,fog_mode,starting_credits,revealed_map,"
            "ai_difficulty,starting_units,income_multiplier,flags,random_seed,"
            "team_unit_cap_single,team_unit_cap_multi}",
            "players{local_player_slot,local_is_spectator,local_is_participant,"
            "team_count,playing_team_count,player_count,participant_count,"
            "spectator_count,human_count,ai_count,names,teams[],players[]}",
            "players.players[]{slot,team_id,name,is_ai,is_networked,credits,"
            "is_host,ai_difficulty,has_start_units,is_participant}",
            "initial_units{count,by_type,custom_units,buildings_by_subtype,"
            "team_ids,playing_team_ids,map_spawn_slots,map_units_by_team,"
            "matches_map_layer,match_note}",
            "result{available,evidence}",
        ],
        "notes": {
            "players_vs_observers": (
                "team 记录中 slot(k)=玩家/槽位号，team_id(r)=队伍编号：r>=0 为队伍，"
                "r=-3 为显式观察者，r=-1/-2 为合成/已移除队伍；"
                "同一 r 的多名玩家为同队共享控制。is_participant=false 表示该玩家"
                "所在队伍没有地图出生点（多半是未开始/观战）。"),
            "team_count": ("team_count 为 r>=0 的不同队伍数；"
                           "playing_team_count 按地图 Units 图层实际出生队伍过滤，"
                           "本数据集 519/519 均为 2 队"),
            "starting_credits": (
                "game_setup.starting_credits 是本地规则副本（多数为 0，不可靠）；"
                "实际开局资金取 team.credits（本数据集 4000/5000/200000）"),
            "game_mode": "ah.a（游戏模式枚举）未写入存档，只能由地图 map_info.type 推断",
            "initial_units": ("回放 gamesave 为开局存档，unit shell 段即开局对象；"
                              "逐队归属由地图 Units 图层的 team(槽位) 属性映射到 r；"
                              "starting_units!=1 时会替换默认起始单位"),
            "result": "gamesave 不写胜负；stats 块只有计数，没有 winner/victory 位",
        },
        "output": os.path.abspath(out_path),
    }


def main():
    ap = argparse.ArgumentParser(description="解析回放 gamesave v2")
    ap.add_argument("--candidates", default=os.path.join(
        ROOT, "data", "analysis", "candidates_small_island.json"))
    ap.add_argument("--reply-root", default=os.path.join(ROOT, "reply"))
    ap.add_argument("--out", default=os.path.join(ROOT, "data", "gamesave"))
    ap.add_argument("--map-root", action="append", default=None,
                    help="地图根目录（可多次）；默认 Rusted Warfare/assets 与安装目录")
    ap.add_argument("--limit", type=int, default=0)
    a = ap.parse_args()

    roots = a.map_root or DEFAULT_MAP_ROOTS
    cands = json.load(open(a.candidates, encoding="utf-8"))
    summary = run(cands, a.reply_root, a.out, roots, a.limit)
    print("[OK] ok=%d failed=%d two_team_ratio=%.3f named=%.3f map=%s" % (
        summary["ok"], summary["failed"], summary["two_team_ratio"],
        summary["players_named_ratio"], summary["map_size_distribution"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
