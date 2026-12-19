# -*- coding: utf-8 -*-
"""D3 read-only decision_shadow.jsonl summarizer (ARCH-20261216-LLM-SKILL-IMPROVEMENT v1.2.0).

Reads an append-only decision_shadow.jsonl and writes a small JSON summary.
Missing fields are reported as unknown/0 and flagged; no writes to the input file.

Usage:
  python3 -B analysis_llmskill/summarize_decision_shadow.py \
      --input <out>/decision_shadow.jsonl \
      --out analysis_llmskill/reports/decision_shadow_summary.json
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
from collections import Counter

FIELDS = [
    "schema", "ts_ms", "game_id", "obs_index", "tick", "intent_id",
    "skill_candidates", "skill_candidate_count", "skill_selected", "route_reason",
    "route_missing_atoms", "router_zero_candidate_streak", "fallback_used",
    "tool_name", "tool_kind", "tool_route", "translation_ok", "translation_error",
    "validation_error", "submit_ok", "submit_status", "sdk_rejected", "effect",
    "llm_latency_ms", "llm_timeout", "llm_error",
]


def _clean(obj):
    if isinstance(obj, Counter):
        return {str(k): int(v) for k, v in obj.items()}
    if isinstance(obj, dict):
        return {str(k): _clean(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_clean(v) for v in obj]
    if isinstance(obj, float):
        return round(obj, 6)
    return obj


def _topn(counter, n=10):
    return [{"key": str(k), "count": int(v)} for k, v in counter.most_common(n)]


def _pct(values, q):
    if not values:
        return None
    vals = sorted(values)
    idx = min(len(vals) - 1, max(0, int(math.ceil(q * len(vals))) - 1))
    return vals[idx]


def summarize(path):
    records = 0
    bad_lines = 0
    schema_dist = Counter()
    cand_counts = Counter()
    selected_counts = Counter()
    tool_kind = Counter()
    tool_name = Counter()
    tool_route = Counter()
    effect = Counter()
    translation_ok = Counter()
    translation_err = Counter()
    validation_err = Counter()
    sdk_status = Counter()
    sdk_by_tool = Counter()
    llm_error = Counter()
    missing_field = Counter()
    latencies = []
    llm_timeout = 0
    sdk_rejected = 0
    fallback_used = 0
    submit_ok = 0
    with_intent = 0
    without_intent = 0
    idle_cycles = 0
    zero_candidate_records = 0
    router_zero_streak_max = 0

    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except Exception:
                bad_lines += 1
                continue
            if not isinstance(rec, dict):
                bad_lines += 1
                continue
            records += 1
            for f in FIELDS:
                if f not in rec:
                    missing_field[f] += 1
            schema_dist[str(rec.get("schema"))] += 1
            if rec.get("note"):
                effect["note:" + str(rec.get("note"))] += 1
            for sid in (rec.get("skill_candidates") or []):
                cand_counts[str(sid)] += 1
            if rec.get("skill_selected") is not None:
                selected_counts[str(rec.get("skill_selected"))] += 1
            if rec.get("tool_kind") is not None:
                tool_kind[str(rec.get("tool_kind"))] += 1
            if rec.get("tool_name") is not None:
                tool_name[str(rec.get("tool_name"))] += 1
            if rec.get("tool_route") is not None:
                tool_route[str(rec.get("tool_route"))] += 1
            if rec.get("effect") is not None:
                effect[str(rec.get("effect"))] += 1
            translation_ok[str(rec.get("translation_ok"))] += 1
            if rec.get("translation_error"):
                translation_err[str(rec.get("translation_error"))[:120]] += 1
            if rec.get("validation_error"):
                validation_err[str(rec.get("validation_error"))[:120]] += 1
            if rec.get("sdk_rejected") is True:
                sdk_rejected += 1
                sdk_status[str(rec.get("submit_status"))] += 1
                sdk_by_tool[str(rec.get("tool_kind") or rec.get("tool_name") or "unknown")] += 1
            if rec.get("submit_ok") is True:
                submit_ok += 1
            if rec.get("fallback_used") is True:
                fallback_used += 1
            if rec.get("llm_timeout") is True:
                llm_timeout += 1
            if rec.get("llm_error"):
                llm_error[str(rec.get("llm_error"))[:120]] += 1
            lat = rec.get("llm_latency_ms")
            if isinstance(lat, (int, float)) and not isinstance(lat, bool):
                latencies.append(float(lat))
            if rec.get("intent_id") is None:
                without_intent += 1
                if rec.get("submit_ok") is not True and rec.get("fallback_used") is not True:
                    idle_cycles += 1
            else:
                with_intent += 1
            cands = rec.get("skill_candidates")
            if isinstance(cands, list) and not cands:
                zero_candidate_records += 1
            z = rec.get("router_zero_candidate_streak")
            if isinstance(z, (int, float)) and not isinstance(z, bool):
                router_zero_streak_max = max(router_zero_streak_max, int(z))

    return {
        "schema": "decision-shadow-summary/1",
        "input": os.path.abspath(path),
        "lines_total": records + bad_lines,
        "records": records,
        "bad_lines": bad_lines,
        "schema_distribution": schema_dist,
        "skill_candidate_counts": cand_counts,
        "skill_selected_counts": selected_counts,
        "tool_kind_counts": tool_kind,
        "tool_name_counts": tool_name,
        "tool_route_counts": tool_route,
        "effect_counts": effect,
        "translation_ok_counts": translation_ok,
        "translation_failure_topn": _topn(translation_err),
        "validation_failure_topn": _topn(validation_err),
        "sdk_rejected_count": sdk_rejected,
        "sdk_rejected_status_topn": _topn(sdk_status),
        "sdk_rejected_by_tool_topn": _topn(sdk_by_tool),
        "llm_latency_ms": {
            "count": len(latencies),
            "mean": (sum(latencies) / len(latencies)) if latencies else None,
            "median": _pct(latencies, 0.5),
            "p90": _pct(latencies, 0.9),
            "max": max(latencies) if latencies else None,
        },
        "llm_timeout_count": llm_timeout,
        "llm_timeout_rate": (float(llm_timeout) / records) if records else 0.0,
        "llm_error_topn": _topn(llm_error),
        "fallback_used_count": fallback_used,
        "cycle_summary": {
            "records_with_intent": with_intent,
            "records_without_intent": without_intent,
            "submitted_ok_count": submit_ok,
            "idle_cycle_records": idle_cycles,
            "idle_cycle_rate": (float(idle_cycles) / records) if records else 0.0,
            "zero_candidate_records": zero_candidate_records,
            "router_zero_candidate_streak_max": router_zero_streak_max,
        },
        "missing_field_counts": missing_field,
        "notes": [
            "missing fields are reported as unknown/0 and counted in missing_field_counts; nothing is fabricated",
            "effect is the current-cycle observable result (submitted/sdk_rejected/unknown), not replay confirmation",
            "this script is read-only for the input JSONL; only --out is written",
        ],
    }


def main():
    ap = argparse.ArgumentParser(description="Summarize decision_shadow.jsonl (read-only)")
    ap.add_argument("--input", required=True)
    ap.add_argument("--out", default=os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                                 "reports", "decision_shadow_summary.json"))
    args = ap.parse_args()
    if not os.path.isfile(args.input):
        print(json.dumps({"error": "input_not_found", "input": args.input}, ensure_ascii=False))
        return 2
    summary = _clean(summarize(args.input))
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(summary, fh, ensure_ascii=False, indent=2, sort_keys=False)
        fh.write("\n")
    print(json.dumps({
        "schema": summary["schema"],
        "records": summary["records"],
        "bad_lines": summary["bad_lines"],
        "skill_selected_counts": summary["skill_selected_counts"],
        "tool_kind_counts": summary["tool_kind_counts"],
        "effect_counts": summary["effect_counts"],
        "sdk_rejected_count": summary["sdk_rejected_count"],
        "llm_timeout_count": summary["llm_timeout_count"],
        "llm_latency_ms": summary["llm_latency_ms"],
        "out": os.path.abspath(args.out),
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
