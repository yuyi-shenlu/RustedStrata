"""Translate LLM function-call tool_calls into SDK intents.

Core API:
    translate_tool_call(name, args, menus, observation, world_map, world_epoch)
        → list[{"route": str, "intent": dict}]

Preserved helpers (lifted verbatim from original strategy.py):
    point(x, y, world_map)    — clamp coords inside playable bounds
    owned(observation, player_id)  — completed units for a player
    valid(action)             — usable menu predicate

Also kept for backwards compatibility:
    parse_llm_json, translate_strategy  — still present but unused by the
    new function-calling pipeline; they are invoked only by any external
    callers that reference this module's phase-1 surface.
"""
from __future__ import annotations

import json
import re
import time
from typing import Any


# ---------------------------------------------------------------------------
# Exceptions
# ---------------------------------------------------------------------------

class StrategyError(Exception):
    """Base for anything that can go wrong while translating."""


class ToolValidationError(StrategyError):
    """translate_tool_call rejected the LLM's args — should NOT be submitted."""

    def __init__(self, tool_name: str, reason: str, detail: str = ""):
        super().__init__(f"tool_validation:{tool_name}:{reason}")
        self.tool_name = tool_name
        self.reason = reason
        self.detail = detail


class SchemaValidationError(StrategyError):
    """parse_llm_json rejected the LLM's text output (legacy path)."""


class TranslationError(StrategyError):
    """translate_tool_call couldn't produce SDK intents (tool not supported)."""


# ---------------------------------------------------------------------------
# Audit event ring（ARCH-20261211-001 v1.1.0 §3-3 RC-m1 / §3-6 RC-m3② / §4-2）
# 离线可读审计环：route_data_invalid / profile_load_failed / skill_id_alias_used /
# skill_load_failed。落点纪律 = 既有 DEV NOTE D1（audit 写入不进 agent.py，零改动面）：
# 事件先落本环，ledger_observe fold 每周期排空进 ledger["econ_events"]（cap 16 既有纪律）。
_ROUTE_AUDIT: list = []


def _audit(event: dict) -> None:
    _ROUTE_AUDIT.append(event)
    del _ROUTE_AUDIT[:-64]


def route_audit_events() -> list:
    """Read-only snapshot of the audit ring (selfcheck / offline forensics)."""
    return list(_ROUTE_AUDIT)


# ---------------------------------------------------------------------------
# Helpers (lifted verbatim from original strategy.py)
# ---------------------------------------------------------------------------

def point(x: float, y: float, world_map: dict[str, Any]) -> dict[str, float]:
    """Clamp a desired target inside the playable map bounds."""
    return {
        "x": min(max(32.0, float(x)), world_map.get("width", 4000) - 32.0),
        "y": min(max(32.0, float(y)), world_map.get("height", 4000) - 32.0),
    }


def owned(observation: dict[str, Any], player_id: str) -> list[dict[str, Any]]:
    """Return completed units/buildings belonging to the nominated player."""
    return [
        u for u in observation.get("ownedUnits", [])
        if u.get("playerId") == player_id and u.get("complete", 0) >= 1
    ]


def valid(action: dict[str, Any]) -> bool:
    """True when an SDK action advertisement is currently usable."""
    return (
        action.get("visible") is True
        and action.get("locked") is False
        and action.get("available") is True
    )


def revalidate_intent(route: str, intent: Any, observation: dict[str, Any],
                      menus: dict[str, list[dict[str, Any]]]) -> tuple[bool, str]:
    """Pre-submit staleness recheck (TASK-20261221-006 A3).

    Returns (True, "") when the envelope still looks submittable against the
    current frame's observe/menus, else (False, reason).  Only ownership and
    menu-presence/availability are checked (never credits: shortfalls are
    handled by auto-defer).  Fail-open when the observation carries no
    ownedUnits list.
    """
    obs = observation if isinstance(observation, dict) else {}
    owned_list = obs.get("ownedUnits")
    if not isinstance(owned_list, list) or not isinstance(intent, dict):
        return True, ""
    ours = {u.get("id") for u in owned(obs, obs.get("playerId", ""))}
    if route == "actions":
        actor = intent.get("actorId")
        if actor is not None and str(actor) not in ours:
            return False, "actor_missing"
        if intent.get("cancel"):
            return True, ""
        action = intent.get("actionId")
        actor_menus = (menus or {}).get(str(actor)) if actor is not None else None
        if action and isinstance(actor_menus, list) and actor_menus:
            entry = None
            for act in actor_menus:
                if isinstance(act, dict) and act.get("actionId") == action:
                    entry = act
                    break
            if entry is None:
                return False, "menu_item_missing"
            if not valid(entry):
                return False, "menu_item_unavailable"
        return True, ""
    # commands route
    subs = intent.get("subjects")
    if not isinstance(subs, list) or not subs:
        return True, ""
    for s in subs:
        if str(s) not in ours:
            return False, "actor_missing"
    if intent.get("kind") == "repair":
        tid = intent.get("targetId")
        if tid is not None and str(tid) not in ours:
            return False, "target_missing"
    return True, ""


# ---------------------------------------------------------------------------
# translate_tool_call — the new pipeline entrypoint
# ---------------------------------------------------------------------------

def translate_tool_call(
    name: str,
    args: dict[str, Any],
    menus: dict[str, list[dict[str, Any]]],
    observation: dict[str, Any],
    world_map: dict[str, Any],
    world_epoch: str | None = None,
    ledger: dict | None = None,
) -> list[dict[str, Any]]:
    """Translate one LLM tool_call into zero or more SDK request bundles.

    Args:
        name:          tool name (move, attack_move, attack_unit, stop,
                       set_attack_mode, patrol, guard, repair, build, train,
                       upgrade, expand, note, query)
        args:          tool arguments dict from the LLM
        menus:         {actorId: [actions]} from /v1/units/{id}/actions
        observation:   /v1/observe response data dict
        world_map:     /v1/map response data dict
        world_epoch:   current worldEpoch string (used for validation context;
                       SDK client.prepare() requires it but agent.py injects it)

    Returns:
        List of {"route": "commands"|"actions", "intent": dict}.
        Empty list for meta-tools (expand/note/query) that don't emit SDK calls.

    Raises:
        ToolValidationError  when args are malformed or fail menu validation
        TranslationError     when the tool name is unknown
    """
    dispatch = {
        "move": _translate_move,
        "attack_move": _translate_attack_move,
        "attack_unit": _translate_attack_unit,
        "stop": _translate_stop,
        "set_attack_mode": _translate_set_attack_mode,
        "patrol": _translate_patrol,      # approximation: two attack_move legs
        "guard": _translate_guard,        # approximation: attack_move + defensive
        "repair": _translate_repair,
        # v1.1.0 §4.7：build 拦截需要 ledger（stalled_builds 烂尾感知），经 A2
        # 豁免（agent.py translate_tool_call 调用点传 ledger=）注入；ledger=None
        # （回滚路径/未传）时 _translate_build 自动降级为现行 waypoints-only 语义。
        "build": lambda a, m, o, w, e: _translate_build(a, m, o, w, e, ledger),
        "train": lambda a, m, o, w, e: _translate_train(a, m, o, w, e, ledger),
        "upgrade": lambda a, m, o, w, e: _translate_upgrade(a, m, o, w, e, ledger),
        "expand": lambda *a, **kw: [],   # meta-only
        "note": lambda *a, **kw: [],     # meta-only
        "query": lambda *a, **kw: [],    # meta-only
    }
    # NOTE: "rally" intentionally absent — setRally is structurally
    # unreachable in SDK 0.2.0 (always 400); removed per
    # ARCH-20261208-002 v1.0.2 §10 W3.

    handler = dispatch.get(name)
    if handler is None:
        raise TranslationError(f"unknown_tool:{name}")

    return handler(args, menus, observation, world_map, world_epoch)


# ---------------------------------------------------------------------------
# Individual translators
# ---------------------------------------------------------------------------

def _extract_point(args: dict, world_map: dict) -> dict[str, float]:
    """Pull {x, y} from args and clamp to map bounds."""
    pt = args.get("point")
    if not isinstance(pt, dict) or "x" not in pt or "y" not in pt:
        raise ToolValidationError("move", "missing_point", str(args))
    return point(float(pt["x"]), float(pt["y"]), world_map)


def _require_subjects(args: dict, tool_name: str) -> list[str]:
    subs = args.get("subjects")
    if not isinstance(subs, list) or not subs:
        raise ToolValidationError(tool_name, "missing_subjects", str(args))
    return [str(s) for s in subs]


# ---------------------------------------------------------------------------
# Optional long-horizon scheduling (T-20261219-001, minimal: defer_sec + append)
# ---------------------------------------------------------------------------
MAX_DEFER_SEC = 90.0


def _append_flag(args: dict) -> bool:
    """Parse optional `append` flag (bool / 'true' / 1); default False."""
    v = args.get("append")
    if isinstance(v, bool):
        return v
    if isinstance(v, str):
        return v.strip().lower() in ("1", "true", "yes", "on")
    if isinstance(v, (int, float)):
        return bool(v)
    return False


def _queue_policy(args: dict) -> str:
    return "append" if _append_flag(args) else "replace"


def _defer_until_game_ms(args: dict, observation: dict, tool_name: str):
    """Optional `defer_sec` → absolute game_ms deadline; None when absent/<=0."""
    raw = args.get("defer_sec")
    if raw is None:
        return None
    if isinstance(raw, bool):
        raise ToolValidationError(tool_name, "invalid_defer_sec", str(raw))
    try:
        sec = float(raw)
    except (TypeError, ValueError):
        raise ToolValidationError(tool_name, "invalid_defer_sec", str(raw))
    if sec != sec or sec in (float("inf"), float("-inf")):
        raise ToolValidationError(tool_name, "invalid_defer_sec", str(raw))
    if sec <= 0:
        return None
    sec = min(sec, MAX_DEFER_SEC)
    try:
        now_ms = float(observation.get("gameTimeMs") or 0)
    except (TypeError, ValueError):
        now_ms = 0.0
    return int(round(now_ms + sec * 1000.0))


def _attach_defer(bundle: dict, args: dict, observation: dict, tool_name: str) -> dict:
    dms = _defer_until_game_ms(args, observation, tool_name)
    if dms is not None:
        bundle["defer_until_game_ms"] = dms
        try:
            bundle["defer_sec"] = min(max(float(args.get("defer_sec")), 0.0), MAX_DEFER_SEC)
        except (TypeError, ValueError):
            pass
    return bundle


def _menu_cost_credits(entry) -> float | None:
    """Extract known credit cost from one menu action entry; None if unknown."""
    try:
        cost = (entry or {}).get("cost") or {}
        if cost.get("known") is True and cost.get("credits") is not None:
            return float(cost.get("credits"))
    except (TypeError, ValueError):
        pass
    return None


def _auto_defer_shortfall(bundle: dict, observation: dict, ledger, tool_name: str,
                          cost_credits, explicit_defer_ms):
    """T-20261219-002: no explicit defer + credits < cost -> auto-defer to
    the projected affordable time using income_rate(ledger). Returns seconds."""
    if explicit_defer_ms is not None:
        return None
    if cost_credits is None or cost_credits <= 0:
        return None
    try:
        credits = float(read_credits(observation))
    except Exception:
        credits = 0.0
    if credits >= cost_credits:
        return None
    try:
        rate = income_rate(ledger) if ledger is not None else None
    except Exception:
        rate = None
    if not rate or rate <= 0:
        rate = 100.0  # conservative fallback before credits ring has 2 samples
    need = (cost_credits - credits) / max(float(rate), 1.0)
    sec = max(1.0, min(need + 0.5, MAX_DEFER_SEC))
    try:
        now_ms = float(observation.get("gameTimeMs") or 0)
    except (TypeError, ValueError):
        now_ms = 0.0
    bundle["defer_until_game_ms"] = int(round(now_ms + sec * 1000.0))
    bundle["defer_sec"] = sec
    bundle["auto_defer_reason"] = "insufficient_credits"
    return sec


def _translate_move(args, menus, observation, world_map, world_epoch) -> list[dict]:
    subjects = _require_subjects(args, "move")
    clamped = _extract_point(args, world_map)
    return [_attach_defer({
        "route": "commands",
        "intent": {
            "subjects": subjects,
            "kind": "move",
            "queuePolicy": _queue_policy(args),
            "point": clamped,
        },
    }, args, observation, "move")]


def _translate_attack_move(args, menus, observation, world_map, world_epoch) -> list[dict]:
    """attack_move: native kind, does NOT exist as menu action — pure command."""
    subjects = _require_subjects(args, "attack_move")
    clamped = _extract_point(args, world_map)
    return [_attach_defer({
        "route": "commands",
        "intent": {
            "subjects": subjects,
            "kind": "attack_move",
            "queuePolicy": _queue_policy(args),
            "point": clamped,
        },
    }, args, observation, "attack_move")]


def _translate_attack_unit(args, menus, observation, world_map, world_epoch) -> list[dict]:
    """attack: kind with targetId, no point (PROTOCOL §Mutation body)."""
    subjects = _require_subjects(args, "attack_unit")
    target_id = args.get("target_id")
    if not target_id or not isinstance(target_id, str):
        raise ToolValidationError("attack_unit", "missing_target_id", str(args))
    return [_attach_defer({
        "route": "commands",
        "intent": {
            "subjects": subjects,
            "kind": "attack",
            "targetId": str(target_id),
            "queuePolicy": _queue_policy(args),
        },
    }, args, observation, "attack_unit")]


def _translate_stop(args, menus, observation, world_map, world_epoch) -> list[dict]:
    subjects = _require_subjects(args, "stop")
    return [{
        "route": "commands",
        "intent": {
            "subjects": subjects,
            "kind": "stop",
            "queuePolicy": "replace",
        },
    }]


def _translate_build(args, menus, observation, world_map, world_epoch,
                     ledger=None) -> list[dict]:
    """build: validate actionId against builder's menu, extract tech.

    ── D-USER-20261210-GATES-OPEN（2026-12-10 人工指令，覆盖 ARCH v1.1.0 §4.7）：
    build 意图不做任何决策拦截——原三处决策拦截（waypoints busy / tasks 形态 /
    重复目标点）全部移除，照常提交；builder busy / 重复目标由引擎拒绝并作为
    回执反馈 LLM，由它自行决定改道。保留项均为协议/格式
    校验（非决策拦截）：builder 必须在 owned、actionId 必须在菜单、必须带 x,y。
    保留项（观测，非拦截）：续建尝试计数（落点 40px 内 stalled 建筑 → attempts+1，
    供板烂尾文案/死建筑降级判定，REQ-3）。ledger 参数保留（A2 豁免，计数用）。
    """
    action = args.get("action")
    builder = args.get("builder")
    if not action or not isinstance(action, str):
        raise ToolValidationError("build", "missing_action", str(args))
    if not builder or not isinstance(builder, str):
        raise ToolValidationError("build", "missing_builder", str(args))

    # Validate builder exists in our observation（协议校验：引用不存在单位必然失败）
    our_ids = {u["id"] for u in owned(observation, observation.get("playerId", ""))}
    if builder not in our_ids:
        raise ToolValidationError(
            "build", "builder_not_in_owned",
            f"builder_id={builder} owned_ids={sorted(our_ids)[:20]}",
        )

    # Validate actionId against builder's menu. placeBuilding entries are usable
    # through the `commands` route (kind=build + buildType) even though the menu
    # marks them supported=false — that flag only covers the `actions` route.
    builder_menus = menus.get(builder, [])
    matched = None
    for act in builder_menus:
        if act.get("actionId") != action:
            continue
        if (act.get("actionType") == "placeBuilding"
                or act.get("buildType")
                or act.get("commandRoute") == "build"):
            matched = act
            break

    if matched is None:
        placeable = [f"{a.get('actionId')}->{a.get('buildType') or a.get('producedType')}"
                     for a in builder_menus if a.get("actionType") == "placeBuilding"][:12]
        raise ToolValidationError(
            "build", "action_not_in_builder_menu",
            f"action={action} buildable={placeable}",
        )

    build_type = matched.get("buildType") or matched.get("producedType")
    if not build_type or not isinstance(build_type, str):
        raise ToolValidationError(
            "build", "missing_build_type",
            f"action={action} menu_entry={matched.get('actionId')}",
        )

    x = args.get("x")
    y = args.get("y")
    if x is None or y is None:
        raise ToolValidationError(
            "build", "missing_point",
            f"action={action} build_type={build_type} — build requires x and y",
        )

    target_x, target_y = float(x), float(y)

    # ── 续建尝试计数（REQ-3/F-ARCH-3，观测非拦截）：新 build 落点 40px 内存在
    # stalled 建筑 → attempts+1（fold 侧 N 次无果 → dead_buildings 事实登记；
    # 板烂尾信号行渲染尝试计数）。仅在此处计数（避免同次续建双计）。
    # D-USER 注：原"重复目标点"拦截（他 builder 已走向同点 → 拒绝）已按人工指令移除
    if ledger is not None:
        try:
            for _uid, _rec in (ledger.get("stalled_builds") or {}).items():
                _sp = (_rec or {}).get("point") or {}
                _sx, _sy = _sp.get("x"), _sp.get("y")
                if _sx is None or _sy is None:
                    continue
                if (abs(float(_sx) - target_x) <= 40.0
                        and abs(float(_sy) - target_y) <= 40.0):
                    _rec["resume_attempts"] = int(_rec.get("resume_attempts", 0)) + 1
                    break
        except Exception:
            pass

    # D-USER-20261210-GATES-OPEN：原"重复目标点"拦截块已移除
    # （他 builder 已走向同点的重复目标照常提交，引擎拒绝作为回执反馈）。

    intent: dict[str, Any] = {
        "subjects": [builder],
        "kind": "build",
        "buildType": build_type,
        "point": point(target_x, target_y, world_map),
        "queuePolicy": _queue_policy(args),
    }

    bundle = _attach_defer({"route": "commands", "intent": intent}, args, observation, "build")
    _auto_defer_shortfall(bundle, observation, ledger, "build",
                          _menu_cost_credits(matched), bundle.get("defer_until_game_ms"))
    return [bundle]


def _translate_train(args, menus, observation, world_map, world_epoch, ledger=None) -> list[dict]:
    """train: validate actionId against factory's menu, route='actions'."""
    action = args.get("action")
    factory = args.get("factory")
    if not action or not isinstance(action, str):
        raise ToolValidationError("train", "missing_action", str(args))
    if not factory or not isinstance(factory, str):
        raise ToolValidationError("train", "missing_factory", str(args))
    cancel = bool(args.get("cancel", False))

    # Validate factory exists
    our_units = owned(observation, observation.get("playerId", ""))
    our_ids = {u["id"] for u in our_units}
    if factory not in our_ids:
        factories = sorted(
            f"{u['id']}:{u.get('type')}" for u in our_units
            if "factory" in str(u.get("type", "")).lower() or u.get("type") == "commandCenter"
        )[:8]
        raise ToolValidationError(
            "train", "factory_not_in_owned",
            f"factory_id={factory} valid_factories={factories}",
        )

    # Validate actionId against factory's menu (must be queueUnit-like).
    # cancel=true is a pure passthrough of the SDK cancel field (engine enforces
    # playerCancel); do not reject based on available/supported so the LLM's
    # cancel decision is never intercepted by code.
    factory_menus = menus.get(factory, [])
    matched = None
    if not cancel:
        for act in factory_menus:
            if act.get("actionId") == action:
                if act.get("displayType") in ("queueUnit", None):  # None = default
                    if not act.get("supported", True):
                        available = [
                            a.get("actionId") for a in factory_menus
                            if a.get("displayType") in ("queueUnit", None) and a.get("supported", True)
                        ][:12]
                        raise ToolValidationError(
                            "train", "action_not_supported",
                            f"action={action} support_reason={act.get('supportReason','')} "
                            f"available={available}",
                        )
                    matched = act
                    break

        if matched is None:
            available = [
                a.get("actionId") for a in factory_menus
                if a.get("displayType") in ("queueUnit", None) and a.get("supported", True)
            ]
            raise ToolValidationError(
                "train", "action_not_in_factory_queue",
                f"action={action} available_queue_units={available}",
            )

    bundle = _attach_defer({
        "route": "actions",
        # Envelope-level semantic kind (W6 O-3): NOT part of the wire body —
        # agent.py copies it onto the IntentEnvelope so evidence.jsonl /
        # llmSubmittedByKind / telemetry can classify produce vs upgrade.
        "kind": "produce",
        "intent": {
            "actorId": factory,
            "actionId": action,
            "cancel": cancel,
        },
    }, args, observation, "train")
    if not cancel:
        _auto_defer_shortfall(bundle, observation, ledger, "train",
                              _menu_cost_credits(matched), bundle.get("defer_until_game_ms"))
    return [bundle]


def _mobile_subjects(subjects: list[str], observation: dict, tool_name: str) -> list[str]:
    """Filter subjects down to mobile combat units (no structures/builders).

    Structures have no stance and cannot manoeuvre; the engine rejects them
    with native_command_precondition.  Shared by set_attack_mode / guard /
    patrol degradation paths.
    """
    _structure_marks = ("commandCenter", "Factory", "extractor", "turret", "wall",
                        "Antinuke", "nuke", "Fabricator")
    ours = {u["id"]: u for u in owned(observation, observation.get("playerId", ""))}
    mobile = [
        s for s in subjects
        if s in ours and not any(m in str(ours[s].get("type", "")) for m in _structure_marks)
    ]
    if not mobile:
        raise ToolValidationError(
            tool_name, "no_combat_subject",
            f"subjects={subjects} — structures/builders cannot hold a stance or "
            f"manoeuvre; pass mobile combat units only",
        )
    return mobile


# ---------------------------------------------------------------------------
# Native stance mapping (W6 O-5 fix)
# ---------------------------------------------------------------------------
# The native posture enum `com.corrodinggames.rts.game.units.a` has exactly
# these constants (javap of game-lib.jar, 2026-12-09):
#     outOfRange / onlyInRange / returnFire / holdFire / guardArea /
#     aggressive / mixed
# W6 O-5 evidence: stance="defensive" was rejected twice with 400
# native_command_precondition (even with the unit idle) while "aggressive"
# returned 200 on the same actor — Enum.valueOf throws
# IllegalArgumentException for unknown names and the dispatcher maps that to
# native_command_precondition (NativeAgentDispatcher.java:125).  So
# LLM-facing stance words are translated to valid native constants here.
NATIVE_STANCE_MAP = {
    "aggressive": "aggressive",   # chase and engage everything in range
    "defensive": "guardArea",     # native guard: engage nearby threats, hold ground
    "hold": "holdFire",           # do not fire on own initiative
}


def _translate_set_attack_mode(args, menus, observation, world_map, world_epoch) -> list[dict]:
    """set_attack_mode: native stance switch.

    The `commands` schema exposes kind=set_attack_mode with a hidden `stance`
    string.  The value MUST be a native posture enum constant name — anything
    else reaches Enum.valueOf, throws IllegalArgumentException and comes back
    as 400 native_command_precondition (W6 O-5: both "defensive" submissions
    were rejected this way).  LLM-facing stances are mapped via
    NATIVE_STANCE_MAP; unknown values are rejected client-side so no doomed
    request ever reaches the wire.
    """
    stance = args.get("stance")
    native_stance = NATIVE_STANCE_MAP.get(stance)
    if native_stance is None:
        raise ToolValidationError(
            "set_attack_mode", "invalid_stance",
            f"stance={stance} allowed={sorted(NATIVE_STANCE_MAP)}",
        )
    subjects = _require_subjects(args, "set_attack_mode")
    combat = _mobile_subjects(subjects, observation, "set_attack_mode")
    return [{
        "route": "commands",
        "intent": {
            "subjects": combat,
            "kind": "set_attack_mode",
            "stance": native_stance,
            "queuePolicy": "replace",
        },
    }]


def _translate_patrol(args, menus, observation, world_map, world_epoch) -> list[dict]:
    """patrol: APPROXIMATION — SDK 0.2.0 has no native patrol route.

    Degraded into two (or more, with loops) attack_move legs:
      leg out   : attack_move to the requested point, queuePolicy=replace
      leg back  : attack_move to the first subject's current position,
                  queuePolicy=append
    The envelope queue (agent.py) keeps both legs alive for the same actor,
    so neither leg is overwritten.  Units engage enemies en route because the
    legs are attack_move, not silent move — documented in prompt.py.
    """
    subjects = _require_subjects(args, "patrol")
    mobile = _mobile_subjects(subjects, observation, "patrol")
    clamped = _extract_point(args, world_map)

    loops = args.get("loops", 1)
    if not isinstance(loops, int) or not (1 <= loops <= 3):
        loops = 1

    # Round-trip anchor: current position of the first mobile subject
    ours = {u["id"]: u for u in owned(observation, observation.get("playerId", ""))}
    anchor = None
    for s in mobile:
        u = ours.get(s)
        if u is not None and u.get("x") is not None and u.get("y") is not None:
            anchor = (float(u["x"]), float(u["y"]))
            break
    if anchor is None:
        raise ToolValidationError(
            "patrol", "no_subject_position",
            f"subjects={subjects} — no subject has a known position",
        )
    back_point = point(anchor[0], anchor[1], world_map)

    bundles: list[dict] = []
    for i in range(loops):
        bundles.append({
            "route": "commands",
            "intent": {
                "subjects": list(mobile),
                "kind": "attack_move",
                "queuePolicy": "replace" if i == 0 else "append",
                "point": dict(clamped),
            },
        })
        bundles.append({
            "route": "commands",
            "intent": {
                "subjects": list(mobile),
                "kind": "attack_move",
                "queuePolicy": "append",
                "point": dict(back_point),
            },
        })
    return bundles


def _translate_guard(args, menus, observation, world_map, world_epoch) -> list[dict]:
    """guard: APPROXIMATION — SDK 0.2.0 has no native guard route.

    Degraded into two envelopes:
      leg 1: attack_move to the guard point, queuePolicy=append
      leg 2: set_attack_mode with native guardArea stance (LLM-facing
             "defensive", replace) so the unit engages only nearby threats
             and holds its ground — the exact native guard semantics.
             W6 O-5: previously sent the literal string "defensive", which
             is not a native enum constant and was rejected 400.
    """
    subjects = _require_subjects(args, "guard")
    mobile = _mobile_subjects(subjects, observation, "guard")
    clamped = _extract_point(args, world_map)

    return [
        {
            "route": "commands",
            "intent": {
                "subjects": list(mobile),
                "kind": "attack_move",
                "queuePolicy": "append",
                "point": dict(clamped),
            },
        },
        {
            "route": "commands",
            "intent": {
                "subjects": list(mobile),
                "kind": "set_attack_mode",
                "stance": NATIVE_STANCE_MAP["defensive"],
                "queuePolicy": "replace",
            },
        },
    ]


def _translate_repair(args, menus, observation, world_map, world_epoch) -> list[dict]:
    """repair: native kind='repair' with targetId (SDK 0.2.0 reachable)."""
    subjects = _require_subjects(args, "repair")
    target_id = args.get("target_id")
    if not target_id or not isinstance(target_id, str):
        raise ToolValidationError("repair", "missing_target_id", str(args))

    # Repair only applies to our own damaged units/buildings.
    our_ids = {u["id"] for u in owned(observation, observation.get("playerId", ""))}
    if str(target_id) not in our_ids:
        raise ToolValidationError(
            "repair", "target_not_owned",
            f"target={target_id} owned_ids={sorted(our_ids)[:20]}",
        )

    return [_attach_defer({
        "route": "commands",
        "intent": {
            "subjects": subjects,
            "kind": "repair",
            "targetId": str(target_id),
            "queuePolicy": _queue_policy(args),
        },
    }, args, observation, "repair")]


def _translate_upgrade(args, menus, observation, world_map, world_epoch, ledger=None) -> list[dict]:
    """upgrade: menu action on route='actions' (factory/extractor/turret T2)."""
    action = args.get("action")
    actor = args.get("actor")
    if not action or not isinstance(action, str):
        raise ToolValidationError("upgrade", "missing_action", str(args))
    if not actor or not isinstance(actor, str):
        raise ToolValidationError("upgrade", "missing_actor", str(args))
    cancel = bool(args.get("cancel", False))

    our_units = owned(observation, observation.get("playerId", ""))
    our_ids = {u["id"] for u in our_units}
    if actor not in our_ids:
        raise ToolValidationError(
            "upgrade", "actor_not_in_owned",
            f"actor={actor} owned_ids={sorted(our_ids)[:20]}",
        )

    # Validate the actionId against the actor's current menu: it must exist,
    # be visible/locked=false/available, and look like an upgrade entry.
    actor_menus = menus.get(actor, [])
    matched = None
    if not cancel:
        unavailable_entry = None
        for act in actor_menus:
            if act.get("actionId") != action:
                continue
            if not _menu_entry_is_upgrade(act):
                continue
            if valid(act):
                if act.get("supported", True):
                    matched = act
                else:
                    raise ToolValidationError(
                        "upgrade", "action_not_supported",
                        f"action={action} support_reason={act.get('supportReason', '')}",
                    )
                break
            if unavailable_entry is None:
                unavailable_entry = act

        if matched is None:
            if unavailable_entry is not None:
                # TASK-20261221-006 A1: entry exists but is not currently usable
                # (credits shortfall / locked / hidden) — distinct from "not in menu".
                _cost = _menu_cost_credits(unavailable_entry)
                raise ToolValidationError(
                    "upgrade", "action_not_available",
                    f"action={action} available={unavailable_entry.get('available')} "
                    f"locked={unavailable_entry.get('locked')} "
                    f"visible={unavailable_entry.get('visible')} "
                    f"cost={_cost if _cost is not None else 'unknown'}",
                )
            available = [
                a.get("actionId") for a in actor_menus
                if _menu_entry_is_upgrade(a) and valid(a)
            ][:12]
            raise ToolValidationError(
                "upgrade", "action_not_in_actor_menu",
                f"action={action} available_upgrades={available}",
            )

    bundle = _attach_defer({
        "route": "actions",
        # Envelope-level semantic kind (W6 O-3): distinguish upgrade from
        # produce in evidence/telemetry without polluting the wire body.
        "kind": "upgrade",
        "intent": {
            "actorId": actor,
            "actionId": action,
            "cancel": cancel,
        },
    }, args, observation, "upgrade")
    if not cancel:
        _auto_defer_shortfall(bundle, observation, ledger, "upgrade",
                              _menu_cost_credits(matched), bundle.get("defer_until_game_ms"))
    return [bundle]


# ---------------------------------------------------------------------------
# Tactical hints (W7 AC5/AC6 behavior guidance) — ROLLBACK PATH ONLY
# ---------------------------------------------------------------------------
# ARCH-20261209-003 §8.4 retires tactical_hints from the active decision path:
# the skill layer replaces both hints (attack_hint → 70_combat_attack trigger + slice;
# repair_hint → 80_logistics trigger + damaged[] slice).  The function is kept
# ONLY for the SKILL_LAYER_ENABLED=False rollback path (§13 code coexistence:
# "False = W7-terminal behaviour, byte-equivalent").  Never call it from the
# skill path.

# Structures/builders are neither attack subjects nor combat units.
_NON_COMBAT_MARKS = ("commandCenter", "Factory", "extractor", "turret", "wall",
                     "Antinuke", "nuke", "Fabricator", "builder")


def tactical_hints(observation: dict[str, Any]) -> list[str]:
    """Context-only tactical suggestions for the LLM decision layer (W7).

    Returns short hint strings that agent.py feeds into
    prompt.build_context(hints=...).  These are SUGGESTIONS derived purely
    from the current /v1/observe snapshot — nothing is submitted, and the LLM
    is free to ignore them (ARCH §5 boundary: the LLM owns all decisions).
    """
    hints: list[str] = []
    player_id = observation.get("playerId", "")
    ours = owned(observation, player_id)
    enemies = observation.get("visibleEnemies") or []

    # --- Attack suggestion: closest (combat unit, visible enemy) pair ---
    combat = [
        u for u in ours
        if not any(m in str(u.get("type", "")) for m in _NON_COMBAT_MARKS)
        and u.get("x") is not None and u.get("y") is not None
    ]
    if enemies and combat:
        best = None
        for u in combat:
            for e in enemies:
                if not isinstance(e, dict):
                    continue
                ex, ey = e.get("x"), e.get("y")
                if ex is None or ey is None:
                    continue
                d = ((float(u["x"]) - float(ex)) ** 2
                     + (float(u["y"]) - float(ey)) ** 2) ** 0.5
                if best is None or d < best[0]:
                    best = (d, u["id"], str(e.get("id", "?")), str(e.get("type", "?")))
        if best is not None:
            dist, uid, eid, etype = best
            hints.append(
                f"attack_hint: enemy {etype} id={eid} visible at ~{dist:.0f}px; "
                f"closest combat unit id={uid} — consider "
                f"attack_unit(subjects=['{uid}'], target_id='{eid}')"
            )

    # --- Repair suggestion: damaged owned units/buildings ---
    damaged = [
        u for u in ours
        if isinstance(u.get("hp"), (int, float))
        and isinstance(u.get("maxHp"), (int, float)) and u["maxHp"] > 0
        and u["hp"] < u["maxHp"] * 0.95
    ]
    if damaged:
        idle_builders = [
            u["id"] for u in ours
            if str(u.get("type", "")) == "builder" and not (u.get("waypoints") or [])
        ]
        detail = ", ".join(
            f"id={u['id']}({u['type']}) {u['hp']:.0f}/{u['maxHp']:.0f}"
            for u in damaged[:3]
        )
        if idle_builders:
            hints.append(
                f"repair_hint: damaged own units [{detail}]; idle builders="
                f"{idle_builders[:3]} — consider repair(subjects=[builder], target_id=...)"
            )
        else:
            hints.append(
                f"repair_hint: damaged own units [{detail}]; no idle builder right now"
            )
    return hints


# ---------------------------------------------------------------------------
# Legacy translate_strategy / parse_llm_json (phase-1 compatibility)
# ---------------------------------------------------------------------------
# These exist so any external code importing strategy_mod.translate_strategy
# or parse_llm_json continues to work.  They are NOT used by the new function-
# calling pipeline — see agent.py for the new path.

_STRATEGY_SCHEMA_DEFINITION: dict[str, Any] = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "title": "LLM Strategy Directive v1 (legacy)",
    "type": "object",
    "required": ["decision_type", "target_actor", "action_kind", "params"],
    "properties": {
        "decision_type": {"type": "string", "enum": ["single_action"]},
        "target_actor": {"type": "string"},
        "action_kind": {"type": "string", "enum": ["move", "build", "production"]},
        "params": {"type": "object"},
        "reasoning": {"type": "string"},
    },
    "additionalProperties": False,
}

_SCHEMA_REQUIRED = ("decision_type", "target_actor", "action_kind", "params")
_ACTION_KIND_ENUM = ("move", "build", "production")
_DECISION_TYPE_ENUM = ("single_action",)


def parse_llm_json(raw: str, expected_schema: dict[str, Any] | None = None) -> dict[str, Any]:
    """Legacy: parse plain-text LLM output as STRATEGY_SCHEMA v1 JSON."""
    if not raw:
        raise SchemaValidationError("empty_llm_response")
    cleaned = raw.strip()
    cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, count=1, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s*```$", "", cleaned, count=1)
    try:
        payload = json.loads(cleaned)
    except json.JSONDecodeError as exc:
        raise SchemaValidationError(f"json_decode_error:{exc.msg}") from exc
    if not isinstance(payload, dict):
        raise SchemaValidationError("top_level_not_object")
    for key in _SCHEMA_REQUIRED:
        if key not in payload:
            raise SchemaValidationError(f"missing_required_field:{key}")
    if payload["decision_type"] not in _DECISION_TYPE_ENUM:
        raise SchemaValidationError(f"bad_decision_type:{payload['decision_type']!r}")
    if payload["action_kind"] not in _ACTION_KIND_ENUM:
        raise SchemaValidationError(f"bad_action_kind:{payload['action_kind']!r}")
    params = payload["params"]
    if not isinstance(params, dict):
        raise SchemaValidationError("params_not_object")
    return payload


def translate_strategy(
    strategy: dict[str, Any],
    observe: dict[str, Any],
    world_map: dict[str, Any],
    menus: dict[str, list[dict[str, Any]]],
    state: dict[str, Any],
) -> list[dict[str, Any]]:
    """Legacy: map a STRATEGY_SCHEMA decision to SDK intents (phase-1 path)."""
    ak = strategy["action_kind"]
    target_actor = strategy["target_actor"]
    params = strategy["params"]
    player_id = state.get("playerId")
    world_epoch = state.get("worldEpoch")
    if not player_id or not world_epoch:
        return []
    units = owned(observe, player_id)

    if ak == "move":
        subject = _pick_actor(units, target_actor)
        if subject is None:
            return []
        tp = params["target_position"]
        return [{
            "route": "commands",
            "intent": {
                "subjects": [subject["id"]],
                "kind": "move",
                "queuePolicy": "replace",
                "point": point(tp["x"], tp["y"], world_map),
            },
        }]
    if ak == "build":
        build_type = params["build_type"]
        tp = params["target_position"]
        clamped = point(tp["x"], tp["y"], world_map)
        for u in units:
            u_menus = menus.get(u["id"], [])
            build_actions = [
                a for a in u_menus
                if valid(a) and a.get("commandRoute") == "build"
                and a.get("buildType") == build_type
            ]
            if build_actions:
                act = build_actions[0]
                return [{
                    "route": "commands",
                    "intent": {
                        "subjects": [u["id"]],
                        "kind": "build",
                        "buildType": build_type,
                        "tech": act.get("buildTech", 1),
                        "queuePolicy": "replace",
                        "point": clamped,
                    },
                }]
        return []
    if ak == "production":
        production_type = params["production_type"]
        candidate_units = [u for u in units if "Factory" in u.get("type", "")]
        for factory in candidate_units:
            acts = [
                a for a in menus.get(factory["id"], [])
                if valid(a) and a.get("supported") is True
                and a.get("displayType") == "queueUnit"
                and a.get("producedType") == production_type
            ]
            if acts:
                return [{
                    "route": "actions",
                    "intent": {
                        "actorId": factory["id"],
                        "actionId": acts[0]["actionId"],
                    },
                }]
        return []
    return []


def _pick_actor(units: list[dict], target_actor: str) -> dict | None:
    ta = target_actor.lower()
    if ta in ("commandcenter", "command_center"):
        return next((u for u in units if u.get("type") == "commandCenter"), None)
    if ta in ("anylandfactory", "landfactory", "factory", "anyfactory"):
        return next((u for u in units if "Factory" in u.get("type", "")), None)
    return units[0] if units else None


# ---------------------------------------------------------------------------
# Skill decision layer (ARCH-20261209-003 v1.0.1 §7/§8/§10 W2)
# ---------------------------------------------------------------------------
# Implements: load_profile / new_ledger / rule_router (§7.2 ladder, validated
# offline by the H1 probe with 100%/100%/100% on the three gates) /
# validate_skill_scope (soft attribution/audit; no scope-based rejection) / ledger helpers (§8.1).
# The ladder mirrors analysis/h1_route_probe.py exactly (R-mod-1 retreat
# trigger, R-mod-2 P5>=P6 weighted ordering) so the in-game router matches the
# probe that passed the §15-3 pause gate.

# ---------------------------------------------------------------------------
# 类型标记表（ARCH-20261211-001 v1.1.0 §2 M-26 + RC-m5）：数据表迁至
# skills/_shared/unit_classes.md（引擎读取；子串匹配语义与迁出前逐值一致，C21c 钉）。
# _NON_COMBAT_MARKS（回滚路径 tactical_hints 专用）随 M-22 byte-frozen 保留，不迁（RC-m5）。
# 载入失败 → 同值内建兜底 + audit profile_load_failed（数据供给类 fail-soft，游戏不瘫）。
def _load_unit_classes() -> dict:
    builtin = {
        "_BUILDING_MARKS": ("commandCenter", "Factory", "extractor", "turret", "wall",
                            "Antinuke", "nuke", "Fabricator", "bunker", "outpost"),
        "_FACTORY_TYPES": ("landFactory", "airFactory", "seaFactory"),
        "_EXTRACTOR_MARKS": ("extractor", "refinery"),
        "_REPAIRABLE_TYPES": ("builder", "landFactory", "airFactory", "seaFactory"),
        # D3 repair domain data switch defaults (legacy preserves old behaviour).
        "_REPAIRABLE_TYPES_EXTENDED": ("builder", "landFactory", "airFactory", "seaFactory",
                                       "extractor", "refinery", "commandCenter",
                                       "turret", "Turret"),
        "_REPAIR_DOMAIN_MODE": "legacy",
        "_OUTLET_NON_COMBAT_TYPES": ("builder", "scout"),
        "_TURRET_MARK": "turret",
    }
    try:
        import os as _os
        import config as _config
        path = _os.path.join(_config.SKILLS_DIR, "_shared", "unit_classes.md")
        table: dict = {}
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line or line.startswith("#") or ":" not in line:
                    continue
                key, _, val = line.partition(":")
                key, val = key.strip(), val.strip()
                if not key or not val:
                    continue
                marks = tuple(m.strip() for m in val.split(",") if m.strip())
                table[key] = marks if len(marks) > 1 else (marks[0] if marks else "")
        missing = [k for k in builtin if k not in table]
        if missing:
            _audit({"note": "profile_load_failed", "missing_keys": missing,
                    "source": "unit_classes.md", "backstop": "builtin"})
            for k in missing:
                table[k] = builtin[k]
        return table
    except Exception:
        _audit({"note": "profile_load_failed", "source": "unit_classes.md",
                "reason": "load_error", "backstop": "builtin"})
        return dict(builtin)


_UNIT_CLASSES = _load_unit_classes()
_BUILDING_MARKS = tuple(_UNIT_CLASSES["_BUILDING_MARKS"])
_FACTORY_TYPES = tuple(_UNIT_CLASSES["_FACTORY_TYPES"])
_EXTRACTOR_MARKS = tuple(_UNIT_CLASSES["_EXTRACTOR_MARKS"])
_REPAIRABLE_TYPES = tuple(_UNIT_CLASSES["_REPAIRABLE_TYPES"])   # 80_logistics target domain (§6.1)
_OUTLET_NON_COMBAT_TYPES = tuple(_UNIT_CLASSES["_OUTLET_NON_COMBAT_TYPES"])
_TURRET_MARK = str(_UNIT_CLASSES["_TURRET_MARK"])


def _repair_types_for_mode(mode):
    """Pure helper: repair target tokens for a mode (case-sensitive substring match).

    legacy   -> _REPAIRABLE_TYPES (old behaviour, byte/result equivalent)
    extended -> _REPAIRABLE_TYPES_EXTENDED (data switch; default NOT enabled)
    unknown  -> legacy (fail-visible audit happens in _resolve_repair_domain_mode)
    """
    m = mode.strip().lower() if isinstance(mode, str) else ""
    if m == "extended":
        ext = _UNIT_CLASSES.get("_REPAIRABLE_TYPES_EXTENDED")
        if isinstance(ext, str):
            ext = (ext,)
        if ext:
            return tuple(ext)
        return _REPAIRABLE_TYPES
    return _REPAIRABLE_TYPES


def _resolve_repair_domain_mode(data_mode):
    """Resolve startup repair domain mode (skills data + env override).

    B11_REPAIR_DOMAIN_MODE is an offline single-run comparison override only;
    unknown mode -> fail-visible audit + fallback legacy.
    """
    import os as _os
    env = _os.environ.get("B11_REPAIR_DOMAIN_MODE")
    requested = env if (isinstance(env, str) and env.strip()) else data_mode
    m = requested.strip().lower() if isinstance(requested, str) else ""
    if m not in ("legacy", "extended"):
        _audit({"note": "repair_domain_mode_fallback", "requested": str(requested),
                "fallback": "legacy"})
        return "legacy"
    return m


_REPAIR_DOMAIN_MODE = _resolve_repair_domain_mode(
    _UNIT_CLASSES.get("_REPAIR_DOMAIN_MODE", "legacy"))
_REPAIRABLE_TYPES_ACTIVE = _repair_types_for_mode(_REPAIR_DOMAIN_MODE)


# ---------------------------------------------------------------------------
# P4 引擎机制表（ARCH-20261216-ENGINE-MECHANICS-INTEGRATION §7.2/§7.3）
# 数据唯一出处 = skills/_shared/mechanics_table.json（schema=mechanics-table/1）。
# 本文件只做装载/校验/供给/协议转换；决策参数与阈值仍在 skills/ 数据文件。
# 载入失败/损坏/schema 或版本不匹配 → mech_table=missing（audit fail-visible），
# 新 atom 输出保守缺省且既有 unit_classes.md 口径/旧 atom/route 决策保持不变。
# 说明：未改 skills/*/route.md 与 unit_classes.md（C21b manifest 钉死）；新 atom 仅作
# 诊断字段，不进入任何现有 route 条件（启用须人类另行批准并单独验证）。
# ---------------------------------------------------------------------------
_MECH_TABLE_SCHEMA = "mechanics-table/1"
_MECH_TABLE_SUPPORTED_MAJOR = 1
_MECH_ATOM_NAMES = (
    "enemy_air_threat_exact", "weapon_min_range_gap", "fixed_firing_caution",
    "placeability_footprint", "transport_unload_ok", "vision_coverage",
    # D4 诊断机制 atom（只作诊断/复合，route.md 零引用由 C24c 守；表 missing 时全 False）。
    # 路由门控 atom mech_defense_air_branch 单独登记在 D4 段（_MECH_DECISION_ATOM_NAMES）。
    "mech_route_enabled", "enemy_air_exact_present", "own_aa_exact_present",
    "own_mech_coverage_ok", "enemy_air_unanswered",
)
_MECH_UNIT_REQUIRED_KEYS = (
    "movement_type", "is_building", "can_attack_air", "can_attack_land",
    "can_attack_underwater", "max_attack_range", "limiting_min_range",
    "is_fixed_firing", "fog_of_war_sight_range", "construction_footprint",
    "footprint", "nano_range", "transport_can_unload",
)


def _mech_table_path() -> str:
    import os as _os
    import config as _config
    env = _os.environ.get("B11_MECH_TABLE_PATH")
    if env:
        return env
    return _os.path.join(_config.SKILLS_DIR, "_shared", "mechanics_table.json")


def _read_mechanics_table(path: str | None = None) -> dict:
    """纯读取+校验（不写全局状态、不 audit）；返回状态 dict。
    mech_table: ok | partial（结构可读但部分字段/覆盖缺失）| missing
    （缺失/损坏/schema 或生成器版本不匹配 → 回退旧 unit_classes.md 口径）。"""
    p = path or _mech_table_path()
    state = {
        "mech_table": "missing", "reason": "", "path": p,
        "schema": None, "generator_version": None,
        "source": {}, "coverage": {}, "units": {}, "aliases": {},
        "counts": {
            "units": 0, "aliases": 0, "aliases_mapped": 0,
            "aliases_unmapped": 0, "missing_field_units": 0,
            "missing_field_keys": {},
        },
    }
    try:
        with open(p, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except FileNotFoundError:
        state["reason"] = "file_missing"
        return state
    except Exception as exc:
        state["reason"] = f"load_error:{exc}"
        return state
    if not isinstance(data, dict):
        state["reason"] = "root_not_object"
        return state
    if data.get("schema") != _MECH_TABLE_SCHEMA:
        state["reason"] = f"schema_mismatch:{data.get('schema')!r}"
        return state
    gv = data.get("generator_version")
    if not isinstance(gv, str) or not gv:
        state["reason"] = "generator_version_missing"
        return state
    try:
        major = int(gv.split(".", 1)[0])
    except (ValueError, TypeError):
        major = None
    if major != _MECH_TABLE_SUPPORTED_MAJOR:
        state["reason"] = f"generator_version_unsupported:{gv}"
        return state
    units = data.get("units")
    aliases = data.get("aliases")
    if not isinstance(units, dict) or not units or not isinstance(aliases, dict):
        state["reason"] = "units_or_aliases_missing"
        return state
    state["schema"] = data.get("schema")
    state["generator_version"] = gv
    state["source"] = data.get("source") if isinstance(data.get("source"), dict) else {}
    state["coverage"] = data.get("coverage") if isinstance(data.get("coverage"), dict) else {}
    state["units"] = units
    state["aliases"] = aliases
    missing_keys: dict = {}
    missing_units = 0
    for _uk, _entry in units.items():
        if not isinstance(_entry, dict):
            missing_units += 1
            continue
        lacks = [k for k in _MECH_UNIT_REQUIRED_KEYS if k not in _entry]
        if lacks:
            missing_units += 1
            for k in lacks:
                missing_keys[k] = missing_keys.get(k, 0) + 1
    mapped = sum(1 for v in aliases.values()
                 if isinstance(v, dict) and v.get("unit_key"))
    state["counts"] = {
        "units": len(units),
        "aliases": len(aliases),
        "aliases_mapped": mapped,
        "aliases_unmapped": len(aliases) - mapped,
        "missing_field_units": missing_units,
        "missing_field_keys": missing_keys,
    }
    reasons = []
    if missing_units:
        reasons.append(f"unit_fields_missing:{missing_units}")
    cov = state["coverage"]
    if not cov:
        reasons.append("coverage_missing")
    else:
        declared = cov.get("units_total")
        if declared != len(units):
            reasons.append(f"coverage_units_total_mismatch:{declared}!={len(units)}")
    if reasons:
        state["mech_table"] = "partial"
        state["reason"] = ",".join(reasons)
    else:
        state["mech_table"] = "ok"
        state["reason"] = ""
    return state


def _init_mechanics_table(path: str | None = None) -> dict:
    """装载机制表并写状态+audit（启动期 fail-visible）。失败不 raise。"""
    global _MECH_STATE
    try:
        state = _read_mechanics_table(path)
    except Exception as exc:   # 防御性兜底（_read 本身已捕获 IO/JSON，绝不静默）
        state = {
            "mech_table": "missing", "reason": f"load_error:{exc}",
            "path": path or "", "schema": None, "generator_version": None,
            "source": {}, "coverage": {}, "units": {}, "aliases": {},
            "counts": {"units": 0, "aliases": 0, "aliases_mapped": 0,
                       "aliases_unmapped": 0, "missing_field_units": 0,
                       "missing_field_keys": {}},
        }
    _MECH_STATE = state
    ev = {
        "note": "mech_table_status",
        "mech_table": state.get("mech_table", "missing"),
        "source": "mechanics_table.json",
        "reason": state.get("reason", ""),
        "counts": dict(state.get("counts") or {}),
    }
    if state.get("mech_table") != "ok":
        ev["fallback"] = "unit_classes.md+legacy_atoms"
    _audit(ev)
    return state


_MECH_STATE: dict = _init_mechanics_table()


def mechanics_table_status() -> dict:
    """Read-only snapshot of mechanics table load state（selfcheck/离线取证）。"""
    st = _MECH_STATE or {}
    return {
        "mech_table": st.get("mech_table", "missing"),
        "reason": st.get("reason", ""),
        "path": st.get("path", ""),
        "schema": st.get("schema"),
        "generator_version": st.get("generator_version"),
        "counts": dict(st.get("counts") or {}),
        "source": dict(st.get("source") or {}),
    }


def _mech_entry(obs_type) -> dict | None:
    """obs.type -> 精简机制条目（只读）；表不可用/未映射返回 None（fail-soft，不猜测）。"""
    st = _MECH_STATE or {}
    if st.get("mech_table") not in ("ok", "partial"):
        return None
    if not isinstance(obs_type, str) or not obs_type.strip():
        return None
    t = obs_type.strip()
    units = st.get("units") or {}
    aliases = st.get("aliases") or {}
    key = None
    entry = aliases.get(t)
    if isinstance(entry, dict):
        if entry.get("method") != "unmapped":
            key = entry.get("unit_key")
    elif isinstance(entry, str) and entry:
        key = entry
    if not key and t in units:
        key = t
    if not key:
        return None
    unit = units.get(key)
    return unit if isinstance(unit, dict) else None


def _mech_route_atoms(ours, enemies, combat, menus, profile_params) -> dict:
    """P4 机制诊断 atoms（只读数据供给；默认不进入任何 route.md 条件，零决策影响）。"""
    out = {name: False for name in _MECH_ATOM_NAMES}
    st = _MECH_STATE or {}
    if st.get("mech_table") not in ("ok", "partial"):
        return out

    def _nearest(u):
        best = None
        for e in enemies:
            d = _dist(u, e)
            if best is None or d < best:
                best = d
        return best

    combat_entries = [(_mech_entry(str(u.get("type", ""))), u) for u in combat]

    # 1) enemy_air_threat_exact: 敌方 AIR 单位 + 我方任意武器 canAttackFlyingUnits
    air_enemy = any(
        (_mech_entry(str(e.get("type", ""))) or {}).get("movement_type") == "AIR"
        for e in enemies)
    if air_enemy:
        for ent, _u in combat_entries:
            if ent and ent.get("can_attack_air") is True:
                out["enemy_air_threat_exact"] = True
                break

    # 2) weapon_min_range_gap: limitingMinRange 数据存在且目标在死角内（缺失→无死角旧行为）
    for ent, u in combat_entries:
        if not ent:
            continue
        mr = ent.get("limiting_min_range")
        if isinstance(mr, (int, float)) and not isinstance(mr, bool) and mr > 0:
            d = _nearest(u)
            if d is not None and d < float(mr):
                out["weapon_min_range_gap"] = True
                break

    # 3) fixed_firing_caution: isFixedFiring 单位在 ENGAGE_RANGE（skills 参数）内
    engage = (profile_params or {}).get("ENGAGE_RANGE")
    if isinstance(engage, (int, float)) and not isinstance(engage, bool):
        for ent, u in combat_entries:
            if ent and ent.get("is_fixed_firing") is True:
                d = _nearest(u)
                if d is not None and d < float(engage):
                    out["fixed_firing_caution"] = True
                    break

    # 4) placeability_footprint: 当前菜单 placeBuilding 目标具已知 footprint 数据
    for acts in (menus or {}).values():
        if not isinstance(acts, list):
            continue
        for act in acts:
            if not isinstance(act, dict):
                continue
            if act.get("actionType") != "placeBuilding" \
                    and act.get("displayType") != "placeBuilding":
                continue
            btype = act.get("buildType")
            if not btype:
                aid = act.get("actionId") or ""
                btype = aid[2:] if isinstance(aid, str) and aid.startswith("b_") else aid
            ent = _mech_entry(btype) if btype else None
            if ent and (ent.get("construction_footprint") is not None
                        or ent.get("footprint") is not None):
                out["placeability_footprint"] = True
                break
        if out["placeability_footprint"]:
            break

    # 5) transport_unload_ok: 仅当数据显式为布尔 True（表达式/False/缺失→False）
    for u in ours:
        ent = _mech_entry(str(u.get("type", "")))
        if ent and ent.get("transport_can_unload") is True:
            out["transport_unload_ok"] = True
            break

    # 6) vision_coverage: 我方任一单位已知视野覆盖最近可见敌
    if enemies:
        for u in ours:
            ent = _mech_entry(str(u.get("type", "")))
            if not ent:
                continue
            fr = ent.get("fog_of_war_sight_range")
            if isinstance(fr, (int, float)) and not isinstance(fr, bool):
                d = _nearest(u)
                if d is not None and float(fr) >= d:
                    out["vision_coverage"] = True
                    break
    return out


# ---------------------------------------------------------------------------
# D4 机制路由数据开关与决策 atoms（ARCH-20261217-002 v1.0.1 §4.2 b/§4.3/§4.4）
# 决策参数/阈值唯一出处 = skills/_shared/unit_classes.md（_MECH_* 键）；本文件只做
# 读取/校验/供给：默认 off（缺失/非法 fail-visible audit mech_route_data_fallback）；
# B11_MECH_ROUTE_MODE=off|active 仅离线单次对比覆盖（同 D3 repair 模式先例）。
# P4 6 个诊断 atom 语义与命名不变；D4 新增 5 个诊断 atom 追加登记进 _MECH_ATOM_NAMES
# （只作诊断/复合，route.md 零引用），路由门控 atom mech_defense_air_branch 登记在
# _MECH_DECISION_ATOM_NAMES；全部进入 _route_atoms 返回字典（未注册 atom 仍按 RC-m1
# 判 unknown_atom，不静默 False）。_MECH_ENGAGE_RANGE_FACTOR 仅作新增诊断系数读取，
# 不改写 P4 fixed_firing_caution 语义。
# ---------------------------------------------------------------------------
_MECH_ROUTE_MODE_DEFAULT = "off"
_MECH_MIN_OWN_COVERAGE_DEFAULT = 0.5
_MECH_AA_MIN_ENEMY_AIR_DEFAULT = 1
_MECH_ENGAGE_RANGE_FACTOR_DEFAULT = 1.0
_MECH_DECISION_ATOM_NAMES = (
    "mech_route_enabled", "enemy_air_exact_present", "own_aa_exact_present",
    "own_mech_coverage_ok", "enemy_air_unanswered", "mech_defense_air_branch",
)
_MECH_ALL_ATOM_NAMES = tuple(dict.fromkeys(_MECH_ATOM_NAMES + _MECH_DECISION_ATOM_NAMES))


def _mech_param_float(unit_classes, key, lo, hi, default):
    """Read a float data key (missing/invalid -> audit + default). Returns (value, ok)."""
    raw = unit_classes.get(key)
    try:
        if raw is None or isinstance(raw, bool) or isinstance(raw, (list, tuple)):
            raise ValueError("bad_type")
        val = float(raw)
        if val != val or val in (float("inf"), float("-inf")):
            raise ValueError("not_finite")
        if lo is not None and val < lo:
            raise ValueError("below_min")
        if hi is not None and val > hi:
            raise ValueError("above_max")
        return val, True
    except (TypeError, ValueError):
        _audit({"note": "mech_route_data_fallback", "key": key,
                "requested": str(raw), "fallback": default})
        return default, False


def _mech_param_int(unit_classes, key, lo, default):
    """Read an integer data key (missing/invalid -> audit + default). Returns (value, ok)."""
    raw = unit_classes.get(key)
    try:
        if raw is None or isinstance(raw, bool) or isinstance(raw, (list, tuple)):
            raise ValueError("bad_type")
        s = str(raw).strip()
        val = int(s)
        if val < lo:
            raise ValueError("below_min")
        return val, True
    except (TypeError, ValueError):
        _audit({"note": "mech_route_data_fallback", "key": key,
                "requested": str(raw), "fallback": default})
        return default, False


def _mech_route_params(unit_classes):
    """Pure: unit_classes dict -> validated D4 mech route params (+fail-visible audit).
    缺失/非法键 → 默认值 + audit mech_route_data_fallback + data_status=fallback。"""
    uc = unit_classes if isinstance(unit_classes, dict) else {}
    status = "data"
    raw_mode = uc.get("_MECH_ROUTE_MODE")
    m = raw_mode.strip().lower() if isinstance(raw_mode, str) else ""
    if m in ("off", "active"):
        mode = m
    else:
        mode = _MECH_ROUTE_MODE_DEFAULT
        status = "fallback"
        _audit({"note": "mech_route_data_fallback", "key": "_MECH_ROUTE_MODE",
                "requested": str(raw_mode), "fallback": mode})
    cov, ok_cov = _mech_param_float(uc, "_MECH_MIN_OWN_COVERAGE", 0.0, 1.0,
                                    _MECH_MIN_OWN_COVERAGE_DEFAULT)
    aa, ok_aa = _mech_param_int(uc, "_MECH_AA_MIN_ENEMY_AIR", 1,
                                _MECH_AA_MIN_ENEMY_AIR_DEFAULT)
    fac, ok_fac = _mech_param_float(uc, "_MECH_ENGAGE_RANGE_FACTOR", 1e-6, None,
                                    _MECH_ENGAGE_RANGE_FACTOR_DEFAULT)
    if not (ok_cov and ok_aa and ok_fac):
        status = "fallback"
    return {
        "mode": mode,
        "min_own_coverage": cov,
        "aa_min_enemy_air": aa,
        "engage_range_factor": fac,
        "data_status": status,
    }


def _resolve_mech_route_mode(data_mode):
    """Startup mech route mode: env B11_MECH_ROUTE_MODE is an offline single-run
    comparison override only; unknown env value -> fail-visible audit + data value."""
    import os as _os
    dm = data_mode.strip().lower() if isinstance(data_mode, str) else ""
    if dm not in ("off", "active"):
        dm = _MECH_ROUTE_MODE_DEFAULT
    env = _os.environ.get("B11_MECH_ROUTE_MODE")
    if isinstance(env, str) and env.strip():
        em = env.strip().lower()
        if em in ("off", "active"):
            return em
        _audit({"note": "mech_route_data_fallback", "key": "B11_MECH_ROUTE_MODE",
                "requested": env, "fallback": dm})
    return dm


_MECH_ROUTE_PARAMS = _mech_route_params(_UNIT_CLASSES)
_MECH_ROUTE_DATA_MODE = _MECH_ROUTE_PARAMS["mode"]
_MECH_ROUTE_DATA_STATUS = _MECH_ROUTE_PARAMS["data_status"]
_MECH_MIN_OWN_COVERAGE = float(_MECH_ROUTE_PARAMS["min_own_coverage"])
_MECH_AA_MIN_ENEMY_AIR = int(_MECH_ROUTE_PARAMS["aa_min_enemy_air"])
_MECH_ENGAGE_RANGE_FACTOR = float(_MECH_ROUTE_PARAMS["engage_range_factor"])
_MECH_ROUTE_MODE = _resolve_mech_route_mode(_MECH_ROUTE_DATA_MODE)
_MECH_ROUTE_MODE_ACTIVE = (_MECH_ROUTE_MODE == "active")


def set_mech_route_active(active: bool) -> bool:
    """Offline runtime toggle (selfcheck/eval) for mode off/active comparison.
    Does not touch skills data; returns previous value; caller restores in finally."""
    global _MECH_ROUTE_MODE_ACTIVE
    prev = bool(_MECH_ROUTE_MODE_ACTIVE)
    _MECH_ROUTE_MODE_ACTIVE = bool(active)
    return prev


def mech_route_status() -> dict:
    """Read-only snapshot of D4 mech route data/runtime state (selfcheck/eval forensics)."""
    return {
        "mode_data": _MECH_ROUTE_DATA_MODE,
        "mode_startup": _MECH_ROUTE_MODE,
        "active": bool(_MECH_ROUTE_MODE_ACTIVE),
        "data_status": _MECH_ROUTE_DATA_STATUS,
        "min_own_coverage": float(_MECH_MIN_OWN_COVERAGE),
        "aa_min_enemy_air": int(_MECH_AA_MIN_ENEMY_AIR),
        "engage_range_factor": float(_MECH_ENGAGE_RANGE_FACTOR),
    }


def _mech_decision_atoms(ours, enemies) -> dict:
    """D4 机制决策 atoms + facts 计数（只读供给；mode off / 表 missing 时门控恒 False）。
    pedia-only/未映射类型不计入 known（不把未知当'无对空'），coverage 门控抑制误判。"""
    st = _MECH_STATE or {}
    table_ok = st.get("mech_table") in ("ok", "partial")
    atoms = {name: False for name in _MECH_DECISION_ATOM_NAMES}
    stats = {"own_units_n": 0, "own_known_n": 0, "own_coverage_ratio": 0.0,
             "enemy_units_n": 0, "enemy_known_n": 0,
             "enemy_air_n": 0, "own_aa_n": 0, "enemy_unknown_ratio": 0.0}
    if not table_ok:
        return {"atoms": atoms, "stats": stats}
    own_list = [u for u in (ours or []) if isinstance(u, dict)]
    enemy_list = [e for e in (enemies or []) if isinstance(e, dict)]
    own_n = len(own_list)
    known_n = 0
    aa_n = 0
    for u in own_list:
        ent = _mech_entry(str(u.get("type", "")))
        if not ent:
            continue
        if ent.get("movement_type") is not None:
            known_n += 1
        if ent.get("can_attack_air") is True:
            aa_n += 1
    air_n = 0
    enemy_unknown = 0
    for e in enemy_list:
        ent = _mech_entry(str(e.get("type", "")))
        if not ent:
            enemy_unknown += 1
            continue
        if ent.get("movement_type") == "AIR":
            air_n += 1
    ratio = (float(known_n) / float(own_n)) if own_n else 0.0
    enemy_unknown_ratio = (float(enemy_unknown) / float(len(enemy_list))
                           if enemy_list else 0.0)
    enemy_air_present = air_n >= int(_MECH_AA_MIN_ENEMY_AIR)
    own_aa_present = aa_n >= 1
    coverage_ok = bool(own_n) and ratio >= float(_MECH_MIN_OWN_COVERAGE)
    unanswered = enemy_air_present and (not own_aa_present) and coverage_ok
    enabled = bool(_MECH_ROUTE_MODE_ACTIVE) and table_ok
    atoms["mech_route_enabled"] = enabled
    atoms["enemy_air_exact_present"] = enemy_air_present
    atoms["own_aa_exact_present"] = own_aa_present
    atoms["own_mech_coverage_ok"] = coverage_ok
    atoms["enemy_air_unanswered"] = unanswered
    atoms["mech_defense_air_branch"] = bool(enabled and unanswered)
    stats.update({
        "own_units_n": own_n,
        "own_known_n": known_n,
        "own_coverage_ratio": ratio,
        "enemy_units_n": len(enemy_list),
        "enemy_known_n": len(enemy_list) - enemy_unknown,
        "enemy_air_n": air_n,
        "own_aa_n": aa_n,
        "enemy_unknown_ratio": enemy_unknown_ratio,
    })
    return {"atoms": atoms, "stats": stats}


def _is_structure(u: dict) -> bool:
    return any(m in str(u.get("type", "")) for m in _BUILDING_MARKS)


def _dist(u: dict, e: dict) -> float:
    try:
        return ((float(u["x"]) - float(e["x"])) ** 2
                + (float(u["y"]) - float(e["y"])) ** 2) ** 0.5
    except (TypeError, ValueError, KeyError):
        return 1e9


def _busy(u: dict) -> bool:
    return bool(u.get("waypoints") or u.get("tasks"))


def read_credits(observe: dict[str, Any]) -> float:
    """Real credit balance from the SDK observe (never raises, returns 0.0 on
    any malformed input).

    Wire truth (W8P-SKILL-20261209-01 forensics, public.jsonl GET /v1/observe
    rows): the engine nests credits under ``observe["resources"]["credits"]``.
    The top-level ``credits`` / ``money`` keys do not exist on the wire —
    reading them (the pre-fix behaviour, strategy.py:1060 / prompt.py:445)
    silently yielded 0.0 every cycle, which starved P5/P6/P7 of the ladder
    (router_starved 34×, frames 18503-224910) even at 190k credits.

    Fallback order kept for backward compatibility with the W3/H1 offline
    harness (mk_observe/to_observe feed top-level credits): resources.credits
    → top-level credits → top-level money → 0.0.
    """
    res = observe.get("resources")
    if isinstance(res, dict):
        v = res.get("credits")
        if v is not None:
            try:
                return float(v)
            except (TypeError, ValueError):
                pass
    for key in ("credits", "money"):
        v = observe.get(key)
        if v is not None:
            try:
                return float(v)
            except (TypeError, ValueError):
                continue
    return 0.0


# ── loaded params（ARCH-20261211-001 v1.1.0 §3-5/§3-6 + RC-M1 方案 A + R3 人类裁决）──
# 唯一权威出处 = skills/profiles/defaults.md → profiles/<mode>.md 两层覆盖。
# 按键类别分流兜底（RC-m3③/R3 方案 A，人类批准 2026-12-11）：
#   策略数值类（15 路由阈值 + 4 经济层参数）：无代码兜底——缺键/非法 → audit
#     profile_load_failed（含缺键明细）+ 消费点 fail-visible（该 RouteDecl 本周期不出候选
#     / fold 机制暂停并高亮），绝不静默用旧值。
#   协议参数类（produce 豁免 5 参数）：D-USER-20261211-SKILLUNBLOCK——豁免 gate
#     及其参数整体删除（.py 重试决策撤除；重试节奏规则在
#     skills/40_production/produce_retry.md），本类别不再存在。
_STRATEGY_PARAM_KEYS = (
    "ENGAGE_RANGE", "FIRST_ATTACK_DEADLINE_PROGRESS", "DEFENSE_RADIUS",
    "EXPAND_MIN", "PRODUCE_MIN", "TECH_MIN", "FORCE_SPEND_LIMIT",
    "RETREAT_HP_RATIO", "REPAIR_HP_RATIO", "EMERGENCY_HP_RATIO",
    "EMERGENCY_ENEMY_DIST", "RECON_GAP_FRAMES", "CIRCLE_RADIUS",
    "EFFECT_WINDOW_FRAMES", "REPAIR_COOLDOWN_FRAMES",
    "UNFINISHED_STALL_FRAMES", "SPOT_ENEMY_EXCLUSION_PX",
    "SPOT_LOSS_EXCLUDE_FRAMES", "BUILD_WAIT_MAX_FRAMES",
)
# D-USER-20261211-SKILLUNBLOCK：原协议参数键元组（produce 豁免 5 参数）
# 随 gate 删除一并移除。
_PARAMS_CACHE = {"sig": None, "params": None}
# 测试/运维显式覆盖钩子（最高优先级，非决策数据；C17/C21e 参数化断言用）。
_PARAMS_OVERRIDE: dict = {}


def _parse_md_kv(path: str) -> dict:
    out: dict = {}
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line or line.startswith("#") or ":" not in line:
                continue
            key, _, val = line.partition(":")
            key, val = key.strip(), val.strip()
            if not key or not val:
                continue
            try:
                out[key] = float(val)
            except ValueError:
                pass
    return out


def load_params(mode: str | None = None) -> dict:
    """defaults.md → <mode>.md 两层覆盖（loader 纪律：绝不 raise；缺键 audit 明细）。"""
    import os as _os
    import config as _config
    mode = (mode or _config.GAME_MODE or "duel").lower()
    params: dict = {}
    dpath = _os.path.join(_config.SKILLS_DIR, "profiles", "defaults.md")
    mpath = _os.path.join(_config.SKILLS_DIR, "profiles", f"{mode}.md")
    if not _os.path.isfile(dpath):
        _audit({"note": "profile_load_failed", "source": "profiles/defaults.md",
                "reason": "file_missing"})
    else:
        params.update(_parse_md_kv(dpath))
        if _os.path.isfile(mpath):
            for k, v in _parse_md_kv(mpath).items():
                if k in params:
                    params[k] = v
    # D-USER-20261211-SKILLUNBLOCK：原协议参数类 config 兜底循环随 gate 删除。
    # 策略数值类：缺键 → audit 明细（消费点 fail-visible，无静默兜底）。
    missing = [k for k in _STRATEGY_PARAM_KEYS if k not in params]
    if missing:
        _audit({"note": "profile_load_failed", "missing_keys": missing,
                "param_class": "strategy", "handling": "fail_visible"})
    params.update(_PARAMS_OVERRIDE)
    return params


def _params(mode: str | None = None) -> dict:
    """Mtime-keyed cached params（defaults.md/<mode>.md 改值即生效，C21e）。"""
    import os as _os
    import config as _config
    md = (mode or _config.GAME_MODE or "duel").lower()
    dpath = _os.path.join(_config.SKILLS_DIR, "profiles", "defaults.md")
    mpath = _os.path.join(_config.SKILLS_DIR, "profiles", f"{md}.md")
    try:
        sig = (_config.SKILLS_DIR, md,
               _os.path.getmtime(dpath) if _os.path.exists(dpath) else None,
               _os.path.getmtime(mpath) if _os.path.exists(mpath) else None,
               tuple(sorted(_PARAMS_OVERRIDE.items())))
    except OSError:
        sig = (_config.SKILLS_DIR, md, None, None, tuple(sorted(_PARAMS_OVERRIDE.items())))
    if _PARAMS_CACHE["sig"] != sig:
        _PARAMS_CACHE["sig"] = sig
        _PARAMS_CACHE["params"] = load_params(md)
    return _PARAMS_CACHE["params"]


def load_profile(mode: str | None = None) -> dict[str, float]:
    """Load route thresholds: skills/profiles/defaults.md overlaid by <mode>.md.

    ARCH-20261211-001 v1.1.0 RC-M1 方案 A：全部阈值读 loaded params（两层覆盖链）；
    旧 config.SKILL_ROUTE_DEFAULTS 直读已撤（策略数值类无代码兜底，R3 裁决）。
    Profile files are read-only resources under config.SKILLS_DIR; missing keys
    are audited (profile_load_failed with key detail) and consumers fail
    visible — never raise (loader discipline §11-W1).
    """
    return dict(_params(mode))


# ---------------------------------------------------------------------------
# H3 (AUDIT-20261221-001 P1-1): per-daemon decision bucket
# ---------------------------------------------------------------------------
class DaemonLedger(dict):
    """dict view: shared observation facts + isolated per-daemon decision state.

    Decision keys (current_skill / skill_hold_cycles / step_no / latch / shadow)
    live in base["_daemon_buckets"][bucket]; all other keys forward to the shared
    base ledger. Two daemons therefore never overwrite each other's
    current_skill / hysteresis counter / latch (H3 root cause).
    """

    BUCKET_KEYS = ("current_skill", "skill_hold_cycles", "step_no",
                   "updated_wall", "_shadow_cycle", "_shadow_llm",
                   "_skill_latch", "_atom_latch", "_fallback_cycles")

    def __init__(self, base: dict, bucket: str):
        super().__init__()
        self._base = base
        self.bucket = str(bucket)

    def _bucket(self) -> dict:
        buckets = self._base.get("_daemon_buckets")
        if not isinstance(buckets, dict):
            buckets = {}
            self._base["_daemon_buckets"] = buckets
        b = buckets.get(self.bucket)
        if not isinstance(b, dict):
            b = {"current_skill": None, "skill_hold_cycles": 0, "step_no": 0}
            buckets[self.bucket] = b
        return b

    def get(self, key, default=None):
        if key in self.BUCKET_KEYS:
            return self._bucket().get(key, default)
        return self._base.get(key, default)

    def __getitem__(self, key):
        if key in self.BUCKET_KEYS:
            return self._bucket()[key]
        return self._base[key]

    def __setitem__(self, key, value):
        if key in self.BUCKET_KEYS:
            self._bucket()[key] = value
        else:
            self._base[key] = value

    def __contains__(self, key):
        if key in self.BUCKET_KEYS:
            return key in self._bucket()
        return key in self._base

    def setdefault(self, key, default=None):
        if key in self.BUCKET_KEYS:
            return self._bucket().setdefault(key, default)
        return self._base.setdefault(key, default)

    def pop(self, key, *args):
        if key in self.BUCKET_KEYS:
            return self._bucket().pop(key, *args)
        return self._base.pop(key, *args)

    def update(self, *args, **kwargs):
        for k, v in dict(*args, **kwargs).items():
            self[k] = v


def daemon_ledger(base: dict, daemon_id: str) -> "DaemonLedger":
    """Return the per-daemon view over the shared ledger (H3/P1-1)."""
    return DaemonLedger(base, daemon_id)


def latest_daemon_skill(ledger: dict) -> str | None:
    """Most recently selected skill across daemon buckets (telemetry only)."""
    buckets = ledger.get("_daemon_buckets") if isinstance(ledger, dict) else None
    if not isinstance(buckets, dict) or not buckets:
        return ledger.get("current_skill") if isinstance(ledger, dict) else None
    best = None
    for b in buckets.values():
        if not isinstance(b, dict) or not b.get("current_skill"):
            continue
        if best is None or float(b.get("updated_wall") or 0) >= float(best.get("updated_wall") or 0):
            best = b
    return best.get("current_skill") if best else None


def new_ledger() -> dict:
    """Skill ledger (§8.1). Created in main() and passed by reference (§6.2
    closure discipline — no module-level mutable state)."""
    return {
        "current_skill": None,          # last selected skill id
        "step_no": 0,                   # progressive-operation step counter
        "last_receipts": [],            # cap 3: recent engine receipts
        # D-USER-20261211-SKILLUNBLOCK：以下两键降级为纯事实数据（no-effect /
        # 404 冷却事实登记），.py 侧零消费（原 damaged[] 过滤已撤除）；
        # "是否回避/重试"的判断规则在 skills/80_logistics/no_effect_feedback.md。
        "cooldowns": {},                # target_id -> until_frame（事实登记，无消费）
        "no_effect_blacklist": set(),   # this-game "accepted but no effect" 事实集（无消费）
        "actor_last_intent": {},        # actor_key -> {kind, frame, effect}
        # --- implementation additions (documented deviations, same structure) ---
        "skill_hold_cycles": 0,         # §13 hysteresis counter
        "cycle_no": 0,
        "zero_candidate_streak": 0,     # §7.3 fallback circuit breaker
        "fallback_strikes": 0,
        "no_select_skill_count": 0,
        "out_of_scope_count": 0,
        "pending_effects": [],          # repair/attack effect tracking rows
        "unit_hp_cache": {},            # unit_id -> (hp, maxHp, frame) from observe
        # G11 evidence-only: enemy_id -> (hp, maxHp, frame) from observe.visibleEnemies
        # (read-only metadata for attack evidence target_hp; no decision path reads it)
        "visible_enemy_hp_cache": {},
        "unit_dead": set(),             # unit ids observed dead/missing after being seen
        "first_attack_seen": False,
        # OP2 produce 豁免 watch（ARCH-20261210-002 v1.2.1 §6）：
        # factory_id -> {last_progress_frame, last_exempt_wall_ts,
        #                last_exempt_frame, exempt_count}
        "produce_watch": {},
        # 经济层收入速率 ring（ARCH-20261210-003 §4.1-③）：
        # list[(frame, credits)]，cap 64 点 / 2×ECON_BOARD_INCOME_WINDOW_FRAMES；
        # 缺键时 ledger_observe fold 侧 setdefault 自愈创建（热载旧结构兼容）。
        "credits_ring": [],
        # ── v1.1.0 经济返工新增键（ARCH-20261210-003 v1.1.0 §4.4~§4.8/§6 契约）──
        # 烂尾检测（§4.4-②）：unit_id -> {type, complete, frame=末次进度变化帧}
        "unfinished_builds": {},
        # 烂尾清单（§4.4-②）：unit_id -> {type, point, complete, stalled_since,
        # resume_attempts}（REQ-3/F-ARCH-3：续建尝试计数随 translate 侧累加）
        "stalled_builds": {},
        # 死建筑降级（§4.4-③ 409/N 次无果）：unit_id list，本局忽略该建筑
        "dead_buildings": [],
        # builder 折损信号（§4.6-②）：unit_id -> (x, y) 末位缓存
        "builder_pos_cache": {},
        # 折损矿点（§4.6-②）："x,y" -> {"count": n, "until": frame}，TTL 软排除
        "spot_loss": {},
        # B15 等待数据源（REQ-2/F-ARCH-2 钉死）：spot_key -> {frame, actor, settled}；
        # 3000=EFFECT_WINDOW 效果结算窗（no_effect→黑名单），6000=BUILD_WAIT_MAX_FRAMES
        # 板建议切换（本键年龄，不随结算清零）——两窗口独立。
        "build_wait_since": {},
        # rule_router 每周期刷新的金属矿点全集（fold 折损判定用，无 world_map 依赖）
        "known_spots": [],
        # 审计事件环（note 形行，cap 16）：build_stalled / build_resumed /
        # build_no_effect / builder_loss_spot / build_dead_downgrade。
        # DEV NOTE（实现偏差 D1）：audit 写入点唯一在 agent.py 闭包内，超出
        # A1/A2 批准范围 → 事件落 ledger 而非 audit 流（离线取证脚本可读，
        # 不改 telemetry schema / evidence 事件名，四角对账不受影响）。
        "econ_events": [],
        # M-30 produce 效果对账环（ARCH-20261211-001 §7-1，独立 cap 32）：
        # {note:"produce_effect_aud", frame, actor, queue_len, credits, producing,
        #  idle_frames}——四列对账（提交 vs 扣费 vs 队列变化 vs 新单位）取证数据源。
        "produce_effect_aud": [],
    }


def ledger_note_receipt(ledger: dict, intent_id: str, kind: str, actor: str,
                        http_status: int, effect: str, frame: int,
                        target_id: str | None = None) -> None:
    """Append an engine receipt to the ledger (§8.1 last_receipts, cap 3).

    effect ∈ confirmed | pending | no_effect | rejected.  404 on a target
    action puts the target on cooldown (§6.1 failure feedback).
    """
    import config as _config
    ledger["last_receipts"].append({
        "intent_id": intent_id, "kind": kind, "actor": actor,
        "httpStatus": http_status, "effect": effect,
    })
    del ledger["last_receipts"][:-3]
    ledger["actor_last_intent"][actor] = {"kind": kind, "frame": frame, "effect": effect}
    if http_status == 404 and target_id:
        # 读点切换（RC-M1 方案 A）：REPAIR_COOLDOWN_FRAMES 改读 loaded params；
        # 缺键 → fail-visible（冷却不登记 + audit 高亮），无静默兜底（R3 裁决）。
        _cd = _params().get("REPAIR_COOLDOWN_FRAMES")
        if _cd is None:
            _audit({"note": "profile_load_failed", "missing_key": "REPAIR_COOLDOWN_FRAMES",
                    "site": "ledger_note_receipt.cooldown"})
        else:
            ledger["cooldowns"][str(target_id)] = frame + _cd


def ledger_observe(ledger: dict, observation: dict, frame: int,
                   player_id: str | None = None) -> None:
    """Fold an observe snapshot into the ledger (main loop, §8.2).

    Updates unit_hp_cache / unit_dead and settles pending_effects:
    HP recovery → confirmed; no recovery after EFFECT_WINDOW_FRAMES → no_effect
    blacklist (§8.3 repair antidote / F-01 closure).
    """
    import config as _config
    seen: set[str] = set()
    for u in observation.get("ownedUnits", []):
        if player_id and u.get("playerId") != player_id:
            continue
        uid = str(u.get("id", ""))
        if not uid:
            continue
        seen.add(uid)
        hp = u.get("hp")
        if isinstance(hp, (int, float)):
            ledger["unit_hp_cache"][uid] = (float(hp), float(u.get("maxHp") or hp), frame)
        seen.add(uid)
    # units that disappeared from ownedUnits after having been seen = dead
    # (§9.1 target_missing_reason="dead" evidence)
    for uid in [k for k in ledger["unit_hp_cache"] if k not in seen]:
        ledger["unit_dead"].add(uid)
        del ledger["unit_hp_cache"][uid]
    # G11 evidence-only: cache last-seen visible enemy HP so attack evidence rows
    # carry target_hp/target_hp_max instead of always null (read-only metadata;
    # not used by any decision/validation path and does not touch unit_hp_cache).
    _ehc = ledger.setdefault("visible_enemy_hp_cache", {})
    for _e in observation.get("visibleEnemies", []) or []:
        if not isinstance(_e, dict):
            continue
        _eid = str(_e.get("id", ""))
        _ehp = _e.get("hp")
        if _eid and isinstance(_ehp, (int, float)):
            _ehc[_eid] = (float(_ehp), float(_e.get("maxHp") or _ehp), frame)
    # settle pending effects
    # 读点切换（RC-M1）：EFFECT_WINDOW_FRAMES 改读 loaded params；缺键 → 结算暂停
    # （window=inf，pending 保守保持 + audit 高亮），绝不误判 no_effect（fail-visible）。
    window = _params().get("EFFECT_WINDOW_FRAMES")
    if window is None:
        _audit({"note": "profile_load_failed", "missing_key": "EFFECT_WINDOW_FRAMES",
                "site": "ledger_observe.effect_window"})
        window = float("inf")
    still_pending = []
    for row in ledger.get("pending_effects", []):
        target = row["target_id"]
        # ── build 效果核验（§4.8-① 配套，v1.1.0）：target=合成坐标键 "spot:(x,y)"，
        # 核验口径 = 目标点 40px 内建筑 built/complete 差分 + 新 extractor 出现
        # （HP 差分对 build 无意义——目标多为空地）。非坐标形键（防御）→ HP 路径兜底。
        if row.get("kind") == "build" and str(target).startswith("spot:("):
            _pt = _parse_spot_key(str(target))
            if _pt is None:
                # 键不可解析 → 按窗口超时判 no_effect（fail-soft，同 repair 语义）
                if frame - row["frame_at_submit"] > window:
                    row["effect"] = "no_effect"
                    ledger["no_effect_blacklist"].add(str(target))
                    ledger_note_receipt(ledger, row["intent_id"], row["kind"],
                                        row["actor"], 200, "no_effect", frame, target)
                    continue
                still_pending.append(row)
                continue
            # baseline 懒初始化（首个 fold 见到时记录基线：目标点 40px 内结构/矿机 complete）
            if "baseline" not in row:
                row["baseline"] = _buildings_near(ledger, observation, player_id,
                                                  _pt[0], _pt[1], 40.0, frame)
            base = row["baseline"]
            progressed = _build_progressed(ledger, observation, player_id,
                                           _pt[0], _pt[1], 40.0, base)
            if progressed:
                row["effect"] = "confirmed"
                # 有进展 → build_wait 条目删除（B15 年龄归零，等待新一轮受理）
                try:
                    (ledger.setdefault("build_wait_since", {})).pop(str(target), None)
                except Exception:
                    pass
                ledger_note_receipt(ledger, row["intent_id"], row["kind"],
                                    row["actor"], 200, "confirmed", frame, target)
                continue
            if frame - row["frame_at_submit"] > window:
                row["effect"] = "no_effect"
                ledger["no_effect_blacklist"].add(str(target))
                # settled=True：条目保留（B15 年龄继续增长 → >6000 切改道文案），
                # 仅在确认进展或新受理覆盖时清除（REQ-2：6000 窗口不随结算清零）
                try:
                    _w = ledger.setdefault("build_wait_since", {})
                    if str(target) in _w and isinstance(_w[str(target)], dict):
                        _w[str(target)]["settled"] = True
                except Exception:
                    pass
                try:
                    _ev = ledger.setdefault("econ_events", [])
                    _ev.append({"note": "build_no_effect", "target": str(target),
                                "frame": frame})
                    del _ev[:-16]
                except Exception:
                    pass
                ledger_note_receipt(ledger, row["intent_id"], row["kind"],
                                    row["actor"], 200, "no_effect", frame, target)
                continue
            still_pending.append(row)
            continue
        snap = ledger["unit_hp_cache"].get(target)
        if snap is not None:
            hp_now = snap[0]
            if hp_now > row["hp_at_submit"] + 1e-6:
                row["effect"] = "confirmed"
                ledger_note_receipt(ledger, row["intent_id"], row["kind"],
                                    row["actor"], 200, "confirmed", frame, target)
                continue
        if frame - row["frame_at_submit"] > window:
            row["effect"] = "no_effect"
            ledger["no_effect_blacklist"].add(str(target))
            ledger_note_receipt(ledger, row["intent_id"], row["kind"],
                                row["actor"], 200, "no_effect", frame, target)
            continue
        still_pending.append(row)
    ledger["pending_effects"] = still_pending

    # OP2 produce_watch fold（ARCH-20261210-002 v1.2.1 §4.3，帧基准 F-REV-1）：
    # 三查 idle（productionQueue + waypoints + tasks，F-REV-4 保守并集）。
    # 三查任一非空 → last_progress_frame 刷新为当帧（生产有进展，豁免资格
    # 复位——produce 版"回执核验"）；三查全空 → 不写（连续空闲帧数自然增长）；
    # productionQueue 字段缺失/类型异常 → 按"有进展"处理（保守，宁可少豁免）。
    # 工厂域 = landFactory/airFactory/seaFactory/commandCenter（与
    # _translate_train 允许的 actor 域一致）。
    pw = ledger.setdefault("produce_watch", {})
    for u in observation.get("ownedUnits", []):
        if player_id and u.get("playerId") != player_id:
            continue
        utype = str(u.get("type", ""))
        if not (utype == "commandCenter"
                or any(f in utype for f in _FACTORY_TYPES)):
            continue
        uid = str(u.get("id", ""))
        if not uid:
            continue
        watch = pw.setdefault(uid, {
            "last_progress_frame": frame,   # 首见=当帧：从首次观察起算满阈值
            "last_exempt_wall_ts": None,
            "last_exempt_frame": None,
            "exempt_count": 0,
        })
        q = u.get("productionQueue")
        progressing = (
            bool(u.get("waypoints")) or bool(u.get("tasks"))
            or (not isinstance(q, (list, tuple))) or bool(q)
        )
        if progressing:
            watch["last_progress_frame"] = frame
        # ── M-30 取证埋点（F-REV3-2 → op2r6；ARCH-20261211-001 §7-1）：produce 效果
        # 对账环（独立 ring cap 32，非 econ_events cap 16）：帧级 productionQueue 长度
        # 差分 + credits 端点 + 三查 producing + 连续空闲帧。纯观测写 ledger，零 gate/
        # 零节流/零 evidence schema 变更（观测非拦截声明 §7-1-4）。
        try:
            _pa = ledger.setdefault("produce_effect_aud", [])
            _q30 = u.get("productionQueue")
            _pa.append({"note": "produce_effect_aud", "frame": frame, "actor": uid,
                        "queue_len": len(_q30) if isinstance(_q30, (list, tuple)) else None,
                        "credits": read_credits(observation),
                        "producing": bool(progressing),
                        "idle_frames": max(0, int(frame - watch["last_progress_frame"]))})
            del _pa[:-32]
        except Exception:
            pass

    # 经济层 credits ring（ARCH-20261210-003 §4.1-③）：每 fold 记录
    # (frame, credits)，裁剪保留 frame >= now − 2×ECON_BOARD_INCOME_WINDOW_FRAMES
    # 且上限 64 点（防膨胀）。纯内存，无 I/O，异常吞掉（fold 纪律同 §11-W1）。
    # 收入速率消费端 = income_rate()（经济板 30s 差分口径，prompt.py 渲染）。
    try:
        _ring = ledger.setdefault("credits_ring", [])
        _ring.append((float(frame), float(read_credits(observation))))
        _cut = float(frame) - 2.0 * float(_config.ECON_BOARD_INCOME_WINDOW_FRAMES)
        while _ring and (len(_ring) > 64 or _ring[0][0] < _cut):
            _ring.pop(0)
    except Exception:
        pass

    # ── 烂尾检测（v1.1.0 §4.4-②）：0<complete<1 我方建筑逐个跟踪，complete 差分
    # 非零 → 刷新末次变化帧；now−frame > UNFINISHED_STALL_FRAMES → stalled_builds
    # 登记（幂等，build_stalled 一次）；恢复差分 → 移出 + build_resumed；
    # resume_attempts ≥ N 次无果 → dead_buildings 降级（REQ-3/F-ARCH-3）。
    # 旧 ledger 结构缺键自愈创建；异常吞掉不上抛（fold 纪律同 §11-W1）。
    try:
        _uf = ledger.setdefault("unfinished_builds", {})
        _st = ledger.setdefault("stalled_builds", {})
        _dead = ledger.setdefault("dead_buildings", [])
        _ev = ledger.setdefault("econ_events", [])
        _stall_n = _params().get("UNFINISHED_STALL_FRAMES")
        if _stall_n is None:
            # 读点切换（RC-M1）：缺键 → fail-visible（烂尾检测暂停 + audit 高亮）。
            _audit({"note": "profile_load_failed", "missing_key": "UNFINISHED_STALL_FRAMES",
                    "site": "ledger_observe.unfinished_stall"})
            _stall_n = float("inf")
        _seen_inprog = set()
        for u in observation.get("ownedUnits", []):
            if player_id and u.get("playerId") != player_id:
                continue
            comp = u.get("complete")
            if not isinstance(comp, (int, float)) or isinstance(comp, bool):
                continue
            comp = float(comp)
            if not (0.0 < comp < 1.0):
                continue
            uid = str(u.get("id", ""))
            if not uid:
                continue
            _seen_inprog.add(uid)
            rec = _uf.get(uid)
            if rec is None:
                rec = {"type": str(u.get("type", "")), "complete": comp, "frame": frame}
                _uf[uid] = rec
            elif abs(comp - float(rec.get("complete", comp))) > 1e-6:
                rec["complete"] = comp
                rec["frame"] = frame
                if uid in _st:
                    # 续建生效：移出 stalled（§4.4-② build_resumed）
                    _st.pop(uid, None)
                    _ev.append({"note": "build_resumed", "unit_id": uid, "frame": frame})
            if uid in _st:
                _st[uid]["complete"] = comp
            elif float(frame) - float(rec.get("frame", frame)) > _stall_n:
                _st[uid] = {"type": str(u.get("type", "")),
                            "point": {"x": u.get("x"), "y": u.get("y")},
                            "complete": comp, "stalled_since": frame,
                            "resume_attempts": 0}
                _ev.append({"note": "build_stalled", "unit_id": uid, "frame": frame})
                del _ev[:-16]
        # 建成（complete≥1，owned() 口径恢复）或消失（阵亡/拆毁）→ 退出跟踪
        for uid in [k for k in list(_uf.keys()) if k not in _seen_inprog]:
            _uf.pop(uid, None)
            _st.pop(uid, None)
        # N 次续建无果 → 死建筑降级（§4.4-③ 第四态收敛路径之一）
        for uid, srec in list(_st.items()):
            if (uid not in _dead
                    and int(srec.get("resume_attempts", 0)) >= _RESUME_ATTEMPTS_TO_DEAD):
                _dead.append(uid)
                _ev.append({"note": "build_dead_downgrade", "unit_id": uid,
                            "attempts": int(srec.get("resume_attempts", 0)),
                            "frame": frame})
                del _ev[:-16]
    except Exception:
        pass

    # ── builder 折损信号（v1.1.0 §4.6-②）：builder 集合缩员 → 缓存末位距矿点
    # < SPOT_ENEMY_EXCLUSION_PX → 该矿折损计数+1，登记 spot_loss（TTL=
    # SPOT_LOSS_EXCLUDE_FRAMES 自动解禁，防永久拉黑 B37）。矿点全集来自
    # rule_router 每周期刷新的 ledger["known_spots"]（fold 无 world_map 依赖）。
    try:
        _bpos = ledger.setdefault("builder_pos_cache", {})
        _loss = ledger.setdefault("spot_loss", {})
        _known = ledger.get("known_spots") or []
        _cur_b = {}
        for u in observation.get("ownedUnits", []):
            if player_id and u.get("playerId") != player_id:
                continue
            if str(u.get("type", "")) != "builder" or u.get("x") is None:
                continue
            _cur_b[str(u.get("id", ""))] = (float(u.get("x")), float(u.get("y")))
        if _known:
            # 读点切换（RC-M1）：SPOT_* 两键改读 loaded params；缺键 → 本块暂停 + audit。
            _x_px = _params().get("SPOT_ENEMY_EXCLUSION_PX")
            _ttl = _params().get("SPOT_LOSS_EXCLUDE_FRAMES")
            if _x_px is None or _ttl is None:
                _audit({"note": "profile_load_failed",
                        "missing_keys": [k for k, v in
                                         (("SPOT_ENEMY_EXCLUSION_PX", _x_px),
                                          ("SPOT_LOSS_EXCLUDE_FRAMES", _ttl)) if v is None],
                        "site": "ledger_observe.spot_loss"})
                _x_px = None
        if _known and _x_px is not None:
            for uid, (bx, by) in _bpos.items():
                if uid in _cur_b:
                    continue
                for (sx, sy) in _known:
                    try:
                        d = ((bx - float(sx)) ** 2 + (by - float(sy)) ** 2) ** 0.5
                    except (TypeError, ValueError):
                        continue
                    if d < _x_px:
                        key = f"{float(sx):.0f},{float(sy):.0f}"
                        e = _loss.setdefault(key, {"count": 0, "until": 0.0})
                        e["count"] = int(e.get("count", 0)) + 1
                        e["until"] = float(frame) + _ttl
                        _ev2 = ledger.setdefault("econ_events", [])
                        _ev2.append({"note": "builder_loss_spot", "builder": uid,
                                     "spot": key, "dist_px": round(d, 1),
                                     "frame": frame})
                        del _ev2[:-16]
        _bpos.clear()
        _bpos.update(_cur_b)
    except Exception:
        pass

    # ── build_wait 条目维护（REQ-2）：cap 8 条，溢出时先删最老 settled，再删最老。
    # settled 条目不按年龄删除（B15 改道文案需持续在场，直至进展/新受理覆盖）。
    try:
        _w = ledger.setdefault("build_wait_since", {})
        if len(_w) > 8:
            _items = sorted(_w.items(), key=lambda kv: float(
                (kv[1] or {}).get("frame", 0) or 0))
            _settled = [k for k, v in _items if isinstance(v, dict) and v.get("settled")]
            for k in (_settled[:1] or [_items[0][0]]):
                _w.pop(k, None)
            while len(_w) > 8:
                _w.pop(sorted(_w.items(), key=lambda kv: float(
                    (kv[1] or {}).get("frame", 0) or 0))[0][0], None)
    except Exception:
        pass

    # ── 审计环排空（ARCH-20261211-001 §3-6/RC-m1）：本周期累积的 route_data_invalid /
    # profile_load_failed / skill_id_alias_used / skill_load_failed 事件入 ledger
    # econ_events（cap 16 既有纪律；离线取证可读，DEV NOTE D1 纪律同款）。
    try:
        _ev = ledger.setdefault("econ_events", [])
        while _ROUTE_AUDIT:
            _ev.append(_ROUTE_AUDIT.pop(0))
        del _ev[:-16]
    except Exception:
        pass


# W7 基准帧率（config.REPAIR_COOLDOWN_FRAMES 注释口径一致：30s @374.9fps）。
_ECON_FPS = 374.9


def income_rate(ledger: dict) -> float | None:
    """经济板收入速率（ARCH-20261210-003 §4.1-③）。

    credits_ring 两端点差分 → credits/s：`(c1 − c0) / (f1 − f0) × 374.9`。
    ring 不足 2 点 / Δframe≤0 / 字段类型异常 → None（fail-soft，渲染侧
    显示 '?'，不抛异常）。credits 单调时差分值≈净积累（收入-投放差代理，
    与 OP-E5 裁量指标同源）。纯内存只读。
    """
    try:
        ring = (ledger or {}).get("credits_ring") or []
        if len(ring) < 2:
            return None
        f0, c0 = ring[0]
        f1, c1 = ring[-1]
        if not all(isinstance(v, (int, float)) and not isinstance(v, bool)
                   for v in (f0, c0, f1, c1)):
            return None
        if f1 - f0 <= 0:
            return None
        return (c1 - c0) / (f1 - f0) * _ECON_FPS
    except Exception:
        return None


# 续建无果 → 死建筑降级的尝试次数阈值（REQ-3/F-ARCH-3；ARCH 未定 N，实现取 2：
# 首次续建失败后再给一次机会，第 2 次仍停滞即降级。模块常量，非 config 旋钮——
# A17 判据已由 UNFINISHED_STALL_FRAMES 承担，本值为板文案切换的保守保险丝）。
_RESUME_ATTEMPTS_TO_DEAD = 2


def _parse_spot_key(key: str):
    """解析合成坐标键 "spot:(x,y)" → (x, y)；不可解析 → None。"""
    try:
        body = str(key)[len("spot:("):].rstrip(")")
        x_s, y_s = body.split(",")
        return (float(x_s), float(y_s))
    except (ValueError, IndexError, AttributeError):
        return None


def _buildings_near(ledger, observation, player_id, px, py, radius, frame):
    """目标点 radius 内我方结构/矿机基线 {uid: complete}（build 效果核验基线）。"""
    base = {}
    for u in observation.get("ownedUnits", []):
        if player_id and u.get("playerId") != player_id:
            continue
        if not (_is_structure(u) or any(m in str(u.get("type", "")) for m in _EXTRACTOR_MARKS)):
            continue
        comp = u.get("complete")
        if not isinstance(comp, (int, float)) or isinstance(comp, bool):
            comp = 1.0
        try:
            d = ((float(u.get("x")) - px) ** 2 + (float(u.get("y")) - py) ** 2) ** 0.5
        except (TypeError, ValueError):
            continue
        if d <= radius:
            base[str(u.get("id", ""))] = float(comp)
    return base


def _build_progressed(ledger, observation, player_id, px, py, radius, baseline):
    """目标点 radius 内建筑进度差分 / 新结构出现（§4.8-① build 效果核验）。"""
    for u in observation.get("ownedUnits", []):
        if player_id and u.get("playerId") != player_id:
            continue
        is_target_kind = (_is_structure(u)
                          or any(m in str(u.get("type", "")) for m in _EXTRACTOR_MARKS))
        if not is_target_kind:
            continue
        comp = u.get("complete")
        if not isinstance(comp, (int, float)) or isinstance(comp, bool):
            continue
        try:
            d = ((float(u.get("x")) - px) ** 2 + (float(u.get("y")) - py) ** 2) ** 0.5
        except (TypeError, ValueError):
            continue
        if d > radius:
            continue
        uid = str(u.get("id", ""))
        base_c = baseline.get(uid)
        if base_c is None or float(comp) > float(base_c) + 1e-6:
            return True
    return False


def actionable_free_spots(observe, world_map, ledger=None, enemies=None):
    """§4.6 空矿供给（v1.1.0 → D-USER-20261211-SKILLUNBLOCK 修订；
    rule_router 与 render_slices 共享实现，防 F-IMPL-4 类口径分歧复发）。

    free = 距我方 extractor ≥30px 的金属矿点（原口径不变）；
    excluded_enemy = 距当帧可见敌 < SPOT_ENEMY_EXCLUSION_PX（每周期按当帧
        visibleEnemies 重算，不持久化——敌走矿活，R7）；
    excluded_loss = ledger.spot_loss 中 until > 当帧 的折损矿记录。

    D-USER-20261211-SKILLUNBLOCK：actionable = 全量 free（不再扣除 excluded_*）
    ——排除即决策，决策撤出 .py；excluded_* 降级为纯事实上报（板 [X] 敌情圈 /
    [L] 折损标注），"避开敌情圈/折损点、选备用点"的判断规则在
    skills/20_expansion/site_selection.md。
    Returns (actionable, excluded_enemy, excluded_loss)，元素为 (x, y) tuple。
    fail-soft：任何异常按"无数据"降级，绝不抛异常。
    """
    import config as _config
    try:
        player_id = observe.get("playerId", "")
        extractors = [u for u in observe.get("ownedUnits", [])
                      if u.get("playerId") == player_id
                      and any(m in str(u.get("type", "")) for m in _EXTRACTOR_MARKS)]
        free = []
        for s in (world_map.get("metalSpots") or []):
            try:
                sx, sy = float(s.get("x", 0)), float(s.get("y", 0))
            except (TypeError, ValueError, AttributeError):
                continue
            if all(_dist(u, {"x": sx, "y": sy}) >= 30.0 for u in extractors):
                free.append((sx, sy))
    except Exception:
        return [], [], []
    try:
        if enemies is None:
            enemies = [e for e in (observe.get("visibleEnemies") or [])
                       if isinstance(e, dict) and e.get("x") is not None]
        _x_px = _params().get("SPOT_ENEMY_EXCLUSION_PX")
        if _x_px is None:
            # 读点切换（RC-M1）：缺键 → fail-visible（敌情圈剔除暂停 + audit 高亮）。
            _audit({"note": "profile_load_failed", "missing_key": "SPOT_ENEMY_EXCLUSION_PX",
                    "site": "actionable_free_spots"})
            return free, [], []   # fail-visible：敌情圈信息缺席（不剔除、不误标）
        excluded_enemy = [s for s in free
                          if any(_dist({"x": s[0], "y": s[1]}, e) < _x_px
                                 for e in enemies)]
        now_f = float(observe.get("frame", 0) or 0)
        loss_map = (ledger or {}).get("spot_loss") or {}
        excluded_loss = []
        for s in free:
            e = loss_map.get(f"{s[0]:.0f},{s[1]:.0f}")
            if isinstance(e, dict):
                try:
                    if float(e.get("until", 0) or 0) > now_f:
                        excluded_loss.append(s)
                except (TypeError, ValueError):
                    pass
        # D-USER-20261211-SKILLUNBLOCK：可行动空矿 = 全量 free（不再扣除
        # excluded_*）；excluded_* 仅作事实上报，供 skill 自行权衡备用点。
        return free, excluded_enemy, excluded_loss
    except Exception:
        return free, [], []


# ---------------------------------------------------------------------------
# 经济出口层·板事实行数据供给（ARCH-20261210-005 v1.0.0 §3.2 数据面 A / §10）
# ---------------------------------------------------------------------------
# SKILL-ONLY 边界（红线 2，§0.3 迁移对照）：本函数只产出**纯数据事实行**——
# 菜单条目/菜单价(cost.credits)/owned 计数/credits，全部为引擎直接事实；
# 不含任何"何时/是否/优先"判断（C20g① 钉住：文本不含建议/推荐/优先/应该字样）。
# "看到事实后怎么做"的全部规则在 skills/（30_tech_upgrade/40_production/60_defense）。
# fail-soft：任何数据缺失/异常返回 []，绝不抛异常（§10 契约）。

# 出口事实行战斗排除表（RC-4 纯数据表，随实现报告归档并与
# skills/40_production/unit_tables.md 贵价族口径对齐）：builder/scout 为
# 经济/侦察单位，不参与"菜单最贵战斗单位"排序；其余 queueUnit 产出单位
# （c_tank/hoverTank/c_artillery/mammoth 等）均计入。价取菜单 cost.credits
# （cost.known=true 才可信，零拍脑袋常量——贵价族≥800 档语义在 skill 文本）。
# 排除表/_TURRET_MARK 已迁 skills/_shared/unit_classes.md（M-26），见模块头部
# _UNIT_CLASSES 载入（子串匹配语义不变）。


def _menu_entry_cost(act: dict) -> float | None:
    """菜单条目 cost.credits（cost.known=true 才可信）；缺失/未知 → None。"""
    c = act.get("cost")
    if not isinstance(c, dict) or not c.get("known"):
        return None
    v = c.get("credits")
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _menu_entry_is_upgrade(act: dict, extended: bool = True) -> bool:
    """upgrade 类条目判定（P7 扩展与事实行共用口径）。

    extended=True（ECON_OUTLET_ENABLED，ARCH §6-②）：三字段匹配
    `"upgrade" in actionId ∨ displayType=upgrade ∨ actionType 含 upgrade`
    ——覆盖数字键 `110`/`109`（M1 菜单取证：displayType=upgrade, supported=True）。
    extended=False（回滚口径）：仅 `"upgrade" in actionId`（原 matcher 逐值等价）。
    """
    aid = str(act.get("actionId", "")).lower()
    if "upgrade" in aid:
        return True
    if not extended:
        return False
    return ("upgrade" in str(act.get("displayType", "")).lower()
            or "upgrade" in str(act.get("actionType", "")).lower())


def menu_outlet_fact_lines(observe, menus, credits, ledger=None,
                           profile=None, world_map=None) -> list:
    """出口事实行数据源（ARCH §3.2 数据面 A / §10 共享函数；prompt.py 板调用
    同一实现，防 F-IMPL-4 类口径分歧）。

    行类别（数据在场即渲染，无触发阈值、无渲染 credits 门）：
      出口事实[工厂T2]: 厂#8,#23 菜单含110(displayType=upgrade,费2000,supported) credits=2450
      出口事实[升级]:   矿#20 extractorT2_0(费1400,busy采矿中) 可行动空矿=0 credits=2450
      出口事实[贵价]:   厂#8,#23 菜单最贵=u_c_artillery(900) credits=2450
      出口事实[防御]:   idle_builder=2 塔存量=2 credits=6800
    渲染主体降级链（R1）：贵价行主体 = 建成工厂 → 在建工厂(标注等待) → idle CC
    （M1：CC 菜单最贵=scout 700，事实行照常渲染）→ 无主体不渲染。
    行数上限 = config.ECON_OUTLET_MAX_FACT_LINES（板预算约束非决策）；升级条目
    按 cost 升序（§4.3-③）；busy extractor 升级条目全程在场照常渲染（M1 事实 2）；
    D-USER-20261211-SKILLUNBLOCK：dead_buildings 不再排除渲染（决策撤出 .py）。
    任何异常 → []。
    """
    try:
        import config as _config
        max_lines = max(0, int(getattr(_config, "ECON_OUTLET_MAX_FACT_LINES", 3)))
        if max_lines == 0:
            return []
        player_id = observe.get("playerId", "")
        ours = [u for u in (observe.get("ownedUnits") or [])
                if u.get("playerId") == player_id]
        if not ours and not menus:
            return []
        # D-USER-20261211-SKILLUNBLOCK：dead_buildings 降级不再作为渲染排除
        # （原 .py "本局忽略该建筑"决策撤除）——烂尾/死建筑菜单事实照常渲染，
        # "放弃/续建"判断规则在 skills/20_expansion/build_commitment.md。
        try:
            credits_txt = f"credits={float(credits):.0f}"
        except (TypeError, ValueError):
            credits_txt = "credits=?"

        def _menu_of(u):
            acts = menus.get(str(u.get("id")), []) or []
            return [a for a in acts if isinstance(a, dict)]

        def _ids_txt(prefix, ids):
            return prefix + ",".join(f"#{i}" for i in ids)

        # ---- E8 工厂T2（landFactory `110` 费 2000 / airFactory `109` 费 1500）----
        lines: list = []
        fac_groups: dict = {}
        for u in ours:
            ut = str(u.get("type", ""))
            if not any(f in ut for f in _FACTORY_TYPES):
                continue
            if not isinstance(u.get("complete"), (int, float)) \
                    or isinstance(u.get("complete"), bool) \
                    or float(u.get("complete")) < 1:
                continue
            for act in _menu_of(u):
                if _menu_entry_is_upgrade(act) and act.get("supported", True):
                    cost = _menu_entry_cost(act)
                    key = (str(act.get("actionId", "?")),
                           None if cost is None else int(cost))
                    fac_groups.setdefault(key, []).append(str(u.get("id")))
                    break
        for (aid, cost) in sorted(fac_groups, key=lambda k: (k[1] is None, k[1] or 0)):
            ids = fac_groups[(aid, cost)]
            cost_txt = f"费{cost}" if cost is not None else "费?"
            lines.append(
                f"出口事实[工厂T2]: {_ids_txt('厂', ids)} 菜单含{aid}"
                f"(displayType=upgrade,{cost_txt},supported) {credits_txt}")

        # ---- E4 升级（extractor/turret；busy 采矿中条目全程在场照常渲染）----
        _act, _ex_enemy, _ex_loss = actionable_free_spots(
            observe, world_map or {}, ledger, None)
        free_n = len(_act)
        up_rows = []
        for u in ours:
            ut = str(u.get("type", ""))
            is_ext = any(m in ut for m in _EXTRACTOR_MARKS)
            is_tur = _TURRET_MARK in ut.lower()
            if not (is_ext or is_tur):
                continue
            for act in _menu_of(u):
                if _menu_entry_is_upgrade(act) and act.get("supported", True):
                    cost = _menu_entry_cost(act)
                    busy = bool(u.get("waypoints") or u.get("tasks"))
                    up_rows.append((None if cost is None else cost,
                                    str(u.get("id")),
                                    "矿" if is_ext else "塔",
                                    str(act.get("actionId", "?")), busy))
                    break
        up_rows.sort(key=lambda r: (r[0] is None, r[0] if r[0] is not None else 0))
        for (cost, uid, prefix, aid, busy) in up_rows:
            cost_txt = f"费{int(cost)}" if cost is not None else "费?"
            busy_txt = ",busy采矿中" if busy else ""
            lines.append(
                f"出口事实[升级]: {prefix}#{uid} {aid}({cost_txt}{busy_txt}) "
                f"可行动空矿={free_n} {credits_txt}")

        # ---- E2 贵价（菜单最贵战斗单位；R1 主体降级链）----
        def _max_combat(acts, exclude_non_combat=True):
            best = None
            for act in acts:
                if not act.get("supported", True):
                    continue
                if act.get("displayType") not in ("queueUnit", None):
                    continue
                pt = str(act.get("producedType") or act.get("buildType") or "")
                if not pt:
                    continue
                if exclude_non_combat and any(m in pt.lower()
                                              for m in _OUTLET_NON_COMBAT_TYPES):
                    continue
                cost = _menu_entry_cost(act)
                if cost is None:
                    continue
                if best is None or cost > best[0]:
                    best = (cost, pt, str(act.get("actionId", "?")))
            return best

        built_factories = [
            u for u in ours
            if any(f in str(u.get("type", "")) for f in _FACTORY_TYPES)
            and isinstance(u.get("complete"), (int, float))
            and not isinstance(u.get("complete"), bool)
            and float(u.get("complete")) >= 1]
        price_subject_ids = None
        best = None
        cc_fallback = False
        inprog_wait = None
        if built_factories:
            all_idle = all(not (u.get("waypoints") or u.get("tasks"))
                           for u in built_factories)
            price_subject_ids = [str(u.get("id")) for u in built_factories]
            idle_txt = " idle" if all_idle else ""
            t2_txt = " ".join(
                "(T2)" if "T2" in str(u.get("type", "")) else ""
                for u in built_factories).strip()
            t2_txt = f" {t2_txt}" if t2_txt else ""
            for u in built_factories:
                b = _max_combat(_menu_of(u))
                if b is not None and (best is None or b[0] > best[0]):
                    best = b
            subject_txt = _ids_txt("厂", price_subject_ids) + idle_txt + t2_txt
        else:
            inprog = [
                u for u in ours
                if any(f in str(u.get("type", "")) for f in _FACTORY_TYPES)
                and isinstance(u.get("complete"), (int, float))
                and not isinstance(u.get("complete"), bool)
                and 0.0 < float(u.get("complete")) < 1.0]
            if inprog:
                inprog_wait = str(inprog[0].get("id"))
                subject_txt = f"厂#{inprog_wait}(建造中,菜单等待)"
            else:
                idle_cc = [
                    u for u in ours
                    if str(u.get("type", "")) == "commandCenter"
                    and not (u.get("waypoints") or u.get("tasks"))
                    and any(a.get("displayType") in ("queueUnit", None)
                            and a.get("supported", True)
                            for a in _menu_of(u))]
                if idle_cc:
                    cc_fallback = True
                    u0 = idle_cc[0]
                    subject_txt = f"CC#{u0.get('id')}"
                    best = _max_combat(_menu_of(u0), exclude_non_combat=False)
                else:
                    subject_txt = None
        if subject_txt is not None:
            if best is not None:
                # 渲染 actionId（ARCH §4.2-③ 样例口径 u_c_artillery(900)/u_scout(700)）；
                # 排除表判定用 producedType（_OUTLET_NON_COMBAT_TYPES），渲染用菜单 actionId
                lines.append(
                    f"出口事实[贵价]: {subject_txt} 菜单最贵="
                    f"{best[2]}({int(best[0])}) {credits_txt}")
            elif inprog_wait is not None or cc_fallback:
                lines.append(
                    f"出口事实[贵价]: {subject_txt} 菜单最贵=? {credits_txt}")

        # ---- E3 防御（idle_builder / 塔存量 计数；idle_builder≥1 才渲染）----
        idle_b = [u for u in ours
                  if str(u.get("type", "")) == "builder"
                  and not (u.get("waypoints") or u.get("tasks"))]
        turret_n = sum(1 for u in ours
                       if _TURRET_MARK in str(u.get("type", "")).lower())
        if idle_b:
            lines.append(
                f"出口事实[防御]: idle_builder={len(idle_b)} "
                f"塔存量={turret_n} {credits_txt}")

        return lines[:max_lines]
    except Exception:
        return []


def build_wait_age(ledger, frame):
    """B15 分支数据源（REQ-2/F-ARCH-2 钉死）：ledger['build_wait_since'] 最老条目
    年龄（frame − 条目登记帧，取 max）。无条目 → None。

    与 EFFECT_WINDOW_FRAMES=3000 的关系：3000 = 单次受理的效果结算窗（结算时
    条目仅标记 settled=True，不清除）；6000 = BUILD_WAIT_MAX_FRAMES 板建议切换
    阈值。年龄只在"该目标出现进展（confirmed）"或"新受理覆盖同键"时归零——
    因此 >6000 文案可在连续无进展时稳定在场。
    """
    try:
        w = (ledger or {}).get("build_wait_since") or {}
        ages = []
        for v in w.values():
            if isinstance(v, dict) and isinstance(v.get("frame"), (int, float)) \
                    and not isinstance(v.get("frame"), bool):
                ages.append(float(frame) - float(v["frame"]))
        return max(ages) if ages else None
    except Exception:
        return None


def enrich_owned_units(ledger: dict, units: list) -> None:
    """OP2（ARCH-20261210-002 v1.2.1 §4.6-③(b)）：给 ownedUnits 注入 purpose
    字段（军事角色 SYSTEM_PROMPT_MILITARY 依赖），供 B11_ROLE_SPLIT=1 档
    使用（调用点在 agent.py 按 ROLE_SPLIT 门控，=0 档不执行）。

    纯内存操作，fail-closed 契约：永不抛异常、永不改动非本次注入的语义。
    purpose 取 ledger.actor_last_intent 中该单位最近意图的 kind，无记录
    → "idle"。
    """
    try:
        last = ledger.get("actor_last_intent") if isinstance(ledger, dict) else None
        if not isinstance(last, dict):
            return
        for u in units or []:
            if not isinstance(u, dict):
                continue
            rec = last.get(str(u.get("id")))
            if isinstance(rec, dict) and rec.get("kind"):
                u["purpose"] = str(rec.get("kind"))
            else:
                u.setdefault("purpose", "idle")
    except Exception:
        pass


def ledger_track_effect(ledger: dict, intent_id: str, kind: str, actor: str,
                        target_id: str, frame: int) -> None:
    """Register a submitted target action whose HP/位移 effect must be observed."""
    snap = ledger["unit_hp_cache"].get(str(target_id))
    hp0 = snap[0] if snap else None
    ledger["pending_effects"].append({
        "intent_id": intent_id, "kind": kind, "actor": actor,
        "target_id": str(target_id), "frame_at_submit": frame,
        "hp_at_submit": hp0 if hp0 is not None else 0.0,
    })
    # B15 等待数据源登记（REQ-2/F-ARCH-2）：build 受理即登记 build_wait_since
    # （同键覆盖 = 新受理重置该目标年龄）；结算/进展由 ledger_observe fold 维护。
    if kind == "build":
        try:
            w = ledger.setdefault("build_wait_since", {})
            w[str(target_id)] = {"frame": float(frame), "actor": str(actor),
                                 "settled": False}
        except Exception:
            pass


def ledger_context_lines(ledger: dict) -> list[str]:
    """≤6-line ledger summary for the per-cycle context (§8.2)."""
    lines = ["-- skill ledger"]
    lines.append(f"current_skill={ledger['current_skill']} step_no={ledger['step_no']}")
    for r in ledger["last_receipts"][-3:]:
        lines.append(
            f"receipt {r['intent_id']} {r['kind']} actor={r['actor']} "
            f"http={r['httpStatus']} effect={r['effect']}")
    lines.append(f"cooldowns={len(ledger['cooldowns'])} blacklist={len(ledger['no_effect_blacklist'])}")
    return lines[:6]


# ---------------------------------------------------------------------------
# 通用路由引擎（ARCH-20261211-001 v1.1.0 §3-3/§3-4；route.md 数据 + 受限文法求值器）
# SKILL-ONLY v2 终态：数值与条件组合的唯一权威出处 = skills/ 数据文件；.py 只是
# 通用求值器，零 per-skill 决策语义。手写 tokenizer + 递归下降，不调用 eval/exec
# （T1/C21h 双钉）。未定义 atom → 整条 RouteDecl 判无效 + audit route_data_invalid
# （RC-m1：禁止静默当 False）。
# ---------------------------------------------------------------------------

# 防御 alias（§4-2）。30_tech 为 ARCH 登记的唯一出错点；70_combat 为 C21c golden
# 等值重放新发现的同族缺陷（旧 P2 硬编码块发旧 id——本表键即归一来源，与目录/INDEX/
# tool_scopes 口径 "70_combat_attack" 错位——F-REV3-6 "唯一" 论断勘误，随实现报告登记）。
ROUTE_ID_ALIASES = {"30_tech": "30_tech_upgrade", "70_combat": "70_combat_attack"}
# 候选构造序 = 旧 P0-P8 插入序（等值保证：稳定排序下并列分 candidates[0] 与索引渲染序
# 与迁移前逐字节一致；C21c golden 钉死）。
SKILL_ROUTE_ORDER = ("90_emergency", "60_defense", "70_combat_attack",
                     "80_logistics", "10_opening_economy", "15_land_winner_opening",
                     "20_expansion", "40_production", "30_tech_upgrade", "50_recon")

_ATOM_MISSING = object()   # 求值期未定义 atom 哨兵（RC-m1：判无效，绝不静默 False）


class _AtomError(Exception):
    """atom 求值失败（未定义/类型不符/缺参数键）→ 整条 RouteDecl 判无效。"""


_EXPR_TOKEN_RE = re.compile(
    r"\s*(->|>=|<=|==|>|<|\(|\)|[A-Za-z_][A-Za-z0-9_]*|[0-9]+(?:\.[0-9]+)?)")

_PLACEHOLDER_RE = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)\}")


def _tokenize_expr(expr: str) -> list:
    tokens = []
    pos = 0
    while pos < len(expr):
        m = _EXPR_TOKEN_RE.match(expr, pos)
        if not m:
            if expr[pos:].strip() == "":
                break
            raise ValueError(f"illegal_token:{expr[pos:pos+8]!r}")
        tokens.append(m.group(1))
        pos = m.end()
    return tokens


def _parse_expr(expr: str):
    """受限文法递归下降：or → and → not → primary（比较/atom）。
    允许：atom 名、数值字面量、比较符 > >= < <= ==、AND OR NOT、括号。
    禁止：算术、函数调用、赋值、跨行——文法外任何内容抛 ValueError（fail-soft 上层捕获）。"""
    tokens = _tokenize_expr(expr)
    pos = [0]

    def peek():
        return tokens[pos[0]] if pos[0] < len(tokens) else None

    def take():
        t = peek()
        pos[0] += 1
        return t

    def parse_or():
        node = parse_and()
        while peek() == "OR":
            take()
            node = ("or", node, parse_and())
        return node

    def parse_and():
        node = parse_not()
        while peek() == "AND":
            take()
            node = ("and", node, parse_not())
        return node

    def parse_not():
        if peek() == "NOT":
            take()
            return ("not", parse_not())
        return parse_primary()

    def parse_primary():
        t = peek()
        if t is None:
            raise ValueError("unexpected_end")
        if t == "(":
            take()
            node = parse_or()
            if peek() != ")":
                raise ValueError("expected_close_paren")
            take()
            return node
        if t in (")", "AND", "OR", "NOT", "->"):
            raise ValueError(f"unexpected_token:{t}")
        if t in (">", ">=", "<", "<=", "=="):
            raise ValueError(f"unexpected_op:{t}")
        if t[0].isdigit():
            take()
            # 数值开头不可能成比较左元（文法：左元=atom 名）
            return ("lit", float(t))
        # NAME：右跟比较符 → 比较（右元 = NAME|NUMBER，阈值经 profile atom 注入）
        take()
        name = t
        if peek() in (">", ">=", "<", "<=", "=="):
            op = take()
            rhs = peek()
            if rhs is None or rhs in (")", "AND", "OR", "NOT", "->",
                                      ">", ">=", "<", "<=", "=="):
                raise ValueError("expected_operand")
            take()
            if rhs[0].isdigit():
                return ("cmp", name, op, ("num", float(rhs)))
            return ("cmp", name, op, ("atom", rhs))
        return ("atom", name)

    node = parse_or()
    if pos[0] != len(tokens):
        raise ValueError(f"trailing_tokens:{tokens[pos[0]]!r}")
    return node


def _eval_expr(node, atoms):
    tag = node[0]
    if tag == "or":
        return bool(_eval_expr(node[1], atoms)) or bool(_eval_expr(node[2], atoms))
    if tag == "and":
        return bool(_eval_expr(node[1], atoms)) and bool(_eval_expr(node[2], atoms))
    if tag == "not":
        return not bool(_eval_expr(node[1], atoms))
    if tag == "lit":
        raise _AtomError("literal_in_boolean_context")
    if tag == "atom":
        v = atoms.get(node[1], _ATOM_MISSING)
        if v is _ATOM_MISSING:
            raise _AtomError(f"unknown_atom:{node[1]}")
        if isinstance(v, bool):
            return v
        if isinstance(v, (int, float)):
            return v != 0
        raise _AtomError(f"non_boolean_atom:{node[1]}")
    if tag == "cmp":
        lv = atoms.get(node[1], _ATOM_MISSING)
        if lv is _ATOM_MISSING:
            raise _AtomError(f"unknown_atom:{node[1]}")
        if isinstance(lv, bool) or not isinstance(lv, (int, float)):
            raise _AtomError(f"non_numeric_atom:{node[1]}")
        kind, rv = node[3]
        if kind == "num":
            rval = rv
        else:
            r2 = atoms.get(rv, _ATOM_MISSING)
            if r2 is _ATOM_MISSING:
                raise _AtomError(f"unknown_atom:{rv}")
            if isinstance(r2, bool) or not isinstance(r2, (int, float)):
                raise _AtomError(f"non_numeric_atom:{rv}")
            rval = r2
        op = node[2]
        if op == ">":
            return lv > rval
        if op == ">=":
            return lv >= rval
        if op == "<":
            return lv < rval
        if op == "<=":
            return lv <= rval
        if op == "==":
            return lv == rval
    raise _AtomError("bad_node")


def _parse_route_md(path: str, skill_id: str) -> dict:
    """解析 route.md（KEY: value + 受限表达式 + 模板）。零执行代码（C21h 白名单在
    tokenizer/占位符 regex 层天然强制）。任何结构性缺失/非法 → raise（上层判无效）。"""
    decl = {"skill_id": None, "always_available": False, "trigger": None,
            "score": None, "score_rules": [], "reason": None, "reason_alt": {}}
    with open(path, encoding="utf-8") as fh:
        for raw in fh:
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            key, _, val = line.partition(":")
            key = key.strip()
            val = val.strip()
            if key == "skill_id":
                decl["skill_id"] = val
            elif key == "always_available":
                if val.lower() not in ("true", "false"):
                    raise ValueError(f"bad_always_available:{val!r}")
                decl["always_available"] = val.lower() == "true"
            elif key == "trigger":
                decl["trigger"] = _parse_expr(val)
            elif key == "score":
                decl["score"] = float(val)
            elif key == "score_rule":
                expr_s, _, score_s = val.rpartition("->")
                if not expr_s or not score_s.strip():
                    raise ValueError(f"bad_score_rule:{val!r}")
                decl["score_rules"].append(
                    (_parse_expr(expr_s.strip()), float(score_s.strip())))
            elif key == "reason":
                if not _template_ok(val):
                    raise ValueError(f"bad_reason_template:{val[:40]!r}")
                decl["reason"] = val
            elif key == "reason_alt":
                branch, _, template = val.partition(":")
                branch = branch.strip()
                if not branch.isdigit() or not template.strip():
                    raise ValueError(f"bad_reason_alt:{val[:40]!r}")
                if not _template_ok(template.strip()):
                    raise ValueError(f"bad_reason_template:{template[:40]!r}")
                decl["reason_alt"][branch] = template.strip()
            else:
                raise ValueError(f"unknown_key:{key}")
    if decl["skill_id"] != skill_id:
        raise ValueError(f"skill_id_mismatch:{decl['skill_id']!r}!={skill_id!r}")
    if skill_id != "99_fallback":
        if decl["trigger"] is None:
            raise ValueError("trigger_missing")
        if decl["score"] is None and not decl["score_rules"]:
            raise ValueError("score_missing")
        if decl["reason"] is None:
            raise ValueError("reason_missing")
    return decl


def _template_ok(template: str) -> bool:
    """reason 模板白名单：仅允许 {atom 占位符} + 任意非花括号文本；占位符名必须为
    标识符形（防塞代码/属性链/格式注入，C21h② 正向白名单的解析层强制）。"""
    pos = 0
    for m in _PLACEHOLDER_RE.finditer(template):
        if "{" in template[pos:m.start()] or "}" in template[pos:m.start()]:
            return False
        pos = m.end()
    rest = template[pos:]
    return "{" not in rest and "}" not in rest


_ROUTE_DECL_CACHE: dict = {}


def load_route(skill_id: str) -> dict | None:
    """load_route(skill_id) -> RouteDecl（§3-4）。mtime 缓存；解析失败/文件缺失 →
    None + audit route_data_invalid（fail-soft，该 skill 本周期不出候选，绝不 raise）。"""
    import os as _os
    import config as _config
    path = _os.path.join(_config.SKILLS_DIR, skill_id, "route.md")
    try:
        sig = _os.path.getmtime(path)
    except OSError:
        sig = None
    cached = _ROUTE_DECL_CACHE.get(skill_id)
    if cached is not None and cached[0] == sig:
        return cached[1]
    decl = None
    if sig is None:
        _audit({"note": "route_data_invalid", "skill_id": skill_id,
                "reason": "route_md_missing"})
    else:
        try:
            decl = _parse_route_md(path, skill_id)
        except Exception as exc:
            decl = None
            _audit({"note": "route_data_invalid", "skill_id": skill_id,
                    "reason": f"parse_error:{exc}"})
    _ROUTE_DECL_CACHE[skill_id] = (sig, decl)
    return decl


def _format_reason(template: str, facts: dict) -> str:
    """reason 模板渲染：{atom} 占位符以当帧事实值替换（纯模板替换，非决策，§3-2）。
    缺失事实 → '?' 占位（可见失败，不静默编造）。"""
    def sub(m):
        v = facts.get(m.group(1))
        return "?" if v is None else str(v)
    return _PLACEHOLDER_RE.sub(sub, template)


def _route_atoms(observe, menus, world_map, lid, profile, frame):
    """atom/facts 供给侧（§3-3 atom 全集 24 + turret_count_n/第 25 个 + 注册偏差
    in_progress_factories_present；数值/布尔量全部为当帧引擎事实）。阈值比较经
    profile 参数注入 atoms（defaults.md → <mode>.md 两层覆盖，M-18）。缺参数键 →
    相关 atom 置 _ATOM_MISSING（求值时判无效 + audit，fail-visible）。"""
    import config as _config
    atoms: dict = {}
    facts: dict = {}

    # 1) 阈值参数注入（数值 atom；缺键不上桌 → 求值期 fail-visible）
    p = profile if profile is not None else _params()
    for k, v in p.items():
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            atoms[k] = float(v)

    def miss(*names):
        for n in names:
            atoms[n] = _ATOM_MISSING

    ours = owned(observe, observe.get("playerId", ""))
    enemies = [e for e in (observe.get("visibleEnemies") or observe.get("enemies") or [])
               if isinstance(e, dict) and e.get("x") is not None]
    credits = read_credits(observe)
    atoms["credits"] = credits
    facts["credits"] = f"{credits:.0f}"
    buildings = [u for u in ours if _is_structure(u)]
    extractors = [u for u in ours if any(m in str(u.get("type", "")) for m in _EXTRACTOR_MARKS)]
    factories = [u for u in ours if any(f in str(u.get("type", "")) for f in _FACTORY_TYPES)]
    combat = [u for u in ours if not _is_structure(u)
              and str(u.get("type", "")) != "builder"]
    builders = [u for u in ours if str(u.get("type", "")) == "builder"]

    def hp_ratio(u):
        m = u.get("maxHp") or u.get("hp") or 0
        return float(u.get("hp") or 0) / float(m) if m else 1.0

    # 基础计数 atom（无阈值依赖，不会失败）
    atoms["extractors_n"] = len(extractors)
    atoms["factories_n"] = len(factories)
    atoms["factories_capped2"] = len(factories) < 2
    atoms["free_spots_n"] = 0
    atoms["actionable_spots_n"] = 0
    atoms["idle_builders_n"] = 0
    atoms["idle_builder_present"] = False
    atoms["idle_factories_n"] = 0
    facts["extractors_n"] = str(len(extractors))
    facts["factories_n"] = str(len(factories))
    atoms["idle_cc_trainable"] = False
    atoms["retreat_units_present"] = False
    atoms["damaged_present"] = False
    atoms["emergency_building_present"] = False
    atoms["enemy_near_building"] = False
    atoms["enemy_near_idle_combat"] = False
    atoms["frontline_contact"] = False
    atoms["menu_upgrade_present"] = False
    atoms["upgrade_min_cost"] = float("inf")
    atoms["no_recon_alive"] = False
    atoms["no_enemy_visible"] = False
    atoms["expand_ready"] = False
    atoms["factory_invested"] = False
    atoms["in_progress_factories_present"] = False
    atoms["turret_count_n"] = sum(
        1 for u in ours if _TURRET_MARK in str(u.get("type", "")).lower())
    facts["turret_count_n"] = str(atoms["turret_count_n"])

    try:
        # progress: prefer world_map.totalFrames; fall back to the opening
        # horizon (TASK-20261221-006 B2), then legacy TOTAL_FRAMES.
        progress = 0.0
        try:
            total = float(world_map.get("totalFrames") or 0)
            if total <= 0:
                total = float(getattr(_config, "OPENING_HORIZON_SEC", 0) or 0) * 60.0
            if total <= 0:
                total = float(_config.TOTAL_FRAMES)
            if total > 0 and frame > 0:
                progress = min(frame / total, 1.0)
        except (TypeError, ValueError):
            pass
        atoms["progress"] = progress
        facts["opening_progress_pct"] = f"{progress * 100:.1f}%"

        # damaged[]（REPAIR_HP_RATIO）。D-USER-20261211-SKILLUNBLOCK（人工指令
        # "把全部拦住 skill 的东西都直接写到 skill 里"）：不再按
        # no_effect_blacklist / cooldowns 过滤——原 .py 否决逻辑（黑名单目标
        # 不上榜/冷却目标不上榜）撤除，全部真实受损目标照常供给；黑名单/冷却
        # 仅作为 ledger 事实数据（板 [BL]/冷却标注 + ledger_context_lines 计数
        # + summary 证据），"是否回避该目标"的判断规则在
        # skills/80_logistics/no_effect_feedback.md。
        try:
            damaged = sorted(
                (u for u in ours
                 if any(t in str(u.get("type", "")) for t in _REPAIRABLE_TYPES_ACTIVE)
                 and hp_ratio(u) < p["REPAIR_HP_RATIO"]),
                key=hp_ratio)
            atoms["damaged_present"] = bool(damaged)
            if damaged:
                t0 = damaged[0]
                facts["damaged_head_type"] = str(t0.get("type"))
                facts["damaged_head"] = str(t0.get("id"))
                facts["damaged_head_hp"] = f"{float(t0.get('hp') or 0):.0f}"
        except KeyError:
            miss("damaged_present")

        idle_builders = [u["id"] for u in builders if not _busy(u)]
        idle_factories = [u for u in factories if not _busy(u)]
        atoms["idle_builders_n"] = len(idle_builders)
        atoms["idle_builder_present"] = bool(idle_builders)
        atoms["idle_factories_n"] = len(idle_factories)
        facts["idle_builders_n"] = str(len(idle_builders))
        facts["idle_factories_n"] = str(len(idle_factories))
        if idle_builders:
            facts["idle_builder_head"] = str(idle_builders[0])

        try:
            retreat_units = [u for u in combat if hp_ratio(u) < p["RETREAT_HP_RATIO"]]
            atoms["retreat_units_present"] = bool(retreat_units)
            if retreat_units:
                u0 = retreat_units[0]
                facts["retreat_unit_head"] = str(u0.get("id"))
                facts["retreat_unit_hp"] = f"{float(u0.get('hp') or 0):.0f}"
        except KeyError:
            miss("retreat_units_present")

        # free_spots（30px 占位全集口径不变；C21i 钉 30.0px 定义性口径）
        free_spots = []
        for s in (world_map.get("metalSpots") or []):
            try:
                sx, sy = float(s.get("x", 0)), float(s.get("y", 0))
            except (TypeError, ValueError, AttributeError):
                continue
            occupied = any(_dist(u, {"x": sx, "y": sy}) < 30.0 for u in extractors)
            if not occupied:
                free_spots.append((sx, sy))
        atoms["free_spots_n"] = len(free_spots)
        facts["free_spots_n"] = str(len(free_spots))
        try:
            actionable_spots, _excl_enemy, _excl_loss = actionable_free_spots(
                observe, world_map, lid, None)
            atoms["actionable_spots_n"] = len(actionable_spots)
            if _excl_enemy or _excl_loss:
                # 板建议尾巴净化（§5）：理由只留可行动性事实，规则在 20_expansion SKILL.md
                facts["actionable_note"] = (
                    f" |可行动空矿={len(actionable_spots)}"
                    f"(敌情圈{len(_excl_enemy)} 折损{len(_excl_loss)})")
            else:
                facts["actionable_note"] = ""
        except Exception:
            miss("actionable_spots_n")
            facts["actionable_note"] = ""
        try:
            lid["known_spots"] = [
                (float(s.get("x", 0)), float(s.get("y", 0)))
                for s in (world_map.get("metalSpots") or [])
                if isinstance(s, dict)]
        except Exception:
            pass

        # P4 存量口径（in_progress_factories 取数定义钉死，REQ-1/F-ARCH-1）。
        # D-USER-20261211-SKILLUNBLOCK：dead_buildings 降级不再过滤在途工厂——
        # 原 .py "本局忽略该建筑"决策撤除（烂尾工厂 214/215 类卡死根因之一）；
        # in_progress_factories 全量供给，"放弃/续建"判断规则在
        # skills/20_expansion/build_commitment.md。
        in_progress_factories = [
            uid for uid, rec in (list((lid.get("unfinished_builds") or {}).items())
                                 + list((lid.get("stalled_builds") or {}).items()))
            if any(f in str((rec or {}).get("type", "")) for f in _FACTORY_TYPES)
        ]
        atoms["factory_invested"] = len(factories) >= 1 or bool(in_progress_factories)
        atoms["in_progress_factories_present"] = bool(in_progress_factories)
        facts["in_progress_factories_n"] = str(len(in_progress_factories))

        # P0 emergency（EMERGENCY_HP_RATIO/EMERGENCY_ENEMY_DIST）
        try:
            emergency = [b for b in buildings
                         if hp_ratio(b) < p["EMERGENCY_HP_RATIO"]
                         and any(_dist(e, b) < p["EMERGENCY_ENEMY_DIST"] for e in enemies)]
            atoms["emergency_building_present"] = bool(emergency)
            if emergency:
                b0 = emergency[0]
                facts["emergency_building_head"] = str(b0.get("id"))
                facts["emergency_building_hp_ratio"] = f"{hp_ratio(b0):.2f}"
        except KeyError:
            miss("emergency_building_present")

        # P1 enemy_near_building（DEFENSE_RADIUS 进 / 退出半径出，H2 双阈值）
        try:
            _la = lid.get("_atom_latch")
            if not isinstance(_la, dict):
                _la = {}
            _thr = (_dual_exit_radius(p["DEFENSE_RADIUS"], "ROUTE_DEFENSE_EXIT_RADIUS", 300.0)
                    if _la.get("enemy_near_building") else p["DEFENSE_RADIUS"])
            near = [e for e in enemies
                    if min((_dist(e, b) for b in buildings), default=1e9) < _thr]
            atoms["enemy_near_building"] = bool(near)
            _la["enemy_near_building"] = bool(near)
            lid["_atom_latch"] = _la
            if near:
                e0 = near[0]
                d0 = min((_dist(e0, b) for b in buildings), default=1e9)
                facts["defense_enemy_head"] = str(e0.get("id"))
                facts["defense_dist"] = f"{d0:.0f}"
        except KeyError:
            miss("enemy_near_building")

        # P2 enemy_near_idle_combat（ENGAGE_RANGE 进 / 退出距离出，H2 双阈值）
        try:
            _la = lid.get("_atom_latch")
            if not isinstance(_la, dict):
                _la = {}
            _ethr = (_dual_exit_radius(p["ENGAGE_RANGE"], "ROUTE_ENGAGE_EXIT_RANGE", 700.0)
                     if _la.get("enemy_near_idle_combat") else p["ENGAGE_RANGE"])
            engaged = []
            for e in enemies:
                for u in combat:
                    if not _busy(u):
                        d = _dist(e, u)
                        if d < _ethr:
                            engaged.append((d, e, u))
            atoms["enemy_near_idle_combat"] = bool(engaged)
            _la["enemy_near_idle_combat"] = bool(engaged)
            lid["_atom_latch"] = _la
            if engaged:
                d, e, u = min(engaged, key=lambda x: x[0])
                facts["engage_enemy_head"] = str(e.get("id"))
                facts["engage_unit_head"] = str(u.get("id"))
                facts["engage_dist"] = f"{d:.0f}"
        except KeyError:
            miss("enemy_near_idle_combat")
        try:
            _la = lid.get("_atom_latch")
            if not isinstance(_la, dict):
                _la = {}
            _fthr = (_dual_exit_radius(p["ENGAGE_RANGE"], "ROUTE_ENGAGE_EXIT_RANGE", 700.0)
                     if _la.get("frontline_contact") else p["ENGAGE_RANGE"])
            fl = []
            for e in enemies:
                for u in combat:
                    d = _dist(e, u)
                    if d < _fthr:
                        fl.append((d, e, u))
            atoms["frontline_contact"] = bool(fl)
            _la["frontline_contact"] = bool(fl)
            lid["_atom_latch"] = _la
            if fl:
                facts["frontline_dist"] = f"{min(fl, key=lambda x: x[0])[0]:.0f}"
        except KeyError:
            miss("frontline_contact")

        # P6 CC 顶替口径（idle_factories 为空时 idle CC 有 queueUnit 菜单）
        if not idle_factories:
            ours_cc = [u for u in ours if str(u.get("type", "")) == "commandCenter"]
            idle_cc = [
                u["id"] for u in ours_cc
                if not _busy(u)
                and any(a.get("displayType") in ("queueUnit", None)
                        and a.get("supported", True)
                        for a in menus.get(str(u.get("id")), []))
            ]
            atoms["idle_cc_trainable"] = bool(idle_cc)
        facts["produce_body"] = "factory" if idle_factories else "CC顶替"

        # B05 联动（expand_ready 三前置 + ECON_BOARD_ENABLED 门语义随迁，F-REV-3/C16f）
        try:
            atoms["expand_ready"] = (
                bool(_config.ECON_BOARD_ENABLED)
                and bool(free_spots) and bool(idle_builders) and len(factories) < 2)
        except AttributeError:
            atoms["expand_ready"] = bool(free_spots) and bool(idle_builders) and len(factories) < 2

        # P7 menu_upgrade_present（matcher/valid/ECON_OUTLET 口径与迁出前逐值一致）
        _p7_ext = bool(getattr(_config, "ECON_OUTLET_ENABLED", True))
        upgrade_actors = []
        _min_cost = None
        for u in factories + extractors:
            if not _p7_ext and _busy(u):
                continue
            for act in menus.get(str(u.get("id")), []):
                if _menu_entry_is_upgrade(act, extended=_p7_ext) and valid(act):
                    upgrade_actors.append(u.get("id"))
                    _c = _menu_entry_cost(act)
                    if _c is not None and (_min_cost is None or _c < _min_cost):
                        _min_cost = _c
                    break
        atoms["menu_upgrade_present"] = bool(upgrade_actors)
        atoms["upgrade_min_cost"] = _min_cost if _min_cost is not None else float("inf")
        if upgrade_actors:
            facts["upgrade_actor_head"] = str(upgrade_actors[0])
        if _min_cost is not None:
            facts["upgrade_min_cost"] = f"{_min_cost:.0f}"

        # P8 no_enemy_visible / no_recon_alive（gap 状态维护与迁出前一致）
        recon_alive = any("fighter" in str(u.get("type", "")).lower()
                          or "scout" in str(u.get("type", "")).lower()
                          or "spyDrone" in str(u.get("type", ""))
                          for u in ours)
        atoms["no_recon_alive"] = not recon_alive
        if not enemies:
            gap = lid.get("_no_enemy_since_frame")
            if gap is None:
                lid["_no_enemy_since_frame"] = frame
                gap = frame
            try:
                atoms["no_enemy_visible"] = bool(combat) and (not recon_alive) \
                    and (frame - gap) > p["RECON_GAP_FRAMES"]
            except KeyError:
                miss("no_enemy_visible")
            facts["no_enemy_frames"] = f"{frame - gap:.0f}"
        else:
            lid["_no_enemy_since_frame"] = None
            facts["no_enemy_frames"] = "0"
    except Exception as exc:   # 供给层意外 → 全部条件 atom 判缺失（fail-visible，绝不崩）
        miss("emergency_building_present", "enemy_near_building",
             "enemy_near_idle_combat", "frontline_contact", "retreat_units_present",
             "damaged_present", "no_enemy_visible", "expand_ready",
             "menu_upgrade_present", "factory_invested",
             "in_progress_factories_present")
        _audit({"note": "route_data_invalid", "skill_id": "*",
                "reason": f"atom_supplier_error:{exc}"})

    # P4 机制诊断 atoms/facts（独立 try：只增不覆盖既有 atom/fact，错误不影响既有路由）
    try:
        _m = _mech_route_atoms(ours, enemies, combat, menus, p)
        for _name in _MECH_ATOM_NAMES:
            atoms[_name] = bool(_m.get(_name, False))
    except Exception as exc:
        for _name in _MECH_ATOM_NAMES:
            atoms[_name] = False
        _audit({"note": "mech_table_fallback", "reason": f"atom_supply_error:{exc}"})
    _mst = _MECH_STATE or {}
    facts["mech_table"] = str(_mst.get("mech_table", "missing"))
    facts["mech_table_units"] = str((_mst.get("counts") or {}).get("units", 0))
    # D4 机制决策 atoms/facts（独立 try：只增不覆盖既有 atom/fact；mode off 门控恒 False）
    try:
        _md = _mech_decision_atoms(ours, enemies)
        _mda = _md.get("atoms") or {}
        for _name in _MECH_DECISION_ATOM_NAMES:
            atoms[_name] = bool(_mda.get(_name, False))
        _mds = _md.get("stats") or {}
    except Exception as exc:
        for _name in _MECH_DECISION_ATOM_NAMES:
            atoms[_name] = False
        _mds = {}
        _audit({"note": "mech_route_data_fallback", "reason": f"atom_supply_error:{exc}"})
    facts["mech_route_mode"] = "active" if _MECH_ROUTE_MODE_ACTIVE else "off"
    facts["mech_route_data_status"] = str(_MECH_ROUTE_DATA_STATUS)
    facts["mech_own_units_n"] = str(int(_mds.get("own_units_n", 0)))
    facts["mech_own_known_n"] = str(int(_mds.get("own_known_n", 0)))
    facts["mech_own_coverage_ratio"] = f"{float(_mds.get('own_coverage_ratio', 0.0)):.3f}"
    facts["mech_enemy_air_n"] = str(int(_mds.get("enemy_air_n", 0)))
    facts["mech_own_aa_n"] = str(int(_mds.get("own_aa_n", 0)))
    facts["mech_enemy_unknown_ratio"] = f"{float(_mds.get('enemy_unknown_ratio', 0.0)):.3f}"
    return atoms, facts


def route_candidates(observe, menus, world_map, ledger=None, profile=None,
                     frame: int = 0) -> list[dict[str, Any]]:
    """route.md 数据驱动的候选生成（§3-4）：逐 RouteDecl 求值 trigger/score_rule/reason。
    候选结构与 rule_router 逐字段兼容 [{skill_id, score, reason}]；99_fallback 永不入候选。"""
    lid = ledger if ledger is not None else new_ledger()
    atoms, facts = _route_atoms(observe, menus, world_map, lid, profile, frame)
    candidates: list[dict[str, Any]] = []
    for skill_id in SKILL_ROUTE_ORDER:
        decl = load_route(skill_id)
        if decl is None:
            continue   # loader 已 audit route_data_invalid
        if decl["trigger"] is None:
            continue   # 99_fallback 类：无 trigger = 永不出候选
        try:
            if not _eval_expr(decl["trigger"], atoms):
                continue
            score = decl["score"] if decl["score"] is not None else 0.0
            rkey = None
            for i, (expr, sc) in enumerate(decl["score_rules"], start=1):
                if _eval_expr(expr, atoms):
                    score = sc
                    rkey = str(i)
                    break
        except _AtomError as exc:
            _audit({"note": "route_data_invalid", "skill_id": skill_id,
                    "reason": str(exc)})
            continue
        template = decl["reason_alt"].get(rkey) if rkey else None
        if template is None:
            template = decl["reason"] or ""
        candidates.append({"skill_id": skill_id, "score": score,
                           "reason": _format_reason(template, facts)})
    return candidates


def rule_router(observe: dict[str, Any],
                menus: dict[str, list[dict[str, Any]]],
                world_map: dict[str, Any],
                ledger: dict | None = None,
                profile: dict[str, float] | None = None,
                frame: int = 0) -> list[dict[str, Any]]:
    """§7.2 route priority ladder → candidate list [{skill_id, score, reason}].

    ARCH-20261211-001 v1.1.0 阶段 2：梯结构数据化（route.md + 通用求值器，§3-4），
    分数/条件值与迁出前逐值不变（C21c golden 等值钉死）；滞回/断路器电路原样保留
    （M-11/M-21）。滞回回填白名单改读 RouteDecl.always_available（M-10）。

    H2 (AUDIT-20261221-001 P0-2)：§13 滞回改为 latch + 双阈值：
      - latch 记录 entered_wall：最小驻留 ≥SKILL_LATCH_MIN_HOLD_SEC（默认 3s）
        或对手分差 >SKILL_LATCH_SWITCH_MARGIN（默认 10）才允许换；
      - P0-P2（score>=80）抢占也需已连续驻留 ≥SKILL_LATCH_PREEMPT_MIN_CYCLES
        （默认 2）周期；
      - skill_hold_cycles 连续累计（不再到 3 归零，消除 T-T-T-F 锯齿）；
      - 平分时当前技能优先（稳定 tie-break）。
    """
    if profile is None:
        profile = load_profile()
    lid = ledger if ledger is not None else new_ledger()
    candidates = route_candidates(observe, menus, world_map, lid, profile, frame)

    always = set()
    for sid in SKILL_ROUTE_ORDER:
        d = load_route(sid)
        if d is not None and d["always_available"]:
            always.add(sid)
    cur = lid.get("current_skill")
    now_wall = time.monotonic()
    latch = lid.get("_skill_latch")
    if not isinstance(latch, dict) or not cur or latch.get("skill") != cur:
        # New skill selected (or first evaluation): open a fresh dwell window.
        latch = {"skill": cur, "entered_wall": now_wall, "cycles": 0} if cur else {}
    if cur:
        cycles = int(latch.get("cycles", 0) or 0)
        try:
            entered = float(latch.get("entered_wall", now_wall))
        except (TypeError, ValueError):
            entered = now_wall
        dwell = max(0.0, now_wall - entered)
        hold = next((c for c in candidates if c["skill_id"] == cur), None)
        top_other = max((c["score"] for c in candidates
                         if c["skill_id"] != cur), default=0.0)
        cur_score = hold["score"] if hold is not None else 0.0
        gap = top_other - cur_score
        preempt = (top_other >= 80
                   and cycles >= _preempt_min_cycles()
                   and (dwell >= _latch_min_hold_sec() or gap > _switch_margin()))
        if not preempt and cycles < _hold_cycles_limit():
            if hold is None and cur in always:
                candidates.append(
                    {"skill_id": cur,
                     "score": top_other + 1,
                     "reason": "路由滞回:保持当前Skill(§13)"})
            elif hold is not None:
                hold["score"] += 5
        latch["cycles"] = cycles + 1
        lid["skill_hold_cycles"] = latch["cycles"]
        lid["_skill_latch"] = latch
    else:
        lid["skill_hold_cycles"] = 0
        lid["_skill_latch"] = {}

    candidates.sort(key=lambda c: (-c["score"],
                                   0 if (cur and c["skill_id"] == cur) else 1))
    return candidates


# §13 hysteresis 回填白名单。M-10（ARCH-20261211-001）：引擎白名单改为读
# RouteDecl.always_available（10/20/40 三 skill route.md 数据位）——本常量仅为
# fail-soft 兼容面保留（C21a 断言其与 route.md 数据逐值一致，防双源漂移）。
# D-USER-20261210-GATES-OPEN（2026-12-10 人工指令）：不从 LLM 可选集合删除任何技能。
_SKILL_ALWAYS_AVAILABLE = ("10_opening_economy", "15_land_winner_opening", "20_expansion", "40_production")


def _hold_cycles_limit() -> int:
    import config as _config
    # D3 approved cap (ARCH-20261216-LLM-SKILL-IMPROVEMENT v1.2.0 §0/§4.2 a):
    # hysteresis backfill at most 3 cycles; default config.SKILL_HOLD_CYCLES=3.
    try:
        return max(0, min(int(_config.SKILL_HOLD_CYCLES), 3))
    except (TypeError, ValueError):
        return 3


def _latch_min_hold_sec() -> float:
    """P0-2 latch minimum dwell (seconds) before a switch is allowed."""
    import config as _config
    try:
        return max(0.0, float(getattr(_config, "SKILL_LATCH_MIN_HOLD_SEC", 3.0)))
    except (TypeError, ValueError):
        return 3.0


def _preempt_min_cycles() -> int:
    """P0-2 minimum dwell cycles before a score>=80 candidate may preempt."""
    import config as _config
    try:
        return max(0, int(getattr(_config, "SKILL_LATCH_PREEMPT_MIN_CYCLES", 2)))
    except (TypeError, ValueError):
        return 2


def _switch_margin() -> float:
    """P0-2 score gap above which a switch may bypass the dwell timer."""
    import config as _config
    try:
        return max(0.0, float(getattr(_config, "SKILL_LATCH_SWITCH_MARGIN", 10.0)))
    except (TypeError, ValueError):
        return 10.0


def _dual_exit_radius(enter_val, cfg_name: str, enter_default: float) -> float:
    """H2 dual threshold: exit radius = enter * (exit_default / enter_default).

    Scales with any profile override of the entry threshold while keeping the
    default ratios exact (300→380 for DEFENSE_RADIUS, 700→820 for ENGAGE_RANGE).
    """
    import config as _config
    try:
        exit_default = float(getattr(_config, cfg_name))
    except (AttributeError, TypeError, ValueError):
        exit_default = enter_default
    try:
        enter_val = float(enter_val)
    except (TypeError, ValueError):
        return enter_val
    if enter_val <= 0 or enter_default <= 0 or exit_default <= enter_default:
        return enter_val
    return enter_val * (exit_default / enter_default)


def validate_skill_scope(tool_calls: list[dict],
                         candidate_ids: set[str],
                         scopes: dict[str, tuple[str, ...]] | None = None) -> dict:
    """Attribute an LLM response to a Skill without blocking supported actions.

    Candidate scores and preferred_tools guide the model, not a client-side
    action gate. All supported calls pass through. Tool schema, translation,
    ownership/menu validation and the game API still determine technical
    validity. Skill selection and scope deviations remain auditable.
    """
    import tools as _tools
    if scopes is None:
        scopes = _tools.SKILL_TOOL_SCOPES
    candidate_ids = set(candidate_ids or ())
    select_calls = [tc for tc in tool_calls if tc.get("name") == "select_skill"]
    action_calls = [tc for tc in tool_calls if tc.get("name") != "select_skill"]
    events: list[dict] = []
    rejected: list[dict] = []

    known = set(SKILL_ROUTE_ORDER) | {"99_fallback"}
    ordered_candidates = [sid for sid in SKILL_ROUTE_ORDER if sid in candidate_ids]
    if "99_fallback" in candidate_ids:
        ordered_candidates.append("99_fallback")

    chosen = None
    if select_calls:
        args = select_calls[0].get("args") or {}
        selected = str(args.get("skill_id", ""))
        normalized = ROUTE_ID_ALIASES.get(selected, selected)
        if normalized in known:
            chosen = normalized
            if selected != normalized:
                events.append({"type": "skill_id_alias_used",
                               "from": selected, "to": normalized})
            if chosen not in candidate_ids and not (chosen == "99_fallback" and not candidate_ids):
                events.append({"type": "skill_not_in_candidates_allowed",
                               "skill_id": chosen})
            if chosen == "99_fallback" and not candidate_ids:
                events.append({"type": "fallback_selected_no_candidates",
                               "skill_id": chosen})
        else:
            events.append({"type": "unknown_skill_attributed",
                           "skill_id": selected})
    else:
        events.append({"type": "missing_select_skill_allowed",
                       "action_count": len(action_calls)})

    if chosen is None:
        names = [tc.get("name", "?") for tc in action_calls]
        chosen = next((sid for sid in ordered_candidates
                       if any(name in scopes.get(sid, ()) for name in names)), None)
        if chosen is None and ordered_candidates:
            # Keep attribution with the top route suggestion when the call
            # intentionally spans its preferred tool list; never route-block.
            chosen = ordered_candidates[0]
        if chosen is None:
            chosen = next((sid for sid in SKILL_ROUTE_ORDER
                           if any(name in scopes.get(sid, ()) for name in names)), None)
        if chosen is None:
            chosen = "99_fallback"
        events.append({"type": "skill_attribution_inferred",
                       "skill_id": chosen})

    allowed = []
    for tc in action_calls:
        name = tc.get("name", "?")
        if name in _tools.FORBIDDEN_TOOLS:
            rejected.append({"call": tc, "reason": f"structurally_unsupported_tool:{name}"})
            events.append({"type": "structurally_unsupported_tool",
                           "skill_id": chosen, "tool": name})
            continue
        allowed.append(tc)
        if name not in scopes.get(chosen, ()):
            events.append({"type": "tool_out_of_scope_allowed",
                           "skill_id": chosen, "tool": name})
    return {"chosen_skill": chosen, "allowed_calls": allowed,
            "rejected_calls": rejected, "events": events}

