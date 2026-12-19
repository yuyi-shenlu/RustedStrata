# -*- coding: utf-8 -*-
"""policy_prior: data-driven feature builder + shadow-only interface (P5 first version).

Design rules:
- Feature definitions come from feature_schema.json; unit mechanics come from the
  branch skills/_shared/mechanics_table.json loaded read-only.
- Only the current observation frame and the static mechanics/alias table are read.
- Missing fields are masked (mask=0) and counted; dict values are null; the vector
  placeholder is 0.0 strictly paired with mask=0 (never a fake observed value).
- Unknown / unmapped unit types are masked + counted, never guessed.
- Shadow mode only appends JSONL; default mode "off" writes nothing; decide() is a
  structural no-op returning None (zero decision impact).
- No mainline imports, no game/LLM/network calls, no training/inference weights.
"""

from __future__ import annotations

import hashlib
import json
import os
from collections import Counter

SUPPORTED_SCHEMA = "policy-prior-feature-schema/1"
SUPPORTED_FEATURE_VERSION = "1.1.0"
SCHEMA_FILE = "feature_schema.json"
DEFAULT_MECH_REL = os.path.join(
    "..", "code", "b11_agent", "skills", "_shared", "mechanics_table.json"
)

_DEFAULT_CONTEXT = None
_DEFAULT_CONTEXT_KEY = None


def _pkg_dir():
    return os.path.dirname(os.path.abspath(__file__))


def _sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _file_sig(path):
    try:
        st = os.stat(path)
        return (st.st_mtime_ns, st.st_size)
    except OSError:
        return None


def _validate_schema_structure(schema):
    reasons = []
    if not isinstance(schema, dict):
        return ["schema_root_not_object"]
    if schema.get("schema") != SUPPORTED_SCHEMA:
        reasons.append("schema_mismatch:%r" % (schema.get("schema"),))
    if schema.get("feature_version") != SUPPORTED_FEATURE_VERSION:
        reasons.append("feature_version_mismatch:%r" % (schema.get("feature_version"),))
    mt = schema.get("mechanics_table")
    if not isinstance(mt, dict):
        reasons.append("mechanics_table_decl_missing")
    else:
        for key in ("schema", "sha256"):
            if not mt.get(key):
                reasons.append("mechanics_table_decl_missing_%s" % key)
    if not schema.get("alias_version"):
        reasons.append("alias_version_missing")
    if not schema.get("alias_version_sha256"):
        reasons.append("alias_version_sha256_missing")
    groups = schema.get("groups")
    if not isinstance(groups, list) or not groups:
        reasons.append("groups_missing")
        return reasons
    seen = set()
    seen_groups = set()
    for g in groups:
        if not isinstance(g, dict) or not g.get("id"):
            reasons.append("group_invalid")
            continue
        gid = g["id"]
        if gid in seen_groups:
            reasons.append("duplicate_group:%s" % gid)
        seen_groups.add(gid)
        deferred = bool(g.get("deferred"))
        implemented = bool(g.get("implemented"))
        feats = g.get("features") or []
        if not isinstance(feats, list):
            reasons.append("group_features_not_list:%s" % gid)
            continue
        if gid in ("C1", "C2", "C3", "C4"):
            if not implemented or deferred:
                reasons.append("group_must_be_implemented:%s" % gid)
            if not feats:
                reasons.append("group_features_empty:%s" % gid)
        if gid in ("C5", "C6"):
            if implemented or not deferred:
                reasons.append("group_must_be_deferred:%s" % gid)
            if feats:
                reasons.append("deferred_group_has_features:%s" % gid)
        for f in feats:
            if not isinstance(f, dict) or not f.get("name"):
                reasons.append("feature_invalid:%s" % gid)
                continue
            name = f["name"]
            if name in seen:
                reasons.append("duplicate_feature:%s" % name)
            seen.add(name)
            if not isinstance(f.get("source"), dict) or not f["source"].get("type"):
                reasons.append("feature_source_missing:%s" % name)
            if not f.get("mask_field"):
                reasons.append("feature_mask_field_missing:%s" % name)
            fill = f.get("missing_fill")
            if not isinstance(fill, dict) or fill.get("strategy") != "masked":
                reasons.append("feature_fill_not_masked:%s" % name)
    for required_gid in ("C1", "C2", "C3", "C4", "C5", "C6"):
        if required_gid not in seen_groups:
            reasons.append("group_missing:%s" % required_gid)
    return reasons


def _resolve_mech_path(schema, mech_path=None):
    if mech_path:
        return mech_path
    env = os.environ.get("POLICY_PRIOR_MECH_TABLE")
    if env:
        return env
    rel = None
    if isinstance(schema, dict):
        rel = (schema.get("mechanics_table") or {}).get("path_default")
    if not rel:
        rel = DEFAULT_MECH_REL
    return os.path.normpath(os.path.join(_pkg_dir(), rel))


def load_context(schema_path=None, mech_path=None):
    """Load + validate schema and mechanics table; fail-visible, never raises."""
    schema_path = schema_path or os.path.join(_pkg_dir(), SCHEMA_FILE)
    state = {
        "status": "ok",
        "reasons": [],
        "schema_path": schema_path,
        "mechanics_path": None,
        "schema": None,
        "mechanics": None,
        "mechanics_sha256": None,
        "mechanics_table_schema": None,
        "mechanics_generator_version": None,
        "alias_version": None,
        "alias_version_sha256": None,
        "counts": {},
    }
    try:
        with open(schema_path, "r", encoding="utf-8") as fh:
            schema = json.load(fh)
    except Exception as exc:
        state["reasons"].append("schema_load_error:%s" % exc)
        state["status"] = "degraded"
        return state
    schema_reasons = _validate_schema_structure(schema)
    if schema_reasons:
        state["reasons"].extend(schema_reasons)
    state["schema"] = schema

    mp = _resolve_mech_path(schema, mech_path)
    state["mechanics_path"] = mp
    if isinstance(schema, dict):
        state["alias_version"] = schema.get("alias_version")
        state["alias_version_sha256"] = schema.get("alias_version_sha256")
    mechanics = None
    try:
        sha = _sha256_file(mp)
        state["mechanics_sha256"] = sha
        with open(mp, "r", encoding="utf-8") as fh:
            mechanics = json.load(fh)
    except Exception as exc:
        state["reasons"].append("mechanics_load_error:%s" % exc)
        mechanics = None

    if mechanics is not None:
        if not isinstance(mechanics, dict):
            state["reasons"].append("mechanics_root_not_object")
            mechanics = None
        else:
            mt_decl = schema.get("mechanics_table") if isinstance(schema, dict) else {}
            mt_decl = mt_decl if isinstance(mt_decl, dict) else {}
            if mechanics.get("schema") != mt_decl.get("schema"):
                state["reasons"].append(
                    "mechanics_schema_mismatch:%r!=%r"
                    % (mechanics.get("schema"), mt_decl.get("schema"))
                )
            gv = mechanics.get("generator_version")
            expected_major = mt_decl.get("generator_major")
            try:
                major = int(str(gv).split(".", 1)[0])
            except (TypeError, ValueError):
                major = None
            if expected_major is not None and major != expected_major:
                state["reasons"].append(
                    "mechanics_generator_major_mismatch:%r!=%r" % (major, expected_major)
                )
            expected_sha = mt_decl.get("sha256")
            if expected_sha and (state["mechanics_sha256"] or "").lower() != str(expected_sha).lower():
                state["reasons"].append("mechanics_sha256_mismatch")
            src = mechanics.get("source") if isinstance(mechanics.get("source"), dict) else {}
            if schema.get("alias_version") and src.get("unit_aliases_schema") != schema.get("alias_version"):
                state["reasons"].append(
                    "alias_version_mismatch:%r!=%r"
                    % (src.get("unit_aliases_schema"), schema.get("alias_version"))
                )
            if schema.get("alias_version_sha256") and src.get("unit_aliases_sha256") != schema.get("alias_version_sha256"):
                state["reasons"].append("alias_version_sha256_mismatch")
            if not isinstance(mechanics.get("units"), dict) or not mechanics.get("units"):
                state["reasons"].append("mechanics_units_missing")
            if not isinstance(mechanics.get("aliases"), dict) or not mechanics.get("aliases"):
                state["reasons"].append("mechanics_aliases_missing")
            if not state["reasons"]:
                state["mechanics"] = mechanics
                state["mechanics_table_schema"] = mechanics.get("schema")
                state["mechanics_generator_version"] = gv
                state["counts"] = {
                    "units": len(mechanics.get("units") or {}),
                    "aliases": len(mechanics.get("aliases") or {}),
                }
            else:
                # Mismatch is fail-visible: do not silently use mismatched table.
                state["mechanics"] = None
    if state["reasons"]:
        state["status"] = "degraded"
    return state


def get_default_context(refresh=False):
    global _DEFAULT_CONTEXT, _DEFAULT_CONTEXT_KEY
    schema_path = os.path.join(_pkg_dir(), SCHEMA_FILE)
    env_mech = os.environ.get("POLICY_PRIOR_MECH_TABLE")
    key = (schema_path, env_mech, _file_sig(schema_path))
    if refresh or _DEFAULT_CONTEXT is None or _DEFAULT_CONTEXT_KEY != key:
        _DEFAULT_CONTEXT = load_context(schema_path=schema_path)
        _DEFAULT_CONTEXT_KEY = key
    return _DEFAULT_CONTEXT


def reset_default_context():
    global _DEFAULT_CONTEXT, _DEFAULT_CONTEXT_KEY
    _DEFAULT_CONTEXT = None
    _DEFAULT_CONTEXT_KEY = None


def status(context=None):
    ctx = context or get_default_context()
    return {
        "status": ctx.get("status"),
        "reasons": list(ctx.get("reasons") or []),
        "schema_path": ctx.get("schema_path"),
        "mechanics_path": ctx.get("mechanics_path"),
        "mechanics_table_schema": ctx.get("mechanics_table_schema"),
        "mechanics_sha256": ctx.get("mechanics_sha256"),
        "mechanics_generator_version": ctx.get("mechanics_generator_version"),
        "alias_version": ctx.get("alias_version"),
        "alias_version_sha256": ctx.get("alias_version_sha256"),
        "counts": dict(ctx.get("counts") or {}),
    }


def iter_feature_defs(schema):
    """Yield (group_id, feature_def) for implemented, non-deferred groups in order."""
    if not isinstance(schema, dict):
        return
    for g in schema.get("groups") or []:
        if not isinstance(g, dict):
            continue
        if g.get("deferred") or not g.get("implemented"):
            continue
        for f in g.get("features") or []:
            if isinstance(f, dict):
                yield g.get("id"), f


def _is_num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _is_bool(v):
    return isinstance(v, bool)


def _transform_value(value, transform):
    if transform is None:
        return value
    if transform == "area":
        if isinstance(value, (list, tuple)) and len(value) >= 2 and _is_num(value[0]) and _is_num(value[1]):
            return float(value[0]) * float(value[1])
        if isinstance(value, str) and "x" in value.lower():
            parts = value.lower().split("x")
            try:
                return float(parts[0]) * float(parts[1])
            except (ValueError, IndexError):
                return None
        return None
    return None


class _FeatureEval(object):
    """Per-observation evaluator; holds only local read-only caches."""

    def __init__(self, obs, schema, mechanics, ctx_status, ctx_reasons, ctx_meta):
        self.obs = obs if isinstance(obs, dict) else {}
        self.schema = schema
        self.mechanics = mechanics if isinstance(mechanics, dict) else None
        self.ctx_status = ctx_status
        self.ctx_reasons = list(ctx_reasons or [])
        self.ctx_meta = dict(ctx_meta or {})
        self.units = self.mechanics.get("units") if self.mechanics else {}
        self.aliases = self.mechanics.get("aliases") if self.mechanics else {}
        self.units = self.units if isinstance(self.units, dict) else {}
        self.aliases = self.aliases if isinstance(self.aliases, dict) else {}
        self.unknown_type_counts = Counter()
        self.unmapped_type_counts = Counter()
        self.missing_field_counts = Counter()
        self.alias_counts = Counter()
        self._missing_top_seen = set()
        self._missing_unit_cache = {}
        self._missing_mech_cache = {}
        self._unit_meta = self._precompute_unit_meta()
        self.fallbacks = {}

    def _get_list(self, list_name):
        if list_name not in self.obs:
            self._note_missing_top(list_name)
            return None, False
        val = self.obs.get(list_name)
        if not isinstance(val, list):
            self._note_missing_top(list_name)
            return None, False
        return val, True

    def _note_missing_top(self, key):
        if key not in self._missing_top_seen:
            self._missing_top_seen.add(key)
            self.missing_field_counts[key] += 1

    def _note_missing_unit(self, list_name, field):
        key = (list_name, field)
        if key not in self._missing_unit_cache:
            units, present = self._get_list(list_name)
            cnt = 0
            if present:
                for u in units:
                    if not isinstance(u, dict) or field not in u or u.get(field) is None:
                        cnt += 1
            self._missing_unit_cache[key] = cnt
            if cnt:
                self.missing_field_counts["%s.%s" % (list_name, field)] += cnt
        return self._missing_unit_cache[key]

    def _precompute_unit_meta(self):
        meta = {}
        for list_name in ("own_units", "ally_units", "enemy_units"):
            units, present = self._get_list(list_name)
            if not present:
                meta[list_name] = None
                continue
            rows = []
            for u in units:
                row = {"unit_key": None, "entry": None, "status": "unknown"}
                if not isinstance(u, dict):
                    self.unknown_type_counts["<non_object_unit>"] += 1
                    self.alias_counts["total"] += 1
                    rows.append(row)
                    continue
                t = u.get("type")
                if not isinstance(t, str) or not t.strip():
                    self.unknown_type_counts["<missing_type>"] += 1
                    self.alias_counts["total"] += 1
                    rows.append(row)
                    continue
                t = t.strip()
                self.alias_counts["total"] += 1
                if not self.mechanics:
                    # Mechanics table unavailable: type resolution is unavailable (masked).
                    row["status"] = "no_mechanics"
                    self.alias_counts["no_mechanics"] += 1
                    rows.append(row)
                    continue
                alias = self.aliases.get(t)
                if alias is None:
                    self.unknown_type_counts[t] += 1
                    self.alias_counts["unknown"] += 1
                elif isinstance(alias, dict):
                    uk = alias.get("unit_key")
                    if alias.get("method") == "unmapped" or not uk:
                        self.unmapped_type_counts[t] += 1
                        self.alias_counts["unmapped"] += 1
                    elif uk in self.units and isinstance(self.units.get(uk), dict):
                        row["unit_key"] = uk
                        row["entry"] = self.units[uk]
                        row["status"] = "mapped"
                        self.alias_counts["mapped"] += 1
                    else:
                        self.unknown_type_counts[t] += 1
                        self.alias_counts["unknown"] += 1
                elif isinstance(alias, str) and alias:
                    uk = alias
                    if uk in self.units and isinstance(self.units.get(uk), dict):
                        row["unit_key"] = uk
                        row["entry"] = self.units[uk]
                        row["status"] = "mapped"
                        self.alias_counts["mapped"] += 1
                    else:
                        self.unknown_type_counts[t] += 1
                        self.alias_counts["unknown"] += 1
                else:
                    self.unknown_type_counts[t] += 1
                    self.alias_counts["unknown"] += 1
                rows.append(row)
            meta[list_name] = rows
        return meta

    def _mech_values(self, list_name, mech_field):
        """Return list of (valid_value_or_None, transform_placeholder) plus present count."""
        rows = self._unit_meta.get(list_name)
        if rows is None:
            return None, 0, 0
        values = []
        present = 0
        missing = 0
        for row in rows:
            if row.get("status") != "mapped" or not isinstance(row.get("entry"), dict):
                values.append(None)
                continue
            entry = row["entry"]
            if mech_field not in entry or entry.get(mech_field) is None:
                values.append(None)
                missing += 1
                continue
            values.append(entry.get(mech_field))
            present += 1
        key = (list_name, mech_field)
        if key not in self._missing_mech_cache:
            self._missing_mech_cache[key] = missing
            if missing:
                self.missing_field_counts["mech.%s" % mech_field] += missing
        return values, present, len(rows)

    def _eval_obs_direct(self, src):
        path = src.get("path") or []
        cur = self.obs
        key_parts = []
        for p in path:
            key_parts.append(str(p))
            if not isinstance(cur, dict) or p not in cur:
                self._note_missing_top(".".join(key_parts))
                return None, 0
            cur = cur[p]
        if cur is None:
            self._note_missing_top(".".join(key_parts))
            return None, 0
        cast = src.get("cast")
        if cast == "bool":
            if _is_bool(cur):
                return (1.0 if cur else 0.0), 1
            return None, 0
        if _is_num(cur):
            return float(cur), 1
        if _is_bool(cur):
            return (1.0 if cur else 0.0), 1
        return None, 0

    def _eval_obs_list_count(self, src):
        list_name = src.get("list")
        _, present = self._get_list(list_name)
        if not present:
            return None, 0
        return float(len(self.obs.get(list_name) or [])), 1

    def _obs_units(self, list_name):
        units, present = self._get_list(list_name)
        if not present:
            return None, 0
        return units, 1

    def _eval_obs_unit_agg(self, src):
        list_name = src.get("list")
        field = src.get("field")
        agg = src.get("agg", "mean")
        units, ok = self._obs_units(list_name)
        if not ok:
            return None, 0
        self._note_missing_unit(list_name, field)
        vals = []
        for u in units:
            if isinstance(u, dict) and field in u and u.get(field) is not None and _is_num(u.get(field)):
                vals.append(float(u.get(field)))
        total = len(units)
        present = len(vals)
        if total == 0 or present == 0:
            return None, 0
        if agg == "sum":
            return sum(vals), 1
        if agg == "mean":
            return sum(vals) / present, 1
        if agg == "min":
            return min(vals), 1
        if agg == "max":
            return max(vals), 1
        if agg == "span":
            return max(vals) - min(vals), 1
        return None, 0

    def _eval_obs_unit_count_eq(self, src):
        list_name = src.get("list")
        field = src.get("field")
        expected = src.get("value")
        units, ok = self._obs_units(list_name)
        if not ok:
            return None, 0
        self._note_missing_unit(list_name, field)
        if len(units) == 0:
            return 0.0, 1
        present = 0
        cnt = 0
        for u in units:
            if isinstance(u, dict) and field in u and u.get(field) is not None:
                present += 1
                if u.get(field) == expected:
                    cnt += 1
        if present == 0:
            return None, 0
        return float(cnt), 1

    def _eval_obs_unit_count_true(self, src):
        list_name = src.get("list")
        field = src.get("field")
        units, ok = self._obs_units(list_name)
        if not ok:
            return None, 0
        self._note_missing_unit(list_name, field)
        if len(units) == 0:
            return 0.0, 1
        present = 0
        cnt = 0
        for u in units:
            if isinstance(u, dict) and field in u and u.get(field) is not None:
                present += 1
                if u.get(field) is True:
                    cnt += 1
        if present == 0:
            return None, 0
        return float(cnt), 1

    def _eval_obs_unit_frac_true(self, src):
        list_name = src.get("list")
        field = src.get("field")
        units, ok = self._obs_units(list_name)
        if not ok:
            return None, 0
        self._note_missing_unit(list_name, field)
        present = 0
        cnt = 0
        for u in units:
            if isinstance(u, dict) and field in u and u.get(field) is not None:
                present += 1
                if u.get(field) is True:
                    cnt += 1
        if present == 0:
            return None, 0
        return float(cnt) / float(present), 1

    def _eval_obs_unit_count_in(self, src):
        list_name = src.get("list")
        field = src.get("field")
        values = src.get("values")
        if values is None and src.get("values_ref"):
            values = ((self.schema.get("constants") or {}).get(src["values_ref"]) or [])
        values = set(values or [])
        units, ok = self._obs_units(list_name)
        if not ok:
            return None, 0
        self._note_missing_unit(list_name, field)
        if len(units) == 0:
            return 0.0, 1
        present = 0
        cnt = 0
        for u in units:
            if isinstance(u, dict) and field in u and u.get(field) is not None:
                present += 1
                if u.get(field) in values:
                    cnt += 1
        if present == 0:
            return None, 0
        return float(cnt), 1

    def _eval_obs_unit_count_type_prefix(self, src):
        list_name = src.get("list")
        field = src.get("field", "type")
        prefixes = tuple(src.get("prefixes") or [])
        units, ok = self._obs_units(list_name)
        if not ok:
            return None, 0
        self._note_missing_unit(list_name, field)
        if len(units) == 0:
            return 0.0, 1
        present = 0
        cnt = 0
        for u in units:
            if isinstance(u, dict) and field in u and u.get(field) is not None:
                present += 1
                val = str(u.get(field))
                if any(val.startswith(p) for p in prefixes):
                    cnt += 1
        if present == 0:
            return None, 0
        return float(cnt), 1

    def _coords(self, list_name):
        units, ok = self._obs_units(list_name)
        if not ok:
            return None
        self._note_missing_unit(list_name, "x")
        self._note_missing_unit(list_name, "y")
        out = []
        for u in units:
            if isinstance(u, dict) and _is_num(u.get("x")) and _is_num(u.get("y")):
                out.append((float(u.get("x")), float(u.get("y"))))
        return out

    def _eval_obs_distance_min(self, src):
        a = self._coords(src.get("list_a"))
        b = self._coords(src.get("list_b"))
        if not a or not b:
            return None, 0
        best = None
        for ax, ay in a:
            for bx, by in b:
                d = ((ax - bx) ** 2 + (ay - by) ** 2) ** 0.5
                if best is None or d < best:
                    best = d
        if best is None:
            return None, 0
        return float(best), 1

    def _eval_obs_distance_nearest_mean(self, src):
        a = self._coords(src.get("list_a"))
        b = self._coords(src.get("list_b"))
        if not a or not b:
            return None, 0
        vals = []
        for ax, ay in a:
            best = None
            for bx, by in b:
                d = ((ax - bx) ** 2 + (ay - by) ** 2) ** 0.5
                if best is None or d < best:
                    best = d
            if best is not None:
                vals.append(best)
        if not vals:
            return None, 0
        return float(sum(vals)) / float(len(vals)), 1

    def _eval_obs_fog_mean(self, src):
        field = src.get("field", "fog")
        keys = src.get("keys") or []
        fog = self.obs.get(field)
        if not isinstance(fog, dict):
            self._note_missing_top(field)
            return None, 0
        vals = []
        for k in keys:
            v = fog.get(k)
            if _is_num(v):
                vals.append(float(v))
            else:
                self._note_missing_top("%s.%s" % (field, k))
        if not vals:
            return None, 0
        return float(sum(vals)) / float(len(vals)), 1

    def _eval_mech_unit_agg(self, src):
        list_name = src.get("list")
        mech_field = src.get("mech_field")
        agg = src.get("agg", "mean")
        transform = src.get("transform")
        expected = src.get("value")
        rows = self._unit_meta.get(list_name)
        if rows is None:
            return None, 0
        if not self.mechanics:
            return None, 0
        values, present, total = self._mech_values(list_name, mech_field)
        if total == 0:
            if agg in ("count_true", "count_eq", "count_in"):
                return 0.0, 1
            return None, 0
        if agg in ("count_true", "fraction_true"):
            cnt = 0
            ok = 0
            for v in values:
                if _is_bool(v):
                    ok += 1
                    if v:
                        cnt += 1
            if ok == 0:
                return None, 0
            if agg == "count_true":
                return float(cnt), 1
            return float(cnt) / float(ok), 1
        if agg == "count_eq":
            cnt = 0
            ok = 0
            for v in values:
                if v is not None:
                    ok += 1
                    if v == expected:
                        cnt += 1
            if ok == 0:
                return None, 0
            return float(cnt), 1
        if agg in ("sum", "mean", "min", "max"):
            nums = []
            for v in values:
                if v is None:
                    continue
                tv = _transform_value(v, transform) if transform else v
                if _is_num(tv):
                    nums.append(float(tv))
            if not nums:
                return None, 0
            if agg == "sum":
                return sum(nums), 1
            if agg == "mean":
                return sum(nums) / float(len(nums)), 1
            if agg == "min":
                return min(nums), 1
            if agg == "max":
                return max(nums), 1
        return None, 0

    def eval_feature(self, feat):
        src = feat.get("source") or {}
        stype = src.get("type")
        if stype == "obs_direct":
            return self._eval_obs_direct(src)
        if stype == "obs_list_count":
            return self._eval_obs_list_count(src)
        if stype == "obs_unit_agg":
            return self._eval_obs_unit_agg(src)
        if stype == "obs_unit_count_eq":
            return self._eval_obs_unit_count_eq(src)
        if stype == "obs_unit_count_true":
            return self._eval_obs_unit_count_true(src)
        if stype == "obs_unit_frac_true":
            return self._eval_obs_unit_frac_true(src)
        if stype == "obs_unit_count_in":
            return self._eval_obs_unit_count_in(src)
        if stype == "obs_unit_count_type_prefix":
            return self._eval_obs_unit_count_type_prefix(src)
        if stype == "obs_distance_min":
            return self._eval_obs_distance_min(src)
        if stype == "obs_distance_nearest_mean":
            return self._eval_obs_distance_nearest_mean(src)
        if stype == "obs_fog_mean":
            return self._eval_obs_fog_mean(src)
        if stype == "mech_unit_agg":
            return self._eval_mech_unit_agg(src)
        return None, 0


def build_features(obs, schema=None, mechanics=None, context=None):
    """Build a fixed-order feature vector/dict + mask + meta from the current obs frame.

    Pure with respect to obs: never mutates obs/schema/mechanics. Fail-visible: schema /
    mechanics / field / alias problems are reflected in meta.status/reasons/counts and
    masks instead of raising or substituting fake values.
    """
    if context is None and (schema is None or mechanics is None):
        context = get_default_context()
    ctx = context or {}
    eff_schema = schema if schema is not None else ctx.get("schema")
    eff_mechanics = mechanics if mechanics is not None else ctx.get("mechanics")
    reasons = list(ctx.get("reasons") or [])
    status = ctx.get("status", "ok") if context is not None else "ok"
    if schema is not None and schema is not eff_schema:
        reasons = []
    if schema is not None and mechanics is None and context is None:
        status = "ok"
    if eff_schema is None:
        if not reasons:
            reasons = ["schema_unavailable"]
        return {
            "schema": SUPPORTED_SCHEMA,
            "feature_version": None,
            "alias_version": None,
            "alias_version_sha256": None,
            "mechanics_table_schema": ctx.get("mechanics_table_schema"),
            "mechanics_table_sha256": ctx.get("mechanics_sha256"),
            "feature_names": [],
            "mask_fields": [],
            "vector": [],
            "mask_vector": [],
            "values": {},
            "masks": {},
            "meta": {
                "status": "degraded",
                "reasons": reasons,
                "feature_version": None,
                "alias_version": None,
                "alias_version_sha256": None,
                "mechanics_table_schema": ctx.get("mechanics_table_schema"),
                "mechanics_table_sha256": ctx.get("mechanics_sha256"),
                "unknown_type_counts": {},
                "unmapped_type_counts": {},
                "alias_counts": {},
                "missing_field_counts": {},
                "fallbacks": {"schema": "degraded"},
            },
        }
    schema_reasons = _validate_schema_structure(eff_schema)
    if schema_reasons:
        reasons.extend(schema_reasons)
    if eff_mechanics is None:
        if not any(r.startswith("mechanics") for r in reasons):
            reasons.append("mechanics_table_unavailable")
    ev = _FeatureEval(obs, eff_schema, eff_mechanics, status, reasons, ctx)
    feature_names = []
    mask_fields = []
    values = {}
    masks = {}
    vector = []
    mask_vector = []
    for _gid, feat in iter_feature_defs(eff_schema):
        name = feat.get("name")
        if not name:
            continue
        val, mask = ev.eval_feature(feat)
        if mask:
            if val is None:
                mask = 0
            else:
                try:
                    val = float(val)
                except (TypeError, ValueError):
                    mask = 0
                    val = None
        else:
            val = None
        feature_names.append(name)
        mfield = feat.get("mask_field") or ("m_" + name)
        mask_fields.append(mfield)
        values[name] = val
        masks[mfield] = int(mask)
        vector.append(0.0 if val is None else float(val))
        mask_vector.append(int(mask))
    if eff_mechanics is None:
        ev.fallbacks["mechanics_table"] = "unavailable_or_degraded"
    if ev.missing_field_counts:
        ev.fallbacks["masked_missing_fields"] = sorted(ev.missing_field_counts.keys())
    if ev.unknown_type_counts or ev.unmapped_type_counts:
        ev.fallbacks["unresolved_types"] = "masked_and_counted"
    final_status = "ok"
    final_reasons = []
    if reasons:
        final_status = "degraded"
        final_reasons = reasons
    elif status == "degraded":
        final_status = "degraded"
    result = {
        "schema": SUPPORTED_SCHEMA,
        "feature_version": eff_schema.get("feature_version"),
        "alias_version": eff_schema.get("alias_version"),
        "alias_version_sha256": eff_schema.get("alias_version_sha256"),
        "mechanics_table_schema": (eff_mechanics or {}).get("schema"),
        "mechanics_table_sha256": ctx.get("mechanics_sha256"),
        "feature_names": feature_names,
        "mask_fields": mask_fields,
        "vector": vector,
        "mask_vector": mask_vector,
        "values": values,
        "masks": masks,
        "meta": {
            "status": final_status,
            "reasons": final_reasons,
            "feature_version": eff_schema.get("feature_version"),
            "alias_version": eff_schema.get("alias_version"),
            "alias_version_sha256": eff_schema.get("alias_version_sha256"),
            "mechanics_table_schema": (eff_mechanics or {}).get("schema"),
            "mechanics_table_sha256": ctx.get("mechanics_sha256"),
            "unknown_type_counts": dict(ev.unknown_type_counts),
            "unmapped_type_counts": dict(ev.unmapped_type_counts),
            "alias_counts": dict(ev.alias_counts),
            "missing_field_counts": dict(ev.missing_field_counts),
            "fallbacks": ev.fallbacks,
        },
    }
    return result


def emit_shadow(record, log_path, mode="off"):
    """Shadow emission: mode=off writes nothing; mode=shadow appends one JSONL line.

    Never mutates record or any decision input. tiebreak is not implemented in v1
    and fails visible without writing.
    """
    if mode not in ("off", "shadow", "tiebreak"):
        return {"written": False, "mode": mode, "reason": "invalid_mode"}
    if mode == "off":
        return {"written": False, "mode": "off", "reason": "mode_off"}
    if mode == "tiebreak":
        return {"written": False, "mode": "tiebreak", "reason": "tiebreak_not_implemented"}
    if not log_path:
        return {"written": False, "mode": "shadow", "reason": "log_path_missing"}
    try:
        line = json.dumps(record, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n"
        data = line.encode("utf-8")
        with open(log_path, "a", encoding="utf-8") as fh:
            fh.write(line)
        return {"written": True, "mode": "shadow", "path": str(log_path), "bytes": len(data)}
    except Exception as exc:
        return {"written": False, "mode": "shadow", "reason": "write_error:%s" % exc}


def decide(obs=None, candidates=None, mode="off", **kwargs):
    """Structural decision interface; first version is a no-op returning None."""
    del obs, candidates, mode, kwargs
    return None
