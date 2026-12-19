# -*- coding: utf-8 -*-
"""M2 read-only streaming sampling for policy_prior features (P5 first version).

Reads pairs_v2 observations/actions without copying them, samples observation windows
across the file, joins matching actions by (game_id, obs.index), builds C1-C4 features,
reconstructs an approximate rule_router candidate set via read-only branch strategy.py,
checks leakage/disk/shadow behavior, writes a small JSON report and prints a summary.

Usage:
  python3 run_m2.py --dataset-dir /root/rw/pairs_v2 --out reports/m2_report_pairs_v2.json
  python3 run_m2.py --dataset-dir /root/rw/train_data/pairs_v2 --out reports/m2_report_train_data_pairs_v2.json
"""

from __future__ import annotations

import argparse
import copy
import json
import os
import re
import shutil
import sys
import tempfile
import time
from collections import Counter

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

import policy_prior  # noqa: E402
import validate_features  # noqa: E402

BRANCH_AGENT_DIR = os.path.normpath(os.path.join(_HERE, "..", "code", "b11_agent"))
DEFAULT_DATASETS = [
    "/root/rw/pairs_v2",
    "/root/rw/train_data/pairs_v2",
]
DISK_STOP_BYTES = 5 * 1024 * 1024 * 1024
THRESH_REQUIRED_MISSING = 0.05
THRESH_ACTION_IN_CANDIDATES = 0.70
THRESH_BUILD_ATTACK_COVERAGE = 0.60
THRESH_ALIAS_RESOLVED = 0.95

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


def _sha256(path):
    import hashlib
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _resolve_dataset(args):
    if args.obs_path or args.act_path:
        return None, args.obs_path, args.act_path, "explicit_paths"
    if args.dataset_dir:
        d = args.dataset_dir
        return d, os.path.join(d, "observations.jsonl"), os.path.join(d, "actions.jsonl"), "explicit_dataset_dir"
    for d in DEFAULT_DATASETS:
        obs = os.path.join(d, "observations.jsonl")
        if os.path.isfile(obs):
            return d, obs, os.path.join(d, "actions.jsonl"), "auto_prefer_3.7GB_pairs_v2_if_present"
    return None, None, None, "not_found"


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
    if BRANCH_AGENT_DIR not in sys.path:
        sys.path.insert(0, BRANCH_AGENT_DIR)
    import config  # branch
    import strategy  # branch
    import tools  # branch
    return strategy, tools, config


def adapt_observe_for_router(obs):
    """Map pairs_v2 obs to runtime observe shape without mutating obs.

    pairs_v2 lacks runtime menus / world_map / metalSpots / waypoints / tasks;
    missing fields are left absent (no synthetic busy flags) and documented in
    the report approximation notes.
    """
    def _copy_unit(u):
        uu = dict(u)
        # M-2: runtime hp_ratio reads hp/maxHp; pairs_v2 stores max_hp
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


def candidate_analysis(obs_sample, matched_actions):
    strategy, tools, config = load_router()
    profile = strategy.load_profile()
    try:
        total_frames = float(getattr(config, "TOTAL_FRAMES", 0) or 0)
    except Exception:
        total_frames = 0.0
    scopes = dict(getattr(tools, "SKILL_TOOL_SCOPES", {}) or {})
    cand_skills = Counter()
    cand_action_obs = Counter()
    errors = 0
    empty = 0
    types_by_key = {}
    skills_by_key = {}
    error_samples = []
    for obs in obs_sample:
        key = (obs.get("game_id"), obs.get("obs_index"))
        try:
            frame = float(obs.get("tick") or 0)
            observe = adapt_observe_for_router(obs)
            world_map = {"metalSpots": [], "totalFrames": total_frames}
            cands = strategy.route_candidates(
                observe, {}, world_map, strategy.new_ledger(), profile, int(frame)
            )
        except Exception as exc:
            errors += 1
            if len(error_samples) < 5:
                error_samples.append("%s: %s" % (type(exc).__name__, exc))
            types_by_key[key] = set()
            skills_by_key[key] = []
            continue
        if not cands:
            empty += 1
        types = set()
        sids = []
        for c in cands:
            sid = c.get("skill_id")
            sids.append(sid)
            cand_skills[sid] += 1
            for tool in scopes.get(sid, []):
                at = TOOL_TO_ACTION.get(tool)
                if at:
                    types.add(at)
        for at in types:
            cand_action_obs[at] += 1
        types_by_key[key] = types
        skills_by_key[key] = sids

    n_obs = len(obs_sample)
    always_skills = {sid for sid, cnt in cand_skills.items() if n_obs and cnt == n_obs}
    strict_types_by_key = {}
    for key, sids in skills_by_key.items():
        st = set()
        for sid in sids:
            if sid in always_skills:
                continue
            for tool in scopes.get(sid, []):
                at = TOOL_TO_ACTION.get(tool)
                if at:
                    st.add(at)
        strict_types_by_key[key] = st

    total_actions = 0
    covered = 0
    strict_covered = 0
    ba_total = 0
    ba_covered = 0
    ba_strict_total = 0
    ba_strict_covered = 0
    per_action = {}
    unmatched_actions = 0
    for a in matched_actions:
        key = (a.get("game_id"), (a.get("obs") or {}).get("index"))
        at = a.get("action_type")
        if key not in types_by_key:
            unmatched_actions += 1
            continue
        total_actions += 1
        types = types_by_key[key]
        ok = at in types
        if ok:
            covered += 1
        strict_ok = at in strict_types_by_key.get(key, set())
        if strict_ok:
            strict_covered += 1
        pa = per_action.setdefault(str(at), {"total": 0, "covered": 0, "strict_covered": 0})
        pa["total"] += 1
        if ok:
            pa["covered"] += 1
        if strict_ok:
            pa["strict_covered"] += 1
        if at in ("build", "attack"):
            ba_total += 1
            if ok:
                ba_covered += 1
            ba_strict_total += 1
            if strict_ok:
                ba_strict_covered += 1
    for at, pa in per_action.items():
        pa["coverage"] = (float(pa["covered"]) / float(pa["total"])) if pa["total"] else 0.0
        pa["strict_coverage"] = (float(pa["strict_covered"]) / float(pa["total"])) if pa["total"] else 0.0
    try:
        mech_status = strategy.mechanics_table_status()
    except Exception as exc:
        mech_status = {"error": str(exc)}
    return {
        "agent_dir": BRANCH_AGENT_DIR,
        "mechanics_table_status": mech_status,
        "profile_keys": sorted(profile.keys()),
        "skill_tool_scopes": scopes,
        "tool_to_action": dict(TOOL_TO_ACTION),
        "candidate_skill_counts": cand_skills,
        "candidate_action_type_obs_counts": cand_action_obs,
        "obs_with_empty_candidates": empty,
        "route_errors": errors,
        "route_error_samples": error_samples,
        "actions_matched": total_actions,
        "actions_unmatched_key": unmatched_actions,
        "action_in_candidates_covered": covered,
        "action_in_candidates_rate": (float(covered) / float(total_actions)) if total_actions else 0.0,
        "build_attack_total": ba_total,
        "build_attack_covered": ba_covered,
        "build_attack_candidate_coverage": (float(ba_covered) / float(ba_total)) if ba_total else 0.0,
        "strict_action_in_candidates_covered": strict_covered,
        "strict_action_in_candidates_rate": (float(strict_covered) / float(total_actions)) if total_actions else 0.0,
        "strict_build_attack_total": ba_strict_total,
        "strict_build_attack_covered": ba_strict_covered,
        "strict_build_attack_candidate_coverage": (float(ba_strict_covered) / float(ba_strict_total)) if ba_strict_total else 0.0,
        "strict_metric_note": "second metric excludes candidate skills present in 100% of sampled obs (always-candidate skills); still a skill-scope union proxy, not strict route conditions",
        "always_candidate_skills": sorted(str(x) for x in always_skills),
        "candidate_method": "skill tool scope union upper-bound proxy: branch strategy.route_candidates -> tools.SKILL_TOOL_SCOPES -> action_type mapping",
        "upper_bound": True,
        "proxy_caveats": [
            "candidate set is the union of action types implied by candidate skills' tool scopes, not a strict set of executable commands/parameters",
            "always-candidate skills (e.g. 10_opening_economy) structurally cover move/produce/build, so the upper-bound proxy is not strong evidence by itself",
            "pairs_v2 lacks runtime menus/world_map.metalSpots/waypoints/tasks; route triggers are approximated",
            "repair/patrol/upgrade/reclaim/load_into/unknown may be uncovered due to missing runtime fields or skill trigger conditions",
            "strict second metric excludes always-candidate skills but remains a skill-scope union proxy, not strict route conditions",
        ],
        "router_adaptation": {
            "max_hp_to_maxHp": True,
            "hp_preserved": True,
            "playerId_complete_synthesized": True,
            "waypoints_tasks_not_synthesized": True,
            "menus_empty": True,
            "metalSpots_empty": True,
        },
        "per_action_type_coverage": per_action,
        "missing_runtime_fields": [
            "menus (pairs_v2 has no runtime action menus; passed {})",
            "world_map.metalSpots (absent; passed [])",
            "world_map.totalFrames (absent; fallback config.TOTAL_FRAMES)",
            "ownedUnits[].waypoints / tasks / busy (absent; left absent -> _busy false/idle approximation)",
            "ownedUnits[].playerId / complete (synthesized from pairs_v2 player_index and own_units membership)",
            "visibleEnemies / enemies mapped from enemy_units (max_hp mapped to maxHp; hp/maxHp absent in stripped variant -> hp_ratio fallback)",
            "resources.credits mapped from self.funds; frame mapped from obs.tick (tick/frame scale approximate)",
        ],
        "approximation_note": (
            "Candidate coverage is an UPPER-BOUND PROXY: union of action types implied by rule_router candidate "
            "skills' tool scopes (SKILL_TOOL_SCOPES read-only from branch tools.py), not strict executable commands. "
            "pairs_v2 lacks runtime menus/metalSpots/waypoints/tasks; missing fields are recorded and never fabricated. "
            "unit max_hp is mapped to runtime maxHp for hp_ratio/damaged_present; busy state is not synthesized."
        ),
    }


def shadow_evidence(obs_sample, ctx, out_dir, sample_log_path):
    evidence = {}
    tmpdir = tempfile.mkdtemp(prefix="pp_shadow_")
    try:
        temp_log = os.path.join(tmpdir, "shadow.jsonl")
        rec = {"schema": "policy-prior-shadow/1", "obs_ref": {"game_id": "selftest", "obs_index": 0},
               "features": {"own_units_n": 0.0}, "meta": {"status": "ok"}}
        rec_before = copy.deepcopy(rec)
        off_res = policy_prior.emit_shadow(rec, temp_log, mode="off")
        evidence["mode_off"] = {
            "written": off_res.get("written"),
            "file_exists_after_off": os.path.exists(temp_log),
            "result": off_res,
        }
        r1 = policy_prior.emit_shadow(rec, temp_log, mode="shadow")
        b1 = open(temp_log, "rb").read() if os.path.exists(temp_log) else b""
        r2 = policy_prior.emit_shadow(rec, temp_log, mode="shadow")
        b2 = open(temp_log, "rb").read() if os.path.exists(temp_log) else b""
        evidence["append_only"] = {
            "first_written": r1.get("written"),
            "second_written": r2.get("written"),
            "bytes_first": len(b1),
            "bytes_second": len(b2),
            "prefix_preserved": bool(b1) and b2.startswith(b1) and len(b2) > len(b1),
            "lines_second": len(b2.splitlines()),
        }
        evidence["record_not_mutated"] = (rec == rec_before)
        cands = [{"skill_id": "10_opening_economy", "score": 60}]
        cands_before = copy.deepcopy(cands)
        obs_copy = copy.deepcopy(obs_sample[0]) if obs_sample else {}
        obs_before = copy.deepcopy(obs_copy)
        dec = policy_prior.decide(obs_copy, cands, mode="shadow")
        evidence["decide"] = {
            "returned": dec,
            "candidates_unchanged": cands == cands_before,
            "obs_unchanged": obs_copy == obs_before,
        }
        # structural sample log (append-only JSONL)
        sample_info = {"path": sample_log_path, "written": 0, "bytes": 0, "records": 0}
        if sample_log_path:
            if os.path.exists(sample_log_path):
                os.remove(sample_log_path)
            for obs in obs_sample[:3]:
                res = policy_prior.build_features(obs, context=ctx)
                record = {
                    "schema": "policy-prior-shadow/1",
                    "obs_ref": {
                        "game_id": obs.get("game_id"),
                        "obs_index": obs.get("obs_index"),
                        "tick": obs.get("tick"),
                    },
                    "feature_version": res.get("feature_version"),
                    "alias_version": res.get("alias_version"),
                    "mechanics_table_sha256": res.get("mechanics_table_sha256"),
                    "feature_names": res.get("feature_names"),
                    "vector": res.get("vector"),
                    "mask_vector": res.get("mask_vector"),
                    "values": res.get("values"),
                    "masks": res.get("masks"),
                    "meta": res.get("meta"),
                }
                r = policy_prior.emit_shadow(record, sample_log_path, mode="shadow")
                if r.get("written"):
                    sample_info["written"] += 1
            if os.path.exists(sample_log_path):
                sample_info["bytes"] = os.path.getsize(sample_log_path)
                with open(sample_log_path, "rb") as fh:
                    sample_info["records"] = sum(1 for _ in fh)
        evidence["sample_log"] = sample_info
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)
    return evidence


def main():
    ap = argparse.ArgumentParser(description="M2 read-only streaming coverage/stop-condition check")
    ap.add_argument("--dataset-dir", default=None)
    ap.add_argument("--obs-path", default=None)
    ap.add_argument("--act-path", default=None)
    ap.add_argument("--out-dir", default=os.path.join(_HERE, "reports"))
    ap.add_argument("--out", default=None)
    ap.add_argument("--max-obs", type=int, default=5000)
    ap.add_argument("--windows", type=int, default=25)
    ap.add_argument("--max-actions", type=int, default=50000)
    ap.add_argument("--shadow-sample", default=None)
    args = ap.parse_args()

    t0 = time.time()
    dataset_dir, obs_path, act_path, selection = _resolve_dataset(args)
    if not obs_path or not os.path.isfile(obs_path):
        print(json.dumps({"error": "observations_not_found", "obs_path": obs_path,
                          "dataset_dir": dataset_dir, "selection": selection}, ensure_ascii=False, indent=2))
        return 2
    obs_size = os.path.getsize(obs_path)
    act_size = os.path.getsize(act_path) if act_path and os.path.isfile(act_path) else None
    if not os.path.isdir(args.out_dir):
        os.makedirs(args.out_dir, exist_ok=True)
    out_path = args.out or os.path.join(args.out_dir, "m2_report.json")
    sample_log_path = args.shadow_sample or os.path.join(args.out_dir, "shadow_sample.jsonl")

    ctx = policy_prior.load_context()
    schema = ctx.get("schema")

    t_sample0 = time.time()
    obs_sample = validate_features.sample_obs_windows(obs_path, windows=args.windows, max_obs=args.max_obs)
    t_sample = time.time() - t_sample0
    key_set = {(d.get("game_id"), d.get("obs_index")) for d in obs_sample}

    t_act0 = time.time()
    matched_actions, act_lines, act_truncated, act_err = scan_actions_for_keys(
        act_path, key_set, max_actions=args.max_actions
    )
    t_act = time.time() - t_act0

    required = validate_features.required_missing_rates(obs_sample, schema) if isinstance(schema, dict) else {}
    coverage = validate_features.feature_coverage(obs_sample, ctx, schema) if isinstance(schema, dict) else {}
    optional = validate_features.optional_empty_rates(obs_sample, schema, coverage) if isinstance(schema, dict) else {}

    action_types = Counter()
    parse_status = Counter()
    parse_status_key_missing = 0
    for a in matched_actions:
        action_types[str(a.get("action_type"))] += 1
        if "parse_status" in a:
            parse_status[str(a.get("parse_status"))] += 1
        else:
            parse_status_key_missing += 1

    cand = candidate_analysis(obs_sample, matched_actions)

    pp_text = open(os.path.join(_HERE, "policy_prior.py"), encoding="utf-8").read()
    rm_text = open(os.path.abspath(__file__), encoding="utf-8").read()
    leak = validate_features.leakage_scan(
        schema if isinstance(schema, dict) else {},
        {"policy_prior.py": pp_text},
        {"run_m2.py(future-only)": rm_text},
    )

    shadow = shadow_evidence(obs_sample, ctx, args.out_dir, sample_log_path)

    disk = shutil.disk_usage("/")
    disk_free_gb = float(disk.free) / (1024.0 ** 3)

    stop_conditions = [
        {
            "name": "required_obs_field_missing_rate",
            "value": required.get("overall_missing_rate"),
            "threshold": "<= 0.05",
            "pass": (required.get("overall_missing_rate") is not None
                     and required.get("overall_missing_rate") <= THRESH_REQUIRED_MISSING),
        },
        {
            "name": "action_in_candidates_rate",
            "value": cand.get("action_in_candidates_rate"),
            "threshold": ">= 0.70",
            "pass": cand.get("action_in_candidates_rate", 0.0) >= THRESH_ACTION_IN_CANDIDATES,
        },
        {
            "name": "build_attack_candidate_coverage",
            "value": cand.get("build_attack_candidate_coverage"),
            "threshold": ">= 0.60",
            "pass": cand.get("build_attack_candidate_coverage", 0.0) >= THRESH_BUILD_ATTACK_COVERAGE,
        },
        {
            "name": "leakage_scan",
            "value": leak.get("pass"),
            "threshold": "no violation (any = STOP)",
            "pass": bool(leak.get("pass")),
        },
        {
            "name": "disk_free_gb",
            "value": round(disk_free_gb, 3),
            "threshold": ">= 5 GB",
            "pass": disk.free >= DISK_STOP_BYTES,
        },
        {
            "name": "h4_alias_resolved_rate",
            "value": (coverage.get("alias_coverage") or {}).get("resolved_rate"),
            "threshold": ">= 0.95",
            "pass": ((coverage.get("alias_coverage") or {}).get("resolved_rate", 0.0)
                     >= THRESH_ALIAS_RESOLVED),
        },
    ]
    triggered = [c["name"] for c in stop_conditions if not c["pass"]]
    verdict = "GO" if not triggered else "STOP"

    report = {
        "schema": "policy-prior-m2-report/1",
        "dataset": {
            "dataset_dir": dataset_dir,
            "selection": selection,
            "obs_path": obs_path,
            "act_path": act_path,
            "obs_size_bytes": obs_size,
            "act_size_bytes": act_size,
            "obs_sha256": _sha256(obs_path),
            "act_sha256": _sha256(act_path) if act_path and os.path.isfile(act_path) else None,
        },
        "sampling": {
            "windows": args.windows,
            "max_obs": args.max_obs,
            "obs_sampled": len(obs_sample),
            "action_lines_scanned": act_lines,
            "actions_matched": len(matched_actions),
            "actions_truncated": act_truncated,
            "actions_note": act_err,
            "sample_seconds": round(t_sample, 3),
            "action_scan_seconds": round(t_act, 3),
            "note": "window sampling reads only small windows of observations; actions are scanned read-only raw and only matched records are parsed; nothing is copied",
        },
        "policy_prior_context": policy_prior.status(ctx),
        "required_obs_fields": required,
        "optional_empty_rates": optional,
        "field_policy": schema.get("required_field_policy") if isinstance(schema, dict) else None,
        "required_vs_optional_methodology": {
            "required": required.get("methodology"),
            "optional": optional.get("methodology"),
        },
        "alias_and_feature_coverage": coverage,
        "action_distribution": dict(action_types),
        "parse_status_distribution": {
            "counts": dict(parse_status),
            "key_missing": parse_status_key_missing,
        },
        "candidate_coverage": cand,
        "leakage_scan": leak,
        "shadow_evidence": shadow,
        "disk": {
            "path": "/",
            "total_bytes": disk.total,
            "used_bytes": disk.used,
            "free_bytes": disk.free,
            "free_gb": round(disk_free_gb, 3),
            "used_percent": round(float(disk.used) / float(disk.total) * 100.0, 2) if disk.total else None,
        },
        "stop_conditions": stop_conditions,
        "triggered": triggered,
        "verdict": verdict,
        "elapsed_s": round(time.time() - t0, 3),
    }
    report = _clean(report)
    with open(out_path, "w", encoding="utf-8") as fh:
        json.dump(report, fh, ensure_ascii=False, indent=2, sort_keys=False)
        fh.write("\n")
    summary = {
        "dataset": dataset_dir,
        "obs_sampled": len(obs_sample),
        "actions_matched": len(matched_actions),
        "required_obs_field_missing_rate": required.get("overall_missing_rate"),
        "optional_empty_rates": {k: v.get("empty_rate") for k, v in ((optional or {}).get("per_field") or {}).items()},
        "alias_resolved_rate": (coverage.get("alias_coverage") or {}).get("resolved_rate"),
        "alias_unresolved_rate": (coverage.get("alias_coverage") or {}).get("unresolved_rate"),
        "action_in_candidates_rate": cand.get("action_in_candidates_rate"),
        "build_attack_candidate_coverage": cand.get("build_attack_candidate_coverage"),
        "strict_action_in_candidates_rate": cand.get("strict_action_in_candidates_rate"),
        "strict_build_attack_candidate_coverage": cand.get("strict_build_attack_candidate_coverage"),
        "candidate_upper_bound_proxy": cand.get("upper_bound"),
        "leakage_pass": leak.get("pass"),
        "disk_free_gb": round(disk_free_gb, 3),
        "shadow_sample": shadow.get("sample_log"),
        "triggered": triggered,
        "verdict": verdict,
        "report": out_path,
        "elapsed_s": report.get("elapsed_s"),
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
