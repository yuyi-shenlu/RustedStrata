"""Read-only awareness panel for the DeepSeek LLM commander.

IMPORTANT: this module only summarizes facts already present in observe/ledger.
It never submits actions, never validates/filters/rewrites decisions, and never
contains strategy gates. Any exception is swallowed by callers so it cannot
block the LLM loop.
"""
from __future__ import annotations

from typing import Any

import perception as _perception

MAX_RECENT_BUILDINGS = 40
MAX_BUILDINGS_SHOWN = 10
RECENT_MAX_MS = 180_000
STALE_MS = 60_000
RECEIPT_TTL_SEC = 90.0
BUILD_MATCH_PX = 100.0

# keyed by epoch/player; values: {id: {...last_seen_ms}}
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
    # P1-2 感知单一事实源：分类口径统一走 perception（禁止本地再写一份清单）。
    return _perception.is_building(t)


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


def _is_built(u: dict[str, Any]) -> bool:
    """Fact-only completion check: complete>=0.999; missing field = built.
    P1-2：实现统一在 perception.is_complete（prompt 同源，禁止两处口径分叉）。"""
    return _perception.is_complete(u)


def _pct_txt(u: dict[str, Any]) -> str:
    c = u.get("complete")
    if c is None:
        return "完工"
    return f"{max(0.0, min(1.0, _num(c, 0.0))) * 100:.0f}%"


def _hp_txt(u: dict[str, Any]) -> str:
    hp = _num(u.get("hp", 0))
    mhp = _num(u.get("maxHp", u.get("hp", 0)))
    if mhp > 0:
        return f"hp{hp:.0f}/{mhp:.0f}"
    return f"hp{hp:.0f}"


def _norm_bt(s: Any) -> str:
    txt = str(s or "").lower()
    return txt[2:] if txt.startswith("b_") else txt


def _point_of(op: dict[str, Any]) -> tuple[float, float] | None:
    """Extract (x,y) from observe waypoint/task dict (nested point or flat)."""
    pt = op.get("point")
    if isinstance(pt, dict) and pt.get("x") is not None and pt.get("y") is not None:
        return (_num(pt.get("x")), _num(pt.get("y")))
    if isinstance(pt, (list, tuple)) and len(pt) >= 2:
        return (_num(pt[0]), _num(pt[1]))
    if op.get("x") is not None and op.get("y") is not None:
        return (_num(op.get("x")), _num(op.get("y")))
    return None


def _op_detail(op: Any) -> str:
    """Compact factual text for a waypoint/task dict (no raw dict dump)."""
    if not isinstance(op, dict):
        return str(op)[:40]
    kind = str(op.get("kind") or "?")
    tid = op.get("targetId")
    if tid is not None and tid != "":
        return f"{kind}->#{tid}"
    pt = _point_of(op)
    if pt is not None:
        return f"{kind}@({pt[0]:.0f},{pt[1]:.0f})"
    bt = op.get("buildType") or op.get("producedType")
    if bt:
        return f"{kind}/{bt}"
    return kind


def _ops_of(u: dict[str, Any]) -> list[Any]:
    """All pending orders of a unit. Observe puts orders in waypoints (list of
    {kind, point|targetId}); tasks may exist in older payloads."""
    ops: list[Any] = []
    wps = u.get("waypoints")
    if isinstance(wps, (list, tuple)):
        ops.extend(list(wps))
    ts = u.get("tasks")
    if isinstance(ts, (list, tuple)):
        # avoid duplicating identical orders already listed in waypoints
        existing = {_op_detail(o) for o in ops}
        for t in ts:
            if _op_detail(t) not in existing:
                ops.append(t)
    return ops


def _builder_activity(u: dict[str, Any]) -> str:
    """Current order queue of a builder/unit, formatted from waypoints."""
    ops = _ops_of(u)
    if not ops:
        return "idle"
    parts = [_op_detail(o) for o in ops[:4]]
    if len(ops) > 4:
        parts.append(f"+{len(ops) - 4}")
    return "; ".join(parts)


def _builder_for_building(u: dict[str, Any],
                          builders: list[dict[str, Any]]) -> str:
    """Which builder's waypoints target this unfinished building (fact match).

    - repair/upgrade/build task with targetId == building id
    - build with point within BUILD_MATCH_PX of the building position
    - legacy tasks with buildType matching the building type
    """
    uid = str(u.get("id", "") or "")
    bx, by = _num(u.get("x", 0)), _num(u.get("y", 0))
    bt_n = _norm_bt(u.get("type", ""))
    for b in builders:
        for op in _ops_of(b):
            if not isinstance(op, dict):
                continue
            kind = str(op.get("kind", "")).lower()
            tid = str(op.get("targetId") or op.get("id") or "")
            if tid and tid == uid and kind in ("repair", "build", "upgrade"):
                return f"#{b.get('id')}({_op_detail(op)})"
            if kind == "build":
                pt = _point_of(op)
                if pt is not None:
                    dist = ((pt[0] - bx) ** 2 + (pt[1] - by) ** 2) ** 0.5
                    if dist <= BUILD_MATCH_PX:
                        return f"#{b.get('id')}({_op_detail(op)})"
                tbt = op.get("buildType") or op.get("producedType")
                if tbt:
                    t_n = _norm_bt(tbt)
                    if t_n and (t_n == bt_n or bt_n in t_n or t_n in bt_n):
                        return f"#{b.get('id')}({_op_detail(op)})"
    return "无明确施工builder(看busy列表)"


def _queue_item_txt(it: Any) -> str:
    if isinstance(it, dict):
        aid = str(it.get("actionId") or it.get("producedType") or it.get("kind") or "?")[:26]
        s = aid
        pr = it.get("progress")
        if isinstance(pr, (int, float)):
            s += f"({max(0.0, min(1.0, _num(pr))) * 100:.0f}%)"
        cnt = it.get("count")
        if isinstance(cnt, (int, float)) and cnt > 1:
            s += f"x{cnt:.0f}"
        return s
    return str(it)[:28]


def _queue_txt(u: dict[str, Any], limit: int = 5) -> str:
    q = u.get("productionQueue")
    if not isinstance(q, (list, tuple)):
        return "queue=?"
    if not q:
        return "queue=0[]"
    items = [_queue_item_txt(it) for it in list(q)[:limit]]
    more = f"+{len(q) - limit}" if len(q) > limit else ""
    return f"queue={len(q)}[{','.join(items)}{more}]"


def _menu_units(menus: Any, uid: str) -> list[str] | None:
    """Supported queueUnit menu entries for a factory/CC (None = menus absent)."""
    if not isinstance(menus, dict):
        return None
    acts = menus.get(uid)
    if acts is None and uid.isdigit():
        acts = menus.get(int(uid))
    if not isinstance(acts, (list, tuple)):
        return None
    out: list[str] = []
    for a in acts:
        if not isinstance(a, dict):
            continue
        if a.get("supported") is False:
            continue
        dt = a.get("displayType")
        if dt not in ("queueUnit", None):
            continue
        aid = a.get("actionId")
        if not aid:
            continue
        pt = str(a.get("producedType") or a.get("buildType") or "")
        out.append(f"{aid}({pt})" if pt and pt != str(aid) else str(aid))
    return out


def _tower_cat(t: str) -> str:
    tl = (t or "").lower()
    if "antiair" in tl or "anti_air" in tl or tl.endswith("aa") or "aa" in tl:
        return "AA"
    if "flame" in tl:
        return "flame"
    return "ground"


def _receipt_status_txt(r: dict[str, Any]) -> str:
    st = r.get("status")
    http = r.get("http")
    reason = str(r.get("reason") or "")[:48]
    if st == "ok":
        return f"{http or 200} accepted"
    if st == "rejected":
        if isinstance(http, int):
            return f"{http} rejected" + (f":{reason}" if reason else "")
        return "rejected" + (f":{reason}" if reason else "")
    if st == "dropped":
        return "dropped" + (f":{reason}" if reason else "")
    if st is None or st == "pending":
        return "pending"
    return str(st)[:24]


def _receipt_summary(receipts: Any, now_ts: float | None = None) -> str | None:
    """Compact read-only summary of recent shared receipts (facts only)."""
    if not isinstance(receipts, (list, tuple)) or not receipts:
        return None
    import time as _time
    if now_ts is None:
        now_ts = _time.time()
    rows = []
    for r in receipts:
        if not isinstance(r, dict):
            continue
        ts = r.get("ts")
        if isinstance(ts, (int, float)) and RECEIPT_TTL_SEC > 0 and (now_ts - ts) > RECEIPT_TTL_SEC:
            continue
        rows.append(r)
    if not rows:
        return "无(TTL内无回执)"
    n_ok = n_404 = n_400 = n_rej = n_val = n_drop = n_pend = 0
    for r in rows:
        st = r.get("status")
        http = r.get("http")
        kind = str(r.get("kind") or "")
        if st == "ok":
            n_ok += 1
        elif st == "dropped":
            n_drop += 1
        elif st in (None, "pending"):
            n_pend += 1
        elif st == "rejected":
            if kind in ("validation_rejected", "scope_rejected"):
                n_val += 1
            elif http == 404:
                n_404 += 1
            elif http == 400:
                n_400 += 1
            else:
                n_rej += 1
        else:
            n_rej += 1
    latest = []
    for r in rows[:4]:
        daemon = r.get("daemon") or "?"
        label = str(r.get("sig") or r.get("kind") or r.get("fp") or "?")[:56]
        latest.append(f"[{daemon}] {label} -> {_receipt_status_txt(r)}")
    return (f"200受理={n_ok} 404={n_404} 400={n_400} 校验/作用域拒={n_val} "
            f"其他拒={n_rej} dropped={n_drop} pending={n_pend}; 最新: " + " | ".join(latest))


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
        _ehp = e.get("hp")
        _emhp = e.get("maxHp")
        mem[eid] = {
            "id": eid,
            "type": t,
            "x": _num(e.get("x", 0)),
            "y": _num(e.get("y", 0)),
            "hp": _num(_ehp) if _ehp is not None else None,
            "maxHp": _num(_emhp) if _emhp is not None else None,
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
                           ledger: dict[str, Any] | None = None,
                           menus: dict[str, Any] | None = None,
                           receipts: list[dict[str, Any]] | None = None) -> str:
    """Return a compact read-only fact panel (best effort, never raises)."""
    try:
        return _render(observe or {}, player_id, role=role, ledger=ledger,
                       menus=menus, receipts=receipts)
    except Exception:
        return ""


def _render(observe: dict[str, Any], player_id: Any, role: str | None = None,
            ledger: dict[str, Any] | None = None,
            menus: dict[str, Any] | None = None,
            receipts: list[dict[str, Any]] | None = None) -> str:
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
    idle_builders = [u for u in complete_builders if not _ops_of(u)]
    busy_builder_desc: list[str] = []
    for _u in builders:
        if _ops_of(_u):
            busy_builder_desc.append(f"#{_u.get('id')}:{_builder_activity(_u)}")
    builder_total = len(complete_builders) + max(len(incomplete_builders), queued_builder_orders)

    extractors: dict[str, int] = {}
    factories: dict[str, int] = {}
    towers = {"AA": 0, "flame": 0, "ground": 0}
    own_combat = {"ground": 0, "aa": 0, "air": 0}
    own_combat_types: dict[str, int] = {}
    unfinished_buildings: list[dict[str, Any]] = []
    factory_units: list[dict[str, Any]] = []
    tower_units: list[dict[str, Any]] = []
    other_queue_units: list[dict[str, Any]] = []

    for u in owned:
        t = str(u.get("type", "") or "?")
        tl = t.lower()
        if _is_builder(t):
            continue
        if "extractor" in tl or "refinery" in tl:
            if isinstance(u.get("productionQueue"), (list, tuple)) and u.get("productionQueue"):
                other_queue_units.append(u)
            if not _is_built(u):
                unfinished_buildings.append(u)
                continue
            tr = _tier(t) or "T?"
            extractors[tr] = extractors.get(tr, 0) + 1
            continue
        if "factory" in tl:
            if not _is_built(u):
                unfinished_buildings.append(u)
                continue
            fl = _factory_label(t)
            factories[fl] = factories.get(fl, 0) + 1
            factory_units.append(u)
            continue
        if "turret" in tl:
            tower_units.append(u)
            if not _is_built(u):
                unfinished_buildings.append(u)
                continue
            towers[_tower_cat(t)] += 1
            continue
        if _is_building(t):
            if isinstance(u.get("productionQueue"), (list, tuple)) and u.get("productionQueue"):
                other_queue_units.append(u)
            if not _is_built(u):
                unfinished_buildings.append(u)
            continue
        cat = _combat_cat(t)
        own_combat[cat] += 1
        own_combat_types[t] = own_combat_types.get(t, 0) + 1

    enemy_buildings = _enemy_building_entries(observe, player_id, enemies, game_ms)
    enemy_builder_n = 0
    enemy_combat = {"ground": 0, "aa": 0, "air": 0, "other": 0}
    enemy_bldg_now = 0
    for e in enemies:
        t = str(e.get("type", "") or "?")
        if _is_building(t):
            enemy_bldg_now += 1
            continue
        if _is_builder(t):
            enemy_builder_n += 1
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
    # recent skill / consecutive cycles (read-only ledger observation)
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
    lines.append(f"我方经济: credits={credits:.0f} 资金净流≈{income_txt}(30s差分含支出); builders total={builder_total} "
                 f"(在场完成={len(complete_builders)}, 在场未完成={len(incomplete_builders)}{_queued_txt}, "
                 f"idle={len(idle_builders)}"
                 + (f" idle_ids={[u.get('id') for u in idle_builders[:6]]}" if idle_builders else "")
                 + f"){_busy_txt}")
    lines.append(f"我方建筑(仅建成complete>=1): 矿[{fmt_counts(extractors)}] 厂[{fmt_counts(factories)}] "
                 f"塔[AA:{towers['AA']} flame:{towers['flame']} ground:{towers['ground']}]")
    if unfinished_buildings:
        _uf_parts = []
        for _u in unfinished_buildings[:8]:
            _br = _builder_for_building(_u, builders)
            _uf_parts.append(
                f"{_u.get('type','?')}#{_u.get('id','?')}(进度{_pct_txt(_u)}, {_hp_txt(_u)}, "
                f"@{_num(_u.get('x',0)):.0f},{_num(_u.get('y',0)):.0f}, 施工builder={_br})")
        lines.append(f"在建/未完工(不计入上方建成数，共{len(unfinished_buildings)}): " + "; ".join(_uf_parts))
    else:
        lines.append("在建/未完工(不计入上方建成数): 无")
    if factory_units:
        _fd_parts = []
        for _u in factory_units[:6]:
            _uid = str(_u.get("id", "?"))
            _ft = str(_u.get("type", ""))
            _tier_s = _tier(_ft) or "T1"
            _mu = _menu_units(menus, _uid)
            if _mu is None:
                _mu_txt = "可产菜单=未知(本轮无menus)"
            elif _mu:
                _mu_txt = "可产菜单=[" + ",".join(_mu[:10]) + "]"
            else:
                _mu_txt = "可产菜单=[]"
            _fd_parts.append(
                f"#{_uid} {_factory_label(_ft)}(tier={_tier_s}, {_hp_txt(_u)}) "
                f"{_queue_txt(_u)} {_mu_txt}")
        lines.append("工厂明细(仅建成): " + "; ".join(_fd_parts))
    if tower_units:
        _tw_parts = []
        for _u in tower_units[:8]:
            _uid = str(_u.get("id", "?"))
            _tt = str(_u.get("type", ""))
            _cat = _tower_cat(_tt)
            _state = "建成100%" if _is_built(_u) else f"在建{_pct_txt(_u)}"
            _tw_parts.append(f"#{_uid} {_tt}[{_cat}] {_state} {_hp_txt(_u)} {_queue_txt(_u)}")
        lines.append("炮塔明细: " + "; ".join(_tw_parts))
    if other_queue_units:
        _oq_parts = []
        for _u in other_queue_units[:8]:
            _oq_parts.append(f"#{_u.get('id','?')} {_u.get('type','?')} {_queue_txt(_u)}")
        lines.append("建筑队列(升级/生产进度): " + "; ".join(_oq_parts))
    lines.append(f"我方战斗: ground:{own_combat['ground']} aa:{own_combat['aa']} air:{own_combat['air']} "
                 f"AA可用(导弹+AA塔)={own_aa}; 类型[{combat_types_txt}]")

    if enemy_buildings:
        parts = []
        for r in enemy_buildings[:MAX_BUILDINGS_SHOWN]:
            age_s = max(0.0, (game_ms - _num(r.get("last_ms", game_ms))) / 1000.0)
            age_txt = "" if age_s < 1.5 else f" age={age_s:.0f}s"
            stale_txt = " stale(可能已毁/未知)" if age_s * 1000 > STALE_MS else ""
            _eb_hp_txt = " last_hp=未知"
            if r.get("hp") is not None:
                _mhp = r.get("maxHp")
                if _mhp is not None and _num(_mhp) > 0:
                    _hp_val = f"{_num(r.get('hp')):.0f}/{_num(_mhp):.0f}"
                else:
                    _hp_val = f"{_num(r.get('hp')):.0f}"
                _eb_hp_txt = f" {'last_hp' if age_s >= 1.5 else 'hp'}={_hp_val}"
            parts.append(f"{r.get('type')}#{r.get('id')}@{_num(r.get('x',0)):.0f},{_num(r.get('y',0)):.0f}{_eb_hp_txt}{age_txt}{stale_txt}")
        enemy_b_txt = "; ".join(parts)
        intel_status = "不完整(仅可见+最近seen；未见≠无)"
    else:
        enemy_b_txt = "未知（未见敌基地/建筑；未见≠无/不是0；禁止写敌无矿无厂；必须先侦察）"
        intel_status = "未侦察/不完整(未见≠无)"

    lines.append(f"情报状态: {intel_status}; 当前可见敌建筑={enemy_bldg_now}")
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

    _rec_txt = _receipt_summary(receipts)
    if _rec_txt is None and isinstance(ledger, dict) and isinstance(ledger.get("last_receipts"), list):
        _rr = []
        for _r in ledger.get("last_receipts")[-3:]:
            if isinstance(_r, dict):
                _rr.append(f"{_r.get('kind','?')} {_r.get('actor','?')} "
                           f"http={_r.get('httpStatus','?')} effect={_r.get('effect','?')}")
        _rec_txt = "; ".join(_rr) if _rr else "无(ledger无回执)"
    if _rec_txt is None:
        _rec_txt = "未知(无receipts/ledger)"
    _ne_bl: list[str] = []
    if isinstance(ledger, dict):
        try:
            _ne_bl = sorted(str(x) for x in (ledger.get("no_effect_blacklist") or []))
        except Exception:
            _ne_bl = []
    lines.append(f"最近回执摘要: {_rec_txt}; no_effect登记={len(_ne_bl)}"
                 + (f"[{', '.join(_ne_bl[:6])}]" if _ne_bl else "")
                 + " (完整共享回执见上下文末尾 -- recent actions)")

    lines.append("面板限制与硬规则: 未知≠无：未见敌方基地/矿/厂/兵=未知，不是0/没有；禁止写‘敌无矿/敌无厂/敌仅1矿’，除非有可见/最近seen坐标证据，否则标未知并先侦察。"
                 "我方建筑只统计complete>=1的已建成建筑，未完工单列且不得当成已投产；busy/施工builder来自observe waypoints；建筑升级/生产进度看工厂明细/炮塔明细/建筑队列（progress%）。"
                 "200受理≠生效，下单后下一周期看队列/进度/effect；60/90连续≥2周期或最近敌距>600px且己方建筑>50%必须重判窗口；builder_total含在场未完成与队列中，idle_ids/busy以本面板为准。")
    return "\n".join(lines)
