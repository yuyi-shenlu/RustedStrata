# -*- coding: utf-8 -*-
"""D4 read-only offline mech-route evaluation (ARCH-20261217-002 v1.0.1 §4.5).

Reads pairs_v2 observations/actions without copying them, samples observation windows,
joins actions by (game_id, obs.index), and compares branch route_candidates under
_MECH_ROUTE_MODE off vs active in ONE process: the module-level runtime flag
strategy.set_mech_route_active is toggled and restored in finally (env
B11_MECH_ROUTE_MODE is a startup-only override). Includes positive/negative toggle
controls so the comparison cannot silently degrade to off vs off. Writes a small JSON
report only; never writes skills/pairs_v2/branch code.

Usage:
  python3 -B analysis_llmskill/eval_mech_route.py --dataset-dir /root/rw/pairs_v2 \
      --max-obs 5000 --windows 25 --out analysis_llmskill/reports/mech_route_report.json
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import time
from collections import Counter

_HERE = os.path.dirname(os.path.abspath(__file__))
_BRANCH_ROOT = os.path.dirname(_HERE)
_BRANCH_AGENT = os.path.normpath(os.path.join(_BRANCH_ROOT, "code", "b11_agent"))

TOOL_TO_ACTION = {
    "build": "build",
    "train": "produce",
    "move": "move",
    "attack_move": "attack_move",
    "attack_unit": "attack",
    "repair": "repair",
    "upgrade": "upgrade",
    "guard": "guard",
    "patrol": "patrol",
}

OBS_IDX_RE = re.compile(rb'"obs"\s*:\s*\{[^}]*?"index"\s*:\s*(\d+)')
GAME_RE = re.compile(rb'"game_id"\s*:\s*"([^"]+)"')

# D3 post-change offline baseline (IMP-20261216-LLM-SKILL-D3 §4.2, same 25-window/5000-obs sample).
D3_BASELINE = {
    "M1_strict_action_coverage": 0.852268,
    "M2_full_action_coverage": 0.970057,
    "M3_strict_build_attack": 0.900098,
    "empty_candidate_rate": 0.0002,
    "opening_10_candidate_rate": 1.0,
    "non_opening_10_candidate_rate": 0.0,
    "candidate_skill_counts": {
        "60_defense": 4210, "70_combat_attack": 4019, "40_production": 3997,
        "10_opening_economy": 4692, "80_logistics": 1279, "90_emergency": 261,
        "20_expansion": 4, "30_tech_upgrade": 0, "50_recon": 0,
    },
}
BASELINE_TOL = 1e-5
GATE_DROP = 0.005          # M1/M2/M3 drop <= 0.5pp
EMPTY_MAX = 0.01           # empty candidate rate <= 1%
DEFENSE_DELTA_MAX = 0.10   # 60_defense candidate-rate increase <= 10pp


def _clean(obj):
    if isinstance(obj, Counter):
        return {str(k): int(v) for k, v in obj.items()}
    if isinstance(obj, dict):
        return {str(k): _clean(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_clean(v) for v in obj]
    if isinstance(obj, set):
        return sorted(_clean(v) for v in obj)
    if isinstance(obj, float):
        return round(obj, 6)
    return obj


def sample_obs_windows(path, windows=25, max_obs=5000):
    """Same window sampling as P5/D3 (read-only)."""
    size = os.path.getsize(path)
    per_window = max(1, int(max_obs) // max(1, int(windows)))
    out = []
    seen = set()
    for w in range(windows):
        frac = (float(w) + 0.5) / float(windows)
        off = int(size * frac)
        with open(path, "rb") as fh:
            if off > 0:
                fh.seek(off)
                fh.readline()
            for _ in range(per_window):
                line = fh.readline()
                if not line:
                    break
                try:
                    d = json.loads(line)
                except Exception:
                    continue
                key = (d.get("game_id"), d.get("obs_index"))
                if key in seen:
                    continue
                seen.add(key)
                out.append(d)
                if len(out) >= max_obs:
                    return out
    return out


def scan_actions_for_keys(act_path, key_set, max_actions=50000):
    games = {k[0] for k in key_set}
    matched = []
    total_lines = 0
    truncated = False
    if not act_path or not os.path.isfile(act_path):
        return matched, total_lines, truncated, "actions_file_missing"
    with open(act_path, "rb") as fh:
        for line in fh:
            total_lines += 1
            m = GAME_RE.search(line)
            if not m:
                continue
            try:
                gid = m.group(1).decode("utf-8", "replace")
            except Exception:
                continue
            if gid not in games:
                continue
            mi = OBS_IDX_RE.search(line)
            if not mi:
                continue
            key = (gid, int(mi.group(1)))
            if key not in key_set:
                continue
            try:
                matched.append(json.loads(line))
            except Exception:
                continue
            if len(matched) >= max_actions:
                truncated = True
                break
    return matched, total_lines, truncated, ""


def load_router():
    """Read-only import of branch strategy/tools/config (never mainline)."""
    sys.dont_write_bytecode = True
    if _BRANCH_AGENT not in sys.path:
        sys.path.insert(0, _BRANCH_AGENT)
    import config  # branch
    import strategy  # branch
    import tools  # branch
    return strategy, tools, config


def adapt_observe_for_router(obs):
    """Map pairs_v2 obs to runtime observe shape without mutating obs (same as D3)."""
    def _copy_unit(u):
        uu = dict(u)
        if uu.get("maxHp") is None and uu.get("max_hp") is not None:
            uu["maxHp"] = uu.get("max_hp")
        return uu

    own = []
    for u in obs.get("own_units") or []:
        if not isinstance(u, dict):
            continue
        uu = _copy_unit(u)
        uu["playerId"] = str(obs.get("player_index", 0))
        uu["complete"] = 1
        own.append(uu)
    enemies = []
    for u in obs.get("enemy_units") or []:
        if isinstance(u, dict):
            enemies.append(_copy_unit(u))
    credits = 0
    if isinstance(obs.get("self"), dict):
        credits = obs["self"].get("funds", 0)
    return {
        "playerId": str(obs.get("player_index", 0)),
        "frame": float(obs.get("tick") or 0),
        "resources": {"credits": credits},
        "ownedUnits": own,
        "visibleEnemies": enemies,
        "enemies": enemies,
    }


def _key_sets(cands, scopes):
    full, strict, sids = set(), set(), []
    for c in cands or []:
        sid = c.get("skill_id")
        sids.append(sid)
        for tool in scopes.get(sid, []):
            at = TOOL_TO_ACTION.get(tool)
            if at:
                full.add(at)
                if sid != "10_opening_economy":
                    strict.add(at)
    return full, strict, sids


def _extractors_n_from_obs(obs, extractor_marks):
    """Same opening-stratum extractors_n proxy as D3 (case-sensitive substring)."""
    own = obs.get("own_units")
    if not isinstance(own, list):
        return 0
    n = 0
    for u in own:
        if isinstance(u, dict) and u.get("type") is not None \
                and any(m in str(u.get("type", "")) for m in extractor_marks):
            n += 1
    return n


def _action_metrics(matched_actions, full_by_key, strict_by_key):
    total = m1 = m2 = m3_total = m3 = 0
    for a in matched_actions:
        key = (a.get("game_id"), (a.get("obs") or {}).get("index"))
        at = a.get("action_type")
        if key not in full_by_key:
            continue
        total += 1
        f_ok = at in full_by_key.get(key, set())
        s_ok = at in strict_by_key.get(key, set())
        if s_ok:
            m1 += 1
        if f_ok:
            m2 += 1
        if at in ("build", "attack"):
            m3_total += 1
            if s_ok:
                m3 += 1
    rate = lambda n, d: (float(n) / float(d)) if d else 0.0
    return {
        "actions_matched": total,
        "M1_strict_action_coverage": rate(m1, total),
        "M2_full_action_coverage": rate(m2, total),
        "M3_strict_build_attack": rate(m3, m3_total),
        "M1_counts": {"covered": m1, "total": total},
        "M2_counts": {"covered": m2, "total": total},
        "M3_counts": {"covered": m3, "total": m3_total},
    }


def _toggle_control(strategy, profile, total_frames):
    """Positive/negative control: active must differ from off on a probe that satisfies
    the mech branch condition; restoring the flag must reproduce off exactly."""
    def _u(uid, ut, x, y):
        return {"id": uid, "type": ut, "x": x, "y": y, "hp": 1000.0, "maxHp": 1000.0,
                "playerId": "0", "complete": 1, "productionQueue": [],
                "waypoints": [], "tasks": []}
    own = [_u("1", "c_tank", 1000.0, 1000.0), _u("2", "c_tank", 1010.0, 1000.0),
           _u("3", "c_tank", 1020.0, 1000.0), _u("4", "builder", 990.0, 1010.0)]
    en = [{"id": "e1", "type": "c_helicopter", "x": 3000.0, "y": 3000.0,
           "hp": 200.0, "maxHp": 200.0}]
    obs = {"playerId": "0", "frame": 121000.0, "resources": {"credits": 20000},
           "ownedUnits": own, "visibleEnemies": en, "enemies": en}
    wm = {"metalSpots": [], "totalFrames": total_frames, "width": 4000, "height": 4000}
    orig = bool(getattr(strategy, "_MECH_ROUTE_MODE_ACTIVE", False))

    def _cands():
        return strategy.route_candidates(
            json.loads(json.dumps(obs)), {}, wm, strategy.new_ledger(), profile, 121000)

    try:
        strategy.set_mech_route_active(False)
        off = _cands()
        strategy.set_mech_route_active(True)
        on = _cands()
        strategy.set_mech_route_active(orig)
        back = _cands()
    finally:
        strategy.set_mech_route_active(orig)
    has = lambda cs, sid: any(c.get("skill_id") == sid for c in cs)
    return {
        "probe_off_has_60_defense": has(off, "60_defense"),
        "probe_active_has_60_defense": has(on, "60_defense"),
        "probe_restored_equals_off": json.dumps(back, sort_keys=True)
        == json.dumps(off, sort_keys=True),
    }


def evaluate(obs_sample, matched_actions, max_actions_note=""):
    strategy, tools, config = load_router()
    profile = strategy.load_profile()
    try:
        total_frames = float(getattr(config, "TOTAL_FRAMES", 0) or 0)
    except Exception:
        total_frames = 0.0
    scopes = dict(getattr(tools, "SKILL_TOOL_SCOPES", {}) or {})
    orig_active = bool(getattr(strategy, "_MECH_ROUTE_MODE_ACTIVE", False))

    off_full, off_strict = {}, {}
    on_full, on_strict = {}, {}
    cand_off = Counter()
    cand_on = Counter()
    empty_off = 0
    empty_on = 0
    errors = 0
    error_samples = []
    opening_flags = []
    has10_off, has10_on = {}, {}
    atom_counts = Counter()
    own_units_total = 0
    own_known_total = 0
    enemy_units_total = 0
    enemy_known_total = 0
    coverage_ratio_sum = 0.0
    coverage_ratio_n = 0
    alias_unmapped = 0
    type_samples_total = 0
    obs_with_enemy_air = 0
    n_obs = len(obs_sample)

    aliases = (getattr(strategy, "_MECH_STATE", {}) or {}).get("aliases") or {}
    units_tbl = (getattr(strategy, "_MECH_STATE", {}) or {}).get("units") or {}
    extractor_marks = tuple(getattr(strategy, "_EXTRACTOR_MARKS", ("extractor", "refinery")))

    def _alias_kind(t):
        entry = aliases.get(t) if isinstance(aliases, dict) else None
        if isinstance(entry, dict):
            if entry.get("method") == "unmapped":
                return "unmapped"
            return "mapped" if entry.get("unit_key") else "unknown"
        if isinstance(entry, str) and entry:
            return "mapped"
        if isinstance(units_tbl, dict) and t in units_tbl:
            return "mapped"
        return "unknown"

    try:
        for obs in obs_sample:
            key = (obs.get("game_id"), obs.get("obs_index"))
            frame = float(obs.get("tick") or 0)
            progress = min(frame / total_frames, 1.0) if total_frames > 0 else 0.0
            ex_n = _extractors_n_from_obs(obs, extractor_marks)
            opening_flags.append((progress < 0.10) or (ex_n < 2))
            try:
                observe = adapt_observe_for_router(obs)
                world_map = {"metalSpots": [], "totalFrames": total_frames}
                strategy.set_mech_route_active(False)
                cands_off = strategy.route_candidates(
                    observe, {}, world_map, strategy.new_ledger(), profile, int(frame))
                strategy.set_mech_route_active(True)
                cands_on = strategy.route_candidates(
                    observe, {}, world_map, strategy.new_ledger(), profile, int(frame))
                ours = strategy.owned(observe, observe.get("playerId", ""))
                enemies = [e for e in (observe.get("visibleEnemies")
                                       or observe.get("enemies") or [])
                           if isinstance(e, dict) and e.get("x") is not None]
                md = strategy._mech_decision_atoms(ours, enemies)
                atoms = md.get("atoms") or {}
                for name, val in atoms.items():
                    if val:
                        atom_counts[name] += 1
                st = md.get("stats") or {}
                own_units_total += int(st.get("own_units_n", 0))
                own_known_total += int(st.get("own_known_n", 0))
                enemy_units_total += int(st.get("enemy_units_n", 0))
                enemy_known_total += int(st.get("enemy_known_n", 0))
                if int(st.get("own_units_n", 0)) > 0:
                    coverage_ratio_sum += float(st.get("own_coverage_ratio", 0.0))
                    coverage_ratio_n += 1
                for u in list(observe.get("ownedUnits") or []) + list(enemies):
                    t = str(u.get("type", ""))
                    type_samples_total += 1
                    if _alias_kind(t) == "unmapped":
                        alias_unmapped += 1
            except Exception as exc:
                errors += 1
                if len(error_samples) < 5:
                    error_samples.append("%s: %s" % (type(exc).__name__, exc))
                off_full[key] = set()
                off_strict[key] = set()
                on_full[key] = set()
                on_strict[key] = set()
                has10_off[key] = False
                has10_on[key] = False
                continue
            finally:
                strategy.set_mech_route_active(orig_active)

            f_o, s_o, sids_o = _key_sets(cands_off, scopes)
            f_a, s_a, sids_a = _key_sets(cands_on, scopes)
            off_full[key], off_strict[key] = f_o, s_o
            on_full[key], on_strict[key] = f_a, s_a
            has10_off[key] = "10_opening_economy" in sids_o
            has10_on[key] = "10_opening_economy" in sids_a
            if not cands_off:
                empty_off += 1
            if not cands_on:
                empty_on += 1
            for sid in sids_o:
                cand_off[sid] += 1
            for sid in sids_a:
                cand_on[sid] += 1
            if atoms.get("enemy_air_exact_present"):
                obs_with_enemy_air += 1
    finally:
        strategy.set_mech_route_active(orig_active)

    m_off = _action_metrics(matched_actions, off_full, off_strict)
    m_on = _action_metrics(matched_actions, on_full, on_strict)
    opening_n = sum(1 for x in opening_flags if x)
    non_opening_n = n_obs - opening_n
    opening_10_off = sum(1 for i, obs in enumerate(obs_sample)
                         if opening_flags[i] and has10_off.get((obs.get("game_id"), obs.get("obs_index"))))
    non_opening_10_off = sum(1 for i, obs in enumerate(obs_sample)
                             if (not opening_flags[i]) and has10_off.get((obs.get("game_id"), obs.get("obs_index"))))
    opening_10_on = sum(1 for i, obs in enumerate(obs_sample)
                        if opening_flags[i] and has10_on.get((obs.get("game_id"), obs.get("obs_index"))))
    non_opening_10_on = sum(1 for i, obs in enumerate(obs_sample)
                            if (not opening_flags[i]) and has10_on.get((obs.get("game_id"), obs.get("obs_index"))))
    rate = lambda n, d: (float(n) / float(d)) if d else 0.0
    empty_off_rate = rate(empty_off, n_obs)
    empty_on_rate = rate(empty_on, n_obs)
    defense_off = rate(cand_off.get("60_defense", 0), n_obs)
    defense_on = rate(cand_on.get("60_defense", 0), n_obs)
    defense_delta_pp = (defense_on - defense_off) * 100.0

    tstatus = strategy.mechanics_table_status()
    table_path = tstatus.get("path") or ""
    table_sha = None
    table_size = None
    if table_path and os.path.isfile(table_path):
        blob = open(table_path, "rb").read()
        table_sha = hashlib.sha256(blob).hexdigest()
        table_size = len(blob)
    cov_tbl = (getattr(strategy, "_MECH_STATE", {}) or {}).get("coverage") or {}
    cov_summary = {}
    for k in ("movement_type", "can_attack_air", "fog_of_war_sight_range",
              "max_attack_range", "is_fixed_firing", "limiting_min_range",
              "armour", "transport_can_unload", "footprint"):
        v = cov_tbl.get(k)
        cov_summary[k] = v.get("present") if isinstance(v, dict) else None

    ctrl = _toggle_control(strategy, profile, total_frames)
    ctrl_ok = (ctrl["probe_off_has_60_defense"] is False
               and ctrl["probe_active_has_60_defense"] is True
               and ctrl["probe_restored_equals_off"] is True)

    def _routing(m, cand_counts, empty_rate, opening_10, non_opening_10, droot):
        return {
            "M1_strict_action_coverage": m["M1_strict_action_coverage"],
            "M2_full_action_coverage": m["M2_full_action_coverage"],
            "M3_strict_build_attack": m["M3_strict_build_attack"],
            "M1_counts": m["M1_counts"],
            "M2_counts": m["M2_counts"],
            "M3_counts": m["M3_counts"],
            "actions_matched": m["actions_matched"],
            "empty_candidate_rate": empty_rate,
            "empty_candidate_n": droot,
            "route_errors": errors,
            "opening_10_candidate_rate": rate(opening_10, opening_n),
            "non_opening_10_candidate_rate": rate(non_opening_10, non_opening_n),
            "overall_10_candidate_rate": rate(opening_10 + non_opening_10, n_obs),
            "opening_10_candidate_n": opening_10,
            "non_opening_10_candidate_n": non_opening_10,
            "candidate_skill_counts": dict(cand_counts),
            "candidate_skill_rate": {k: rate(v, n_obs) for k, v in cand_counts.items()},
        }

    routing_off = _routing(m_off, cand_off, empty_off_rate, opening_10_off,
                           non_opening_10_off, empty_off)
    routing_on = _routing(m_on, cand_on, empty_on_rate, opening_10_on,
                          non_opening_10_on, empty_on)

    def _close(a, b):
        return abs(float(a) - float(b)) <= BASELINE_TOL

    off_counts = dict(cand_off)
    base_counts = D3_BASELINE["candidate_skill_counts"]
    counts_match = all(int(off_counts.get(k, 0)) == int(v) for k, v in base_counts.items()) \
        and all(k in base_counts for k in off_counts)
    off_matches = (
        _close(routing_off["M1_strict_action_coverage"], D3_BASELINE["M1_strict_action_coverage"])
        and _close(routing_off["M2_full_action_coverage"], D3_BASELINE["M2_full_action_coverage"])
        and _close(routing_off["M3_strict_build_attack"], D3_BASELINE["M3_strict_build_attack"])
        and _close(routing_off["empty_candidate_rate"], D3_BASELINE["empty_candidate_rate"])
        and _close(routing_off["opening_10_candidate_rate"], D3_BASELINE["opening_10_candidate_rate"])
        and _close(routing_off["non_opening_10_candidate_rate"],
                   D3_BASELINE["non_opening_10_candidate_rate"])
        and counts_match
    )
    drops_ok = (
        routing_on["M1_strict_action_coverage"] >= routing_off["M1_strict_action_coverage"] - GATE_DROP
        and routing_on["M2_full_action_coverage"] >= routing_off["M2_full_action_coverage"] - GATE_DROP
        and routing_on["M3_strict_build_attack"] >= routing_off["M3_strict_build_attack"] - GATE_DROP
    )
    gates = {
        "toggle_control_ok": ctrl_ok,
        "mode_off_matches_d3_baseline": off_matches,
        "mode_off_candidate_counts_match_d3": counts_match,
        "m1_m2_m3_drop_le_0p5pp": drops_ok,
        "empty_le_1pct": empty_on_rate <= EMPTY_MAX,
        "defense_delta_le_10pp": (defense_on - defense_off) <= DEFENSE_DELTA_MAX,
        "opening10_unchanged": (opening_10_on == opening_10_off
                                and non_opening_10_on == non_opening_10_off),
        "route_errors_zero": errors == 0,
    }
    verdict = "GO_ACTIVE_ELIGIBLE" if all(gates.values()) else "STOP"

    return {
        "schema": "mech-route-eval/1",
        "dataset": {
            "agent_dir": _BRANCH_AGENT,
            "candidate_method": "skill tool scope union upper-bound proxy (read-only branch "
                                "strategy.route_candidates + tools.SKILL_TOOL_SCOPES)",
            "upper_bound": True,
        },
        "sampling": {
            "obs_sampled": n_obs,
            "actions_matched": m_off["actions_matched"],
            "actions_note": max_actions_note,
            "opening_obs_n": opening_n,
            "non_opening_obs_n": non_opening_n,
            "opening_stratum_share": rate(opening_n, n_obs),
            "opening_stratum_definition": "progress < 0.10 OR extractors_n < 2 "
                                          "(progress=min(tick/TOTAL_FRAMES,1), TOTAL_FRAMES=%s)" % total_frames,
            "extractors_n_marks": list(extractor_marks),
        },
        "mech_table": {
            "status": tstatus.get("mech_table"),
            "reason": tstatus.get("reason"),
            "schema": tstatus.get("schema"),
            "generator_version": tstatus.get("generator_version"),
            "units": (tstatus.get("counts") or {}).get("units"),
            "aliases": (tstatus.get("counts") or {}).get("aliases"),
            "aliases_mapped": (tstatus.get("counts") or {}).get("aliases_mapped"),
            "aliases_unmapped": (tstatus.get("counts") or {}).get("aliases_unmapped"),
            "size_bytes": table_size,
            "sha256": table_sha,
            "coverage_present": cov_summary,
        },
        "switch": {
            "mode_data": getattr(strategy, "_MECH_ROUTE_DATA_MODE", None),
            "mode_startup": getattr(strategy, "_MECH_ROUTE_MODE", None),
            "data_status": getattr(strategy, "_MECH_ROUTE_DATA_STATUS", None),
            "active_at_start": orig_active,
            "runtime_flag": "strategy._MECH_ROUTE_MODE_ACTIVE via set_mech_route_active",
            "toggle_control": ctrl,
            "toggle_control_ok": ctrl_ok,
        },
        "coverage": {
            "obs_with_enemy_air_rate": rate(obs_with_enemy_air, n_obs),
            "obs_own_aa_available_rate": rate(atom_counts.get("own_aa_exact_present", 0), n_obs),
            "own_mech_coverage_ok_rate": rate(atom_counts.get("own_mech_coverage_ok", 0), n_obs),
            "own_known_unit_sample_share": rate(own_known_total, own_units_total),
            "enemy_known_unit_sample_share": rate(enemy_known_total, enemy_units_total),
            "alias_unmapped_rate": rate(alias_unmapped, type_samples_total),
            "own_unit_samples": own_units_total,
            "own_known_unit_samples": own_known_total,
            "enemy_unit_samples": enemy_units_total,
            "type_samples_total": type_samples_total,
            "own_coverage_ratio_mean": rate(coverage_ratio_sum, coverage_ratio_n),
            "atom_trigger_counts": {
                k: atom_counts.get(k, 0) for k in (
                    "mech_route_enabled", "enemy_air_exact_present",
                    "own_aa_exact_present", "own_mech_coverage_ok",
                    "enemy_air_unanswered", "mech_defense_air_branch")
            },
            "atom_trigger_rates": {
                k: rate(atom_counts.get(k, 0), n_obs) for k in (
                    "mech_route_enabled", "enemy_air_exact_present",
                    "own_aa_exact_present", "own_mech_coverage_ok",
                    "enemy_air_unanswered", "mech_defense_air_branch")
            },
            "obs_branch_true_n": int(atom_counts.get("mech_defense_air_branch", 0)),
            "obs_branch_added_60_defense_candidate_n": int(
                cand_on.get("60_defense", 0) - cand_off.get("60_defense", 0)),
            "obs_branch_already_60_defense_candidate_n": int(
                atom_counts.get("mech_defense_air_branch", 0)
                - (cand_on.get("60_defense", 0) - cand_off.get("60_defense", 0))),
            "note": "atom trigger rates are evaluated under active runtime flag; "
                    "coverage applies to mechanics_table v1.0.1 (pedia-only 20 units null)",
        },
        "routing_off": routing_off,
        "routing_active": routing_on,
        "deltas": {
            "M1_delta_pp": (routing_on["M1_strict_action_coverage"]
                            - routing_off["M1_strict_action_coverage"]) * 100.0,
            "M2_delta_pp": (routing_on["M2_full_action_coverage"]
                            - routing_off["M2_full_action_coverage"]) * 100.0,
            "M3_delta_pp": (routing_on["M3_strict_build_attack"]
                            - routing_off["M3_strict_build_attack"]) * 100.0,
            "empty_candidate_rate_delta_pp": (empty_on_rate - empty_off_rate) * 100.0,
            "60_defense_candidate_rate_delta_pp": defense_delta_pp,
            "60_defense_candidate_count_delta": int(cand_on.get("60_defense", 0)
                                                    - cand_off.get("60_defense", 0)),
        },
        "gates": gates,
        "baselines": {
            "d3_baseline": D3_BASELINE,
            "baseline_tolerance": BASELINE_TOL,
            "thresholds": {
                "m1_m2_m3_drop_le_pp": GATE_DROP * 100.0,
                "empty_le_pct": EMPTY_MAX * 100.0,
                "defense_delta_le_pp": DEFENSE_DELTA_MAX * 100.0,
            },
        },
        "verdict": verdict,
        "route_errors": errors,
        "route_error_samples": error_samples,
        "caveats": [
            "candidate action types are an UPPER-BOUND PROXY: union of SKILL_TOOL_SCOPES for candidate skills, not strict executable commands/parameters",
            "pairs_v2 lacks runtime menus/world_map.metalSpots/waypoints/tasks; route triggers are approximated (30_tech/50_recon may be under-triggered, 60/70/40 may be over-triggered)",
            "per-observation evaluation uses a fresh ledger (stateless); hysteresis backfill is not simulated as a continuous stream",
            "pedia-only 20 units in mechanics_table v1.0.1 are all-null; own_mech_coverage_ok gates the branch but unknown units are never treated as 'no AA'",
            "no branch runtime logs exist; these are offline replay proxies, NOT LLM skill selection / win-rate evidence",
            "mode is toggled in-process via strategy.set_mech_route_active and restored in finally; data file stays _MECH_ROUTE_MODE: off",
            "verdict GO_ACTIVE_ELIGIBLE only means offline gates pass; enabling active requires separate human approval (D4-2)",
        ],
    }


def main():
    ap = argparse.ArgumentParser(description="D4 read-only mech route evaluation")
    ap.add_argument("--dataset-dir", default="/root/rw/pairs_v2")
    ap.add_argument("--obs-path", default=None)
    ap.add_argument("--act-path", default=None)
    ap.add_argument("--max-obs", type=int, default=5000)
    ap.add_argument("--windows", type=int, default=25)
    ap.add_argument("--max-actions", type=int, default=50000)
    ap.add_argument("--out", default=os.path.join(_HERE, "reports", "mech_route_report.json"))
    args = ap.parse_args()

    t0 = time.time()
    obs_path = args.obs_path or os.path.join(args.dataset_dir, "observations.jsonl")
    act_path = args.act_path or os.path.join(args.dataset_dir, "actions.jsonl")
    if not os.path.isfile(obs_path):
        print(json.dumps({"error": "observations_not_found", "obs_path": obs_path},
                         ensure_ascii=False))
        return 2
    obs_sample = sample_obs_windows(obs_path, windows=args.windows, max_obs=args.max_obs)
    key_set = {(d.get("game_id"), d.get("obs_index")) for d in obs_sample}
    matched_actions, act_lines, act_truncated, act_note = scan_actions_for_keys(
        act_path, key_set, max_actions=args.max_actions)
    report = evaluate(obs_sample, matched_actions, act_note)
    report["dataset"].update({
        "dataset_dir": args.dataset_dir,
        "obs_path": obs_path,
        "act_path": act_path,
        "obs_size_bytes": os.path.getsize(obs_path),
        "act_size_bytes": os.path.getsize(act_path) if os.path.isfile(act_path) else None,
    })
    report["sampling"].update({
        "windows": args.windows,
        "max_obs": args.max_obs,
        "action_lines_scanned": act_lines,
        "actions_truncated": act_truncated,
    })
    report["elapsed_s"] = round(time.time() - t0, 3)
    report = _clean(report)
    out_path = args.out
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as fh:
        json.dump(report, fh, ensure_ascii=False, indent=2, sort_keys=False)
        fh.write("\n")
    summary = {
        "schema": report.get("schema"),
        "obs_sampled": report["sampling"]["obs_sampled"],
        "actions_matched": report["sampling"]["actions_matched"],
        "off_M1": report["routing_off"]["M1_strict_action_coverage"],
        "off_M2": report["routing_off"]["M2_full_action_coverage"],
        "off_M3": report["routing_off"]["M3_strict_build_attack"],
        "off_empty": report["routing_off"]["empty_candidate_rate"],
        "active_M1": report["routing_active"]["M1_strict_action_coverage"],
        "active_M2": report["routing_active"]["M2_full_action_coverage"],
        "active_M3": report["routing_active"]["M3_strict_build_attack"],
        "active_empty": report["routing_active"]["empty_candidate_rate"],
        "60_defense_off": report["routing_off"]["candidate_skill_counts"].get("60_defense", 0),
        "60_defense_active": report["routing_active"]["candidate_skill_counts"].get("60_defense", 0),
        "60_defense_delta_pp": report["deltas"]["60_defense_candidate_rate_delta_pp"],
        "coverage_ok_rate": report["coverage"]["own_mech_coverage_ok_rate"],
        "enemy_air_rate": report["coverage"]["obs_with_enemy_air_rate"],
        "own_known_share": report["coverage"]["own_known_unit_sample_share"],
        "atom_trigger_counts": report["coverage"]["atom_trigger_counts"],
        "gates": report["gates"],
        "verdict": report["verdict"],
        "out": out_path,
        "elapsed_s": report["elapsed_s"],
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
