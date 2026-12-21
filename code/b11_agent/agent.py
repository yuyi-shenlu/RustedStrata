"""B11 LLM Agent — function-calling pipeline, dual staggered daemons.

Architecture (ARCH-20261207-B11 §4, frozen 2026-12-07):
  1. **Bootstrap** — reference_agent.py's while-budget, epoch-guard,
     pending-PreparedRequest replay, audit hook and cleanup (unchanged).
  2. **Dual staggered LLM daemons** — daemon-A + daemon-B, stagger offset
     LLM_STAGGER_SEC (default 1.25s), each with interval LLM_DAEMON_INTERVAL_SEC
     (default 2.5s).  Effective decision cadence = interval/2 = 1.25s.
  3. **Pure function-calling** — LLM returns tool_calls (no JSON schema),
     strategy.translate_tool_call() maps them to SDK intents directly.
     NO executor/reflex scripts — 10 tools from tools.TOOLS.
  4. **Shared state** — daemon threads read observe/menus from agent_state
     (updated by main loop) with a threading.Lock.  No duplicate HTTP calls.
  5. **Intent envelopes** — lock-protected dict {actor: deque[IntentEnvelope]},
     FIFO per actor + global seq order across actors; deferred intents are
     held in a separate list until their game_ms deadline (ARCH-20261208-002
     v1.0.2 §6.1).  Main loop drains a globally-sorted batch each tick.
  6. **Feedback loop** — SDK rejections (400/409/422) → append to
     last_rejections (cap 5) → next build_context surfaces them to LLM.
  7. **Fallback minimum guarantee** — only after the LLM backend is
     unavailable and no builder is constructing, try one menu-validated
     opening-economy action (extractor, then first factory, then affordable
     combat production); otherwise send a harmless command-center STOP.
  8. **client.py never modified** — imported as black box; SHA256 verified
     by source_identity().
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import queue
import sys
import threading
import time
import uuid
from collections import Counter, deque
from itertools import count
from pathlib import Path


# ---------------------------------------------------------------------------
# SDK import with robust path resolution (unchanged from skeleton)
# ---------------------------------------------------------------------------

def _find_sdk_dir() -> str | None:
    here = Path(__file__).resolve().parent
    candidates = []
    env_path = os.environ.get("AGENT_SDK_PATH", "").strip()
    if env_path:
        candidates.append(Path(env_path).resolve())
    candidates.append(Path(os.environ.get("AGENT_SDK_PATH", str(here.parent / "agent-sdk"))).resolve())
    candidates.append(Path(os.getcwd()).resolve())
    candidates.append(here.parent)
    candidates.append(here)
    seen = set()
    for c in candidates:
        s = str(c)
        if s in seen:
            continue
        seen.add(s)
        client_py = c / "client.py"
        if client_py.is_file():
            return str(c)
    return None


def _bootstrap_sdk_imports():
    sdk_dir = _find_sdk_dir()
    if sdk_dir:
        if sdk_dir not in sys.path:
            sys.path.insert(0, sdk_dir)
        import sys as _sys, os as _os
        _sys.stderr.write(f"[B11] SDK dir: {sdk_dir}, AGENT_SDK_PATH env: {_os.environ.get('AGENT_SDK_PATH', 'unset')}, sys.path[0:3]={_sys.path[:3]}\n")
        _sys.stderr.flush()
    else:
        sys.stderr.write(
            "[B11] WARNING: client.py not found on disk. "
            "Set AGENT_SDK_PATH or place agent-sdk/ next to B11_llm_agent/.\n"
        )


_bootstrap_sdk_imports()

import config  # noqa: E402
import llm_client  # noqa: E402
import prompt as prompt_mod  # noqa: E402
import strategy as strategy_mod  # noqa: E402
import tools as tools_mod  # noqa: E402

try:
    from client import API_VERSION, SDK_VERSION, Client  # type: ignore
except ImportError as exc:  # pragma: no cover
    sys.stderr.write(f"[B11] FATAL — cannot import SDK client.py: {exc}\n")
    sys.exit(2)


# ---------------------------------------------------------------------------
# Identity (unchanged — SHA256 provenance)
# ---------------------------------------------------------------------------

def source_identity() -> dict[str, str]:
    """SHA256 of the local B11 modules + SDK client.py for provenance."""
    here = Path(__file__).resolve().parent
    sdk_dir = _find_sdk_dir()
    result: dict[str, str] = {}
    for name in ("client.py",):
        if sdk_dir:
            p = Path(sdk_dir) / name
            if p.is_file():
                result[f"sdk:{name}"] = hashlib.sha256(p.read_bytes()).hexdigest()
    for name in ("agent.py", "config.py", "llm_client.py", "prompt.py", "strategy.py", "tools.py"):
        p = here / name
        if p.is_file():
            result[f"b11:{name}"] = hashlib.sha256(p.read_bytes()).hexdigest()
    return result


# ---------------------------------------------------------------------------
# LLM daemon factory (replaces old llm_loop)
# ---------------------------------------------------------------------------

def make_llm_daemon(
    daemon_id: str,
    user_id: str,
    agent_state: dict,
    pending_intents: dict,
    pending_intents_lock: threading.Lock,
    deferred_intents: list,
    deferred_lock: threading.Lock,
    seq_counter,
    audit,
    ledger: dict | None = None,
    profile: dict | None = None,
) -> callable:
    """Return a Thread target for one LLM daemon.

    Two staggered daemons (A then B with offset) produce one decision every
    LLM_DAEMON_INTERVAL_SEC / 2 seconds (~1.25s with defaults).

    Args:
        daemon_id:            "A" or "B" for audit labels
        user_id:              isolated user_id for backend scheduling
        agent_state:          shared mutable state dict (has _lock for observe/menus)
        pending_intents:      dict {actor_key: deque[IntentEnvelope]} — FIFO per
                              actor, created by main() and shared by reference
                              (ARCH-20261208-002 v1.0.2 §6.1/§6.2)
        pending_intents_lock: threading.Lock guarding pending_intents
        deferred_intents:     list[IntentEnvelope] — envelopes waiting for their
                              defer_until_game_ms deadline; also created by main()
        deferred_lock:        threading.Lock guarding deferred_intents
        seq_counter:          itertools.count(1) owned by main() — source of the
                              global monotonic FIFO seq / intent_id
        audit:                audit closure from main()
        ledger:               Skill ledger created by main() (ARCH-20261209-003
                              §8.1 closure discipline); unused on the W7 rollback
                              path (SKILL_LAYER_ENABLED=False)
        profile:              route threshold profile (strategy.load_profile())

    All queue state is created in main() and passed in here; this factory must
    not create module-level state and must not expose any module-level intent
    deposit helper (§6.2).

    The returned function swallows *all* exceptions internally — a crash in
    one daemon must never take the main loop or sibling daemon down.

    The loop is exception-proof by construction: a failure in any single
    iteration is logged (audit, with a stderr fallback if the audit channel
    itself fails) and the loop continues — it never exits via return or an
    escaping raise.  Each iteration also writes a wall-clock heartbeat into
    agent_state so the main loop's telemetry can report how recently every
    daemon actually cycled (W5 O-2: daemons_alive previously reported the
    one-shot stagger-wrapper thread instead of the real daemon-B thread).
    """
    interval = config.LLM_DAEMON_INTERVAL_SEC
    consecutive_failures = 0

    def _failure_sleep():
        # Fast recovery: retry within 0.5s for the first failures, then back
        # off exponentially (capped at 10s) so a flaky backend cannot burn
        # through the whole intent TTL window while both daemons are stuck.
        if consecutive_failures <= 2:
            time.sleep(0.5)
        else:
            time.sleep(min(2.0 ** (consecutive_failures - 2), 10.0))

    # --- T-20261219-002 adaptive cadence helpers (default OFF) ---
    def _adaptive_snapshot():
        try:
            with agent_state["_lock"]:
                obs = agent_state.get("_shared_observe") or {}
                rejs = list(agent_state.get("last_rejections", []))
                rcpts = list(agent_state.get("_ctx_receipts", []) or [])
        except Exception:
            return (frozenset(), {}, (), frozenset())
        enemies = frozenset((str(e.get("id")), str(e.get("type")))
                            for e in (obs.get("visibleEnemies") or [])
                            if isinstance(e, dict))
        owned = {}
        for u in (obs.get("ownedUnits") or []):
            if isinstance(u, dict) and u.get("id") is not None:
                try:
                    owned[str(u.get("id"))] = float(u.get("hp") or 0)
                except (TypeError, ValueError):
                    pass
        rej_sig = tuple((str(r.get("tool")), str(r.get("action_id")), str(r.get("reason")))
                        for r in rejs if isinstance(r, dict))
        bad_rc = frozenset(str(r.get("rid") or r.get("fp"))
                           for r in rcpts
                           if isinstance(r, dict)
                           and r.get("status") in ("rejected", "dropped", "error"))
        return enemies, owned, rej_sig, bad_rc

    def _adaptive_wake_reason(old, new):
        oe, oo, orj, ob = old
        ne, no, nrj, nb = new
        if ne != oe:
            return "enemy_visible_changed"
        for uid, hp in oo.items():
            if uid not in no:
                return "own_unit_lost"
            if no[uid] < hp - 0.5:
                return "own_unit_damaged"
        if nrj != orj:
            return "rejection_changed"
        if nb - ob:
            return "receipt_rejected"
        return None

    def _adaptive_sleep(replan_after_sec=None):
        if not getattr(config, "ADAPTIVE_SLEEP_ENABLED", False):
            time.sleep(interval)
            return
        try:
            snap0 = _adaptive_snapshot()
            with agent_state["_lock"]:
                obs = agent_state.get("_shared_observe") or {}
            own = [u for u in (obs.get("ownedUnits") or []) if isinstance(u, dict)]
            damaged = any(
                u.get("complete", 1) not in (False, 0)
                and float(u.get("hp") or 0) < float(u.get("maxHp") or 0) - 0.5
                for u in own)
            combat = bool(obs.get("visibleEnemies")) or damaged
            if combat:
                base = float(getattr(config, "LLM_ADAPTIVE_COMBAT_INTERVAL_SEC", interval))
            else:
                base = float(getattr(config, "LLM_IDLE_INTERVAL_SEC", interval))
            dur = float(replan_after_sec) if replan_after_sec is not None else base
            if combat and replan_after_sec is not None:
                dur = min(dur, base)
            dur = min(max(dur, interval), float(getattr(config, "LLM_ADAPTIVE_MAX_SEC", 30.0)))
            t0 = time.monotonic()
            slept = 0.0
            reason = "timer"
            while slept < dur - 1e-3:
                chunk = min(0.5, dur - slept)
                time.sleep(max(chunk, 0.05))
                slept = time.monotonic() - t0
                why = _adaptive_wake_reason(snap0, _adaptive_snapshot())
                if why:
                    reason = why
                    break
            try:
                audit({"note": f"daemon_{daemon_id}_adaptive_sleep",
                       "planned_sec": round(dur, 2), "slept_sec": round(slept, 2),
                       "wake_reason": reason, "combat": combat,
                       "frame": agent_state.get("_shared_frame", 0)})
            except Exception:
                pass
        except Exception:
            time.sleep(interval)

    def daemon_loop():
        nonlocal consecutive_failures, ledger
        _role_audit_once = set()   # T-20261218-005: once per reason per daemon
        # H3 (AUDIT-20261221-001 P1-1): per-daemon decision bucket. Daemon A/B
        # used to share one ledger[current_skill / skill_hold_cycles / step_no],
        # so each cycle overwrote the other daemon's routing state. Observation
        # facts (receipts, known_spots, stalled_builds) stay shared.
        if isinstance(ledger, dict) and getattr(config, "DAEMON_LEDGER_BUCKETS", True):
            ledger = strategy_mod.daemon_ledger(ledger, daemon_id)
        while True:
            try:
                # Heartbeat for telemetry (single-key dict write: GIL-atomic,
                # no lock needed).  Goes stale only if this thread stops
                # cycling — the main loop reports the age every telemetry row.
                agent_state[f"_daemon_{daemon_id}_last_activity_wall"] = time.time()
                _replan_after = None

                # --- Gate: is LLM even enabled? ---
                if not config.llm_enabled():
                    audit({"note": f"daemon_{daemon_id}_no_backend", "enabled": False})
                    time.sleep(interval)
                    continue

                # --- Read shared state (main loop updates it every frame) ---
                agent_lock = agent_state["_lock"]
                with agent_lock:
                    shared_observe = agent_state.get("_shared_observe")
                    shared_menus = agent_state.get("_shared_menus", {})
                    shared_world_map = agent_state.get("_shared_world_map", {})
                    shared_frame = agent_state.get("_shared_frame", 0)
                    rejections = list(agent_state.get("last_rejections", []))
                    player_id = agent_state.get("playerId")
                    world_epoch = agent_state.get("worldEpoch")

                if shared_observe is None or not player_id or not world_epoch:
                    # Not bootstrapped yet; wait for main loop
                    time.sleep(0.5)
                    continue

                # --- Build context + tools (Skill layer / W7 rollback path) ---
                skill_layer = bool(getattr(config, "SKILL_LAYER_ENABLED", False))
                chosen_skill = None
                router_no_match = False
                candidates = None   # skill_layer=False 回退路径无候选集（显式判空，OP2 §4.6-③(c)）
                # T-20261218-005 role resolution (ARCH-20261218-005-ROLE-SPLIT
                # v1.2.1 §5.5): evaluated once per cycle before any branch so
                # _role is defined on every path (None when inactive). Audit
                # only legacy_ctx / manual_missing, once per reason per daemon.
                _role, _role_reason = _role_resolution(daemon_id)
                if (_role_reason in ("legacy_ctx", "manual_missing")
                        and _role_reason not in _role_audit_once):
                    _role_audit_once.add(_role_reason)
                    audit({"note": ("role_split_requires_history_ctx"
                                    if _role_reason == "legacy_ctx"
                                    else "role_split_fallback_missing_manual"),
                           "daemon": daemon_id, "frame": shared_frame,
                           "role": _role})
                if skill_layer:
                    # ARCH-20261209-003 §4 S1/S2: rule_router → index render
                    candidates = strategy_mod.rule_router(
                        shared_observe, shared_menus, shared_world_map,
                        ledger, profile, frame=shared_frame)
                    # §7.3-3 fallback circuit breaker: N consecutive zero-candidate
                    # cycles → audit + relax one notch and recompute once.
                    if not candidates:
                        ledger["zero_candidate_streak"] = ledger.get("zero_candidate_streak", 0) + 1
                        if ledger["zero_candidate_streak"] >= config.FALLBACK_STRIKE_LIMIT:
                            audit({"note": "router_starved",
                                   "streak": ledger["zero_candidate_streak"],
                                   "frame": shared_frame})
                            relaxed = dict(profile)
                            relaxed["ENGAGE_RANGE"] = relaxed.get("ENGAGE_RANGE", 700.0) * 1.5
                            relaxed["EXPAND_MIN"] = relaxed.get("EXPAND_MIN", 1500.0) * 0.5
                            candidates = strategy_mod.rule_router(
                                shared_observe, shared_menus, shared_world_map,
                                ledger, relaxed, frame=shared_frame)
                            ledger["zero_candidate_streak"] = 0
                    else:
                        ledger["zero_candidate_streak"] = 0
                    router_no_match = not candidates
                    if _role:
                        _, candidates = _apply_role_split(daemon_id, "", candidates)
                    # P1-1 (H3): recompute after role filtering — a role with
                    # zero allowed candidates IS a router no-match even when the
                    # global candidate list was non-empty.
                    router_no_match = not candidates
                    skill_tool_ids = [c["skill_id"] for c in candidates]
                    _cur = ledger.get("current_skill")
                    # P1-1 (H3): only pin the previous skill when the active
                    # role may use it (never leak the other daemon's choice
                    # into a role that forbids it).
                    _cur_ok = bool(_cur) and (
                        not _role
                        or _cur in prompt_mod.filter_skills_by_role({_cur}, _role))
                    if _cur_ok and _cur not in skill_tool_ids:
                        skill_tool_ids.append(_cur)
                    if not skill_tool_ids:
                        # P1-1/M5: 99_fallback gets a 2-cycle minimum dwell
                        # (no flap fallback -> candidate -> fallback).
                        ledger["_fallback_cycles"] = int(
                            ledger.get("_fallback_cycles", 0) or 0) + 1
                        skill_tool_ids = ["99_fallback"]
                    elif (int(ledger.get("_fallback_cycles", 0) or 0) == 1
                          and not any(c.get("score", 0) >= 80 for c in candidates)):
                        ledger["_fallback_cycles"] = 2
                        candidates = []
                        router_no_match = True
                        skill_tool_ids = ["99_fallback"]
                    else:
                        ledger["_fallback_cycles"] = 0
                    cycle_tools = tools_mod.tools_for_skills(skill_tool_ids)
                    _ctx_mode = getattr(config, "CTX_MODE", "history")
                    if _ctx_mode == "history":
                        # DESIGN-20261218-B11-CTX-CACHE: static prefix (cached,
                        # DeepSeek prefix-cache hit) + dynamic tail + receipts.
                        _rc_lock_r = agent_state.get("_lock")
                        if _rc_lock_r is not None:
                            with _rc_lock_r:
                                _rcpts = list(agent_state.get("_ctx_receipts", []) or [])
                        else:
                            _rcpts = list(agent_state.get("_ctx_receipts", []) or [])
                        _static_prefix = prompt_mod.build_static_prefix(role=_role)
                        context = prompt_mod.build_dynamic_context(
                            candidates=candidates,
                            observe=shared_observe,
                            world_map=shared_world_map,
                            menus_dict=shared_menus,
                            ledger=ledger,
                            rejections=rejections,
                            player_id=player_id,
                            frame=shared_frame,
                            total_frames=config.TOTAL_FRAMES,
                            role=_role,
                            receipts=_rcpts,
                        )
                        _rcpt_txt = prompt_mod.render_last_receipt(
                            _rcpts,
                            max_rows=getattr(config, "CTX_RECEIPT_MAX", 10),
                            mode=getattr(config, "RECEIPT_MODE", "semantic"),
                            max_chars=getattr(config, "RECEIPT_MAX_CHARS", 1600),
                            ttl_sec=getattr(config, "RECEIPT_TTL_SEC", 90.0),
                        )
                        if _rcpt_txt:
                            context = context + "\n" + _rcpt_txt
                        system_prompt = _static_prefix
                    else:
                        # legacy: unchanged full-inject behavior
                        context = prompt_mod.build_skill_context(
                            candidates=candidates,
                            skill_id=_cur,
                            observe=shared_observe,
                            world_map=shared_world_map,
                            menus_dict=shared_menus,
                            ledger=ledger,
                            rejections=rejections,
                            player_id=player_id,
                            frame=shared_frame,
                            total_frames=config.TOTAL_FRAMES,
                        )
                        system_prompt = prompt_mod.SKILL_SYSTEM_PROMPT
                    ledger["ledger_rows_emitted"] = ledger.get("ledger_rows_emitted", 0) + 1
                else:
                    # W7 rollback path — byte-equivalent with the W7 terminal state
                    context = prompt_mod.build_context(
                        world_data={"playerId": player_id, "worldEpoch": world_epoch,
                                    "frame": shared_frame, "features": [], "anchor_x": anchor[0] if isinstance(anchor,(list,tuple)) else 0, "anchor_y": anchor[1] if isinstance(anchor,(list,tuple)) else 0},
                        observe_data=shared_observe,
                        map_data=shared_world_map,
                        menus_dict=shared_menus,
                        rejections=rejections,
                        # W7 AC5/AC6 behavior guidance: context-only suggestions
                        # (attack/repair candidates).  The LLM decides — hints
                        # never submit anything themselves.
                        hints=strategy_mod.tactical_hints(shared_observe),
                    )
                    system_prompt = prompt_mod.SYSTEM_PROMPT
                    cycle_tools = tools_mod.TOOLS

                # T-20261218-005: role candidate filtering moved above (before
                # context build); system_prompt is never replaced here.

                if getattr(config, "DECISION_SHADOW_ENABLED", False):
                    _sh_cands = [c.get("skill_id") for c in (candidates or [])]
                    _sh_cycle = {
                        "skill_candidates": _sh_cands,
                        "route_reason": (candidates[0].get("reason") if candidates else None),
                        "route_missing_atoms": [],
                        "router_zero_candidate_streak": (
                            ledger.get("zero_candidate_streak", 0)
                            if isinstance(ledger, dict) else 0),
                        "skill_selected": None,
                    }
                    if _policy_prior_mode() != "off":
                        try:
                            _sh_cycle["mlp_prior"] = _policy_prior_cycle_prior(
                                agent_state, candidates or [])
                        except Exception as exc:
                            _sh_cycle["mlp_prior"] = _mlp_prior_stub(
                                "error", ["prior_build:%s" % type(exc).__name__],
                                candidates or [])
                    agent_state["_shadow_cycle"] = _sh_cycle

                # --- MLP drive (B11_POLICY_PRIOR_MODE=drive) -------------------
                # MLP prior picks the skill from the full route candidate list;
                # the LLM is demoted to an executor confined to that skill's
                # tool scope. Prior unavailable -> idle this cycle (never guess).
                _drive_skill = None
                if _policy_prior_mode() == "drive" and skill_layer:
                    _drive_prior = None
                    try:
                        _drive_prior = _policy_prior_cycle_prior(
                            agent_state, candidates or [])
                    except Exception as exc:
                        _drive_prior = _mlp_prior_stub(
                            "error", ["prior_build:%s" % type(exc).__name__],
                            candidates or [])
                    _drive_skill = _drive_choose_skill(_drive_prior)
                    if _drive_skill is None:
                        audit({"note": f"daemon_{daemon_id}_drive_idle",
                               "frame": shared_frame,
                               "prior_status": (_drive_prior or {}).get("status"),
                               "reasons": (_drive_prior or {}).get("reasons")})
                        time.sleep(interval)
                        continue
                    _drive_scopes = ", ".join(
                        tools_mod.SKILL_TOOL_SCOPES.get(_drive_skill, ()) or ())
                    context = (
                        context
                        + "\n-- [MLP_DRIVE] 本周期 skill 已由策略先验(MLP)锁定为 %s。"
                          "第一件事必须是 select_skill(skill_id=\"%s\")；"
                          "本周期只允许调用这些工具: %s；其他动作工具调用会被丢弃。"
                        % (_drive_skill, _drive_skill, _drive_scopes))
                    candidates = [c for c in (candidates or [])
                                  if c.get("skill_id") == _drive_skill] or (candidates or [])
                    audit({"note": f"daemon_{daemon_id}_drive_pick",
                           "frame": shared_frame, "skill": _drive_skill,
                           "prior_status": (_drive_prior or {}).get("status")})

                # V7 AUDIT: LLM 输入留痕（截断版，§4.6-④：context_preview 截
                # B11_AUDIT_CONTEXT_PREVIEW_CHARS（默认 1500），system_prompt
                # 只落长度，日志压力不再放大）
                if _role:
                    audit({
                        "note": f"daemon_{daemon_id}_llm_input",
                        "frame": shared_frame,
                        "system_prompt_len": len(system_prompt or ""),
                        "context_preview": context[:config.AUDIT_CONTEXT_PREVIEW_CHARS] if context else "",
                        "context_len": len(context),
                        "role": _role,
                        "prefix_sha16": hashlib.sha256((system_prompt or "").encode("utf-8")).hexdigest()[:16],
                        "prefix_len": len(system_prompt or ""),
                        "cand_ids": [c["skill_id"] for c in (candidates or [])],
                    })
                else:
                    audit({
                        "note": f"daemon_{daemon_id}_llm_input",
                        "frame": shared_frame,
                        "system_prompt_len": len(system_prompt or ""),
                        "context_preview": context[:config.AUDIT_CONTEXT_PREVIEW_CHARS] if context else "",
                        "context_len": len(context),
                    })
                messages = [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": context},
                ]
                # --- Call LLM (function calling) ---
                _shadow_t0 = time.monotonic()
                try:
                    tool_calls = llm_client.call(
                        messages=messages,
                        tools=cycle_tools,
                        user_id=user_id,
                        timeout=config.LLM_TIMEOUT_SEC,
                    )
                except llm_client.LLMTimeout:
                    consecutive_failures += 1
                    audit({"note": f"daemon_{daemon_id}_timeout", "failures": consecutive_failures})
                    if getattr(config, "DECISION_SHADOW_ENABLED", False):
                        agent_state["_shadow_llm"] = {
                            "latency_ms": round((time.monotonic() - _shadow_t0) * 1000.0, 3),
                            "timeout": True, "error": "LLMTimeout"}
                    _failure_sleep()
                    continue
                except llm_client.LLMHTTPError as exc:
                    consecutive_failures += 1
                    audit({"note": f"daemon_{daemon_id}_http_error",
                           "status": exc.status, "failures": consecutive_failures})
                    if getattr(config, "DECISION_SHADOW_ENABLED", False):
                        agent_state["_shadow_llm"] = {
                            "latency_ms": round((time.monotonic() - _shadow_t0) * 1000.0, 3),
                            "timeout": False, "error": f"LLMHTTPError:{exc.status}"}
                    _failure_sleep()
                    continue
                except llm_client.LLMTransportError as exc:
                    consecutive_failures += 1
                    audit({"note": f"daemon_{daemon_id}_transport_error",
                           "error": type(exc).__name__, "failures": consecutive_failures})
                    if getattr(config, "DECISION_SHADOW_ENABLED", False):
                        agent_state["_shadow_llm"] = {
                            "latency_ms": round((time.monotonic() - _shadow_t0) * 1000.0, 3),
                            "timeout": False, "error": type(exc).__name__}
                    _failure_sleep()
                    continue
                except llm_client.LLMError as exc:
                    consecutive_failures += 1
                    audit({"note": f"daemon_{daemon_id}_llm_error",
                           "error": type(exc).__name__, "failures": consecutive_failures})
                    if getattr(config, "DECISION_SHADOW_ENABLED", False):
                        agent_state["_shadow_llm"] = {
                            "latency_ms": round((time.monotonic() - _shadow_t0) * 1000.0, 3),
                            "timeout": False, "error": type(exc).__name__}
                    _failure_sleep()
                    continue

                consecutive_failures = 0
                _usage = None
                try:
                    _get_usage = getattr(llm_client, "get_last_usage", None)
                    if callable(_get_usage):
                        _usage = _get_usage()
                except Exception:
                    _usage = None
                if isinstance(_usage, dict):
                    _usage_keys = ("requests", "prompt_tokens", "completion_tokens",
                                   "total_tokens", "cached_prompt_tokens", "reasoning_tokens")
                    _usage_vals = {k: int(_usage.get(k) or 0) for k in _usage_keys}
                    audit({
                        "note": f"daemon_{daemon_id}_llm_usage",
                        "frame": shared_frame,
                        "model": getattr(config, "DEEPSEEK_MODEL", ""),
                        **_usage_vals,
                    })
                    with agent_lock:
                        _tot = agent_state.get("_llm_usage_totals")
                        if not isinstance(_tot, dict):
                            _tot = {"calls": 0}
                        for _k, _v in _usage_vals.items():
                            _tot[_k] = int(_tot.get(_k) or 0) + _v
                        _tot["calls"] = int(_tot.get("calls") or 0) + 1
                        agent_state["_llm_usage_totals"] = _tot
                if getattr(config, "DECISION_SHADOW_ENABLED", False):
                    agent_state["_shadow_llm"] = {
                        "latency_ms": round((time.monotonic() - _shadow_t0) * 1000.0, 3),
                        "timeout": False, "error": None}
                # D-USER-20261211-SKILLUNBLOCK：成功调用心跳（主循环据此判定
                # "LLM 后端仍存活"——数据供给判据，fallback 兜底触发的依据）。
                agent_state[f"_daemon_{daemon_id}_ok_wall"] = time.time()

                if not tool_calls:
                    audit({"note": f"daemon_{daemon_id}_empty_response", "frame": shared_frame})
                    _adaptive_sleep(None)
                    continue

                audit({
                    "note": f"daemon_{daemon_id}_tool_calls",
                    "count": len(tool_calls),
                    "names": [tc["name"] for tc in tool_calls],
                    "tool_calls": tool_calls,  # V7: full args
                    "frame": shared_frame,
                })
                # T-20261219-002: select_skill.replan_after_sec → next-call cadence.
                for _tc0 in tool_calls:
                    if isinstance(_tc0, dict) and _tc0.get("name") == "select_skill":
                        _raw_ra = (_tc0.get("args") or {}).get("replan_after_sec")
                        if _raw_ra is not None:
                            try:
                                _raf = float(_raw_ra)
                                if _raf == _raf and _raf > 0:
                                    _replan_after = min(
                                        max(_raf, interval),
                                        float(getattr(config, "LLM_ADAPTIVE_MAX_SEC", 30.0)))
                            except (TypeError, ValueError):
                                pass
                        break

                if _drive_skill:
                    tool_calls, _drive_dropped = _drive_filter_tool_calls(
                        tool_calls, _drive_skill)
                    audit({"note": f"daemon_{daemon_id}_drive_override",
                           "frame": shared_frame, "skill": _drive_skill,
                           "dropped": _drive_dropped,
                           "kept": [tc.get("name") for tc in tool_calls]})
                    for _dn in _drive_dropped:
                        _append_rejection(agent_state, _dn, "", "drive_out_of_scope")
                    if len(tool_calls) <= 1:
                        audit({"note": f"daemon_{daemon_id}_drive_no_action",
                               "frame": shared_frame, "skill": _drive_skill})
                        _adaptive_sleep(_replan_after)
                        continue

                # --- Skill attribution and soft-scope audit (supported actions are not scope-gated) ---
                if skill_layer:
                    candidate_ids = {c["skill_id"] for c in candidates}
                    verdict = strategy_mod.validate_skill_scope(
                        tool_calls, candidate_ids, scopes=tools_mod.SKILL_TOOL_SCOPES)
                    for ev in verdict["events"]:
                        if ev["type"] == "missing_select_skill_allowed":
                            ledger["no_select_skill_count"] = ledger.get("no_select_skill_count", 0) + 1
                            audit({"note": "missing_select_skill_allowed",
                                   "action_count": ev["action_count"], "frame": shared_frame})
                        elif ev["type"] == "skill_not_in_candidates_allowed":
                            ledger["out_of_scope_count"] = ledger.get("out_of_scope_count", 0) + 1
                            audit({"note": "skill_not_in_candidates_allowed",
                                   "chosen": ev["skill_id"], "allowed": True, "frame": shared_frame})
                        elif ev["type"] == "fallback_selected_no_candidates":
                            # W8' fix (DIAG-ROUTER-STARVATION-20261209 §3):
                            # zero-candidate cycle, LLM picked the designed
                            # downgrade target (§7.3/§7.2-P9).  Explicit record
                            # only — envelope skill/routerNoMatch evidence and
                            # telemetry routerNoMatchCount still mark the
                            # cycle; it must not inflate outOfScopeSkillCount.
                            audit({"note": "fallback_selected_no_candidates",
                                   "frame": shared_frame})
                        elif ev["type"] == "tool_out_of_scope_allowed":
                            audit({"note": "tool_out_of_scope_allowed",
                                   "skill": ev["skill_id"], "tool": ev["tool"],
                                   "allowed": True, "frame": shared_frame})
                        elif ev["type"] == "scope_bypass_active":
                            # V5 drift retained档（B11_SCOPE_BYPASS=1）：
                            # 旁路不可静默（ARCH v1.2.1 §4.6-②）
                            audit({"note": "scope_bypass_active",
                                   "skill": ev["skill_id"],
                                   "allowed_calls_count": ev["allowed_calls_count"],
                                   "frame": shared_frame})
                    chosen_skill = verdict.get("chosen_skill")
                    if chosen_skill is None:
                        # Defensive attribution fallback only; never discard
                        # action calls because Skill attribution was missing.
                        chosen_skill = ledger.get("current_skill") or (
                            candidates[0]["skill_id"] if candidates else "99_fallback")
                        audit({"note": "skill_attribution_fallback_allowed",
                               "skill": chosen_skill, "frame": shared_frame})
                    # W8 report §5: chosen_skill was never persisted, so the
                    # online routing divergence rate could not be reconstructed
                    # from evidence.  Persist every cycle's selection.
                    audit({"note": "skill_selected",
                           "skill": chosen_skill, "frame": shared_frame})
                    if chosen_skill != ledger.get("current_skill"):
                        ledger["step_no"] = 0
                    ledger["current_skill"] = chosen_skill
                    ledger["updated_wall"] = time.time()
                    if getattr(config, "DECISION_SHADOW_ENABLED", False):
                        _sh_c = dict(agent_state.get("_shadow_cycle") or {})
                        _sh_c["skill_selected"] = chosen_skill
                        agent_state["_shadow_cycle"] = _sh_c
                    ledger["step_no"] = ledger.get("step_no", 0) + 1
                    for r in verdict["rejected_calls"]:
                        _rc_name = r["call"].get("name", "?")
                        _rc_reason = r["reason"]
                        _append_rejection(agent_state, _rc_name, "", _rc_reason)
                        # DESIGN-20261218-B11-CTX-CACHE: record rejection for next-cycle receipts.
                        _rc_lock = agent_state.get("_lock")
                        if _rc_lock is not None:
                            try:
                                with _rc_lock:
                                    _rc_q = agent_state.setdefault(
                                        "_ctx_receipts", deque(maxlen=64))
                                    _rc_q.appendleft({
                                        "ts": time.time(),
                                        "daemon": daemon_id,
                                        "kind": "scope_rejected",
                                        "fp": _rc_name,
                                        "status": "rejected",
                                        "reason": _rc_reason,
                                        "detail": "",
                                    })
                            except Exception:
                                pass
                    tool_calls = verdict["allowed_calls"]
                    if not tool_calls:
                        # select_skill only — nothing to submit this cycle
                        _adaptive_sleep(_replan_after)
                        continue

                # --- Translate each tool_call to SDK intents ---
                for tc in tool_calls:
                    name = tc["name"]
                    args = tc["args"]

                    try:
                        intents = strategy_mod.translate_tool_call(
                            name=name,
                            args=args,
                            menus=shared_menus,
                            observation=shared_observe,
                            world_map=shared_world_map,
                            world_epoch=world_epoch,
                            ledger=(ledger if config.SKILL_LAYER_ENABLED else None),  # 豁免 A2（§4.8-②）：§4.7 烂尾感知拦截；None 时 strategy 侧降级
                        )
                    except strategy_mod.ToolValidationError as exc:
                        # Menu mismatch / bad actionId → surface as rejection feedback
                        audit({
                            "note": f"daemon_{daemon_id}_tool_validation_error",
                            "tool": name, "reason": exc.reason, "detail": exc.detail,
                        })
                        _shadow_note_tool_error(agent_state, "validation_error", name,
                                                f"{exc.reason}:{exc.detail}")
                        _append_rejection(agent_state, name,
                                          args.get("action") or args.get("actor") or args.get("builder") or "",
                                          f"validation:{exc.reason}:{exc.detail}")
                        # DESIGN-20261218-B11-CTX-CACHE: record validation rejection for next-cycle receipts.
                        _rc_lock2 = agent_state.get("_lock")
                        if _rc_lock2 is not None:
                            try:
                                with _rc_lock2:
                                    _rc_q2 = agent_state.setdefault(
                                        "_ctx_receipts", deque(maxlen=64))
                                    _rc_q2.appendleft({
                                        "ts": time.time(),
                                        "daemon": daemon_id,
                                        "kind": "validation_rejected",
                                        "fp": name,
                                        "status": "rejected",
                                        "reason": exc.reason,
                                        "detail": str(exc.detail)[:200] if exc.detail else "",
                                    })
                            except Exception:
                                pass
                        continue
                    except strategy_mod.TranslationError as exc:
                        audit({
                            "note": f"daemon_{daemon_id}_translation_error",
                            "tool": name, "error": str(exc)[:200],
                        })
                        _shadow_note_tool_error(agent_state, "translation_error", name, str(exc))
                        continue
                    except Exception as exc:
                        audit({
                            "note": f"daemon_{daemon_id}_translate_uncaught",
                            "tool": name, "error": f"{type(exc).__name__}:{str(exc)[:120]}",
                        })
                        _shadow_note_tool_error(agent_state, "translation_error", name,
                                                f"{type(exc).__name__}:{exc}")
                        continue

                    # --- Deposit intents as envelopes (FIFO, never overwrite) ---
                    for sdk_intent in intents:
                        route = sdk_intent["route"]
                        intent_body = sdk_intent["intent"]

                        # Optional code-side deferral; rebase onto latest game
                        # time from shared observe so API latency does not eat
                        # the requested defer window.
                        defer_ms = sdk_intent.get("defer_until_game_ms")
                        if defer_ms is not None and sdk_intent.get("defer_sec") is not None:
                            try:
                                with agent_lock:
                                    _obs_now = agent_state.get("_shared_observe") or {}
                                _now_ms = float(_obs_now.get("gameTimeMs") or 0)
                                if _now_ms > 0:
                                    defer_ms = int(round(_now_ms + float(sdk_intent["defer_sec"]) * 1000.0))
                            except (TypeError, ValueError):
                                pass
                        _auto_defer_reason = sdk_intent.get("auto_defer_reason")

                        seq_val = next(seq_counter)
                        envelope = _make_envelope(
                            seq_val, route, intent_body,
                            sdk_intent.get("kind") or intent_body.get("kind"),
                            defer_ms, chosen_skill, router_no_match, skill_layer,
                            daemon_id=daemon_id)

                        # ARCH-20261218-003-RECEIPT-V2 (REVIEW M1): write the
                        # pending receipt BEFORE the envelope becomes visible to
                        # the consume loop, so a fast consume can always update it.
                        try:
                            _append_receipt_pending(agent_state, {
                                "ts": time.time(),
                                "daemon": daemon_id,
                                "kind": envelope["kind"] or "?",
                                "fp": envelope["intent_id"],
                                "rid": envelope["intent_id"],
                                "status": "pending",
                                "http": None,
                                "reason": "",
                                "detail": route,
                                "sig": _receipt_sig(name, args),
                                "actor": envelope["actor_key"],
                                "skill": chosen_skill,
                                "frame": shared_frame,
                            })
                        except Exception:
                            pass

                        if defer_ms is not None and _auto_defer_reason:
                            _is_dup = False
                            with deferred_lock:
                                _is_dup = any(
                                    e.get("route") == route and e.get("intent") == intent_body
                                    for e in deferred_intents)
                            if _is_dup:
                                try:
                                    _update_receipt_result(
                                        agent_state, envelope["intent_id"],
                                        status="dropped", reason="auto_defer_duplicate")
                                except Exception:
                                    pass
                                audit({"note": f"daemon_{daemon_id}_auto_defer_duplicate_skipped",
                                       "intent_id": envelope["intent_id"],
                                       "actor": envelope["actor_key"],
                                       "kind": envelope["kind"] or "?"})
                                continue

                        _dropped_env = None
                        if defer_ms is None:
                            with pending_intents_lock:
                                # W8 fix (T-20261209-003 R1): actor_key lives on
                                # the envelope (computed in _make_envelope) — it
                                # is NOT a daemon-loop local.  The three bare
                                # references here raised NameError on every
                                # action cycle (W8 report §2), silently eaten by
                                # the catch-all below.
                                q = pending_intents.setdefault(envelope["actor_key"], deque())
                                if config.PENDING_QUEUE_MAX_PER_ACTOR and len(q) >= config.PENDING_QUEUE_MAX_PER_ACTOR:
                                    _dropped_env = q.popleft()
                                    audit({"note": f"daemon_{daemon_id}_pending_overflow_drop_oldest",
                                           "actor": envelope["actor_key"]})
                                q.append(envelope)
                            if _dropped_env is not None:
                                try:
                                    _update_receipt_result(
                                        agent_state, _dropped_env.get("intent_id"),
                                        status="dropped", reason="pending_overflow")
                                except Exception:
                                    pass
                        else:
                            with deferred_lock:
                                if config.DEFERRED_QUEUE_MAX and len(deferred_intents) >= config.DEFERRED_QUEUE_MAX:
                                    _dropped_env = deferred_intents.pop(0)
                                    audit({"note": f"daemon_{daemon_id}_deferred_overflow_drop_oldest"})
                                deferred_intents.append(envelope)
                            if _dropped_env is not None:
                                try:
                                    _update_receipt_result(
                                        agent_state, _dropped_env.get("intent_id"),
                                        status="dropped", reason="deferred_overflow")
                                except Exception:
                                    pass

                        audit({
                            "note": f"daemon_{daemon_id}_intent_deposited",
                            "intent_id": envelope["intent_id"],
                            "seq": envelope["seq"],
                            "route": route, "actor": envelope["actor_key"], "kind": envelope["kind"] or "?",
                            "defer_until_game_ms": defer_ms,
                        })
                        if _auto_defer_reason:
                            audit({"note": f"daemon_{daemon_id}_auto_deferred",
                                   "intent_id": envelope["intent_id"],
                                   "reason": _auto_defer_reason,
                                   "defer_sec": sdk_intent.get("defer_sec"),
                                   "defer_until_game_ms": defer_ms,
                                   "frame": shared_frame})

                _adaptive_sleep(_replan_after)

            except Exception as exc:
                # Defensive catch-all — the daemon must never exit because of
                # a single failed iteration.  The audit call itself is guarded:
                # if the audit channel fails (log full/closed), fall back to
                # stderr and keep looping.  Only an external stop ends this
                # thread — never an exception, never a return.
                try:
                    audit({
                        "note": f"daemon_{daemon_id}_uncaught_exception",
                        "error": f"{type(exc).__name__}:{str(exc)[:120]}",
                        # W8 report §2: uncaught_exception rows had no frame —
                        # post-mortem could only locate them by line order.
                        "frame": agent_state.get("_shared_frame", 0),
                    })
                except Exception:
                    sys.stderr.write(
                        f"[B11] daemon_{daemon_id} uncaught "
                        f"{type(exc).__name__}:{str(exc)[:120]} (audit unavailable)\n"
                    )
                    sys.stderr.flush()
                time.sleep(5)

    return daemon_loop


def _append_rejection(agent_state: dict, tool_name: str, action_id: str, reason: str):
    """Append a rejection to the ring buffer (max 5 entries, LRU)."""
    lock = agent_state.get("_lock")
    if lock is None:
        return
    with lock:
        buf = agent_state.setdefault("last_rejections", [])
        buf.append({
            "tool": tool_name,
            "action_id": action_id,
            "reason": reason,
        })
        if len(buf) > 5:
            # Keep only the most recent 5
            agent_state["last_rejections"] = buf[-5:]


# ---------------------------------------------------------------------------
# Skill layer pure helpers (ARCH-20261209-003 §9) — module-level for offline
# self-test (W3); the daemon/main closures call these instead of inlining.
# ---------------------------------------------------------------------------

def _make_envelope(seq_val: int, route: str, intent_body: dict,
                   kind: str | None, defer_ms, chosen_skill, router_no_match,
                   skill_layer: bool, daemon_id: str | None = None) -> dict:
    """Assemble one IntentEnvelope (identical to the W7 layout plus, on the
    skill path only, the envelope-level "skill"/"routerNoMatch" keys — same
    W7 "kind" precedent: never part of the intent 10-key whitelist / wire body).
    """
    actor_key: str
    if route == "actions":
        actor_key = intent_body.get("actorId", f"unknown-{uuid.uuid4().hex[:6]}")
    else:  # commands
        subs = intent_body.get("subjects", [])
        actor_key = subs[0] if subs else f"unknown-{uuid.uuid4().hex[:6]}"
    return {
        "daemon_id": daemon_id,            # 观测字段：真实 daemon A/B 归属（不做决策拦截）
        "intent_id": f"i-{seq_val:06d}",   # §6.1: envelope-level id
        "seq": seq_val,                    # global monotonic FIFO
        "actor_key": actor_key,
        "route": route,
        # Envelope-level semantic kind (W6 O-3): train → "produce",
        # upgrade → "upgrade", commands intents carry their native kind.
        "kind": kind,
        # ARCH-20261209-003 §9: envelope-level skill field (skill path only)
        "skill": chosen_skill if skill_layer else None,
        "routerNoMatch": router_no_match if skill_layer else False,
        "intent": intent_body,             # stays inside the SDK 10-key whitelist
        "defer_until_game_ms": defer_ms,
    }


def _receipt_sig(tool_name, args) -> str:
    """Canonical one-line action signature for the receipt ledger (§6.1)."""
    import re as _re
    a = args if isinstance(args, dict) else {}

    def _coord(v):
        try:
            return str(int(round(float(v))))
        except (TypeError, ValueError):
            return None

    def _pt_txt(pt):
        if not isinstance(pt, dict):
            return ""
        x = _coord(pt.get("x"))
        y = _coord(pt.get("y"))
        if x is None or y is None:
            return ""
        return f"@({x},{y})"

    def _sub_key(v):
        s = str(v)
        try:
            return (0, int(s), s)
        except ValueError:
            return (1, 0, s)

    def _subs(v):
        try:
            items = sorted({str(x) for x in (v or [])}, key=_sub_key)
        except TypeError:
            items = [str(v)]
        if len(items) > 6:
            return ",".join(items[:6]) + f"+{len(items) - 6}"
        return ",".join(items)

    name = str(tool_name or "?")
    if name == "build":
        action = a.get("action") or a.get("buildType") or "?"
        s = f"build {action}"
        if a.get("builder") is not None:
            s += f" builder={a.get('builder')}"
        _pt = _pt_txt(a.get("point") if isinstance(a.get("point"), dict) else a)
        if _pt:
            s += f" {_pt}"
    elif name == "train":
        s = f"train {a.get('action') or '?'}"
        if a.get("factory") is not None:
            s += f" factory={a.get('factory')}"
    elif name == "upgrade":
        s = f"upgrade {a.get('action') or '?'}"
        if a.get("actor") is not None:
            s += f" actor={a.get('actor')}"
    elif name == "attack_unit":
        s = "attack_unit"
        if a.get("subjects"):
            s += f" [{_subs(a.get('subjects'))}]"
        if a.get("target_id") is not None:
            s += f" -> target={a.get('target_id')}"
    elif name == "attack_move":
        _pt = _pt_txt(a.get("point") if isinstance(a.get("point"), dict) else a)
        s = "attack_move"
        if a.get("subjects"):
            s += f" [{_subs(a.get('subjects'))}]"
        if _pt:
            s += f" -> {_pt}"
    elif name == "move":
        _pt = _pt_txt(a.get("point") if isinstance(a.get("point"), dict) else a)
        s = "move"
        if a.get("subjects"):
            s += f" [{_subs(a.get('subjects'))}]"
        if _pt:
            s += f" -> {_pt}"
    elif name == "repair":
        subs = a.get("subjects")
        actor = subs[0] if isinstance(subs, (list, tuple)) and subs else a.get("actor")
        target = a.get("target_id", a.get("target"))
        s = "repair"
        if actor is not None:
            s += f" actor={actor}"
        if target is not None:
            s += f" target={target}"
    elif name == "stop":
        s = "stop"
        if a.get("subjects"):
            s += f" [{_subs(a.get('subjects'))}]"
    elif name == "set_attack_mode":
        s = "set_attack_mode"
        if a.get("subjects"):
            s += f" [{_subs(a.get('subjects'))}]"
        mode = a.get("stance", a.get("mode"))
        if mode is not None:
            s += f" mode={mode}"
    else:
        keys = [k for k in sorted(a) if a[k] is not None][:3]
        kv = " ".join(f"{k}={a[k]}" for k in keys)
        s = f"{name} {kv}".strip()
    s = _re.sub(r"[\x00-\x1f\x7f]+", " ", str(s))
    s = _re.sub(r"\s+", " ", s).strip()
    return s[:72]


def _receipt_reason(reply_data) -> str:
    """Short single-line reason from an SDK reply payload (error [+ retryable])."""
    import re as _re
    if not isinstance(reply_data, dict):
        return ""
    err = reply_data.get("error")
    if err is None:
        err = reply_data.get("result")
    if err is None:
        return ""
    txt = _re.sub(r"[\x00-\x1f\x7f]+", " ", str(err))
    txt = _re.sub(r"\s+", " ", txt).strip()[:48]
    if reply_data.get("retryable") is True:
        txt += "(retryable)"
    return txt


def _append_receipt_pending(agent_state: dict, entry: dict) -> None:
    """Append one pending receipt under agent_state['_lock'] (exception-isolated)."""
    lock = agent_state.get("_lock")
    try:
        if lock is not None:
            with lock:
                agent_state.setdefault("_ctx_receipts", deque(maxlen=64)).appendleft(entry)
        else:
            agent_state.setdefault("_ctx_receipts", deque(maxlen=64)).appendleft(entry)
    except Exception:
        pass


def _update_receipt_result(agent_state: dict, intent_id, http=None,
                           reply_data=None, status=None, reason=None) -> bool:
    """Write the real consume outcome back into a pending receipt (idempotent).

    status=None -> "ok" if http==200 else "rejected"; reason from reply_data's
    short `error` field (+ "(retryable)"). Explicit `status` (e.g. "dropped")
    is used for queue overflow. Terminal entries are never overwritten.
    """
    if not intent_id:
        return False

    def _apply():
        q = agent_state.get("_ctx_receipts")
        if q is None:
            return False
        for rc in list(q):
            if not isinstance(rc, dict):
                continue
            if rc.get("rid") is not None:
                if rc.get("rid") != intent_id:
                    continue
            elif rc.get("fp") != intent_id:
                continue
            if rc.get("status") != "pending":
                return False
            if status is not None:
                rc["status"] = status
                rs = str(reason or "")
                rc["reason"] = _receipt_reason({"error": rs}) if rs else ""
                if http is not None:
                    rc["http"] = http
            else:
                if http is None:
                    return False
                rc["http"] = http
                if http == 200:
                    rc["status"] = "ok"
                    rc["reason"] = ""
                else:
                    rc["status"] = "rejected"
                    rc["reason"] = _receipt_reason(reply_data)
            rc["done_ts"] = time.time()
            return True
        return False

    lock = agent_state.get("_lock")
    try:
        if lock is not None:
            with lock:
                return _apply()
        return _apply()
    except Exception:
        return False


def _receipt_writeback(agent_state, env, reply):
    """Consume-side receipt write-back helper (ARCH §6.3).

    main() calls this with its `state` dict after submit(); factored out so
    the production call point can be unit-tested with a fake reply.
    """
    return _update_receipt_result(agent_state, env.get("intent_id"),
                                  http=reply.status, reply_data=reply.data)


def _evidence_row(env: dict, rid: str, reply, frame: int, game_ms: int,
                  ledger: dict | None, skill_layer: bool) -> dict:
    """Build one evidence.jsonl row (ARCH-20261208-002 §10 W4 + §9/§9.1
    extension of ARCH-20261209-003, gated on skill_layer so the rollback path
    emits byte-identical rows to the W7 terminal state).

    §9.1 target fields: target_id / target_hp / target_hp_max come from the
    ledger unit-HP cache (latest observe snapshot before submission);
    target missing → target_hp=null, target_hp_missing=true with
    target_missing_reason ∈ {dead, not_in_witness} — never silently dropped.
    """
    kind = env.get("kind") or env["intent"].get("kind")
    if not kind and env["route"] == "actions":
        kind = "produce"  # route=actions intents are produce/upgrade menu actions
    is_b = kind in ("stop", "set_attack_mode")
    row = {
        "daemon_id": env.get("daemon_id"),  # 观测字段：真实 A/B，不与 evidenceType 混用
        "intent_id": env["intent_id"],
        "request_id": rid,
        "seq": env["seq"],
        "actor": env["actor_key"],
        "route": env["route"],
        "kind": kind or "?",
        "frame": frame,
        "gameTimeMs": game_ms,
        "httpStatus": reply.status,
        "result": reply.data.get("result") if isinstance(reply.data, dict) else None,
        "evidenceType": "B" if is_b else "A",
    }
    if is_b:
        row["engine_submitted_only"] = True
    if skill_layer:
        row["skill"] = env.get("skill")
        row["routerNoMatch"] = bool(env.get("routerNoMatch"))
        tgt = env["intent"].get("targetId")
        if tgt is not None:
            tgt = str(tgt)
            row["target_id"] = tgt
            snap = (ledger or {}).get("unit_hp_cache", {}).get(tgt)
            if snap is None:
                # G11 evidence-only fallback: visible enemy HP cache (read-only)
                snap = (ledger or {}).get("visible_enemy_hp_cache", {}).get(tgt)
            if snap is not None:
                row["target_hp"] = snap[0]
                row["target_hp_max"] = snap[1]
                row["target_hp_missing"] = False
            else:
                row["target_hp"] = None
                row["target_hp_max"] = None
                row["target_hp_missing"] = True
                row["target_missing_reason"] = (
                    "dead" if tgt in (ledger or {}).get("unit_dead", set())
                    else "not_in_witness")
        else:
            row["target_id"] = None
            row["target_hp"] = None
            row["target_hp_missing"] = False
    return row


# ---------------------------------------------------------------------------
# D3 decision shadow log (ARCH-20261216-LLM-SKILL-IMPROVEMENT v1.2.0 §4.2 c)
# Append-only <out>/decision_shadow.jsonl; default off (config.DECISION_SHADOW_ENABLED
# False -> no file, zero behaviour change). Exception-isolated; size-capped with a
# single shadow_log_capped marker; never mutates record/candidates/intents.
# ---------------------------------------------------------------------------
DECISION_SHADOW_SCHEMA = "decision-shadow/1"
_DECISION_SHADOW_CAPPED: set = set()


def _shadow_cfg_get(cfg, name, default):
    if isinstance(cfg, dict):
        return cfg.get(name, default)
    return getattr(cfg, name, default)


def append_decision_shadow(record, out_dir, cfg=None):
    """Append one decision-shadow JSON line; return status dict, never raise.

    cfg may be the config module or a dict with DECISION_SHADOW_ENABLED,
    DECISION_SHADOW_MAX_BYTES and optional audit callback.
    """
    try:
        enabled = bool(_shadow_cfg_get(cfg, "DECISION_SHADOW_ENABLED", False))
        if not enabled:
            return {"written": False, "reason": "disabled"}
        max_bytes = int(_shadow_cfg_get(cfg, "DECISION_SHADOW_MAX_BYTES", 20 * 1024 * 1024))
        out = Path(out_dir)
        path = out / "decision_shadow.jsonl"
        payload = dict(record or {})
        payload.setdefault("schema", DECISION_SHADOW_SCHEMA)
        payload.setdefault("ts_ms", int(time.time() * 1000))
        line = json.dumps(payload, ensure_ascii=False, allow_nan=False, default=str) + "\n"
        raw = line.encode("utf-8")
        key = str(path)
        if key in _DECISION_SHADOW_CAPPED:
            return {"written": False, "reason": "capped"}
        size = path.stat().st_size if path.exists() else 0
        if max_bytes >= 0 and size + len(raw) > max_bytes:
            _DECISION_SHADOW_CAPPED.add(key)
            audit = _shadow_cfg_get(cfg, "audit", None)
            if callable(audit):
                try:
                    audit({"note": "shadow_log_capped", "size_bytes": size,
                           "max_bytes": max_bytes})
                except Exception:
                    pass
            try:
                out.mkdir(parents=True, exist_ok=True)
                marker = {
                    "schema": DECISION_SHADOW_SCHEMA,
                    "note": "shadow_log_capped",
                    "ts_ms": int(time.time() * 1000),
                    "size_bytes": size,
                    "max_bytes": max_bytes,
                }
                with path.open("a", encoding="utf-8") as fh:
                    fh.write(json.dumps(marker, ensure_ascii=False) + "\n")
            except Exception:
                pass
            return {"written": False, "reason": "capped", "marker_written": True}
        out.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as fh:
            fh.write(line)
        return {"written": True, "bytes": len(raw)}
    except Exception as exc:
        return {"written": False, "reason": "error:" + type(exc).__name__}


def _shadow_effect_for_status(status):
    if status == 200:
        return "submitted"
    if status in (400, 401, 403, 404, 409, 422):
        return "sdk_rejected"
    return "unknown"


def _shadow_tool_name(kind, route):
    if route == "actions":
        if kind == "upgrade":
            return "upgrade"
        return "train"
    if kind == "attack":
        return "attack_unit"
    return kind or "?"


def _shadow_note_tool_error(agent_state, etype, tool, error):
    """Queue one daemon-side translation/validation error for the next shadow write."""
    if not getattr(config, "DECISION_SHADOW_ENABLED", False):
        return
    try:
        errs = agent_state.setdefault("_shadow_tool_errors", [])
        if len(errs) < 100:
            errs.append({"type": etype, "tool": tool, "error": str(error)[:200]})
    except Exception:
        pass


# ---------------------------------------------------------------------------
# MLP policy-prior shadow helpers (T-20261218-004)
# Read observe + rule_router candidates; write ONLY the `mlp_prior` field of
# decision_shadow records. Never mutates candidates / intents / payload / LLM
# calls; default off (POLICY_PRIOR_MODE="off") does zero work and imports no
# torch/mlp_scorer modules.
# ---------------------------------------------------------------------------
MLP_PRIOR_SCHEMA = "mlp-prior-shadow/1"
_POLICY_PRIOR_SCORER = None
_POLICY_PRIOR_SCORER_LOCK = threading.Lock()


def _policy_prior_mode() -> str:
    mode = str(getattr(config, "POLICY_PRIOR_MODE", "off") or "off").strip().lower()
    return mode if mode in ("off", "shadow", "tiebreak", "drive") else "off"


def _policy_prior_active() -> bool:
    """True only when both D3 shadow log and a non-off prior mode are enabled."""
    return (bool(getattr(config, "DECISION_SHADOW_ENABLED", False))
            and _policy_prior_mode() in ("shadow", "tiebreak", "drive"))


def _reset_policy_prior_scorer_cache():
    """Test hook: drop cached scorer so weights-dir/config changes take effect."""
    global _POLICY_PRIOR_SCORER
    with _POLICY_PRIOR_SCORER_LOCK:
        _POLICY_PRIOR_SCORER = None


def _get_mlp_scorer():
    """Lazy singleton; imports torch/mlp_scorer only when shadow scoring is on."""
    global _POLICY_PRIOR_SCORER
    import mlp_scorer
    wdir = getattr(config, "POLICY_PRIOR_WEIGHTS_DIR", None)
    want = os.path.abspath(str(wdir)) if wdir else None
    with _POLICY_PRIOR_SCORER_LOCK:
        cur = _POLICY_PRIOR_SCORER
        if cur is None or getattr(cur, "weights_dir", None) != want:
            _POLICY_PRIOR_SCORER = mlp_scorer.PriorScorer(wdir)
        return _POLICY_PRIOR_SCORER


def _mlp_prior_stub(status, reasons, candidates=None):
    cands = []
    for c in (candidates or []):
        if isinstance(c, dict):
            cands.append(c)
    try:
        import mlp_scorer
        return mlp_scorer.stub_prior(status, reasons, cands)
    except Exception:
        return {
            "schema": MLP_PRIOR_SCHEMA,
            "model_sha256": None,
            "feature_version": "sdk-v2-temporal-609d/1",
            "status": str(status),
            "reasons": [str(r) for r in (reasons or [])],
            "candidate_ids": [str(c.get("skill_id")) for c in cands],
            "scores": [],
            "rule_scores": [float(c.get("score") or 0.0) for c in cands],
            "latency_ms": 0.0,
        }


def _policy_prior_frame_score(observe, frame):
    """Called once per main-loop observe when shadow prior is active; never raises."""
    scorer = _get_mlp_scorer()
    return scorer.score_frame(observe, frame=frame)


def _policy_prior_cycle_prior(agent_state, candidates):
    """Build mlp_prior block for this daemon cycle from latest cached frame probs."""
    mode = _policy_prior_mode()
    if mode == "tiebreak":
        return _mlp_prior_stub("skipped", ["tiebreak_not_implemented"], candidates)
    if mode not in ("shadow", "drive"):
        return None
    frame_res = agent_state.get("_mlp_frame")
    if frame_res is None:
        return _mlp_prior_stub("skipped", ["no_frame_cache"], candidates)
    try:
        scorer = _get_mlp_scorer()
        return scorer.prior_from_candidates(frame_res, candidates or [])
    except Exception as exc:
        return _mlp_prior_stub("error", ["scorer_error:%s" % type(exc).__name__], candidates)


def _attach_mlp_prior(record, sh_ctx):
    """Attach mlp_prior to a shadow record only when prior mode is non-off."""
    mode = _policy_prior_mode()
    if not bool(getattr(config, "DECISION_SHADOW_ENABLED", False)) or mode == "off":
        return record
    prior = (sh_ctx or {}).get("mlp_prior")
    if prior is None:
        ids = list((sh_ctx or {}).get("skill_candidates") or [])
        prior = _mlp_prior_stub("skipped", ["no_daemon_prior"],
                                [{"skill_id": s} for s in ids])
    record["mlp_prior"] = prior
    return record


def _drive_choose_skill(prior):
    """Pick the MLP-preferred candidate skill from an ok mlp_prior block."""
    if not isinstance(prior, dict) or prior.get("status") != "ok":
        return None
    ids = prior.get("candidate_ids") or []
    scores = prior.get("scores") or []
    if not ids or len(ids) != len(scores):
        return None
    try:
        best = max(range(len(scores)), key=lambda i: float(scores[i]))
        return str(ids[best])
    except Exception:
        return None


def _drive_filter_tool_calls(tool_calls, skill_id):
    """Force select_skill to the MLP-chosen skill; drop out-of-scope calls.

    Returns (kept_tool_calls, dropped_names). Meta-tools note/query/expand
    emit no SDK intents and are always kept.
    """
    try:
        import tools as _tools
        allowed = set((_tools.SKILL_TOOL_SCOPES or {}).get(skill_id, ()) or ())
    except Exception:
        allowed = set()
    allowed |= {"note", "query", "expand"}
    kept = []
    dropped = []
    for tc in (tool_calls or []):
        name = (tc or {}).get("name")
        if name == "select_skill":
            continue
        if name in allowed:
            kept.append(tc)
        else:
            dropped.append(str(name))
    forced = {"name": "select_skill",
              "args": {"skill_id": str(skill_id), "step_intent": "mlp_drive"}}
    return [forced] + kept, dropped


# ---------------------------------------------------------------------------
# OP2 consume-gate helpers (ARCH-20261210-002 v1.2.1 §4.2) — module-level for
# offline self-test (C13); the main() consume loop calls these.
# D-USER-20261211-SKILLUNBLOCK 终态：open passthrough——任何指纹（含 produce）
# 永不 skip，照常提交，重试节奏由 skills/ 数据文件决定；原 produce 豁免 gate
# （三查 idle + 帧基准 + 双闸限频 + 局级上限）已整体删除。
# ---------------------------------------------------------------------------

def _consume_dedup_gate(env: dict, fp: str, actor: str, active_intents: dict,
                        ledger: dict, observation: dict, frame: int,
                        now_wall: float, counts, audit) -> tuple[str, bool]:
    """Decide one envelope against the dedup gate. Returns (action, exempted)
    with action ∈ {"submit","skip"}; exempted always False (kept for the
    _consume_record_submit signature compatibility).

    ── D-USER-20261210-GATES-OPEN + D-USER-20261211-SKILLUNBLOCK ──
    不得拦截/丢弃 LLM 任何意图：重复指纹照常提交（open passthrough），由引擎
    回执反馈 LLM，由它自行决定是否重试（冷却节奏在
    skills/40_production/produce_retry.md）。每次 passthrough 落 audit 事件
    （llm_intent_dedup_open_passthrough，kind/actor/frame 全记录）供频次取证；
    桶时间戳仍刷新（保持"重复提交"观测口径连续）。
    D-USER-20261211-SKILLUNBLOCK：原 OP2 produce 豁免分支（三查 idle + 帧基准
    + 双闸限频 + 局级上限——.py 重试决策）连同其不可达 legacy dedup-skip 分支
    一并删除；.py 终态 = 数据供给 + 路由引擎 + 协议转换，重试与否全权在 skill。
    """
    if fp in active_intents.get(actor, {}):
        counts["dedupOpenPassthrough"] = counts.get("dedupOpenPassthrough", 0) + 1
        audit({"note": "llm_intent_dedup_open_passthrough",
               "intent_id": env["intent_id"], "kind": env.get("kind"),
               "actor": actor, "frame": frame})
        active_intents[actor][fp] = now_wall
    return "submit", False


def _consume_record_submit(actor: str, fp: str, active_intents: dict,
                           now_wall: float, exempted: bool) -> None:
    """Post-submit bucket rule (F-REV-2): regular submissions (including the
    first produce submission and every build/upgrade/move kind) are
    unconditionally bucketed; ONLY exempted submissions skip bucketing so the
    exemption cadence stays owned by the gate + fold."""
    if not exempted:
        active_intents.setdefault(actor, {})[fp] = now_wall


# ---------------------------------------------------------------------------
# T-20261218-005 role resolution (ARCH-20261218-005-ROLE-SPLIT v1.2.1 §5.5)
# Pure functions: no audit / ledger / frame side effects. The daemon loop
# emits the one-time legacy_ctx / manual_missing audits itself.
# ---------------------------------------------------------------------------
_ROLE_BY_DAEMON = {"A": "economy", "B": "military"}


def _role_name_for(daemon_id):
    """Pure map: "A" -> "economy", "B" -> "military", others -> None."""
    return _ROLE_BY_DAEMON.get(daemon_id)


def _role_resolution(daemon_id, *, role_split=None, ctx_mode=None,
                     skill_layer=None, manuals_exist=None):
    """Return (role|None, reason).

    Defaults read config / prompt live. reason is one of:
    ok, unknown_daemon, split_off, legacy_ctx, skill_layer_off, manual_missing.
    Only reason == "ok" yields a non-None role.
    """
    if _role_name_for(daemon_id) is None:
        return None, "unknown_daemon"
    if role_split is None:
        role_split = getattr(config, "ROLE_SPLIT", "0")
    if role_split != "1":
        return None, "split_off"
    if ctx_mode is None:
        ctx_mode = getattr(config, "CTX_MODE", "history")
    if ctx_mode != "history":
        return None, "legacy_ctx"
    if skill_layer is None:
        skill_layer = bool(getattr(config, "SKILL_LAYER_ENABLED", False))
    if not skill_layer:
        return None, "skill_layer_off"
    role = _role_name_for(daemon_id)
    if manuals_exist is None:
        manuals_exist = prompt_mod.role_manual_available(role)
    if not manuals_exist:
        return None, "manual_missing"
    return role, "ok"


def _apply_role_split(daemon_id: str, system_prompt: str, candidates):
    """T-20261218-005 role split: prompt-layer candidate filter only.

    Role active iff _role_resolution(daemon_id) is (role, "ok"): ROLE_SPLIT=1
    AND CTX_MODE=history AND SKILL_LAYER_ENABLED AND the handbook exists.
    The system prompt is never replaced (identity); candidates are filtered
    to the role's skill set (including 99_fallback), preserving input order.
    candidates=None / [] pass through unchanged (explicit emptiness check).
    """
    _role, _ = _role_resolution(daemon_id)
    if not _role:
        return system_prompt, candidates
    if candidates:
        _allowed = prompt_mod.filter_skills_by_role(
            set(c["skill_id"] for c in candidates), _role)
        candidates = [c for c in candidates if c["skill_id"] in _allowed]
    return system_prompt, candidates


# ---------------------------------------------------------------------------
# Fallback minimum guarantee helper (D-USER-20261211-SKILLUNBLOCK)
# ---------------------------------------------------------------------------

def _llm_backend_unavailable(state: dict, daemon_threads: list,
                             began: float, now_wall: float) -> bool:
    """判定 LLM 后端死亡/不可用（fallback 兜底 STOP 的唯一触发依据）。

    D-USER-20261211-SKILLUNBLOCK：.py 不再因"LLM intent 空闲/过期"接管发
    STOP（CNKD 2026-12-11 14:45 局 177 条 fallback STOP 取证）。仅在：
      ① 后端未配置（config.llm_enabled()=False）；
      ② 全部 daemon 线程死亡；
      ③ daemon 存活但已过开局宽限，且无任一 daemon 成功调用距今
         <= config.LLM_ALIVE_WALL_SEC（后端挂死/持续失败）。
    返回 True = 后端不可用，允许最低保障 STOP；False = LLM 治理中，绝不发。
    成功调用心跳由 daemon_loop 写入 state["_daemon_<id>_ok_wall"]（数据供给）。
    """
    if not config.llm_enabled():
        return True
    if not any(t.is_alive() for t in daemon_threads):
        return True
    for d in ("A", "B"):
        ts = state.get(f"_daemon_{d}_ok_wall")
        if isinstance(ts, (int, float)) and now_wall - ts <= config.LLM_ALIVE_WALL_SEC:
            return False
    # 开局宽限：尚无任何成功样本（ok_wall 缺失/全过期）且运行未超过宽限期
    # → 不判死，避免启动阶段误发兜底。
    if time.monotonic() - began <= config.LLM_ALIVE_WALL_SEC:
        return False
    return True


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(description="B11 LLM Agent — function-calling")
    parser.add_argument("--out", required=True)
    parser.add_argument("--ready", required=True)
    args = parser.parse_args()

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    began = time.monotonic()
    budget = float(os.environ.get("B06_CLIENT_WALL", "650"))
    if not math.isfinite(budget) or budget <= 0:
        raise ValueError("invalid_wall_budget")

    public = (out / "public.jsonl").open("x", encoding="utf-8")
    telemetry = (out / "telemetry.jsonl").open("x", encoding="utf-8")
    counts, latest, pending = Counter(), {}, {}

    # --- agent_state: ALL shared mutable state ---
    state: dict = {
        "playerId": None,
        "worldEpoch": None,
        "reason": "wall_budget_reached",
        "clientPid": str(os.getpid()),
        "sdkVersion": SDK_VERSION,
        "apiVersion": API_VERSION,
        "sourceSHA256": source_identity(),
        "gameExperimentsClaimedBySample": 0,
        "logTruncated": False,
        # LLM pipeline additions
        "_lock": threading.Lock(),          # protects observe/menus rejections below
        "_shared_observe": None,
        "_shared_menus": {},
        "_shared_world_map": {},
        "_shared_frame": 0,
        "last_rejections": [],
    }

    logged_bytes = 0
    client: Client | None = None

    # Intent queue state (ARCH-20261208-002 v1.0.2 §6.1/§6.2/§10 W1).
    # All state lives in main() and is passed by reference into the daemons.
    pending_intents_lock = threading.Lock()
    pending_intents: dict[str, deque] = {}          # actor_key -> deque[IntentEnvelope]

    deferred_lock = threading.Lock()
    deferred_intents: list[dict] = []               # list[IntentEnvelope] waiting for deadline

    seq_counter = count(1)                          # global monotonic FIFO seq

    # Skill decision layer state (ARCH-20261209-003 §8.1): ledger + profile
    # created in main() and passed by reference (§6.2 closure discipline —
    # no module-level mutable state).  Unused on the W7 rollback path.
    ledger = strategy_mod.new_ledger()
    profile = strategy_mod.load_profile()

    # Active LLM intents persist after submission until TTL expiry.
    # actor_key -> {intent_fingerprint: last_submitted_wall_ts}  (nested, §6.4)
    active_intents: dict[str, dict[str, float]] = {}

    # Daemon threads
    daemon_threads: list[threading.Thread] = []

    # ------------------------------------------------------------------
    # audit / submit closures (unchanged from skeleton)
    # ------------------------------------------------------------------
    def audit(row):
        nonlocal logged_bytes
        counts["httpCalls"] += 1
        if row.get("status") is None:
            counts["transportUnknown"] += 1
        elif row.get("status", -1) >= 400:
            counts["httpErrors"] += 1
        try:
            text = json.dumps(row, ensure_ascii=False, allow_nan=False)
        except (TypeError, ValueError):
            safe_row = {
                k: (v if not isinstance(v, (bytes, bytearray)) else "<binary>")
                for k, v in row.items()
            }
            text = json.dumps(safe_row, ensure_ascii=False, allow_nan=False)
        line = client.redact(text) if client is not None else text
        line += "\n"
        size = len(line.encode("utf-8"))
        if logged_bytes + size <= 32 * 1024 * 1024:
            public.write(line)
            public.flush()
            logged_bytes += size
        else:
            state["logTruncated"] = True

    def submit(route, intent, label=None):
        counts["submitted"] += 1
        rid = f"sdk-p{state['playerId']}-{nonce}-{counts['submitted']:05}"
        prepared = client.prepare(
            route,
            dict(intent, requestId=rid, worldEpoch=state["worldEpoch"]),
        )
        reply = client.submit(prepared)
        latest[rid] = reply.data
        if reply.status not in (400, 401, 403, 404, 409, 422):
            pending[rid] = prepared
        else:
            # Rejection — surface to LLM via feedback loop
            err_kind = "unknown"
            err_detail = str(reply.data)[:200]
            if isinstance(reply.data, dict):
                err_kind = reply.data.get("category", reply.data.get("result", "unknown"))
            # TASK-20261221-006 A2: never label an actions envelope with its
            # actionId (e.g. u_mechMinigun) as if it were the tool name.
            tool_label = (label or intent.get("kind")
                          or ("produce" if route == "actions" else "?"))
            _append_rejection(state, tool_label,
                              intent.get("actionId", intent.get("actorId", "")),
                              f"sdk_rejected:{err_kind}:{err_detail}")
        return rid, reply

    # ------------------------------------------------------------------
    # Evidence collection (ARCH-20261208-002 v1.0.2 §10 W4 / §12.2)
    # One row per submitted LLM envelope with intent_id + request_id.
    # A-type: observable action — needs a before/after game-state diff.
    # B-type: stop / set_attack_mode are not observable as state diffs in
    #         observe data → recorded as engine_submitted_only, no fake diff.
    # reclaim / load_into / load_up are structurally unreachable and never
    # submitted, so they never appear here (handled by prompt unavailable list).
    # ------------------------------------------------------------------
    evidence_file = (out / "evidence.jsonl").open("x", encoding="utf-8")
    EVIDENCE_B_KINDS = frozenset({"stop", "set_attack_mode"})
    evidence_counts = {"A": 0, "B": 0}

    def _record_evidence(env: dict, rid: str, reply, frame: int, game_ms: int) -> None:
        # Row construction moved to module-level _evidence_row (§9 extension,
        # gated on config.SKILL_LAYER_ENABLED inside the helper) so the W3
        # offline self-test can exercise the exact production code path.
        row = _evidence_row(env, rid, reply, frame, game_ms,
                            ledger, bool(config.SKILL_LAYER_ENABLED))
        is_b = row.get("engine_submitted_only", False)
        try:
            text = json.dumps(row, ensure_ascii=False, allow_nan=False)
            evidence_file.write((client.redact(text) if client is not None else text) + "\n")
            evidence_file.flush()
        except Exception:
            pass
        evidence_counts["B" if is_b else "A"] += 1

    # Strategy helpers (unchanged from skeleton)
    owned = strategy_mod.owned
    valid = strategy_mod.valid
    point = strategy_mod.point

    nonce = uuid.uuid4().hex[:12]

    # D3 decision shadow config (default off; helper is exception-isolated).
    shadow_enabled = bool(getattr(config, "DECISION_SHADOW_ENABLED", False))
    shadow_cfg = {
        "DECISION_SHADOW_ENABLED": shadow_enabled,
        "DECISION_SHADOW_MAX_BYTES": int(getattr(config, "DECISION_SHADOW_MAX_BYTES", 20971520)),
        "audit": audit,
    }

    # ------------------------------------------------------------------
    # Phase 1: bootstrapping (unchanged — reference_agent.py pattern)
    # ------------------------------------------------------------------
    world_map: dict = {}
    anchor: tuple[float, float] = (0.0, 0.0)
    initial_ids: set[str] = set()
    fallback_cmds_submitted = 0
    last_telemetry_ms = -100000

    try:
        import sys as _sys, os as _os
        _sys.stderr.write(f"[B11] main() started. args.out={args.out}, args.ready={args.ready}, CWD={_os.getcwd()}\n")
        _sys.stderr.flush()
        import sys as _sys, os as _os
        _sys.stderr.write(f"[B11] Starting bootstrap. budget={budget}, B05_URL={_os.environ.get('B05_URL','unset')[:50]}, B05_TOKEN={'set' if _os.environ.get('B05_TOKEN') else 'unset'}, B06_CLIENT_WALL={_os.environ.get('B06_CLIENT_WALL','unset')}\n")
        _sys.stderr.flush()
        client = Client.from_environment(audit=audit)
        while time.monotonic() - began < budget:
            w = client.world()
            import sys as _sys
            _sys.stderr.write(f"[B11] bootstrap poll: elapsed={time.monotonic()-began:.1f}s, world status={w.status}, state={w.data.get('state')}, epoch={w.data.get('worldEpoch')}\n")
            _sys.stderr.flush()
            if w.status == 200 and w.data.get("state") in ("CLOSING", "CLOSED", "ERROR"):
                state["reason"] = "world_" + w.data["state"].lower()
                return
            if w.status == 200 and w.data.get("state") == "RUNNING":
                if w.data.get("apiVersion") != API_VERSION:
                    state["reason"] = "api_version_mismatch"
                    return
                mp, obs = client.map(), client.observe()
                if (
                    mp.status == obs.status == 200
                    and "ownedUnits" in obs.data
                    and mp.data.get("worldEpoch") == obs.data.get("worldEpoch") == w.data["worldEpoch"]
                ):
                    state.update(playerId=w.data["playerId"], worldEpoch=w.data["worldEpoch"])
                    world_map = mp.data
                    initial_ids = {u["id"] for u in owned(obs.data, state["playerId"])}
                    base = next(
                        (u for u in owned(obs.data, state["playerId"])
                         if u.get("type") == "commandCenter"),
                        next(iter(owned(obs.data, state["playerId"])), None),
                    )
                    if base is None:
                        state["reason"] = "no_owned_start_object"
                        return
                    anchor = (base["x"], base["y"])
                    ready_marker_path = Path(args.ready)
                    ready_marker_path.parent.mkdir(parents=True, exist_ok=True)
                    with ready_marker_path.open("x", encoding="utf-8") as marker:
                        json.dump({
                            "publicReady": True,
                            "apiVersion": API_VERSION,
                            "worldEpoch": state["worldEpoch"],
                            "playerId": state["playerId"],
                            "clientPid": state["clientPid"],
                            "sourceSHA256": state["sourceSHA256"],
                        }, marker)
                    break
                    import sys as _sys
                    _sys.stderr.write(f"[B11] READY MARKER WRITTEN. worldEpoch={state['worldEpoch']}, playerId={state['playerId']}\n")
                    _sys.stderr.flush()
            time.sleep(0.1)
        else:
            state["reason"] = "bootstrap_unresolved"
            return

        # ------------------------------------------------------------------
        # Phase 2: start dual LLM daemons (staggered)
        # ------------------------------------------------------------------
        if config.IDLE_MODE:
            audit({"note": "idle_mode", "detail": "connect+ready only; external controller drives the game"})
        else:
            daemon_a = threading.Thread(
                target=make_llm_daemon("A", config.LLM_USER_ID_A, state,
                                       pending_intents, pending_intents_lock,
                                       deferred_intents, deferred_lock, seq_counter, audit,
                                       ledger=ledger, profile=profile),
                name="llm-daemon-A", daemon=True,
            )
            daemon_a.start()
            daemon_threads.append(daemon_a)
            audit({
                "note": "daemon_A_started",
                "user_id": config.LLM_USER_ID_A,
                "interval_sec": config.LLM_DAEMON_INTERVAL_SEC,
            })

            if config.LLM_DUAL_MODE:
                def _start_daemon_b_later():
                    time.sleep(config.LLM_STAGGER_SEC)
                    try:
                        daemon_b = threading.Thread(
                            target=make_llm_daemon("B", config.LLM_USER_ID_B, state,
                                                   pending_intents, pending_intents_lock,
                                                   deferred_intents, deferred_lock, seq_counter, audit,
                                                   ledger=ledger, profile=profile),
                            name="llm-daemon-B", daemon=True,
                        )
                        daemon_b.start()
                        # Track the REAL daemon-B thread (W5 O-2 fix): the
                        # one-shot stagger wrapper below exits by design right
                        # after starting B, so it must never be the thread
                        # whose liveness telemetry reports as "daemon B".
                        daemon_threads.append(daemon_b)
                        audit({
                            "note": "daemon_B_started",
                            "user_id": config.LLM_USER_ID_B,
                            "stagger_sec": config.LLM_STAGGER_SEC,
                        })
                    except Exception as exc:
                        try:
                            audit({"note": "daemon_B_start_failed", "error": str(exc)[:200]})
                        except Exception:
                            sys.stderr.write(f"[B11] daemon_B start failed: {str(exc)[:200]}\n")
                            sys.stderr.flush()

                delay_thread = threading.Thread(
                    target=_start_daemon_b_later,
                    name="daemon-B-stagger-wrapper", daemon=True,
                )
                delay_thread.start()
                # NOTE: delay_thread is intentionally NOT appended to
                # daemon_threads — it is a one-shot starter that returns right
                # after launching daemon B (the real thread is appended inside
                # _start_daemon_b_later).  W5's daemons_alive=[true,false] was
                # this wrapper exiting by design, not daemon B dying.

            audit({
                "note": "llm_pipeline_ready",
                "dual_mode": config.LLM_DUAL_MODE,
                "llm_config": config.describe(),
            })

        # ------------------------------------------------------------------
        # Phase 3: main loop (unchanged epoch guard / observe / pending replay)
        # ------------------------------------------------------------------
        idle_keepalive_ts = [0.0]
        fallback_ts = [0.0]
        replay_ts = [0.0]
        menu_cache = {"ts": 0.0, "ids": frozenset(), "menus": {}}
        while time.monotonic() - began < budget:
            # --- epoch guard / shutdown guard (unchanged) ---
            w = client.world()
            if w.status == 200:
                if w.data.get("worldEpoch") != state["worldEpoch"]:
                    state["reason"] = "world_epoch_changed"
                    break
                if w.data.get("state") in ("CLOSING", "CLOSED", "ERROR"):
                    state["reason"] = "world_" + w.data["state"].lower()
                    break

            # --- observe + epoch guard (unchanged) ---
            reply = client.observe()
            if reply.status != 200 or "ownedUnits" not in reply.data:
                time.sleep(0.1)
                continue
            observation = reply.data
            if observation.get("worldEpoch") != state["worldEpoch"]:
                state["reason"] = "world_epoch_changed"
                break

            frame = observation["frame"]
            game_ms = observation["gameTimeMs"]
            player_id = state["playerId"]
            units = owned(observation, player_id)
            # V4 inject purpose into owned units — B11_ROLE_SPLIT=1 gated
            # (ARCH-20261210-002 v1.2.1 F-REV-5: =0 档不执行，与 W8'' 一致)。
            # enrich_owned_units 为 fail-closed 纯内存契约，永不抛异常，
            # 原漂移版的 except Exception: pass 静默兜底一并删除。
            if config.ROLE_SPLIT == "1":
                strategy_mod.enrich_owned_units(ledger, units)

            now_wall = time.time()

            # Skill ledger observation fold (§8.2): unit HP cache + pending
            # repair effect settlement (no-effect → blacklist). Skill path only.
            if config.SKILL_LAYER_ENABLED:
                strategy_mod.ledger_observe(ledger, observation, frame, player_id)

            # --- pending replay: throttled to 2 Hz (was every 0.1s tick) ---
            if now_wall - replay_ts[0] >= 0.5:
                replay_ts[0] = now_wall
                for rid, prepared in list(pending.items())[:8]:
                    receipt = client.request(rid)
                    if receipt.status == 404:
                        receipt = client.submit(prepared)
                    if receipt.status == 200 and receipt.data.get("requestId") == rid:
                        latest[rid] = receipt.data
                        if receipt.data.get("result") in (
                            "effect_confirmed", "rejected", "cancelled", "interrupted",
                        ):
                            pending.pop(rid, None)
                    elif receipt.status in (400, 401, 403, 409, 422):
                        latest[rid] = receipt.data
                        pending.pop(rid, None)

            # --- actions menu: cached. Requesting every unit's menu on every
            # 0.1s tick (N units → 10N req/s) flooded the engine and froze
            # lockstep once the unit count grew past ~7. ---
            unit_ids = frozenset(u["id"] for u in units)
            if unit_ids != menu_cache["ids"] or (now_wall - menu_cache["ts"]) >= 2.0:
                menus = {}
                for unit in units:
                    menu = client.actions(unit["id"])
                    if menu.status == 200 and menu.data.get("worldEpoch") == state["worldEpoch"]:
                        menus[unit["id"]] = menu.data.get("actions", [])
                menu_cache.update(ts=now_wall, ids=unit_ids, menus=menus)
            else:
                menus = menu_cache["menus"]

            # =========================================================
            # ★ NEW: publish shared state for daemons
            # =========================================================
            with state["_lock"]:
                state["_shared_observe"] = observation
                state["_shared_menus"] = menus
                state["_shared_world_map"] = world_map
                state["_shared_frame"] = frame

            # --- MLP policy-prior shadow: score current observe once per loop ---
            # Double-gated (DECISION_SHADOW + POLICY_PRIOR_MODE=shadow); writes
            # only the in-memory `_mlp_frame` cache consumed by shadow records.
            if _policy_prior_active() and _policy_prior_mode() in ("shadow", "drive"):
                try:
                    _pp_frame_res = _policy_prior_frame_score(observation, frame)
                except Exception as exc:
                    _pp_frame_res = {
                        "status": "error",
                        "reasons": ["%s:%s" % (type(exc).__name__, str(exc)[:120])],
                        "latency_ms": 0.0,
                        "obs_frame": frame,
                    }
                state["_mlp_frame"] = _pp_frame_res

            # =========================================================
            # ★ Consume LLM intents (ARCH-20261208-002 v1.0.2 §6.3/§6.4)
            # =========================================================
            action_submitted = False
            cycle_shadow_records = []
            cycle_fallback_used = False

            # 1) Deferred release: envelopes whose game_ms deadline has passed
            with deferred_lock:
                due = [
                    e for e in deferred_intents
                    if game_ms >= (e["defer_until_game_ms"] or 0)
                ]
                if due:
                    deferred_intents[:] = [
                        e for e in deferred_intents
                        if game_ms < (e["defer_until_game_ms"] or 0)
                    ]
            for env in due:
                with pending_intents_lock:
                    pending_intents.setdefault(env["actor_key"], deque()).append(env)
            if due:
                audit({"note": "deferred_intents_released",
                       "count": len(due),
                       "intent_ids": [e["intent_id"] for e in due][:10],
                       "frame": frame})

            # 2) Global-FIFO drain across all actors, sorted by seq
            with pending_intents_lock:
                batch = []
                for actor in list(pending_intents):
                    batch.extend(pending_intents.pop(actor))
                batch.sort(key=lambda e: e["seq"])

            # 3) Nested-fingerprint dedup + one submit per envelope.
            #    D-USER-20261211-SKILLUNBLOCK 终态：open passthrough——任何
            #    指纹（含 produce）永不 skip，照常提交，引擎回执反馈 LLM，
            #    重试节奏规则在 skills/40_production/produce_retry.md。
            #    （原 OP2 produce 带门控豁免分支已随 .py 重试决策撤除删除。）
            for env in batch:
                fp = hashlib.sha256(
                    json.dumps(
                        {"route": env["route"], "intent": env["intent"]},
                        sort_keys=True, ensure_ascii=False,
                    ).encode("utf-8")
                ).hexdigest()
                actor = env["actor_key"]
                _action, _exempt = _consume_dedup_gate(
                    env, fp, actor, active_intents, ledger, observation,
                    frame, now_wall, counts, audit)
                if _action == "skip":
                    continue

                # TASK-20261221-006 A3: recheck against this frame's
                # observe/menus; stale envelopes are dropped locally instead
                # of becoming SDK unit_unavailable / predictive rejections.
                _label = (env.get("kind") or env["intent"].get("kind")
                          or ("produce" if env["route"] == "actions" else "?"))
                if getattr(config, "PRE_SUBMIT_REVALIDATE_ENABLED", False):
                    _ok, _why = strategy_mod.revalidate_intent(
                        env["route"], env["intent"], observation, menus)
                    if not _ok:
                        _append_rejection(
                            state, _label,
                            env["intent"].get("actionId", env["intent"].get("actorId", "")),
                            f"stale_skipped:{_why}")
                        audit({"note": "pre_submit_stale_skip",
                               "intent_id": env.get("intent_id"),
                               "route": env["route"], "tool": _label,
                               "reason": _why, "frame": frame})
                        continue

                rid, reply = submit(env["route"], env["intent"], _label)
                action_submitted = True
                counts["llmConsumed"] += 1
                counts.setdefault("llmSubmittedByKind", Counter())[env.get("kind")
                                                                  or env["intent"].get("kind")
                                                                  or ("produce" if env["route"] == "actions" else "?")] += 1
                # 入桶规则（F-REV-2）：常规提交（含 produce 首提）无条件入桶；
                # 仅豁免提交跳过入桶/刷新（豁免节奏由 gate 限频 + fold 进展
                # 复位管理）。
                _consume_record_submit(actor, fp, active_intents, now_wall, _exempt)
                _record_evidence(env, rid, reply, frame, game_ms)
                # ARCH-20261218-003-RECEIPT-V2: write the real HTTP result back
                # into the pending receipt (never a gate; audit/state only).
                # NOTE: main()'s shared state dict is named `state` (REVIEW C1).
                try:
                    _receipt_writeback(state, env, reply)
                except Exception as exc:
                    audit({"note": "receipt_writeback_error",
                           "intent_id": env.get("intent_id"),
                           "error": f"{type(exc).__name__}:{str(exc)[:120]}"})
                if config.SKILL_LAYER_ENABLED:
                    # §8.1/§8.2 feedback loop: engine receipt → ledger, and
                    # repair effects (200) become HP-observation rows.
                    _sk = env.get("skill") or "none"
                    _knd = env.get("kind") or env["intent"].get("kind") or "?"
                    # ── 豁免 A1（ARCH-20261210-003 v1.1.0 §4.8-①，人类批准
                    # 2026-12-10）：build 200 受理后合成坐标键 target（repair 保持
                    # targetId 原键）→ ledger_track_effect 效果跟踪兑现 skill 层
                    # "200 受理无进展→本局黑名单"承诺（20_expansion §6 / esports
                    # H14 [V]）。produce/dedup/gate 路径不经过此条件（无交集，
                    # C19f 回归门 + C13/C17 全量回归钉住）。
                    _tgt = env["intent"].get("targetId")
                    if _tgt is None and _knd == "build":
                        _pt = env["intent"].get("point") or {}
                        _tgt = f"spot:({float(_pt.get('x', 0) or 0):.0f},{float(_pt.get('y', 0) or 0):.0f})"
                    _eff = "pending" if reply.status == 200 else "rejected"
                    strategy_mod.ledger_note_receipt(
                        ledger, env["intent_id"], _knd, actor,
                        reply.status, _eff, frame, _tgt)
                    if reply.status == 200 and _knd in ("repair", "build") and _tgt:
                        strategy_mod.ledger_track_effect(
                            ledger, env["intent_id"], _knd, actor, str(_tgt), frame)
                    ledger.setdefault("skill_submit_counts", Counter())[_sk] += 1
                    if env.get("routerNoMatch"):
                        ledger["router_no_match_count"] = ledger.get("router_no_match_count", 0) + 1
                if shadow_enabled:
                    _sh_ctx = dict(state.get("_shadow_cycle") or {})
                    _sh_llm = dict(state.get("_shadow_llm") or {})
                    _sh_kind = env.get("kind") or env["intent"].get("kind") or (
                        "produce" if env["route"] == "actions" else "?")
                    _sh_cands = list(_sh_ctx.get("skill_candidates") or [])
                    _sh_rec = {
                        "schema": DECISION_SHADOW_SCHEMA,
                        "ts_ms": int(time.time() * 1000),
                        "game_id": (observation.get("gameId")
                                    or observation.get("game_id")
                                    or (world_map or {}).get("gameId")),
                        "obs_index": observation.get("obsIndex", observation.get("obs_index")),
                        "tick": frame,
                        "intent_id": env.get("intent_id"),
                        "skill_candidates": _sh_cands,
                        "skill_candidate_count": len(_sh_cands),
                        "skill_selected": env.get("skill") or _sh_ctx.get("skill_selected"),
                        "route_reason": _sh_ctx.get("route_reason"),
                        "route_missing_atoms": list(_sh_ctx.get("route_missing_atoms") or []),
                        "router_zero_candidate_streak": _sh_ctx.get(
                            "router_zero_candidate_streak", ledger.get("zero_candidate_streak", 0)),
                        "fallback_used": False,
                        "tool_name": _shadow_tool_name(_sh_kind, env.get("route")),
                        "tool_kind": _sh_kind,
                        "tool_route": env.get("route"),
                        "translation_ok": True,
                        "translation_error": None,
                        "validation_error": None,
                        "submit_ok": reply.status == 200,
                        "submit_status": reply.status,
                        "sdk_rejected": reply.status in (400, 401, 403, 404, 409, 422),
                        "effect": _shadow_effect_for_status(reply.status),
                        "llm_latency_ms": _sh_llm.get("latency_ms"),
                        "llm_timeout": bool(_sh_llm.get("timeout", False)),
                        "llm_error": _sh_llm.get("error"),
                    }
                    cycle_shadow_records.append(_attach_mlp_prior(_sh_rec, _sh_ctx))

            if batch:
                audit({
                    "note": "llm_intents_consumed",
                    "count": len(batch),
                    "intent_ids": [e["intent_id"] for e in batch][:10],
                    "frame": frame,
                })

            # 4) Nested TTL expiry: actor -> {fingerprint: wall_ts}  (§6.4)
            ttl = config.INTENT_TTL_WALL_SEC
            expired_fps: list[str] = []
            for actor, fps in list(active_intents.items()):
                for fp, ts in list(fps.items()):
                    if now_wall - ts > ttl:
                        del fps[fp]
                        expired_fps.append(fp)
                if not fps:
                    del active_intents[actor]
            if expired_fps:
                audit({"note": "llm_intents_expired",
                       "count": len(expired_fps),
                       "fps": expired_fps[:10], "frame": frame})

            # LLM intents are still governing the units → do not overwrite with fallback.
            if any(active_intents.values()):
                action_submitted = True

            # --- Idle keepalive: the engine marks a client AFK
            # ("Sharing control due to afk") when it never submits, which then
            # stalls lockstep. A harmless stop on the CC keeps the slot active
            # without making any decisions.
            if config.IDLE_MODE and now_wall - idle_keepalive_ts[0] >= 2.0:
                idle_keepalive_ts[0] = now_wall
                base_unit = next(
                    (u for u in units if u.get("type") == "commandCenter"), None,
                )
                if base_unit is not None:
                    try:
                        submit("commands", {
                            "subjects": [base_unit["id"]],
                            "kind": "stop",
                            "queuePolicy": "replace",
                        })
                    except Exception:
                        pass

            # --- Explicit opt-in degraded mode only ---
            # Default runtime leaves all battlefield decisions to LLM Skills.
            # Automatic Python expansion/STOP decisions require B11_AUTO_FALLBACK=1.
            if (config.AUTO_FALLBACK_ENABLED and not action_submitted and not config.IDLE_MODE
                    and now_wall - fallback_ts[0] >= 2.0):
                fallback_ts[0] = now_wall
                if _llm_backend_unavailable(state, daemon_threads, began, now_wall):
                    _busy_builders = [
                        u for u in units
                        if str(u.get("type", "")) == "builder" and u.get("tasks")
                    ]
                    if _busy_builders:
                        audit({"note": "fallback_deferred_builder_busy",
                               "frame": frame,
                               "builders": [str(b.get("id")) for b in _busy_builders][:8]})
                    else:
                        submitted = _do_fallback_move(
                            client, units, world_map, menus, state, submit, anchor, game_ms, frame,
                        )
                        if submitted:
                            fallback_cmds_submitted += 1
                            action_submitted = True
                            cycle_fallback_used = True

            # --- D3 decision shadow: per-cycle append after submit/result handling ---
            if shadow_enabled:
                try:
                    _sh_errs = state.pop("_shadow_tool_errors", None) or []
                except Exception:
                    _sh_errs = []
                for _sh_e in _sh_errs:
                    _sh_ctx_e = dict(state.get("_shadow_cycle") or {})
                    _sh_llm_e = dict(state.get("_shadow_llm") or {})
                    _sh_cands_e = list(_sh_ctx_e.get("skill_candidates") or [])
                    _sh_type = _sh_e.get("type") or "translation_error"
                    _sh_rec = {
                        "schema": DECISION_SHADOW_SCHEMA,
                        "ts_ms": int(time.time() * 1000),
                        "game_id": (observation.get("gameId")
                                    or observation.get("game_id")
                                    or (world_map or {}).get("gameId")),
                        "obs_index": observation.get("obsIndex", observation.get("obs_index")),
                        "tick": frame,
                        "intent_id": None,
                        "skill_candidates": _sh_cands_e,
                        "skill_candidate_count": len(_sh_cands_e),
                        "skill_selected": _sh_ctx_e.get("skill_selected"),
                        "route_reason": _sh_ctx_e.get("route_reason"),
                        "route_missing_atoms": list(_sh_ctx_e.get("route_missing_atoms") or []),
                        "router_zero_candidate_streak": _sh_ctx_e.get(
                            "router_zero_candidate_streak", ledger.get("zero_candidate_streak", 0)),
                        "fallback_used": False,
                        "tool_name": _sh_e.get("tool"),
                        "tool_kind": None,
                        "tool_route": None,
                        "translation_ok": _sh_type != "translation_error",
                        "translation_error": (_sh_e.get("error") if _sh_type == "translation_error" else None),
                        "validation_error": (_sh_e.get("error") if _sh_type == "validation_error" else None),
                        "submit_ok": False,
                        "submit_status": None,
                        "sdk_rejected": False,
                        "effect": _sh_type,
                        "llm_latency_ms": _sh_llm_e.get("latency_ms"),
                        "llm_timeout": bool(_sh_llm_e.get("timeout", False)),
                        "llm_error": _sh_llm_e.get("error"),
                    }
                    cycle_shadow_records.append(_attach_mlp_prior(_sh_rec, _sh_ctx_e))
                if not cycle_shadow_records:
                    _sh_ctx = dict(state.get("_shadow_cycle") or {})
                    _sh_llm = dict(state.get("_shadow_llm") or {})
                    _sh_cands = list(_sh_ctx.get("skill_candidates") or [])
                    _sh_rec = {
                        "schema": DECISION_SHADOW_SCHEMA,
                        "ts_ms": int(time.time() * 1000),
                        "game_id": (observation.get("gameId")
                                    or observation.get("game_id")
                                    or (world_map or {}).get("gameId")),
                        "obs_index": observation.get("obsIndex", observation.get("obs_index")),
                        "tick": frame,
                        "intent_id": None,
                        "skill_candidates": _sh_cands,
                        "skill_candidate_count": len(_sh_cands),
                        "skill_selected": _sh_ctx.get("skill_selected"),
                        "route_reason": _sh_ctx.get("route_reason"),
                        "route_missing_atoms": list(_sh_ctx.get("route_missing_atoms") or []),
                        "router_zero_candidate_streak": _sh_ctx.get(
                            "router_zero_candidate_streak", ledger.get("zero_candidate_streak", 0)),
                        "fallback_used": False,
                        "tool_name": None,
                        "tool_kind": None,
                        "tool_route": None,
                        "translation_ok": None,
                        "translation_error": None,
                        "validation_error": None,
                        "submit_ok": None,
                        "submit_status": None,
                        "sdk_rejected": None,
                        "effect": "unknown",
                        "llm_latency_ms": _sh_llm.get("latency_ms"),
                        "llm_timeout": bool(_sh_llm.get("timeout", False)),
                        "llm_error": _sh_llm.get("error"),
                    }
                    cycle_shadow_records.append(_attach_mlp_prior(_sh_rec, _sh_ctx))
                for _sh_rec in cycle_shadow_records:
                    _sh_rec["fallback_used"] = cycle_fallback_used
                    append_decision_shadow(_sh_rec, out, shadow_cfg)

            # --- telemetry (§6.5: len(batch) + queue depth) ---
            if game_ms - last_telemetry_ms >= 15000:
                with pending_intents_lock:
                    _pending_depth = sum(len(q) for q in pending_intents.values())
                with deferred_lock:
                    _pending_depth += len(deferred_intents)
                row = {
                    "worldEpoch": state["worldEpoch"],
                    "playerId": state["playerId"],
                    "frame": frame,
                    "gameTimeMs": game_ms,
                    "ownedCount": len(units),
                    "submitted": counts["submitted"],
                    "fallbackSubmitted": fallback_cmds_submitted,
                    "llmConsumed": counts.get("llmConsumed", 0),
                    "consumedThisTick": len(batch),
                    "dedupSkipped": counts.get("dedupSkipped", 0),
                    "dedupExemptProduce": counts.get("dedupExemptProduce", 0),
                    "pendingIntentsDepth": _pending_depth,
                    "activeActors": len(active_intents),
                    "evidenceRows": dict(evidence_counts),
                    "daemons_alive": [t.is_alive() for t in daemon_threads],
                    # Wall-clock seconds since each daemon last completed a
                    # loop iteration (heartbeat written by daemon_loop).  A
                    # value growing without bound = a daemon stuck inside one
                    # iteration (e.g. a hung LLM call), even though is_alive()
                    # would still report True.
                    "daemonsLastActivityAgeSec": {
                        _did: round(time.time() - _ts, 1)
                        for _did in ("A", "B")
                        for _ts in [state.get(f"_daemon_{_did}_last_activity_wall")]
                        if _ts is not None
                    },
                    "latestRequestResults": dict(
                        Counter(r.get("result", "unknown") for r in latest.values())
                    ),
                }
                if config.SKILL_LAYER_ENABLED:
                    # ARCH-20261209-003 §9 telemetry additions (pure addition)
                    row["activeSkillCounts"] = dict(ledger.get("skill_submit_counts", Counter()))
                    row["routerNoMatchCount"] = ledger.get("router_no_match_count", 0)
                    row["ledgerRowsEmitted"] = ledger.get("ledger_rows_emitted", 0)
                    row["noSelectSkillCount"] = ledger.get("no_select_skill_count", 0)
                    row["outOfScopeSkillCount"] = ledger.get("out_of_scope_count", 0)
                    row["routerZeroCandidateStreak"] = ledger.get("zero_candidate_streak", 0)
                telemetry.write(client.redact(json.dumps(row, ensure_ascii=False)) + "\n")
                telemetry.flush()
                last_telemetry_ms = game_ms

            time.sleep(0.1)

    except Exception as failure:
        state["reason"] = "client_error"
        state["errorType"] = type(failure).__name__
    finally:
        _usage_totals = state.get("_llm_usage_totals")
        if not isinstance(_usage_totals, dict):
            _usage_totals = {"calls": 0}
        llm_usage = {
            "model": getattr(config, "DEEPSEEK_MODEL", ""),
            "calls": int(_usage_totals.get("calls") or 0),
        }
        for _k in ("requests", "prompt_tokens", "completion_tokens",
                   "total_tokens", "cached_prompt_tokens", "reasoning_tokens"):
            llm_usage[_k] = int(_usage_totals.get(_k) or 0)
        state.update(
            counts=dict(counts),
            wallSeconds=time.monotonic() - began,
            fallbackSubmitted=fallback_cmds_submitted,
            latestRequests=latest,
            pendingUnknownIds=sorted(pending),
            publicLogBytes=logged_bytes,
            llmDaemonsAlive=[t.is_alive() for t in daemon_threads],
            llmUsage=llm_usage,
            # AC6 (§12.3): denominator = LLM-submitted envelope count; the
            # per-kind split lets move>=60% / attack<=15% be computed on the
            # same population. 336,741 (human baseline) is comparison-only.
            llmSubmittedEnvelopes=counts.get("llmConsumed", 0),
            llmSubmittedByKind=dict(counts.get("llmSubmittedByKind", Counter())),
            evidenceRows=dict(evidence_counts),
        )
        if config.SKILL_LAYER_ENABLED:
            # ARCH-20261209-003 §8: ledger summary for acceptance forensics
            state.update(skillLedger={
                "current_skill": (strategy_mod.latest_daemon_skill(ledger)
                                  if isinstance(ledger, dict) else None)
                                 or ledger.get("current_skill"),
                "daemon_skills": {
                    k: v.get("current_skill")
                    for k, v in (ledger.get("_daemon_buckets") or {}).items()
                    if isinstance(v, dict)
                } if isinstance(ledger, dict) else {},
                "skill_submit_counts": dict(ledger.get("skill_submit_counts", Counter())),
                "routerNoMatchCount": ledger.get("router_no_match_count", 0),
                "noSelectSkillCount": ledger.get("no_select_skill_count", 0),
                "outOfScopeSkillCount": ledger.get("out_of_scope_count", 0),
                "ledgerRowsEmitted": ledger.get("ledger_rows_emitted", 0),
                "no_effect_blacklist": sorted(ledger.get("no_effect_blacklist", set())),
                "cooldowns": dict(ledger.get("cooldowns", {})),
            })
        try:
            public.close()
        except Exception:
            pass
        try:
            telemetry.close()
        except Exception:
            pass
        try:
            evidence_file.close()
        except Exception:
            pass
        # Strip private runtime keys (_lock, _shared_*, etc.) before JSON serialization
        clean_state = {k: v for k, v in state.items() if not k.startswith("_")}
        text = json.dumps(clean_state, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
        safe_text = client.redact(text) if client is not None else text
        try:
            (out / "summary.json").write_text(safe_text, encoding="utf-8")
        except Exception:
            sys.stderr.write("[B11] failed to write summary.json\n")


# ---------------------------------------------------------------------------
# LLM-unavailable fallback — one guarded opening-economy step, then STOP
# ---------------------------------------------------------------------------

def _do_fallback_move(
    client: Client,
    units: list[dict],
    world_map: dict,
    menus: dict,
    state: dict,
    submit,  # type: ignore
    anchor: tuple[float, float],
    game_ms: int,
    frame: int,
) -> bool:
    """Make one conservative opening-economy action when the LLM is down.

    Follow the opening-economy sequence when the LLM is unavailable: build a
    missing extractor at a free metal spot, then the first factory by the base,
    then the cheapest affordable supported combat unit from an idle factory.
    Every order requires an idle builder, available affordable menu action, and
    a placement candidate clear of map edges, buildings, and visible enemies.
    Otherwise retain the harmless command-center stop heartbeat.
    """
    observation = state.get("_shared_observe") or {}
    owned_units = observation.get("ownedUnits", units)
    extractors = [u for u in owned_units
                  if any(mark in str(u.get("type", "")).lower()
                         for mark in ("extractor", "refinery"))]
    idle_builders = [u for u in units
                     if str(u.get("type", "")).lower() == "builder"
                     and not (u.get("tasks") or u.get("waypoints"))]
    if len(extractors) < 2 and idle_builders:
        credits = strategy_mod.read_credits(observation)
        candidates = []
        for builder in idle_builders:
            for action in menus.get(str(builder.get("id")), []):
                if (action.get("actionId") != "b_extractorT1"
                        or action.get("buildType") != "extractorT1"
                        or action.get("available") is not True):
                    continue
                cost = action.get("cost") or {}
                price = cost.get("credits") if cost.get("known") is True else None
                if price is None or credits < float(price):
                    continue
                candidates.append((builder, action, float(price)))
        if candidates:
            spots, _, _ = strategy_mod.actionable_free_spots(
                observation, world_map, None)
            occupied_targets = []
            for unit in owned_units:
                for task in unit.get("tasks") or []:
                    point = task.get("point") or task.get("targetPoint")
                    if isinstance(point, dict) and point.get("x") is not None and point.get("y") is not None:
                        occupied_targets.append((float(point["x"]), float(point["y"])))
            spots = [spot for spot in spots
                     if all(math.hypot(float(spot[0]) - x, float(spot[1]) - y) >= 30.0
                            for x, y in occupied_targets)]
            enemies = [e for e in observation.get("visibleEnemies", [])
                       if isinstance(e, dict) and e.get("x") is not None and e.get("y") is not None]
            spots = [spot for spot in spots
                     if all(math.hypot(float(spot[0]) - float(enemy["x"]),
                                       float(spot[1]) - float(enemy["y"])) >= 250.0
                            for enemy in enemies)]
            if spots:
                builder, action, _price = candidates[0]
                bx, by = float(builder.get("x", anchor[0])), float(builder.get("y", anchor[1]))
                sx, sy = min(spots, key=lambda xy: math.hypot(float(xy[0]) - bx, float(xy[1]) - by))
                spot_key = (round(float(sx)), round(float(sy)))
                last_build = state.get("_fallback_last_extractor")
                if last_build == spot_key:
                    alternatives = [spot for spot in spots
                                    if (round(float(spot[0])), round(float(spot[1]))) != tuple(last_build)]
                    if not alternatives:
                        cmd_centers = [u for u in units if u.get("type") == "commandCenter"]
                        if not cmd_centers:
                            return False
                        submit("commands", {"subjects": [cmd_centers[0]["id"]],
                                               "kind": "stop", "queuePolicy": "replace"})
                        return True
                    sx, sy = min(alternatives, key=lambda xy: math.hypot(float(xy[0]) - bx, float(xy[1]) - by))
                    spot_key = (round(float(sx)), round(float(sy)))
                submit("commands", {
                    "subjects": [str(builder["id"])],
                    "kind": "build",
                    "buildType": "extractorT1",
                    "tech": int(action.get("buildTech") or 1),
                    "point": {"x": float(sx), "y": float(sy)},
                    "queuePolicy": "replace",
                })
                state["_fallback_last_extractor"] = spot_key
                return True

    # Opening-economy step 2: once the extractor target is met, put down
    # the first factory near the command center using an affordable menu item.
    factories = [u for u in owned_units
                 if "factory" in str(u.get("type", "")).lower()]
    credits = strategy_mod.read_credits(observation)
    force_spend_limit = float(strategy_mod._params().get("FORCE_SPEND_LIMIT", 5000))
    target_factories = 2 if len(extractors) >= 2 and credits > force_spend_limit else 1
    if len(extractors) >= 2 and len(factories) < target_factories and idle_builders:
        centers = [u for u in owned_units if u.get("type") == "commandCenter"]
        build_options = []
        for builder in idle_builders:
            for action in menus.get(str(builder.get("id")), []):
                if (action.get("actionId") != "b_landFactory"
                        or action.get("buildType") != "landFactory"
                        or action.get("available") is not True):
                    continue
                cost = action.get("cost") or {}
                price = cost.get("credits") if cost.get("known") is True else None
                if price is not None and credits >= float(price):
                    build_options.append((builder, action))
        if centers and build_options:
            center = centers[0]
            cx, cy = float(center.get("x", 0)), float(center.get("y", 0))
            width, height = float(world_map.get("width", 4000)), float(world_map.get("height", 4000))
            enemies = [e for e in observation.get("visibleEnemies", [])
                       if isinstance(e, dict) and e.get("x") is not None and e.get("y") is not None]
            buildings = [u for u in owned_units
                         if any(mark in str(u.get("type", "")).lower()
                                for mark in ( "commandcenter", "factory", "extractor", "turret", "wall"))]
            candidates = []
            for radius in (80.0, 100.0):
                for dx, dy in ((radius, 0), (-radius, 0), (0, radius), (0, -radius),
                               (radius * .707, radius * .707), (-radius * .707, radius * .707),
                               (radius * .707, -radius * .707), (-radius * .707, -radius * .707)):
                    x, y = cx + dx, cy + dy
                    if x < 32 or y < 32 or x > width - 32 or y > height - 32:
                        continue
                    if any(math.hypot(x - float(u.get("x", 0)), y - float(u.get("y", 0))) <= 40
                           for u in buildings):
                        continue
                    if any(math.hypot(x - float(e["x"]), y - float(e["y"])) < 300
                           for e in enemies):
                        continue
                    candidates.append((x, y))
            if candidates:
                builder, action = build_options[0]
                x, y = min(candidates, key=lambda pt: math.hypot(pt[0] - float(builder.get("x", cx)),
                                                                  pt[1] - float(builder.get("y", cy))))
                site = (round(x), round(y))
                last_site = state.get("_fallback_factory_site")
                if last_site == site:
                    alternatives = [pt for pt in candidates
                                    if (round(pt[0]), round(pt[1])) != tuple(last_site)]
                    if alternatives:
                        x, y = min(alternatives, key=lambda pt: math.hypot(pt[0] - float(builder.get("x", cx)),
                                                                          pt[1] - float(builder.get("y", cy))))
                        site = (round(x), round(y))
                    else:
                        cmd_centers = [u for u in units if u.get("type") == "commandCenter"]
                        if not cmd_centers:
                            return False
                        submit("commands", {"subjects": [cmd_centers[0]["id"]],
                                               "kind": "stop", "queuePolicy": "replace"})
                        return True
                submit("commands", {"subjects": [str(builder["id"])],
                                    "kind": "build", "buildType": "landFactory",
                                    "tech": int(action.get("buildTech") or 1),
                                    "point": {"x": x, "y": y}, "queuePolicy": "replace"})
                state["_fallback_factory_site"] = site
                return True

    # Production fallback: spend only from an idle, completed factory and
    # select the cheapest affordable supported combat unit in its live menu.
    idle_factories = [u for u in factories
                      if float(u.get("complete", 0) or 0) >= 1
                      and not (u.get("tasks") or u.get("waypoints"))]
    if idle_factories:
        credits = strategy_mod.read_credits(observation)
        choices = []
        for factory in idle_factories:
            produce_attempts = state.setdefault("_fallback_produce_attempts", {})
            now_mono = time.monotonic()
            for action in menus.get(str(factory.get("id")), []):
                attempt_key = str(factory.get("id")) + ":" + str(action.get("actionId"))
                if now_mono - float(produce_attempts.get(attempt_key, 0)) < 30.0:
                    continue
                produced = str(action.get("producedType") or "")
                if (action.get("displayType") not in ("queueUnit", None)
                        or action.get("supported") is not True
                        or action.get("available") is not True
                        or not produced
                        or any(tag in produced.lower() for tag in ("builder", "extractor", "factory", "turret", "wall"))):
                    continue
                cost = action.get("cost") or {}
                price = cost.get("credits") if cost.get("known") is True else None
                if price is not None and credits >= float(price):
                    choices.append((float(price), factory, action))
        if choices:
            _price, factory, action = min(choices, key=lambda row: row[0])
            submit("actions", {"actorId": str(factory["id"]),
                              "actionId": str(action["actionId"]), "cancel": False})
            produce_attempts[str(factory.get("id")) + ":" + str(action.get("actionId"))] = time.monotonic()
            return True

    # No safe economy action is currently available; preserve the existing
    # low-impact keepalive so multiplayer lockstep does not mark this agent AFK.
    cmds = [u for u in units if u.get("type") == "commandCenter"]
    if not cmds:
        return False
    submit("commands", {
        "subjects": [cmds[0]["id"]],
        "kind": "stop",
        "queuePolicy": "replace",
    })
    return True


# ---------------------------------------------------------------------------
# Entrypoint
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    main()
