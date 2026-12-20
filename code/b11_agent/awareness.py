"""Read-only awareness panel for the DeepSeek LLM commander.

IMPORTANT: this module only summarizes facts already present in observe/ledger.
It never submits actions, never validates/filters/rewrites decisions, and never
contains strategy gates. Any exception is swallowed by callers so it cannot
block the LLM loop.
"""
from __future__ import annotations

from typing import Any

MAX_RECENT_BUILDINGS = 40
MAX_BUILDINGS_SHOWN = 10
RECENT_MAX_MS = 180_000
STALE_MS = 60_000

# keyed by player_id (or epoch if present); values: {id: {...last_seen_ms}}
_RECENT: dict[str, dict[str, dict[str, Any]]] = {}
_LAST_FRAME: dict[str, int] = {}
_SKILL_STATE: dict[str, dict[str, Any]] = {}


def reset_memory() -> None:
    _RECENT.clear()
    _LAST_FRAME.clear()
    _SKILL_STATE.clear()


def _num(v: Any, default: float = 0.0) -> float:
    try:
        return float(v)
    except Exception:
        return default


def _is_building(t: str) -> bool:
    tl = (t or "").lower()
    return any(k in tl for k in (
        "commandcenter", "factory", "extractor", "refinery", "turret",
        "repairbay", "wall", "bunker", "outpost",
    ))


def _is_builder(t: str) -> bool:
    return (t or "") == "builder"


def _combat_cat(t: str) -> str:
    tl = (t or "").lower()
    if "missile" in tl or "antiair" in tl or "anti_air" in tl or tl.endswith("aa"):
        return "aa"
    if any(k in tl for k in ("gunship", "interceptor", "heli", "airship", "bomber")):
        return "air"
    return "ground"


def _tier(t: str) -> str:
    s = t or ""
    if "T3" in s:
        return "T3"
    if "T2" in s:
        return "T2"
    if "T1" in s:
        return "T1"
    return ""


def _factory_label(t: str) -> str:
    tl = (t or "").lower()
    if "landfactory" in tl:
        base = "landFactory"
    elif "mechfactory" in tl:
        base = "mechFactory"
    elif "airfactory" in tl:
        base = "airFactory"
    else:
        base = t or "factory"
    tr = _tier(t)
    return base + tr


def _enemy_building_entries(observe: dict[str, Any], player_id: Any,
                            enemies: list[dict[str, Any]],
                            now_ms: float) -> list[dict[str, Any]]:
    epoch = str(observe.get("worldEpoch") or observe.get("epoch") or player_id or "?")
    frame = int(_num(observe.get("frame", 0)))
    mem = _RECENT.setdefault(epoch, {})
    prev_frame = _LAST_FRAME.get(epoch)
    if prev_frame is not None and frame < prev_frame:
        mem.clear()
    _LAST_FRAME[epoch] = frame

    for e in enemies:
        if not isinstance(e, dict):
            continue
        t = str(e.get("type", "") or "")
        if not _is_building(t):
            continue
        eid = str(e.get("id", "?"))
        mem[eid] = {
            "id": eid,
            "type": t,
            "x": _num(e.get("x", 0)),
            "y": _num(e.get("y", 0)),
            "last_ms": now_ms,
        }

    # purge very old / cap entries
    for eid in list(mem.keys()):
        if now_ms - _num(mem[eid].get("last_ms", now_ms)) > RECENT_MAX_MS:
            del mem[eid]
    if len(mem) > MAX_RECENT_BUILDINGS:
        keep = sorted(mem.values(), key=lambda r: _num(r.get("last_ms", 0)), reverse=True)[:MAX_RECENT_BUILDINGS]
        _RECENT[epoch] = mem = {str(r["id"]): r for r in keep}

    rows = list(mem.values())
    rows.sort(key=lambda r: (_num(r.get("last_ms", 0)), str(r.get("id"))), reverse=True)
    return rows


def render_awareness_panel(observe: dict[str, Any] | None,
                           player_id: Any,
                           role: str | None = None,
                           ledger: dict[str, Any] | None = None) -> str:
    """Return a compact read-only fact panel (best effort, never raises)."""
    try:
        return _render(observe or {}, player_id, role=role, ledger=ledger)
    except Exception:
        return ""


def _render(observe: dict[str, Any], player_id: Any, role: str | None = None,
            ledger: dict[str, Any] | None = None) -> str:
    game_ms = _num(observe.get("gameTimeMs", observe.get("game_ms", 0)))
    tsec = game_ms / 1000.0
    frame = observe.get("frame", "?")

    try:
        import strategy as _strategy
        credits = _strategy.read_credits(observe)
    except Exception:
        res = observe.get("resources") if isinstance(observe.get("resources"), dict) else {}
        credits = res.get("credits", observe.get("credits", observe.get("money", 0)))
    credits = _num(credits, 0.0)
    income = None
    if isinstance(ledger, dict):
        try:
            import strategy as _strategy
            _v = _strategy.income_rate(ledger)
            if _v is not None:
                income = _num(_v)
        except Exception:
            income = None
    income_txt = f"{income:.0f}/s" if income is not None else "未知"

    owned = [u for u in (observe.get("ownedUnits") or [])
             if isinstance(u, dict) and str(u.get("playerId")) == str(player_id)]
    enemies = [e for e in (observe.get("visibleEnemies") or [])
               if isinstance(e, dict)]

    builders = [u for u in owned if _is_builder(str(u.get("type", ""))) and not u.get("dead")]
    complete_builders = [u for u in builders
                         if u.get("complete") is None or _num(u.get("complete"), 1.0) >= 0.999]
    incomplete_builders = [u for u in builders
                           if u.get("complete") is not None and _num(u.get("complete"), 1.0) < 0.999]
    queued_builder_orders = 0
    queued_builder_desc: list[str] = []
    for _u in owned:
        _q = _u.get("productionQueue")
        if not isinstance(_q, (list, tuple)):
            continue
        for _it in _q:
            if isinstance(_it, dict):
                _txt = " ".join(str(_it.get(k, "")) for k in ("actionId", "producedType", "type", "name"))
                _aid = str(_it.get("actionId") or _it.get("producedType") or "?")
            else:
                _txt = str(_it)
                _aid = str(_it)
            if "builder" in _txt.lower():
                queued_builder_orders += 1
                queued_builder_desc.append(_aid[:28])
    idle_builders = [u for u in complete_builders
                     if not (u.get("waypoints") or u.get("tasks"))]
    busy_builder_desc: list[str] = []
    for _u in builders:
        _ts = _u.get("tasks") or []
        _wp = _u.get("waypoints") or []
        if _ts or _wp:
            _detail = ("tasks=" + str(_ts)[:60]) if _ts else ("wp=" + str(len(_wp)))
            busy_builder_desc.append(f"#{_u.get('id')}:{_detail}")
    builder_total = len(complete_builders) + max(len(incomplete_builders), queued_builder_orders)
    incomplete = [u for u in owned
                  if u.get("complete") is not None and _num(u.get("complete"), 1.0) < 0.999]

    extractors: dict[str, int] = {}
    factories: dict[str, int] = {}
    towers = {"AA": 0, "flame": 0, "ground": 0}
    own_combat = {"ground": 0, "aa": 0, "air": 0}
    own_combat_types: dict[str, int] = {}

    for u in owned:
        t = str(u.get("type", "") or "?")
        tl = t.lower()
        if _is_builder(t):
            continue
        if "extractor" in tl or "refinery" in tl:
            tr = _tier(t) or "T?"
            extractors[tr] = extractors.get(tr, 0) + 1
            continue
        if "factory" in tl:
            fl = _factory_label(t)
            factories[fl] = factories.get(fl, 0) + 1
            continue
        if "turret" in tl:
            if "antiair" in tl or "anti_air" in tl or "aa" in tl:
                towers["AA"] += 1
            elif "flame" in tl:
                towers["flame"] += 1
            else:
                towers["ground"] += 1
            continue
        if _is_building(t):
            continue
        cat = _combat_cat(t)
        own_combat[cat] += 1
        own_combat_types[t] = own_combat_types.get(t, 0) + 1

    enemy_buildings = _enemy_building_entries(observe, player_id, enemies, game_ms)
    enemy_builder_n = 0
    enemy_combat = {"ground": 0, "aa": 0, "air": 0, "other": 0}
    for e in enemies:
        t = str(e.get("type", "") or "?")
        if _is_builder(t):
            enemy_builder_n += 1
            continue
        if _is_building(t):
            continue
        tl = t.lower()
        if "turret" in tl:
            continue
        cat = _combat_cat(t)
        if cat in enemy_combat:
            enemy_combat[cat] += 1
        else:
            enemy_combat["other"] += 1

    def fmt_counts(d: dict[str, int]) -> str:
        return ", ".join(f"{k}:{v}" for k, v in sorted(d.items())) if d else "无"

    own_aa = own_combat["aa"] + towers["AA"]
    combat_types_sorted = sorted(own_combat_types.items(), key=lambda kv: (-kv[1], kv[0]))
    combat_types_txt = ", ".join(f"{k}:{v}" for k, v in combat_types_sorted[:8]) if combat_types_sorted else "无"
    enemy_air_only = enemy_combat["air"] > 0 and enemy_combat["ground"] == 0
    # recent skill / consecutive defensive cycles (read-only ledger observation)
    cur_skill = ""
    if isinstance(ledger, dict):
        cur_skill = str(ledger.get("current_skill") or "")
    _skey = f"{player_id}:{role or '?'}"
    _st = _SKILL_STATE.setdefault(_skey, {"skill": "", "consec": 0})
    if cur_skill and cur_skill == _st.get("skill"):
        _st["consec"] = int(_st.get("consec", 0)) + 1
    elif cur_skill:
        _st["skill"] = cur_skill
        _st["consec"] = 1
    recent_skill_txt = (f"{_st.get('skill')} 连续{_st.get('consec')}周期" if _st.get("skill") else "未知")
    # nearest visible enemy to own units/buildings
    nearest_enemy_txt = "未见敌（≠无敌/需侦察）"
    if enemies and owned:
        _dmin = None
        _who = ""
        for _e in enemies:
            _ex, _ey = _num(_e.get("x", 0)), _num(_e.get("y", 0))
            for _o in owned:
                _d = ((_ex - _num(_o.get("x", 0))) ** 2 + (_ey - _num(_o.get("y", 0))) ** 2) ** 0.5
                if _dmin is None or _d < _dmin:
                    _dmin = _d
                    _who = f"{_e.get('type')}#{_e.get('id')}"
        if _dmin is not None:
            nearest_enemy_txt = f"{_dmin:.0f}px ({_who} 距我方最近单位/建筑)"
            if enemy_buildings:
                _ebmin = None
                for _r in enemy_buildings:
                    _rx, _ry = _num(_r.get("x", 0)), _num(_r.get("y", 0))
                    for _o in owned:
                        _d = ((_rx - _num(_o.get("x", 0))) ** 2 + (_ry - _num(_o.get("y", 0))) ** 2) ** 0.5
                        if _ebmin is None or _d < _ebmin:
                            _ebmin = _d
                if _ebmin is not None:
                    nearest_enemy_txt += f"; 最近已知敌建筑距我={_ebmin:.0f}px"
    known_enemy_points = "; ".join(
        f"{r.get('type')}#{r.get('id')}@{_num(r.get('x',0)):.0f},{_num(r.get('y',0)):.0f}"
        for r in enemy_buildings[:5]
    ) if enemy_buildings else "未知/未侦察"

    lines: list[str] = []
    lines.append(f"== 意识面板（只读事实，不是命令） T={tsec:.1f}s frame={frame} role={role or '?'} ==")
    _busy_txt = f" busy=[{'; '.join(busy_builder_desc[:6])}]" if busy_builder_desc else ""
    _queued_txt = f" queued={queued_builder_orders}({','.join(queued_builder_desc[:5])})" if queued_builder_orders else " queued=0"
    lines.append(f"我方经济: credits={credits:.0f} 收入≈{income_txt}; builders total={builder_total} "
                 f"(在场完成={len(complete_builders)}, 在场未完成={len(incomplete_builders)}{_queued_txt}, "
                 f"idle={len(idle_builders)}"
                 + (f" idle_ids={[u.get('id') for u in idle_builders[:6]]}" if idle_builders else "")
                 + f"){_busy_txt}")
    lines.append(f"我方建筑: 矿[{fmt_counts(extractors)}] 厂[{fmt_counts(factories)}] "
                 f"塔[AA:{towers['AA']} flame:{towers['flame']} ground:{towers['ground']}]"
                 + (f" 在建/未完成={len(incomplete)}" if incomplete else ""))
    lines.append(f"我方战斗: ground:{own_combat['ground']} aa:{own_combat['aa']} air:{own_combat['air']} "
                 f"AA可用(导弹+AA塔)={own_aa}; 类型[{combat_types_txt}]")

    if enemy_buildings:
        parts = []
        for r in enemy_buildings[:MAX_BUILDINGS_SHOWN]:
            age_s = max(0.0, (game_ms - _num(r.get("last_ms", game_ms))) / 1000.0)
            age_txt = "" if age_s < 1.5 else f" age={age_s:.0f}s"
            stale_txt = " stale" if age_s * 1000 > STALE_MS else ""
            parts.append(f"{r.get('type')}#{r.get('id')}@{_num(r.get('x',0)):.0f},{_num(r.get('y',0)):.0f}{age_txt}{stale_txt}")
        enemy_b_txt = "; ".join(parts)
        intel_status = "不完整(仅可见+最近seen；未见≠无)"
    else:
        enemy_b_txt = "未知（未见敌基地/建筑；未见≠无/不是0；禁止写敌无矿无厂；必须先侦察）"
        intel_status = "未侦察/不完整(未见≠无)"

    lines.append(f"情报状态: {intel_status}")
    lines.append(f"敌方建筑(可见+最近seen): {enemy_b_txt}")
    lines.append(f"敌方当前可见: builders=可见{enemy_builder_n}(未见≠0); 战斗[ground:{enemy_combat['ground']} "
                 f"aa:{enemy_combat['aa']} air:{enemy_combat['air']} other:{enemy_combat['other']}]"
                 + ("; 敌当前可见=仅空军/无地面(仅指当前可见)" if enemy_air_only else "")
                 + "; (visible 可能不完整，未见≠无)")

    own_mine_n = sum(extractors.values())
    enemy_mine_n = sum(1 for r in enemy_buildings if "extractor" in str(r.get("type", "")).lower())
    own_fac_n = sum(factories.values())
    enemy_fac_n = sum(1 for r in enemy_buildings if "factory" in str(r.get("type", "")).lower())
    _emy_mine_txt = f"{enemy_mine_n}（已知下界，未见≠0）" if enemy_mine_n == 0 else str(enemy_mine_n)
    _emy_fac_txt = f"{enemy_fac_n}（已知下界，未见≠0）" if enemy_fac_n == 0 else str(enemy_fac_n)
    lines.append(f"派生事实: 矿对比 我={own_mine_n} 敌已知={_emy_mine_txt}; 厂对比 我={own_fac_n} 敌已知={_emy_fac_txt}; "
                 f"敌可见单维空军={'是' if enemy_air_only else '否'}(仅可见口径); 已知敌产兵/矿点={known_enemy_points}")
    lines.append(f"近期技能记录: {recent_skill_txt}; 最近可见敌距={nearest_enemy_txt}")
    lines.append("面板限制与硬规则: 未知≠无：未见敌方基地/矿/厂/兵=未知，不是0/没有；禁止写‘敌无矿/敌无厂/敌仅1矿’，除非有可见/最近seen坐标证据，否则标未知并先侦察。"
                 "60/90连续≥2周期或最近敌距>600px且己方建筑>50%必须重判窗口；builder_total含在场未完成与队列中，idle_ids/busy以本面板为准。")
    return "\n".join(lines)
