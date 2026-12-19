# -*- coding: utf-8 -*-
"""D3 read-only offline skill-route evaluation (ARCH-20261216-LLM-SKILL-IMPROVEMENT v1.2.0).

Reads pairs_v2 observations/actions without copying them, samples observation windows,
joins actions by (game_id, obs.index), and evaluates the branch route_candidates with
the D3 route.md trigger (progress < 0.10 OR extractors_n < 2) and repair legacy/extended
domain switch in one process. Writes a small JSON report only.

Usage:
  python3 -B analysis_llmskill/eval_skill_route.py --dataset-dir /root/rw/pairs_v2 \
      --max-obs 5000 --out analysis_llmskill/reports/route_v2_report.json
"""

from __future__ import annotations

import argparse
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

# P5 baseline metrics (m2_report_pairs_v2.json, same 25-window/5000-obs sample).
BASELINE = {
    "M1_strict_action_coverage": 0.852268,
    "M2_full_action_coverage": 0.972039,
    "M3_strict_build_attack": 0.900098,
}
GATE_DROP_PP = 0.005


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
    """Same window sampling as P5 validate_features.sample_obs_windows (read-only)."""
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
    """Map pairs_v2 obs to runtime observe shape without mutating obs."""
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


def _types_for(cands, scopes, exclude=None):
    types = set()
    sids = []
    for c in cands or []:
        sid = c.get("skill_id")
        sids.append(sid)
        if exclude and sid in exclude:
            continue
        for tool in scopes.get(sid, []):
            at = TOOL_TO_ACTION.get(tool)
            if at:
                types.add(at)
    return types, sids


def _extractors_n_from_obs(obs, extractor_marks):
    own = obs.get("own_units")
    if not isinstance(own, list):
        return 0, True
    missing_type = False
    n = 0
    for u in own:
        if not isinstance(u, dict) or u.get("type") is None:
            missing_type = True
            continue
        if any(m in str(u.get("type", "")) for m in extractor_marks):
            n += 1
    return n, missing_type


def evaluate(obs_sample, matched_actions, max_actions_note=""):
    strategy, tools, config = load_router()
    profile = strategy.load_profile()
    try:
        total_frames = float(getattr(config, "TOTAL_FRAMES", 0) or 0)
    except Exception:
        total_frames = 0.0
    scopes = dict(getattr(tools, "SKILL_TOOL_SCOPES", {}) or {})
    extractor_marks = tuple(getattr(strategy, "_EXTRACTOR_MARKS", ("extractor", "refinery")))
    hp_ratio_thresh = float(profile.get("REPAIR_HP_RATIO", 0.9))
    legacy_tokens = tuple(strategy._repair_types_for_mode("legacy"))
    extended_tokens = tuple(strategy._repair_types_for_mode("extended"))
    orig_active = getattr(strategy, "_REPAIRABLE_TYPES_ACTIVE", legacy_tokens)

    legacy_types_by_key = {}
    full_types_by_key = {}
    strict_types_by_key = {}
    ext_types_by_key = {}
    ext_strict_types_by_key = {}
    cand_skills_legacy = Counter()
    cand_skills_ext = Counter()
    cand_count_legacy = []
    cand_count_ext = []
    empty_legacy = 0
    errors = 0
    error_samples = []
    opening_flags = []
    has10_by_key = {}
    extractors_hist = Counter()
    extractors_missing = 0
    damaged_hist = Counter()
    damaged_tokens = {}
    n_obs = len(obs_sample)

    try:
        for obs in obs_sample:
            key = (obs.get("game_id"), obs.get("obs_index"))
            frame = float(obs.get("tick") or 0)
            ex_n, ex_missing = _extractors_n_from_obs(obs, extractor_marks)
            extractors_hist[ex_n] += 1
            if ex_missing:
                extractors_missing += 1
            progress = min(frame / total_frames, 1.0) if total_frames > 0 else 0.0
            opening = (progress < 0.10) or (ex_n < 2)
            opening_flags.append(opening)
            try:
                observe = adapt_observe_for_router(obs)
                world_map = {"metalSpots": [], "totalFrames": total_frames}
                strategy._REPAIRABLE_TYPES_ACTIVE = legacy_tokens
                cands_legacy = strategy.route_candidates(
                    observe, {}, world_map, strategy.new_ledger(), profile, int(frame))
                strategy._REPAIRABLE_TYPES_ACTIVE = extended_tokens
                cands_ext = strategy.route_candidates(
                    observe, {}, world_map, strategy.new_ledger(), profile, int(frame))
            except Exception as exc:
                errors += 1
                if len(error_samples) < 5:
                    error_samples.append("%s: %s" % (type(exc).__name__, exc))
                legacy_types_by_key[key] = set()
                full_types_by_key[key] = set()
                strict_types_by_key[key] = set()
                ext_types_by_key[key] = set()
                ext_strict_types_by_key[key] = set()
                has10_by_key[key] = False
                continue
            finally:
                strategy._REPAIRABLE_TYPES_ACTIVE = orig_active

            full_types, sids_l = _types_for(cands_legacy, scopes)
            strict_types, _ = _types_for(cands_legacy, scopes, exclude={"10_opening_economy"})
            ext_types, sids_e = _types_for(cands_ext, scopes)
            ext_strict_types, _ = _types_for(cands_ext, scopes, exclude={"10_opening_economy"})
            legacy_types_by_key[key] = full_types
            full_types_by_key[key] = full_types
            strict_types_by_key[key] = strict_types
            ext_types_by_key[key] = ext_types
            ext_strict_types_by_key[key] = ext_strict_types
            has10_by_key[key] = "10_opening_economy" in sids_l
            cand_count_legacy.append(len(cands_legacy))
            cand_count_ext.append(len(cands_ext))
            if not cands_legacy:
                empty_legacy += 1
            for sid in sids_l:
                cand_skills_legacy[sid] += 1
            for sid in sids_e:
                cand_skills_ext[sid] += 1

            # damaged own-unit type histogram + token match verification (case-sensitive)
            own = obs.get("own_units")
            if isinstance(own, list):
                for u in own:
                    if not isinstance(u, dict):
                        continue
                    t = str(u.get("type", ""))
                    try:
                        hp = float(u.get("hp") or 0)
                        mx = float(u.get("max_hp") or u.get("maxHp") or 0)
                    except (TypeError, ValueError):
                        continue
                    if mx <= 0:
                        continue
                    if (hp / mx) < hp_ratio_thresh:
                        damaged_hist[t] += 1
                        rec = damaged_tokens.setdefault(t, {
                            "matched_legacy": [tok for tok in legacy_tokens if tok in t],
                            "matched_extended": [tok for tok in extended_tokens if tok in t],
                            "lowercase_turret_matches": "turret" in t,
                            "uppercase_Turret_matches": "Turret" in t,
                        })

    finally:
        strategy._REPAIRABLE_TYPES_ACTIVE = orig_active

    total_actions = 0
    m1_covered = 0
    m2_covered = 0
    m3_total = 0
    m3_covered = 0
    repair_total = 0
    repair_legacy_covered = 0
    repair_ext_covered = 0
    unmatched_actions = 0
    per_action = {}
    for a in matched_actions:
        key = (a.get("game_id"), (a.get("obs") or {}).get("index"))
        at = a.get("action_type")
        if key not in full_types_by_key:
            unmatched_actions += 1
            continue
        total_actions += 1
        full_ok = at in full_types_by_key.get(key, set())
        strict_ok = at in strict_types_by_key.get(key, set())
        ext_ok = at in ext_types_by_key.get(key, set())
        if strict_ok:
            m1_covered += 1
        if full_ok:
            m2_covered += 1
        if at in ("build", "attack"):
            m3_total += 1
            if strict_ok:
                m3_covered += 1
        if at == "repair":
            repair_total += 1
            if at in legacy_types_by_key.get(key, set()):
                repair_legacy_covered += 1
            if ext_ok:
                repair_ext_covered += 1
        pa = per_action.setdefault(str(at), {"total": 0, "strict_covered": 0,
                                             "full_covered": 0, "ext_covered": 0})
        pa["total"] += 1
        if strict_ok:
            pa["strict_covered"] += 1
        if full_ok:
            pa["full_covered"] += 1
        if ext_ok:
            pa["ext_covered"] += 1
    for at, pa in per_action.items():
        pa["strict_coverage"] = (float(pa["strict_covered"]) / pa["total"]) if pa["total"] else 0.0
        pa["full_coverage"] = (float(pa["full_covered"]) / pa["total"]) if pa["total"] else 0.0
        pa["ext_coverage"] = (float(pa["ext_covered"]) / pa["total"]) if pa["total"] else 0.0

    opening_n = sum(1 for x in opening_flags if x)
    non_opening_n = n_obs - opening_n
    opening_10 = sum(1 for i, obs in enumerate(obs_sample)
                     if opening_flags[i] and has10_by_key.get((obs.get("game_id"), obs.get("obs_index"))))
    non_opening_10 = sum(1 for i, obs in enumerate(obs_sample)
                         if (not opening_flags[i]) and has10_by_key.get((obs.get("game_id"), obs.get("obs_index"))))
    overall_10 = opening_10 + non_opening_10

    def _rate(num, den):
        return (float(num) / float(den)) if den else 0.0

    m1_rate = _rate(m1_covered, total_actions)
    m2_rate = _rate(m2_covered, total_actions)
    m3_rate = _rate(m3_covered, m3_total)
    repair_legacy_rate = _rate(repair_legacy_covered, repair_total)
    repair_ext_rate = _rate(repair_ext_covered, repair_total)
    log80_legacy = _rate(cand_skills_legacy.get("80_logistics", 0), n_obs)
    log80_ext = _rate(cand_skills_ext.get("80_logistics", 0), n_obs)
    empty_rate = _rate(empty_legacy, n_obs)

    gate = {
        "opening_10_candidate_rate_eq_1": (_rate(opening_10, opening_n) == 1.0) if opening_n else None,
        "non_opening_10_candidate_rate_eq_0": (_rate(non_opening_10, non_opening_n) == 0.0) if non_opening_n else None,
        "empty_candidate_rate_le_1pct": empty_rate <= 0.01,
        "M1_strict_action_coverage_ge_baseline_minus_0_5pp": m1_rate >= BASELINE["M1_strict_action_coverage"] - GATE_DROP_PP,
        "M2_full_action_coverage_ge_baseline_minus_0_5pp": m2_rate >= BASELINE["M2_full_action_coverage"] - GATE_DROP_PP,
        "M3_strict_build_attack_ge_baseline_minus_0_5pp": m3_rate >= BASELINE["M3_strict_build_attack"] - GATE_DROP_PP,
    }
    gate_pass = all(v is True for v in gate.values())
    # Separate switch gate for enabling repair extended (default stays legacy).
    repair_switch_gate = {
        "repair_extended_ge_legacy": repair_ext_rate >= repair_legacy_rate,
        "logistics80_increase_le_10pp": (log80_ext - log80_legacy) <= 0.10,
    }
    repair_switch_recommended = all(v is True for v in repair_switch_gate.values())

    return {
        "schema": "route-eval/1",
        "dataset": {
            "agent_dir": _BRANCH_AGENT,
            "candidate_method": "skill tool scope union upper-bound proxy (read-only branch strategy.route_candidates + tools.SKILL_TOOL_SCOPES)",
            "upper_bound": True,
        },
        "sampling": {
            "obs_sampled": n_obs,
            "actions_matched": total_actions,
            "actions_unmatched_key": unmatched_actions,
            "actions_note": max_actions_note,
        },
        "opening_stratum_definition": "progress < 0.10 OR extractors_n < 2 (progress=min(tick/TOTAL_FRAMES,1), TOTAL_FRAMES=%s)" % total_frames,
        "opening_stratum_share": _rate(opening_n, n_obs),
        "opening_10_candidate_rate": _rate(opening_10, opening_n),
        "non_opening_10_candidate_rate": _rate(non_opening_10, non_opening_n),
        "overall_10_candidate_rate": _rate(overall_10, n_obs),
        "opening_obs_n": opening_n,
        "non_opening_obs_n": non_opening_n,
        "candidate_count_mean": (float(sum(cand_count_legacy)) / len(cand_count_legacy)) if cand_count_legacy else 0.0,
        "candidate_count_mean_extended": (float(sum(cand_count_ext)) / len(cand_count_ext)) if cand_count_ext else 0.0,
        "empty_candidate_rate": empty_rate,
        "route_errors": errors,
        "route_error_samples": error_samples,
        "M1_strict_action_coverage": m1_rate,
        "M2_full_action_coverage": m2_rate,
        "M3_strict_build_attack": m3_rate,
        "M1_strict_action_coverage_counts": {"covered": m1_covered, "total": total_actions},
        "M2_full_action_coverage_counts": {"covered": m2_covered, "total": total_actions},
        "M3_strict_build_attack_counts": {"covered": m3_covered, "total": m3_total},
        "repair_coverage_legacy": repair_legacy_rate,
        "repair_coverage_extended": repair_ext_rate,
        "repair_coverage_counts": {
            "legacy_covered": repair_legacy_covered,
            "extended_covered": repair_ext_covered,
            "total": repair_total,
        },
        "logistics80_candidate_rate_legacy": log80_legacy,
        "logistics80_candidate_rate_extended": log80_ext,
        "logistics80_candidate_rate_delta_pp": (log80_ext - log80_legacy) * 100.0,
        "candidate_skill_counts_legacy": cand_skills_legacy,
        "candidate_skill_counts_extended": cand_skills_ext,
        "damaged_type_histogram": {
            t: {"count": n, "tokens": damaged_tokens.get(t, {})}
            for t, n in sorted(damaged_hist.items(), key=lambda kv: (-kv[1], kv[0]))
        },
        "repair_domain_tokens": {"legacy": list(legacy_tokens), "extended": list(extended_tokens)},
        "repair_domain_mode_default": getattr(strategy, "_REPAIR_DOMAIN_MODE", None),
        "extractors_n_histogram": extractors_hist,
        "extractors_n_missing_rate": _rate(extractors_missing, n_obs),
        "extractors_n_zero_rate": _rate(extractors_hist.get(0, 0), n_obs),
        "hysteresis_backfill_max_cycles": strategy._hold_cycles_limit(),
        "per_action_type_coverage": per_action,
        "baseline": BASELINE,
        "gate": gate,
        "gate_pass": gate_pass,
        "verdict": "GO" if gate_pass else "STOP",
        "repair_switch_gate": repair_switch_gate,
        "repair_switch_recommended": repair_switch_recommended,
        "repair_switch_note": (
            "repair extended remains OFF (default legacy); switching requires "
            "repair coverage improvement AND 80_logistics candidate-rate increase <= 10pp "
            "AND separate human approval"),
        "caveats": [
            "candidate action types are an UPPER-BOUND PROXY: union of SKILL_TOOL_SCOPES for candidate skills, not strict executable commands/parameters",
            "pairs_v2 lacks runtime menus/world_map.metalSpots/waypoints/tasks; route triggers are approximated (30_tech/50_recon may be under-triggered, 60/70/40 may be over-triggered)",
            "per-observation evaluation uses a fresh ledger (stateless); runtime hysteresis backfill exception is capped at %s cycles (not simulated as a continuous stream)" % strategy._hold_cycles_limit(),
            "extractors_n uses case-sensitive substring match against _EXTRACTOR_MARKS (%s) on own_units[].type" % (list(extractor_marks),),
            "repair extended is a data-switch offline comparison only; default remains legacy; switching requires separate approval",
            "M1 excludes 10_opening_economy unconditionally (P5 strict baseline); M2 uses the D3 new trigger candidates; M3 is build+attack strict excluding 10",
            "small lowercase 'turret' token does not match 'c_antiAirTurret'; extended uses explicit 'Turret' token (verified via damaged_type_histogram)",
            "actions are joined by (game_id, obs.index) with max_actions cap; unmatched keys are reported separately",
        ],
    }


def main():
    ap = argparse.ArgumentParser(description="D3 read-only skill route evaluation")
    ap.add_argument("--dataset-dir", default="/root/rw/pairs_v2")
    ap.add_argument("--obs-path", default=None)
    ap.add_argument("--act-path", default=None)
    ap.add_argument("--max-obs", type=int, default=5000)
    ap.add_argument("--windows", type=int, default=25)
    ap.add_argument("--max-actions", type=int, default=50000)
    ap.add_argument("--out", default=os.path.join(_HERE, "reports", "route_v2_report.json"))
    args = ap.parse_args()

    t0 = time.time()
    obs_path = args.obs_path or os.path.join(args.dataset_dir, "observations.jsonl")
    act_path = args.act_path or os.path.join(args.dataset_dir, "actions.jsonl")
    if not os.path.isfile(obs_path):
        print(json.dumps({"error": "observations_not_found", "obs_path": obs_path}, ensure_ascii=False))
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
        "opening_stratum_share": report["opening_stratum_share"],
        "opening_10_candidate_rate": report["opening_10_candidate_rate"],
        "non_opening_10_candidate_rate": report["non_opening_10_candidate_rate"],
        "overall_10_candidate_rate": report["overall_10_candidate_rate"],
        "candidate_count_mean": report["candidate_count_mean"],
        "empty_candidate_rate": report["empty_candidate_rate"],
        "M1_strict_action_coverage": report["M1_strict_action_coverage"],
        "M2_full_action_coverage": report["M2_full_action_coverage"],
        "M3_strict_build_attack": report["M3_strict_build_attack"],
        "repair_coverage_legacy": report["repair_coverage_legacy"],
        "repair_coverage_extended": report["repair_coverage_extended"],
        "logistics80_candidate_rate_legacy": report["logistics80_candidate_rate_legacy"],
        "logistics80_candidate_rate_extended": report["logistics80_candidate_rate_extended"],
        "logistics80_candidate_rate_delta_pp": report["logistics80_candidate_rate_delta_pp"],
        "repair_switch_recommended": report["repair_switch_recommended"],
        "extractors_n_missing_rate": report["extractors_n_missing_rate"],
        "extractors_n_zero_rate": report["extractors_n_zero_rate"],
        "gate_pass": report["gate_pass"],
        "verdict": report["verdict"],
        "out": out_path,
        "elapsed_s": report["elapsed_s"],
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
