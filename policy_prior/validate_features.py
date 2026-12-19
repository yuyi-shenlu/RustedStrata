# -*- coding: utf-8 -*-
"""Validate policy_prior feature schema, version chain, leakage guards and coverage.

Run:
  python3 validate_features.py --self-test
  python3 validate_features.py [--obs-path ...] [--sample-obs 500] [--out report.json]
Exit code 0 only when schema/version checks and leakage scan PASS (and self-test PASS).
"""

from __future__ import annotations

import argparse
import copy
import json
import os
import re
import sys
import tempfile
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

import policy_prior  # noqa: E402

ALLOWED_OPS = {
    "obs_direct", "obs_list_count", "obs_unit_agg", "obs_unit_count_eq",
    "obs_unit_count_true", "obs_unit_frac_true", "obs_unit_count_in",
    "obs_unit_count_type_prefix", "obs_distance_min", "obs_distance_nearest_mean",
    "obs_fog_mean", "mech_unit_agg",
}
ALLOWED_LISTS = {"own_units", "ally_units", "enemy_units"}

FORBIDDEN_SOURCE_PATTERNS = [
    ("obs_index+1", r"\bobs_index\b[\s\]\)\"']*\+"),
    ("tick+1", r"\btick\b[\s\]\)\"']*\+"),
    ("next_frame", r"\bnext_frame\b"),
    ("future_field", r"\bfuture_\w+"),
    ("action_type", r"\baction_type\b"),
    ("action_type_id", r"\baction_type_id\b"),
    ("parse_status", r"\bparse_status\b"),
    ("actor_unit_ids", r"\bactor_unit_ids\b"),
    ("build_unit_type", r"\bbuild_unit_type\b"),
    ("train_unit_type", r"\btrain_unit_type\b"),
    ("target_unit_type", r"\btarget_unit_type\b"),
    ("target_unit_id", r"\btarget_unit_id\b"),
    ("game_result", r"\bgame_result\b"),
    ("winner", r"\bwinner\b"),
]
FORBIDDEN_CODE_EXTRA = [
    ("mainline_import", r"\bimport\s+strategy\b|\bfrom\s+strategy\s+import\b"),
    ("mainline_path", r"b09_probe"),
    ("write_mode_open", r"open\s*\([^)]*,\s*[\"']w[\"']"),
    ("eval_call", r"\beval\s*\("),
    ("exec_call", r"\bexec\s*\("),
]
FUTURE_ONLY_PATTERNS = [
    ("obs_index+1", r"\bobs_index\b[\s\]\)\"']*\+"),
    ("tick+1", r"\btick\b[\s\]\)\"']*\+"),
    ("next_frame", r"\bnext_frame\b"),
    ("future_field", r"\bfuture_\w+"),
]


def _load_json(path):
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def _read_text(path):
    with open(path, "r", encoding="utf-8") as fh:
        return fh.read()


def scan_source_text(label, text, extra_patterns=True):
    violations = []
    pats = list(FORBIDDEN_SOURCE_PATTERNS)
    if extra_patterns:
        pats += FORBIDDEN_CODE_EXTRA
    for name, pat in pats:
        for m in re.finditer(pat, text):
            line = text.count("\n", 0, m.start()) + 1
            violations.append({
                "file": label, "pattern": name, "line": line,
                "match": m.group(0)[:60],
            })
    return violations


def validate_schema_sources(schema):
    violations = []
    wl = schema.get("whitelist") or {}
    obs_paths = set(wl.get("obs_paths") or [])
    obs_unit_fields = set(wl.get("obs_unit_fields") or [])
    mech_fields = set(wl.get("mechanics_fields") or [])
    constants = schema.get("constants") or {}
    for gid, feat in policy_prior.iter_feature_defs(schema):
        name = feat.get("name")
        src = feat.get("source") or {}
        stype = src.get("type")
        if stype not in ALLOWED_OPS:
            violations.append({"feature": name, "reason": "unknown_op:%r" % (stype,)})
            continue
        src_text = json.dumps(src, ensure_ascii=False, sort_keys=True)
        for pname, pat in FORBIDDEN_SOURCE_PATTERNS:
            if re.search(pat, src_text):
                violations.append({"feature": name, "reason": "forbidden_source_token:%s" % pname})
        if stype == "obs_direct":
            path = ".".join(str(p) for p in (src.get("path") or []))
            if path not in obs_paths:
                violations.append({"feature": name, "reason": "obs_path_not_whitelisted:%s" % path})
        elif stype == "obs_fog_mean":
            if src.get("field") != "fog":
                violations.append({"feature": name, "reason": "fog_field_not_whitelisted"})
            for k in src.get("keys") or []:
                if "fog." + str(k) not in obs_paths:
                    violations.append({"feature": name, "reason": "fog_key_not_whitelisted:%s" % k})
        elif stype in ("obs_distance_min", "obs_distance_nearest_mean"):
            for lk in ("list_a", "list_b"):
                if src.get(lk) not in ALLOWED_LISTS:
                    violations.append({"feature": name, "reason": "obs_list_not_whitelisted:%s" % src.get(lk)})
            for f in src.get("fields") or []:
                if f not in obs_unit_fields:
                    violations.append({"feature": name, "reason": "obs_unit_field_not_whitelisted:%s" % f})
        elif stype == "obs_list_count":
            if src.get("list") not in ALLOWED_LISTS:
                violations.append({"feature": name, "reason": "obs_list_not_whitelisted:%s" % src.get("list")})
        elif stype == "obs_unit_count_type_prefix":
            if src.get("list") not in ALLOWED_LISTS:
                violations.append({"feature": name, "reason": "obs_list_not_whitelisted:%s" % src.get("list")})
            f = src.get("field", "type")
            if f not in obs_unit_fields:
                violations.append({"feature": name, "reason": "obs_unit_field_not_whitelisted:%s" % f})
        elif stype == "mech_unit_agg":
            if src.get("list") not in ALLOWED_LISTS:
                violations.append({"feature": name, "reason": "obs_list_not_whitelisted:%s" % src.get("list")})
            mf = src.get("mech_field")
            if mf not in mech_fields:
                violations.append({"feature": name, "reason": "mechanics_field_not_whitelisted:%s" % mf})
        else:
            if src.get("list") not in ALLOWED_LISTS:
                violations.append({"feature": name, "reason": "obs_list_not_whitelisted:%s" % src.get("list")})
            f = src.get("field")
            if f is not None and f not in obs_unit_fields:
                violations.append({"feature": name, "reason": "obs_unit_field_not_whitelisted:%s" % f})
            ref = src.get("values_ref")
            if ref is not None and ref not in constants:
                violations.append({"feature": name, "reason": "constants_ref_missing:%s" % ref})
    return violations


def leakage_scan(schema, source_texts, extra_texts=None):
    violations = []
    for label, text in (source_texts or {}).items():
        violations.extend(scan_source_text(label, text, extra_patterns=True))
    violations.extend(validate_schema_sources(schema))
    for label, text in (extra_texts or {}).items():
        for pname, pat in FUTURE_ONLY_PATTERNS:
            for m in re.finditer(pat, text):
                line = text.count("\n", 0, m.start()) + 1
                violations.append({
                    "file": label, "pattern": pname, "line": line,
                    "match": m.group(0)[:60],
                })
    return {
        "pass": len(violations) == 0,
        "violations": violations,
        "scanned_feature_sources": True,
    }


def validate_versions(ctx, schema):
    checks = []

    def add(name, ok, detail):
        checks.append({"name": name, "pass": bool(ok), "detail": detail})

    add("context_status_ok", ctx.get("status") == "ok", ctx.get("reasons") or [])
    add("schema_matches_supported", schema.get("schema") == policy_prior.SUPPORTED_SCHEMA, schema.get("schema"))
    add("feature_version_matches_supported",
        schema.get("feature_version") == policy_prior.SUPPORTED_FEATURE_VERSION,
        schema.get("feature_version"))
    mt_decl = schema.get("mechanics_table") or {}
    add("mechanics_table_schema_matches",
        (ctx.get("mechanics_table_schema") == mt_decl.get("schema")) and bool(mt_decl.get("schema")),
        {"expected": mt_decl.get("schema"), "actual": ctx.get("mechanics_table_schema")})
    add("mechanics_table_sha256_matches",
        bool(mt_decl.get("sha256")) and ctx.get("mechanics_sha256") == mt_decl.get("sha256"),
        {"expected": mt_decl.get("sha256"), "actual": ctx.get("mechanics_sha256")})
    add("alias_version_matches",
        bool(schema.get("alias_version")) and ctx.get("alias_version") == schema.get("alias_version"),
        {"expected": schema.get("alias_version"), "actual": ctx.get("alias_version")})
    add("alias_version_sha256_matches",
        bool(schema.get("alias_version_sha256")) and ctx.get("alias_version_sha256") == schema.get("alias_version_sha256"),
        {"expected": schema.get("alias_version_sha256"), "actual": ctx.get("alias_version_sha256")})
    groups = schema.get("groups") or []
    implemented = [g.get("id") for g in groups if g.get("implemented") and not g.get("deferred")]
    deferred = [g.get("id") for g in groups if g.get("deferred")]
    add("c1_c4_implemented", implemented == ["C1", "C2", "C3", "C4"], implemented)
    add("c5_c6_deferred", deferred == ["C5", "C6"], deferred)
    feats = list(policy_prior.iter_feature_defs(schema))
    names = [f.get("name") for _, f in feats]
    add("feature_names_unique", len(names) == len(set(names)), {"count": len(names)})
    add("feature_mask_fields_present",
        all(f.get("mask_field") for _, f in feats),
        {"count": len(feats)})
    add("feature_fill_masked",
        all(isinstance(f.get("missing_fill"), dict) and f["missing_fill"].get("strategy") == "masked" for _, f in feats),
        {"count": len(feats)})
    return checks


def required_missing_rates(obs_sample, schema):
    req = schema.get("required_obs_fields") or {}
    top = req.get("top") or []
    self_fields = req.get("self") or []
    map_fields = req.get("map") or []
    unit_fields = req.get("unit") or []
    counts = {}
    totals = {}

    def bump(key, missing, total):
        counts[key] = counts.get(key, 0) + missing
        totals[key] = totals.get(key, 0) + total

    for d in obs_sample:
        if not isinstance(d, dict):
            continue
        for k in top:
            bump("top." + k, 1 if (k not in d or d.get(k) is None) else 0, 1)
        sd = d.get("self") if isinstance(d.get("self"), dict) else {}
        for k in self_fields:
            bump("self." + k, 1 if (k not in sd or sd.get(k) is None) else 0, 1)
        md = d.get("map") if isinstance(d.get("map"), dict) else {}
        for k in map_fields:
            bump("map." + k, 1 if (k not in md or md.get(k) is None) else 0, 1)
        for side in ("own_units", "ally_units", "enemy_units"):
            units = d.get(side)
            if not isinstance(units, list):
                for k in unit_fields:
                    bump("unit." + k, 1, 1)
                continue
            for u in units:
                for k in unit_fields:
                    miss = 1 if (not isinstance(u, dict) or k not in u) else 0
                    bump("unit." + k, miss, 1)
    per_field = {}
    for k in sorted(totals.keys()):
        t = totals[k]
        per_field[k] = {
            "missing": counts[k],
            "total": t,
            "missing_rate": (float(counts[k]) / float(t)) if t else 0.0,
        }
    total_missing = sum(counts.values())
    total_checks = sum(totals.values())
    return {
        "overall_missing": total_missing,
        "overall_checks": total_checks,
        "overall_missing_rate": (float(total_missing) / float(total_checks)) if total_checks else 0.0,
        "per_field": per_field,
        "required_fields": {
            "top": list(top),
            "self": list(self_fields),
            "map": list(map_fields),
            "unit": list(unit_fields),
        },
        "field_policy": schema.get("required_field_policy"),
        "methodology": (
            "required_missing_rates counts ONLY required fields: top/self/map key must exist and value not null; "
            "unit required field key must exist (unit value null is allowed for keys such as bld because null means "
            "not applicable for mobile units). fog (empty dict common) and queue (semantically N/A for non-producing "
            "units) are optional/sparse and reported separately in optional_empty_rates; they are NOT included in "
            "the required overall missing rate."
        ),
    }


def _optional_feature_refs(schema):
    refs = {}
    for _gid, feat in policy_prior.iter_feature_defs(schema):
        src = feat.get("source") or {}
        st = src.get("type")
        fields = []
        if st == "obs_direct":
            path = src.get("path") or []
            if path and path[0] == "fog":
                fields.append("fog")
            elif path and path[-1] in ("queue", "act", "visible", "age_since_seen"):
                fields.append(path[-1])
        elif st == "obs_fog_mean":
            fields.append("fog")
        elif st in ("obs_unit_agg", "obs_unit_count_eq", "obs_unit_count_true",
                    "obs_unit_frac_true", "obs_unit_count_in", "obs_unit_count_type_prefix"):
            f = src.get("field")
            if f in ("queue", "act", "visible", "age_since_seen"):
                fields.append(f)
        for f in fields:
            refs.setdefault(f, []).append(feat.get("name"))
    return refs


def optional_empty_rates(obs_sample, schema, coverage=None):
    """Per-field empty/null rates for optional/sparse obs fields (excluded from required rate)."""
    opt = schema.get("optional_sparse_fields") or {}
    top_opts = opt.get("top") or ["fog"]
    unit_opts = opt.get("unit") or ["queue", "act", "visible", "age_since_seen"]
    counts = {}
    totals = {}

    def bump(key, empty, total):
        counts[key] = counts.get(key, 0) + empty
        totals[key] = totals.get(key, 0) + total

    for d in obs_sample:
        if not isinstance(d, dict):
            continue
        for f in top_opts:
            v = d.get(f)
            if f == "fog":
                empty = (not isinstance(v, dict)) or len(v) == 0 or all(x is None for x in v.values())
            else:
                empty = (f not in d) or (v is None)
            bump("top." + f, 1 if empty else 0, 1)
        for side in ("own_units", "ally_units", "enemy_units"):
            units = d.get(side)
            if not isinstance(units, list):
                for f in unit_opts:
                    bump("unit." + f, 1, 1)
                continue
            for u in units:
                for f in unit_opts:
                    empty = (not isinstance(u, dict)) or (f not in u) or (u.get(f) is None)
                    bump("unit." + f, 1 if empty else 0, 1)
    refs = _optional_feature_refs(schema)
    feats = (coverage or {}).get("features") or {}

    def related_mask(field):
        names = refs.get(field) or []
        rates = [feats[nm]["masked_rate"] for nm in names if nm in feats]
        return {
            "features": names,
            "mean_masked_rate": (sum(rates) / float(len(rates))) if rates else None,
        }

    out = {}
    for k in sorted(totals.keys()):
        t = totals[k]
        field = k.split(".", 1)[1]
        item = {
            "empty": counts[k],
            "total": t,
            "empty_rate": (float(counts[k]) / float(t)) if t else 0.0,
        }
        item.update(related_mask(field))
        out[k] = item
    return {
        "methodology": (
            "optional/sparse fields are excluded from required missing rate. fog empty means missing/None/not dict/"
            "empty dict/all-None; queue/act/visible/age_since_seen empty means key missing or value null. "
            "queue null is semantically N/A for non-producing units; related_features/mean_masked_rate show feature impact."
        ),
        "per_field": out,
    }


def feature_coverage(obs_sample, ctx, schema):
    group_of = {}
    group_features = {}
    for g in schema.get("groups") or []:
        gid = g.get("id")
        if not g.get("implemented") or g.get("deferred"):
            continue
        group_features[gid] = []
        for f in g.get("features") or []:
            group_of[f["name"]] = gid
            group_features[gid].append(f["name"])
    present = {}
    value_sum = {}
    value_n = {}
    missing_fields = {}
    unknown_types = {}
    unmapped_types = {}
    alias_counts = {}
    status_counts = {}
    n = 0
    t0 = time.time()
    for obs in obs_sample:
        res = policy_prior.build_features(obs, context=ctx)
        n += 1
        meta = res.get("meta") or {}
        status_counts[meta.get("status", "unknown")] = status_counts.get(meta.get("status", "unknown"), 0) + 1
        for k, v in (meta.get("missing_field_counts") or {}).items():
            missing_fields[k] = missing_fields.get(k, 0) + int(v)
        for k, v in (meta.get("unknown_type_counts") or {}).items():
            unknown_types[k] = unknown_types.get(k, 0) + int(v)
        for k, v in (meta.get("unmapped_type_counts") or {}).items():
            unmapped_types[k] = unmapped_types.get(k, 0) + int(v)
        for k, v in (meta.get("alias_counts") or {}).items():
            alias_counts[k] = alias_counts.get(k, 0) + int(v)
        for name, m in zip(res.get("feature_names") or [], res.get("mask_vector") or []):
            present[name] = present.get(name, 0) + (1 if m else 0)
            if m:
                val = res.get("values", {}).get(name)
                if isinstance(val, (int, float)):
                    value_sum[name] = value_sum.get(name, 0.0) + float(val)
                    value_n[name] = value_n.get(name, 0) + 1
    features = {}
    for name in present:
        p = present.get(name, 0)
        features[name] = {
            "group": group_of.get(name),
            "present_count": p,
            "masked_count": n - p,
            "present_rate": (float(p) / float(n)) if n else 0.0,
            "masked_rate": (float(n - p) / float(n)) if n else 0.0,
            "mean_when_present": (value_sum.get(name, 0.0) / value_n[name]) if value_n.get(name) else None,
        }
    groups = {}
    for gid, names in group_features.items():
        rates = [features.get(nm, {}).get("present_rate", 0.0) for nm in names]
        groups[gid] = {
            "feature_count": len(names),
            "mean_present_rate": (sum(rates) / float(len(rates))) if rates else 0.0,
            "features_any_present": sum(1 for r in rates if r > 0),
            "features_all_masked": [nm for nm, r in zip(names, rates) if r == 0.0],
        }
    total_alias = alias_counts.get("total", 0)
    return {
        "n_obs": n,
        "elapsed_s": round(time.time() - t0, 3),
        "status_counts": status_counts,
        "alias_coverage": {
            "mapped": alias_counts.get("mapped", 0),
            "unmapped": alias_counts.get("unmapped", 0),
            "unknown": alias_counts.get("unknown", 0),
            "no_mechanics": alias_counts.get("no_mechanics", 0),
            "total": total_alias,
            "resolved_rate": (float(alias_counts.get("mapped", 0)) / float(total_alias)) if total_alias else 0.0,
            "unresolved_rate": (float(alias_counts.get("unmapped", 0) + alias_counts.get("unknown", 0)) / float(total_alias)) if total_alias else 0.0,
            "unknown_type_counts": unknown_types,
            "unmapped_type_counts": unmapped_types,
        },
        "field_missing_counts": missing_fields,
        "field_missing_per_obs": {k: (float(v) / float(n)) if n else 0.0 for k, v in missing_fields.items()},
        "mask_ratio_by_feature": {k: v["masked_rate"] for k, v in features.items()},
        "present_ratio_by_feature": {k: v["present_rate"] for k, v in features.items()},
        "features": features,
        "groups": groups,
        "c1_c4_coverage": groups,
    }


def sample_obs_windows(path, windows=10, max_obs=500):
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


def _default_obs_path():
    for p in ("/root/rw/pairs_v2/observations.jsonl",
              "/root/rw/train_data/pairs_v2/observations.jsonl"):
        if os.path.isfile(p):
            return p
    return None


def run_default(args):
    ctx = policy_prior.load_context(schema_path=args.schema, mech_path=args.mechanics)
    schema = ctx.get("schema")
    if not isinstance(schema, dict):
        print(json.dumps({"pass": False, "context": policy_prior.status(ctx)}, ensure_ascii=False, indent=2))
        return 1
    version_checks = validate_versions(ctx, schema)
    pp_path = os.path.join(_HERE, "policy_prior.py")
    rm_path = os.path.join(_HERE, "run_m2.py")
    sources = {}
    if os.path.isfile(pp_path):
        sources["policy_prior.py"] = _read_text(pp_path)
    extras = {}
    if os.path.isfile(rm_path):
        extras["run_m2.py(future-only)"] = _read_text(rm_path)
    leak = leakage_scan(schema, sources, extras)
    obs_path = args.obs_path or _default_obs_path()
    coverage = None
    optional = None
    if obs_path and os.path.isfile(obs_path):
        sample = sample_obs_windows(obs_path, windows=args.windows, max_obs=args.sample_obs)
        coverage = feature_coverage(sample, ctx, schema)
        coverage["obs_path"] = obs_path
        coverage["obs_sampled"] = len(sample)
        coverage["required_obs_fields"] = required_missing_rates(sample, schema)
        optional = optional_empty_rates(sample, schema, coverage)
        coverage["optional_empty_rates"] = optional
    else:
        coverage = {"note": "no observations file found; coverage skipped", "obs_path": obs_path}
    all_ok = all(c["pass"] for c in version_checks) and leak["pass"]
    report = {
        "pass": bool(all_ok),
        "schema": schema.get("schema"),
        "feature_version": schema.get("feature_version"),
        "alias_version": schema.get("alias_version"),
        "version_checks": version_checks,
        "leakage_scan": leak,
        "required_missing_rates": (coverage or {}).get("required_obs_fields"),
        "optional_empty_rates": optional,
        "field_policy": schema.get("required_field_policy"),
        "coverage": coverage,
    }
    if args.out:
        out_dir = os.path.dirname(os.path.abspath(args.out))
        if out_dir and not os.path.isdir(out_dir):
            os.makedirs(out_dir, exist_ok=True)
        with open(args.out, "w", encoding="utf-8") as fh:
            json.dump(report, fh, ensure_ascii=False, indent=2, sort_keys=False)
            fh.write("\n")
    print(json.dumps({
        "pass": report["pass"],
        "version_checks": [{"name": c["name"], "pass": c["pass"]} for c in version_checks],
        "leakage_scan": {"pass": leak["pass"], "violations": leak["violations"]},
        "coverage_summary": {
            "obs_sampled": coverage.get("obs_sampled"),
            "groups": coverage.get("groups"),
            "alias_resolved_rate": (coverage.get("alias_coverage") or {}).get("resolved_rate"),
            "required_overall_missing_rate": (coverage.get("required_obs_fields") or {}).get("overall_missing_rate"),
            "optional_empty_rates": {
                k: v.get("empty_rate") for k, v in ((optional or {}).get("per_field") or {}).items()
            },
        },
    }, ensure_ascii=False, indent=2))
    return 0 if all_ok else 1


def _synthetic_obs():
    return {
        "schema_version": "obs-v1", "game_id": "selftest", "obs_index": 0, "tick": 10,
        "time_ms": 100, "delta_ticks": 0, "player_index": 0,
        "self": {"team_id": 0, "funds": 1000, "income": 10, "expense": 0},
        "counts": {"own": 2, "ally": 0, "enemy": 1, "own_buildings": 1},
        "own_units": [
            {"id": 1, "type": "c_tank", "side": "own", "x": 100, "y": 100, "dir": 0.0,
             "hp": 200, "max_hp": 200, "hp_frac": 1.0, "act": "idle", "bld": False,
             "queue": 0, "visible": True, "last_seen_tick": None, "age_since_seen": 0},
            {"id": 2, "type": "repairbay", "side": "own", "x": 120, "y": 100, "dir": 0.0,
             "hp": 100, "max_hp": 100, "hp_frac": 1.0, "act": "idle", "bld": True,
             "queue": 0, "visible": True, "last_seen_tick": None, "age_since_seen": 0},
        ],
        "ally_units": [],
        "enemy_units": [
            {"id": 3, "type": "heavyArtillery", "side": "enemy", "x": 200, "y": 100,
             "dir": 180.0, "hp": 50, "max_hp": 100, "hp_frac": 0.5, "act": "idle",
             "bld": False, "queue": 0, "visible": True, "last_seen_tick": None,
             "age_since_seen": 0},
        ],
        "fog": {"NW": 0.0, "N": 0.1, "NE": 0.0, "W": 0.2, "C": 0.3,
                "E": 0.0, "SW": 0.0, "S": 0.4, "SE": 0.0},
        "trainable": True,
        "map": {"tiles_w": 110, "tiles_h": 110, "coord_scale": "px"},
    }


def self_test():
    results = []

    def check(name, cond, detail=""):
        results.append((name, bool(cond), detail))
        print("%s %s%s" % ("PASS" if cond else "FAIL", name, (" — " + str(detail)) if detail else ""))

    ctx = policy_prior.load_context()
    schema = ctx.get("schema")
    check("context_load_ok", ctx.get("status") == "ok" and isinstance(schema, dict), ctx.get("reasons"))
    if not isinstance(schema, dict):
        print("SELF-TEST: FAIL (schema unavailable)")
        return 1

    vchecks = validate_versions(ctx, schema)
    for c in vchecks:
        check("version:" + c["name"], c["pass"], c["detail"])
    pp_path = os.path.join(_HERE, "policy_prior.py")
    leak = leakage_scan(schema, {"policy_prior.py": _read_text(pp_path)})
    check("leakage_scan_actual_pass", leak["pass"], leak["violations"][:3])

    # Positive feature build + purity
    obs = _synthetic_obs()
    obs_before = copy.deepcopy(obs)
    res = policy_prior.build_features(obs, context=ctx)
    check("pure_function_obs_unchanged", obs == obs_before)
    names = res.get("feature_names") or []
    check("fixed_feature_count_100", len(names) == 100, len(names))
    check("vector_mask_aligned",
          len(res.get("vector") or []) == len(names) == len(res.get("mask_vector") or []))
    check("mask0_implies_null_and_zero_placeholder",
          all((res["values"][nm] is None and res["vector"][i] == 0.0)
              for i, nm in enumerate(names) if res["mask_vector"][i] == 0))
    vals = res.get("values") or {}
    masks = res.get("masks") or {}
    check("own_units_n", vals.get("own_units_n") == 2.0 and masks.get("m_own_units_n") == 1)
    check("own_hp_sum", vals.get("own_hp_sum") == 300.0 and masks.get("m_own_hp_sum") == 1)
    check("enemy_hp_frac_mean", vals.get("enemy_hp_frac_mean") == 0.5)
    check("own_act_idle_n", vals.get("own_act_idle_n") == 2.0)
    check("own_static_max_attack_range_max",
          vals.get("own_static_max_attack_range_max") == 130.0 and masks.get("m_own_static_max_attack_range_max") == 1)
    check("static_price_present",
          vals.get("own_static_price_mean") == 350.0 and masks.get("m_own_static_price_mean") == 1)
    check("static_tech_present",
          vals.get("own_static_tech_mean") == 1.0 and masks.get("m_own_static_tech_mean") == 1)
    check("static_armour_min_damage_to_keep_present",
          vals.get("own_static_armour_min_damage_to_keep_mean") == 1.0
          and masks.get("m_own_static_armour_min_damage_to_keep_mean") == 1)
    check("static_direct_damage_present",
          vals.get("own_static_direct_damage_mean") == 25.0
          and masks.get("m_own_static_direct_damage_mean") == 1)
    check("static_shoot_delay_present",
          vals.get("own_static_shoot_delay_mean") == 75.0
          and masks.get("m_own_static_shoot_delay_mean") == 1)
    check("static_weapon_dps_present",
          vals.get("own_static_dps_mean") == 20.0
          and masks.get("m_own_static_dps_mean") == 1)
    check("missing_static_armour_masked",
          vals.get("own_static_armour_mean") is None and masks.get("m_own_static_armour_mean") == 0)
    check("missing_static_shield_masked",
          vals.get("own_static_shield_mean") is None and masks.get("m_own_static_shield_mean") == 0)
    check("unknown_enemy_type_masked_static",
          vals.get("enemy_static_movement_air_n") is None and masks.get("m_enemy_static_movement_air_n") == 0)
    check("distance_min", vals.get("nearest_enemy_dist_min") == 80.0)
    check("distance_mean", vals.get("nearest_enemy_dist_mean") == 90.0)
    check("fog_direct", vals.get("fog_NW") == 0.0 and masks.get("m_fog_NW") == 1)
    meta = res.get("meta") or {}
    check("unknown_type_counted",
          (meta.get("unknown_type_counts") or {}).get("heavyArtillery") == 1,
          meta.get("unknown_type_counts"))
    check("unmapped_type_counted",
          (meta.get("unmapped_type_counts") or {}).get("repairbay") == 1,
          meta.get("unmapped_type_counts"))
    check("alias_counts",
          (meta.get("alias_counts") or {}).get("mapped") == 1
          and (meta.get("alias_counts") or {}).get("unmapped") == 1
          and (meta.get("alias_counts") or {}).get("unknown") == 1,
          meta.get("alias_counts"))
    check("meta_version_fields",
          meta.get("feature_version") == schema.get("feature_version")
          and meta.get("alias_version") == schema.get("alias_version"))

    # M-1 required vs optional/sparse field policy
    req_ok = required_missing_rates([obs], schema)
    check("required_missing_rate_zero_on_complete_obs",
          req_ok.get("overall_missing_rate") == 0.0 and req_ok.get("overall_missing", 0) == 0,
          {"overall_missing_rate": req_ok.get("overall_missing_rate"),
           "checks": req_ok.get("overall_checks")})
    obs_opt = copy.deepcopy(obs)
    obs_opt["fog"] = {}
    for side in ("own_units", "ally_units", "enemy_units"):
        for u in obs_opt.get(side) or []:
            u["queue"] = None
            u["act"] = None
    req_opt = required_missing_rates([obs_opt], schema)
    opt_rates = optional_empty_rates([obs_opt], schema, None)
    check("optional_fog_queue_excluded_from_required",
          req_opt.get("overall_missing_rate") == 0.0
          and (opt_rates.get("per_field") or {}).get("top.fog", {}).get("empty_rate") == 1.0
          and (opt_rates.get("per_field") or {}).get("unit.queue", {}).get("empty_rate") == 1.0
          and (opt_rates.get("per_field") or {}).get("unit.act", {}).get("empty_rate") == 1.0,
          {"required": req_opt.get("overall_missing_rate"),
           "fog": (opt_rates.get("per_field") or {}).get("top.fog", {}).get("empty_rate"),
           "queue": (opt_rates.get("per_field") or {}).get("unit.queue", {}).get("empty_rate")})

    # Missing field negative case
    obs_missing = copy.deepcopy(obs)
    for u in obs_missing["own_units"]:
        for k in ("hp", "max_hp", "hp_frac"):
            u.pop(k, None)
    obs_missing.pop("fog", None)
    check("required_missing_detects_hp_missing",
          required_missing_rates([obs_missing], schema).get("overall_missing_rate", 0.0) > 0.0)
    res_m = policy_prior.build_features(obs_missing, context=ctx)
    m_masks = res_m.get("masks") or {}
    m_vals = res_m.get("values") or {}
    m_meta = res_m.get("meta") or {}
    check("missing_hp_masked", m_vals.get("own_hp_sum") is None and m_masks.get("m_own_hp_sum") == 0)
    check("missing_fog_masked", m_vals.get("fog_NW") is None and m_masks.get("m_fog_NW") == 0)
    check("missing_fields_counted",
          (m_meta.get("missing_field_counts") or {}).get("own_units.hp", 0) > 0
          and (m_meta.get("missing_field_counts") or {}).get("fog", 0) > 0,
          m_meta.get("missing_field_counts"))

    # Degraded mechanics table (schema mismatch) fail-visible
    tmpdir = tempfile.mkdtemp(prefix="pp_selftest_")
    try:
        bad_mech = os.path.join(tmpdir, "bad_mech.json")
        with open(bad_mech, "w", encoding="utf-8") as fh:
            json.dump({"schema": "mechanics-table/0", "units": {}, "aliases": {}}, fh)
        bad_ctx = policy_prior.load_context(mech_path=bad_mech)
        check("degraded_mech_status", bad_ctx.get("status") == "degraded" and bool(bad_ctx.get("reasons")),
              bad_ctx.get("reasons"))
        res_d = policy_prior.build_features(obs, context=bad_ctx)
        check("degraded_build_no_exception",
              (res_d.get("meta") or {}).get("status") == "degraded"
              and (res_d.get("masks") or {}).get("m_own_static_max_attack_range_max") == 0)

        # Shadow off/shadow append + decide no-op
        logp = os.path.join(tmpdir, "shadow.jsonl")
        rec = {"schema": "policy-prior-shadow/1", "obs_ref": {"game_id": "selftest", "obs_index": 0},
               "features": {"own_units_n": 2.0}, "meta": {"status": "ok"}}
        rec_before = copy.deepcopy(rec)
        off_res = policy_prior.emit_shadow(rec, logp, mode="off")
        check("shadow_off_zero_write", off_res.get("written") is False and not os.path.exists(logp), off_res)
        tb_res = policy_prior.emit_shadow(rec, logp, mode="tiebreak")
        check("shadow_tiebreak_not_implemented",
              tb_res.get("written") is False and tb_res.get("reason") == "tiebreak_not_implemented", tb_res)
        r1 = policy_prior.emit_shadow(rec, logp, mode="shadow")
        b1 = open(logp, "rb").read()
        r2 = policy_prior.emit_shadow(rec, logp, mode="shadow")
        b2 = open(logp, "rb").read()
        check("shadow_append_only",
              r1.get("written") and r2.get("written") and b2.startswith(b1)
              and len(b2) > len(b1) and len(b2.splitlines()) == 2,
              {"bytes1": len(b1), "bytes2": len(b2)})
        check("shadow_record_not_mutated", rec == rec_before)
        cands = [{"skill_id": "10_opening_economy", "score": 60}]
        cands_before = copy.deepcopy(cands)
        obs_for_decide = copy.deepcopy(obs)
        dec = policy_prior.decide(obs_for_decide, cands, mode="shadow")
        check("decide_returns_none_and_no_mutation",
              dec is None and cands == cands_before and obs_for_decide == obs, dec)

        # Leakage negative cases
        bad_src = _read_text(pp_path) + "\n_x = obs['obs_index'] + 1\n"
        leak_bad = leakage_scan(schema, {"policy_prior.py": bad_src})
        check("leakage_scan_detects_obs_index_plus_1", not leak_bad["pass"], leak_bad["violations"][:2])
        bad_schema = copy.deepcopy(schema)
        for g in bad_schema["groups"]:
            if g["features"]:
                g["features"][0]["source"] = {"type": "obs_direct", "path": ["parse_status"]}
                break
        leak_bad2 = leakage_scan(bad_schema, {"policy_prior.py": _read_text(pp_path)})
        check("leakage_scan_detects_forbidden_source", not leak_bad2["pass"], leak_bad2["violations"][:2])
    finally:
        try:
            import shutil
            shutil.rmtree(tmpdir, ignore_errors=True)
        except Exception:
            pass

    failed = [n for n, ok, _ in results if not ok]
    print("SELF-TEST: %d/%d PASS%s" % (len(results) - len(failed), len(results),
                                       (", FAIL: " + ",".join(failed)) if failed else ""))
    return 0 if not failed else 1


def main():
    ap = argparse.ArgumentParser(description="Validate policy_prior feature schema/version/leakage/coverage")
    ap.add_argument("--self-test", action="store_true")
    ap.add_argument("--schema", default=None)
    ap.add_argument("--mechanics", default=None)
    ap.add_argument("--obs-path", default=None)
    ap.add_argument("--sample-obs", type=int, default=500)
    ap.add_argument("--windows", type=int, default=10)
    ap.add_argument("--out", default=None)
    args = ap.parse_args()
    if args.self_test:
        return self_test()
    return run_default(args)


if __name__ == "__main__":
    sys.exit(main())
