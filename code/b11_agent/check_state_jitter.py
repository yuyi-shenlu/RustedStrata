#!/usr/bin/env python3
"""State-jitter offline checker (AUDIT-20261221-001 P0-1 / H5 + M2).

Measures the skill switch rate of captured decision streams and fails when a
stream flips faster than --max-rate (default 2.0 switches per second). The
three-way state churn (router hysteresis + shared ledger + no latch) could
not be observed offline before this script existed.

Inputs (either or both, repeatable):
  --evidence <evidence.jsonl>   rows with gameTimeMs/frame, daemon_id, skill
  --shadow   <decision_shadow.jsonl>  rows with ts_ms, game_id, skill_selected

Streams are keyed by (game, daemon) because daemon A and daemon B legitimately
hold different skills at the same time; mixing them would always look like
jitter. Rows without a skill are ignored and consecutive duplicate skills
collapse before counting switches.

Exit codes: 0 = all streams within threshold (or --self-test PASS); 1 = at
least one stream over threshold / self-test FAIL.
"""
from __future__ import annotations

import argparse
import json
import sys

DEFAULT_MAX_RATE = 2.0
SELF_TEST_POINTS = 16
SELF_TEST_STEP_SEC = 0.25


def summarize_stream(rows, max_rate: float = DEFAULT_MAX_RATE) -> dict:
    """rows: iterable of (t_sec, skill). Returns switch stats for one stream."""
    ordered = sorted(rows, key=lambda r: r[0])
    collapsed: list[tuple[float, str]] = []
    for t, sk in ordered:
        if collapsed and collapsed[-1][1] == sk:
            continue
        collapsed.append((float(t), str(sk)))
    switches = max(0, len(collapsed) - 1)
    duration = (ordered[-1][0] - ordered[0][0]) if len(ordered) > 1 else 0.0
    # Short streams still fail on immediate flapping: fall back to 1s window.
    rate = (switches / duration) if duration > 0 else float(switches)
    switch_times = [t for t, _ in collapsed[1:]]
    peak = 0
    j = 0
    for i, t in enumerate(switch_times):
        while switch_times[i] - switch_times[j] > 1.0:
            j += 1
        peak = max(peak, i - j + 1)
    return {
        "rows": len(ordered),
        "switches": switches,
        "duration_sec": round(duration, 3),
        "rate_per_sec": round(rate, 3),
        "peak_switches_1s": peak,
        "ok": rate <= max_rate,
    }


def _iter_jsonl(path: str):
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        for ln in fh:
            ln = ln.strip()
            if not ln:
                continue
            try:
                row = json.loads(ln)
            except (ValueError, TypeError):
                continue
            if isinstance(row, dict):
                yield row


def load_streams(paths: list[str], kind: str) -> dict:
    """Build {stream_key: [(t_sec, skill)]} from evidence / shadow files."""
    streams: dict[str, list[tuple[float, str]]] = {}
    for path in paths:
        for row in _iter_jsonl(path):
            if kind == "evidence":
                raw_ms = row.get("gameTimeMs")
                if raw_ms is None:
                    raw_ms = float(row.get("frame") or 0) * 1000.0 / 60.0
                try:
                    t_sec = float(raw_ms) / 1000.0
                except (TypeError, ValueError):
                    continue
                skill = row.get("skill")
            else:
                try:
                    t_sec = float(row.get("ts_ms") or 0) / 1000.0
                except (TypeError, ValueError):
                    continue
                skill = row.get("skill_selected")
            if not skill:
                continue
            game = row.get("game_id") or row.get("gameId") or row.get("game_ids") or "unknown"
            daemon = row.get("daemon_id") or row.get("daemon") or "-"
            streams.setdefault(f"{game}/{kind}/{daemon}", []).append((t_sec, str(skill)))
    return streams


def run_check(paths: list[str], kind: str, max_rate: float) -> tuple[int, list[str]]:
    streams = load_streams(paths, kind)
    if not streams:
        print(f"no skill rows found in {kind}: {', '.join(paths)}")
        return 0, []
    bad = []
    for key in sorted(streams):
        stat = summarize_stream(streams[key], max_rate)
        print(json.dumps({"stream": key, **stat}, ensure_ascii=False, sort_keys=True))
        if not stat["ok"]:
            bad.append(key)
    print(f"JITTER-CHECK({kind}): {len(streams)} streams, {len(bad)} over max_rate={max_rate:.2f} "
          f"{bad if bad else 'OK'}")
    return (1 if bad else 0), bad


def self_test() -> int:
    stable = summarize_stream([(i * 1.0, "40_production") for i in range(10)])
    zigzag = summarize_stream([
        (i * SELF_TEST_STEP_SEC, "40_production" if i % 2 else "60_defense")
        for i in range(SELF_TEST_POINTS)
    ])
    bounce = summarize_stream([(0.0, "a"), (1.0, "b"), (2.0, "a"), (2.5, "b")])
    checks = [
        ("stable", stable["ok"] is True and stable["switches"] == 0, stable),
        ("zigzag", zigzag["ok"] is False and abs(zigzag["rate_per_sec"] - 4.0) < 0.01, zigzag),
        ("bounce", bounce["ok"] is True and bounce["switches"] == 3, bounce),
    ]
    ok = True
    for name, passed, stat in checks:
        print(f"SELF-TEST {name}: {'PASS' if passed else 'FAIL'} {json.dumps(stat, sort_keys=True)}")
        ok = ok and passed
    print("SELF-TEST: PASS" if ok else "SELF-TEST: FAIL")
    return 0 if ok else 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="RustedStrata skill state-jitter offline checker")
    ap.add_argument("--evidence", action="append", default=[], help="evidence.jsonl path(s)")
    ap.add_argument("--shadow", action="append", default=[], help="decision_shadow.jsonl path(s)")
    ap.add_argument("--max-rate", type=float, default=DEFAULT_MAX_RATE,
                    help="max skill switches per second (default 2.0)")
    ap.add_argument("--self-test", action="store_true", help="run synthetic fixtures and exit")
    args = ap.parse_args(argv)
    if args.self_test:
        return self_test()
    if not args.evidence and not args.shadow:
        ap.error("need --evidence and/or --shadow (or --self-test)")
    rc = 0
    if args.evidence:
        code, _ = run_check(args.evidence, "evidence", args.max_rate)
        rc = rc or code
    if args.shadow:
        code, _ = run_check(args.shadow, "shadow", args.max_rate)
        rc = rc or code
    return rc


if __name__ == "__main__":
    sys.exit(main())
