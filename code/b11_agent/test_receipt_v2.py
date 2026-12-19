# -*- coding: utf-8 -*-
"""Independent unit tests for B11 receipt v2 (ARCH-20261218-003 §12.2).

Run on the server branch:
    PYTHONDONTWRITEBYTECODE=1 python3 -B test_receipt_v2.py

No pytest dependency; pure-function assertions + one 2-thread concurrency test.
Exit code 0 iff every check passes.
"""
import ast
import json
import os
import sys
import threading
import time
from collections import Counter, deque
from types import SimpleNamespace

HERE = os.path.dirname(os.path.abspath(__file__))
STUB = os.path.join(os.path.dirname(HERE), "work_econ_impl", "stub")
if os.path.isdir(STUB) and STUB not in sys.path:
    sys.path.insert(0, STUB)
if HERE not in sys.path:
    sys.path.insert(0, HERE)

os.environ["B11_SKILLS_DIR"] = os.path.join(HERE, "skills")
os.environ.setdefault("B11_GAME_MODE", "duel")

import prompt as prompt_mod  # noqa: E402
import strategy as strategy_mod  # noqa: E402
import agent as agent_mod  # noqa: E402

RESULTS = []


def check(name, ok, detail=""):
    RESULTS.append((name, bool(ok)))
    print(("PASS " if ok else "FAIL ") + name + ((" -- " + detail) if detail and not ok else ""))


def semantic(receipts, **kw):
    kw.setdefault("max_rows", 10)
    kw.setdefault("mode", "semantic")
    kw.setdefault("max_chars", 1600)
    kw.setdefault("ttl_sec", 90.0)
    return prompt_mod.render_last_receipt(receipts, **kw)


def test_sig_table():
    cases = [
        ("build", {"action": "b_extractorT1", "builder": 7,
                   "point": {"x": 470.0, "y": 1070.0}},
         "build b_extractorT1 builder=7 @(470,1070)"),
        ("build", {"buildType": "b_turret", "builder": "3", "x": 10.4, "y": 20.6},
         "build b_turret builder=3 @(10,21)"),
        ("train", {"action": "u_c_tank", "factory": 67}, "train u_c_tank factory=67"),
        ("upgrade", {"action": "c_turret_t2_gun_0", "actor": 132},
         "upgrade c_turret_t2_gun_0 actor=132"),
        ("attack_unit", {"subjects": [65, 60, 63, 60], "target_id": 9},
         "attack_unit [60,63,65] -> target=9"),
        ("attack_unit", {"subjects": [9, 8, 7, 6, 5, 4, 3, 2], "target_id": 1},
         "attack_unit [2,3,4,5,6,7+2] -> target=1"),
        ("attack_move", {"subjects": [373], "point": {"x": 930, "y": 370}},
         "attack_move [373] -> @(930,370)"),
        ("move", {"subjects": [12], "point": {"x": 800, "y": 900}},
         "move [12] -> @(800,900)"),
        ("repair", {"subjects": [7], "target_id": 3}, "repair actor=7 target=3"),
        ("stop", {"subjects": [12]}, "stop [12]"),
        ("set_attack_mode", {"subjects": [12], "stance": "aggressive"},
         "set_attack_mode [12] mode=aggressive"),
        ("select_skill", {"skill_id": "60_defense"}, "select_skill skill_id=60_defense"),
    ]
    bad = [(t, a, agent_mod._receipt_sig(t, a), exp) for t, a, exp in cases
           if agent_mod._receipt_sig(t, a) != exp]
    a = agent_mod._receipt_sig("attack_unit", {"subjects": [63, 60, 65], "target_id": 9})
    b = agent_mod._receipt_sig("attack_unit", {"target_id": 9, "subjects": [65, 63, 60]})
    long_sig = agent_mod._receipt_sig("build", {"action": "b_" + "x" * 200, "builder": 1,
                                                "point": {"x": 1, "y": 2}})
    omit = [
        agent_mod._receipt_sig("train", {}) == "train ?",
        agent_mod._receipt_sig("train", {"action": "u_x"}) == "train u_x",
        agent_mod._receipt_sig("build", {"action": "b_x", "builder": 1})
        == "build b_x builder=1",
        agent_mod._receipt_sig("stop", {}) == "stop",
        agent_mod._receipt_sig("note", {"text": "hi", "x": None}) == "note text=hi",
        agent_mod._receipt_sig("move", {"subjects": [1], "point": {"x": "bad", "y": 2}})
        == "move [1]",
        agent_mod._receipt_sig("attack_unit", {"subjects": [10, 2, 1], "target_id": 3})
        == "attack_unit [1,2,10] -> target=3",
    ]
    check("T01 _receipt_sig format table (12 cases) deterministic, missing params/"
          "invalid coords omitted (action fallback '?'), numeric subjects sort, <=72",
          not bad and all(omit) and a == b and len(long_sig) == 72
          and long_sig.startswith("build b_xxx"),
          f"bad={bad} omit={omit}")


def test_semantic_exact():
    fixture = [
        {"sig": "build b_extractorT1 builder=7 @(470,1070)", "kind": "build",
         "status": "rejected", "http": 400, "reason": "action_unavailable(retryable)",
         "daemon": "B", "actor": "7", "frame": 1614, "ts": 100.0},
        {"sig": "build b_extractorT1 builder=7 @(470,1070)", "kind": "build",
         "status": "pending", "http": None, "reason": "", "daemon": "A",
         "actor": "7", "frame": 1602, "ts": 98.0},
        {"sig": "attack_unit [60,63,65] -> target=9", "kind": "attack", "status": "ok",
         "http": 200, "reason": "", "daemon": "A", "actor": "60", "frame": 1700, "ts": 99.6},
        {"sig": "attack_unit [60,63,65] -> target=9", "kind": "attack", "status": "ok",
         "http": 200, "reason": "", "daemon": "B", "actor": "60", "frame": 1701, "ts": 99.5},
        {"sig": "train u_c_tank factory=67", "kind": "produce", "status": "ok",
         "http": 200, "reason": "", "daemon": "B", "actor": "67", "frame": 1702, "ts": 99.0},
        {"kind": "scope_rejected", "status": "rejected",
         "reason": "structurally_unsupported_tool:reclaim", "daemon": "A", "ts": 98.8},
        {"kind": "produce", "fp": "i-000010", "detail": "actions", "status": "ok",
         "daemon": "A", "ts": 98.5},
    ]
    exp = "\n".join([
        "-- recent actions (global, newest first; facts only -- use these states when "
        "choosing the next action)",
        "  1. build b_extractorT1 builder=7 @(470,1070) -> 400 rejected: "
        "action_unavailable(retryable) [daemon A+B, x2, f1614]",
        "  2. attack_unit [60,63,65] -> target=9 -> 200 accepted [daemon A+B, x2, f1700]",
        "  3. train u_c_tank factory=67 -> 200 accepted [daemon B, f1702]",
        "  4. rejected: structurally_unsupported_tool:reclaim [daemon A]",
        "  5. produce -> 200 accepted [daemon A]",
    ])
    out = semantic(fixture, now_ts=100.0)
    check("T02 semantic exact fixture (sig/status/group xN/daemon A+B/frame)", out == exp,
          f"got={out!r}")


def test_status_mapping():
    now = 100.0
    rows = [
        {"sig": "stop [1]", "status": "pending", "daemon": "A", "ts": 99.0},
        {"sig": "stop [2]", "kind": "stop", "status": "ok", "http": 200,
         "daemon": "A", "ts": 99.0},
        {"sig": "stop [3]", "kind": "stop", "status": "ok", "daemon": "A", "ts": 99.0},
        {"sig": "stop [4]", "kind": "stop", "status": "rejected", "http": 400,
         "reason": "bad", "daemon": "A", "ts": 99.0},
        {"sig": "stop [5]", "kind": "stop", "status": "rejected", "http": 409,
         "reason": "", "daemon": "A", "ts": 99.0},
        {"kind": "validation_rejected", "status": "rejected", "reason": "nope",
         "daemon": "A", "ts": 99.0},
        {"kind": "validation_rejected", "status": "rejected", "daemon": "A", "ts": 99.0,
         "detail": "v2"},
        {"sig": "stop [6]", "kind": "stop", "status": "dropped",
         "reason": "pending_overflow", "daemon": "A", "ts": 99.0},
        {"sig": "stop [7]", "kind": "stop", "status": "dropped", "daemon": "A", "ts": 99.0},
        {"sig": "stop [8]", "kind": "stop", "daemon": "A", "ts": 99.0},
    ]
    out = semantic(rows, now_ts=now)
    lines = out.split("\n")
    checks = [
        "stop [1] -> pending [daemon A]" in out,
        "stop [2] -> 200 accepted [daemon A]" in out,
        "stop [3] -> 200 accepted [daemon A]" in out,
        "stop [4] -> 400 rejected: bad [daemon A]" in out,
        "stop [5] -> 409 rejected [daemon A]" in out,
        "rejected: nope [daemon A]" in out,
        " 7. rejected [daemon A]" in out,
        "stop [6] -> dropped: pending_overflow [daemon A]" in out,
        "stop [7] -> dropped [daemon A]" in out,
        "stop [8] -> pending [daemon A]" in out,
        "None rejected" not in out,
    ]
    check("T03 status mapping table (pending/ok/rejected/dropped/missing)", all(checks),
          f"lines={lines}")


def test_ttl_rows_chars():
    now = 100.0
    rows = [{"sig": f"move [{i}] -> @(1,{i})", "kind": "move", "status": "ok",
             "http": 200, "daemon": "A", "frame": 100 + i, "ts": 99.0}
            for i in range(1, 9)]
    r_ttl = semantic([{"sig": "stop [9]", "kind": "stop", "status": "ok",
                       "http": 200, "daemon": "A", "ts": 5.0},
                      {"sig": "stop [8]", "kind": "stop", "status": "ok",
                       "http": 200, "daemon": "A"}] + rows,
                     now_ts=now, ttl_sec=90.0)
    r_rows = semantic(rows, now_ts=now, max_rows=2)
    r_zero = semantic(rows, now_ts=now, max_rows=0)
    r_cap = semantic(rows, now_ts=now, max_chars=160)
    r_tiny = semantic(rows, now_ts=now, max_chars=10)
    hdr = prompt_mod._RECEIPT_SEMANTIC_HEADER
    r_hdr = semantic(rows, now_ts=now, max_chars=len(hdr))
    check("T04 ttl filter (old dropped, missing ts kept); max_rows=2 -> 3 lines; "
          "max_rows=0 -> empty; max_chars row-level truncation keeps header; "
          "budget too small -> header only (rows never split)",
          "stop [9]" not in r_ttl and "stop [8]" in r_ttl and "move [1]" in r_ttl
          and len(r_rows.split("\n")) == 3 and "move [2]" in r_rows
          and "move [3]" not in r_rows
          and r_zero == ""
          and r_cap.startswith("-- recent actions") and len(r_cap) <= 160
          and r_cap.count("\n") == 1
          and len(r_tiny) == 10 and r_hdr == hdr,
          f"rows_lines={len(r_rows.split(chr(10)))} cap_len={len(r_cap)} "
          f"hdr_only={r_hdr == hdr}")


def test_sanitize():
    out = semantic([{"sig": "train u_x\nfactory=1\x00\x1b",
                     "kind": "produce", "status": "ok", "http": 200,
                     "daemon": "A", "ts": 99.0}], now_ts=100.0)
    reason_out = semantic([{"sig": "stop [1]", "kind": "stop", "status": "rejected",
                            "http": 400, "reason": "bad\n\x00reason" + "z" * 100,
                            "daemon": "A", "ts": 99.0}], now_ts=100.0)
    row_r = reason_out.split("\n")[-1]
    check("T05 control chars sanitized, single-line rows, reason truncated <=64 "
          "(48 + '(retryable)')",
          "train u_x factory=1" in out and "\x00" not in out
          and "\x1b" not in out and out.count("\n") == 1
          and "bad reason" in row_r and "\x00" not in reason_out
          and reason_out.count("\n") == 1
          and ("z" * 55) not in row_r and ("z" * 54) in row_r,
          f"out={out!r} reason_row={row_r!r}")


def test_legacy_equivalence():
    old = [{"kind": "produce", "fp": "i-000001", "detail": "actions",
            "status": "ok", "daemon": "A", "ts": 1.0}]
    exp = ("-- last receipts (global, ~60s, reference only -- avoid blind repeats)\n"
           "  [produce] actions -> 200 OK (daemon A)")
    empty_exp = ("-- last receipts (global, ~60s, reference only -- avoid blind repeats)\n"
                 "  (no recent submissions)")
    leg = prompt_mod.render_last_receipt(old, max_rows=10, mode="legacy")
    default = prompt_mod.render_last_receipt(old, max_rows=10)
    v2 = [{"kind": "produce", "fp": "i-000002", "rid": "i-000002", "detail": "actions",
           "status": "pending", "http": None, "reason": "", "sig": "produce",
           "actor": "17", "skill": "40_production", "frame": 1200,
           "daemon": "A", "ts": 2.0}]
    old2 = [{"kind": "produce", "fp": "i-000002", "detail": "actions",
             "status": "ok", "daemon": "A", "ts": 2.0}]
    check("T06 legacy equivalence: old-style exact, pending->200 OK, default mode, "
          "empty placeholder, off -> ''",
          leg == exp and default == exp
          and prompt_mod.render_last_receipt([], mode="legacy") == empty_exp
          and prompt_mod.render_last_receipt(v2, mode="legacy")
          == prompt_mod.render_last_receipt(old2, mode="legacy")
          and "200 OK" in prompt_mod.render_last_receipt(v2, mode="legacy")
          and prompt_mod.render_last_receipt(old, mode="off") == "",
          f"leg={leg!r}")


def test_backward_compat():
    old_shapes = [
        {"kind": "build", "detail": "commands", "status": "ok", "daemon": "A", "ts": 99.0},
        {"kind": "scope_rejected", "status": "rejected", "reason": "r", "ts": 99.0},
        {"kind": "produce", "fp": "i-1", "detail": "x", "ts": 99.0},
        {"sig": "custom", "ts": 99.0},
    ]
    try:
        a = semantic(old_shapes, now_ts=100.0)
        b = prompt_mod.render_last_receipt(old_shapes, mode="legacy")
        ok = isinstance(a, str) and isinstance(b, str) and "no recent" not in a
    except Exception as exc:  # pragma: no cover
        ok, a, b = False, repr(exc), ""
    check("T07 backward-compat old entries missing sig/http/frame/rid/status do not crash",
          ok, f"semantic={a!r}")


def test_update_result():
    st = {}
    agent_mod._append_receipt_pending(st, {
        "rid": "i-1", "fp": "i-1", "status": "pending", "kind": "produce",
        "sig": "train x factory=17", "daemon": "A", "http": None, "reason": "", "ts": 100.0})
    u1 = agent_mod._update_receipt_result(st, "i-1", http=200, reply_data={"result": "ok"})
    q1 = [r for r in st["_ctx_receipts"] if r.get("rid") == "i-1"][0]
    agent_mod._append_receipt_pending(st, {
        "rid": "i-2", "fp": "i-2", "status": "pending", "kind": "build",
        "sig": "build x builder=7", "daemon": "B", "http": None, "reason": "", "ts": 100.0})
    u2 = agent_mod._update_receipt_result(
        st, "i-2", http=400, reply_data={"error": "action_unavailable", "retryable": True})
    q2 = [r for r in st["_ctx_receipts"] if r.get("rid") == "i-2"][0]
    again = agent_mod._update_receipt_result(st, "i-1", http=500,
                                             reply_data={"error": "late"})
    q1b = [r for r in st["_ctx_receipts"] if r.get("rid") == "i-1"][0]
    unknown = agent_mod._update_receipt_result(st, "i-999", http=200)
    agent_mod._append_receipt_pending(st, {
        "rid": "i-3", "fp": "i-3", "status": "pending", "kind": "build",
        "sig": "build y builder=7", "daemon": "A", "http": None, "reason": "", "ts": 100.0})
    u3 = agent_mod._update_receipt_result(st, "i-3", status="dropped",
                                          reason="pending_overflow")
    q3 = [r for r in st["_ctx_receipts"] if r.get("rid") == "i-3"][0]
    agent_mod._append_receipt_pending(st, {
        "rid": "i-4", "fp": "i-4", "status": "pending", "kind": "build",
        "sig": "build z builder=7", "daemon": "B", "http": None, "reason": "", "ts": 100.0})
    u4 = agent_mod._update_receipt_result(
        st, "i-4", http=400, reply_data={"error": "e" * 60, "retryable": True})
    q4 = [r for r in st["_ctx_receipts"] if r.get("rid") == "i-4"][0]
    agent_mod._append_receipt_pending(st, {
        "rid": "i-5", "fp": "i-5", "status": "pending", "kind": "build",
        "sig": "build w builder=7", "daemon": "B", "http": None, "reason": "", "ts": 100.0})
    u5 = agent_mod._update_receipt_result(st, "i-5", status="dropped",
                                          reason="bad\n\x00reason")
    q5 = [r for r in st["_ctx_receipts"] if r.get("rid") == "i-5"][0]
    check("T08 _update_receipt_result: ok/rejected(retryable)/dropped/terminal-immutable/"
          "unknown-False/done_ts; long error truncates 48 BEFORE '(retryable)' suffix; "
          "explicit reason sanitized",
          u1 is True and q1.get("status") == "ok" and q1.get("http") == 200
          and q1.get("reason") == "" and isinstance(q1.get("done_ts"), float)
          and u2 is True and q2.get("status") == "rejected" and q2.get("http") == 400
          and q2.get("reason") == "action_unavailable(retryable)"
          and again is False and q1b.get("status") == "ok" and q1b.get("http") == 200
          and unknown is False
          and u3 is True and q3.get("status") == "dropped"
          and q3.get("reason") == "pending_overflow"
          and u4 is True and q4.get("status") == "rejected"
          and q4.get("reason") == ("e" * 48) + "(retryable)"
          and u5 is True and q5.get("status") == "dropped"
          and q5.get("reason") == "bad reason",
          f"q1={q1} q2={q2} q3={q3} q4={q4} q5={q5}")


def test_m1_order():
    st = {}
    env = agent_mod._make_envelope(
        9201, "actions", {"actorId": "17", "actionId": "u_builder", "cancel": False},
        "produce", None, "40_production", False, True)
    # deposit writes pending receipt BEFORE the envelope enters the queue
    agent_mod._append_receipt_pending(st, {
        "rid": env["intent_id"], "fp": env["intent_id"], "status": "pending",
        "kind": "produce", "sig": "train u_builder factory=17", "daemon": "A",
        "http": None, "reason": "", "ts": 100.0})
    q = deque([env])  # enqueue
    consumed = q.popleft()  # immediate consume on the other daemon/loop
    ok_u = agent_mod._update_receipt_result(
        st, consumed["intent_id"], http=200, reply_data={"result": "ok"})
    row = [r for r in st["_ctx_receipts"] if r.get("rid") == env["intent_id"]][0]
    check("T09 M1 order: pending receipt exists before enqueue; immediate consume "
          "updates same row to terminal ok",
          ok_u is True and row.get("status") == "ok" and row.get("http") == 200,
          f"row={row}")


def test_gate_unchanged():
    env = {"intent_id": "i-009202", "seq": 9202, "actor_key": "17",
           "route": "actions", "kind": "produce", "skill": "40_production",
           "routerNoMatch": False,
           "intent": {"actorId": "17", "actionId": "u_builder", "cancel": False}}
    fp = agent_mod.hashlib.sha256(
        agent_mod.json.dumps({"route": env["route"], "intent": env["intent"]},
                             sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()
    obs = {"playerId": "0", "frame": 100000, "resources": {"credits": 200000},
           "ownedUnits": [{"id": "17", "type": "landFactory", "x": 1090.0, "y": 1590.0,
                           "hp": 1200.0, "maxHp": 1200.0, "playerId": "0",
                           "complete": 1, "productionQueue": [], "waypoints": [],
                           "tasks": []}]}
    led = strategy_mod.new_ledger()
    strategy_mod.ledger_observe(led, obs, 100000, "0")
    counts = Counter()
    audit = []
    active = {}
    a0, e0 = agent_mod._consume_dedup_gate(env, fp, "17", active, led, obs,
                                           100000, 1000.0, counts, audit.append)
    agent_mod._consume_record_submit("17", fp, active, 1000.0, e0)
    a1, e1 = agent_mod._consume_dedup_gate(env, fp, "17", active, led, obs,
                                           100050, 1001.0, counts, audit.append)
    check("T10 gate never blocks: duplicate still ('submit', False) + "
          "llm_intent_dedup_open_passthrough",
          a0 == "submit" and a1 == "submit" and e1 is False
          and counts.get("dedupOpenPassthrough") == 1
          and any(x.get("note") == "llm_intent_dedup_open_passthrough" for x in audit),
          f"a0={a0} a1={a1} e1={e1} counts={dict(counts)}")


def test_concurrency():
    st = {"_lock": threading.Lock(), "_ctx_receipts": deque(maxlen=64)}
    updated = [0, 0]
    errors = []

    def worker(tid):
        try:
            for i in range(500):
                rid = f"t{tid}-{i}"
                agent_mod._append_receipt_pending(st, {
                    "rid": rid, "fp": rid, "status": "pending", "kind": "produce",
                    "sig": f"train u_{tid}_{i} factory=17", "daemon": "A" if tid == 0 else "B",
                    "http": None, "reason": "", "ts": time.time()})
                if agent_mod._update_receipt_result(st, rid, http=200,
                                                    reply_data={"result": "ok"}):
                    updated[tid] += 1
        except Exception as exc:  # pragma: no cover
            errors.append(f"t{tid}:{type(exc).__name__}:{exc}")

    t0 = threading.Thread(target=worker, args=(0,))
    t1 = threading.Thread(target=worker, args=(1,))
    t0.start(); t1.start(); t0.join(); t1.join()
    q = list(st["_ctx_receipts"])
    terminal = all(r.get("status") in ("ok", "rejected") for r in q)
    check("T11 concurrency: 2 threads x 500 append+update, zero exceptions, "
          "1000 terminal writes, queue bounded 64",
          not errors and updated == [500, 500] and terminal
          and len(st["_ctx_receipts"]) <= 64 and len(q) > 0,
          f"errors={errors} updated={updated} qlen={len(q)} terminal={terminal}")


def test_no_lock_state_and_missing_lock():
    st = {}
    agent_mod._append_receipt_pending(st, {"rid": "x-1", "status": "pending", "ts": 1.0})
    ok = agent_mod._update_receipt_result(st, "x-1", http=200, reply_data={})
    row = st["_ctx_receipts"][0]
    check("T12 works without _lock in agent_state and without _ctx_receipts preinit",
          ok is True and row.get("status") == "ok",
          f"row={row}")


def test_render_empty_and_bad_args():
    out = prompt_mod.render_last_receipt(None, mode="semantic", now_ts=100.0)
    out_bad_mode = prompt_mod.render_last_receipt(
        [{"kind": "produce", "detail": "a", "status": "ok", "daemon": "A", "ts": 99.0}],
        mode="bogus", max_rows=5, now_ts=100.0, ttl_sec=90.0)
    no_daemon = semantic([{"sig": "stop [1]", "kind": "stop", "status": "ok",
                           "http": 200, "ts": 99.0}], now_ts=100.0)
    check("T13 None receipts -> header+placeholder; unknown mode falls back to semantic "
          "(same as config.py); missing daemon -> '?'",
          out.startswith("-- recent actions") and "(no recent actions)" in out
          and out_bad_mode.startswith("-- recent actions")
          and "200 accepted" in out_bad_mode
          and "[daemon ?]" in no_daemon,
          f"out={out!r} out_bad={out_bad_mode!r} nod={no_daemon!r}")


def test_evidence_write_back():
    ev = os.environ.get(
        "B11_EVIDENCE_JSONL",
        "/root/rw/b09_probe/sdk/research/attempts/ctx-cache-20261218-A01/"
        "native/host/public/evidence.jsonl")
    if not os.path.isfile(ev):
        check("T14 evidence-driven write-back", False, f"missing evidence file {ev}")
        return
    rows = []
    with open(ev, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    st = {"_lock": threading.Lock(), "_ctx_receipts": deque(maxlen=1000), "_ctx_ts": 100.0}
    for r in rows:
        rid = r.get("intent_id")
        agent_mod._append_receipt_pending(st, {
            "rid": rid, "fp": rid, "status": "pending", "kind": r.get("kind") or "?",
            "sig": None, "daemon": None, "http": None, "reason": "",
            "frame": r.get("frame"), "ts": 100.0})
    for r in rows:
        agent_mod._update_receipt_result(
            st, r.get("intent_id"), http=r.get("httpStatus"),
            reply_data={"result": r.get("result")})
    q = list(st["_ctx_receipts"])
    ok_n = sum(1 for x in q if x.get("status") == "ok")
    rej_n = sum(1 for x in q if x.get("status") == "rejected")
    pend_n = sum(1 for x in q if x.get("status") == "pending")
    out = semantic(q, now_ts=100.0, ttl_sec=0.0, max_rows=20)
    real_reason_1 = agent_mod._receipt_reason(
        {"error": "native_action_rejected:native_unavailable_predictive",
         "category": "access_or_unavailable", "retryable": False})
    real_reason_2 = agent_mod._receipt_reason(
        {"error": "action_unavailable", "category": "native_condition", "retryable": True})
    long_r = agent_mod._receipt_reason({"error": "x" * 60, "retryable": True})
    check("T14 evidence-driven write-back: 159 real rows -> 101 ok / 58 rejected / 0 pending; "
          "semantic render has accepted+rejected and no pending; real 400-body reason",
          len(rows) == 159 and ok_n == 101 and rej_n == 58 and pend_n == 0
          and "200 accepted" in out and "rejected" in out and "pending" not in out
          and real_reason_1
          == "native_action_rejected:native_unavailable_predictive"[:48]
          and real_reason_2 == "action_unavailable(retryable)"
          and long_r == ("x" * 48) + "(retryable)",
          f"n={len(rows)} ok={ok_n} rej={rej_n} pend={pend_n} "
          f"r1={real_reason_1!r} r2={real_reason_2!r}")


def test_production_call_point():
    src = open(os.path.join(HERE, "agent.py"), encoding="utf-8").read()
    tree = ast.parse(src)
    main_fn = [n for n in tree.body
               if isinstance(n, ast.FunctionDef) and n.name == "main"][0]
    ag_names = [n.lineno for n in ast.walk(main_fn)
                if isinstance(n, ast.Name) and n.id == "agent_state"]
    calls = [n for n in ast.walk(main_fn)
             if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
             and n.func.id == "_receipt_writeback"]
    args_ok = (len(calls) == 1 and len(calls[0].args) >= 1
               and isinstance(calls[0].args[0], ast.Name)
               and calls[0].args[0].id == "state")
    st = {}
    env = agent_mod._make_envelope(
        9204, "actions", {"actorId": "17", "actionId": "u_builder", "cancel": False},
        "produce", None, "40_production", False, True)
    agent_mod._append_receipt_pending(st, {
        "rid": env["intent_id"], "fp": env["intent_id"], "status": "pending",
        "kind": "produce", "sig": "train u_builder factory=17", "daemon": "A",
        "http": None, "reason": "", "ts": 100.0})
    rep = SimpleNamespace(status=200, data={"result": "ok"})
    wb = agent_mod._receipt_writeback(st, env, rep)
    row = st["_ctx_receipts"][0]
    check("T15 production call point: main() has no agent_state Name, calls "
          "_receipt_writeback(state, ...); fake-reply write-back -> ok",
          not ag_names and args_ok and "def _receipt_writeback(" in src
          and wb is True and row.get("status") == "ok" and row.get("http") == 200,
          f"ag={ag_names} calls={len(calls)} args_ok={args_ok} wb={wb} row={row}")


def main():
    tests = [
        test_sig_table, test_semantic_exact, test_status_mapping, test_ttl_rows_chars,
        test_sanitize, test_legacy_equivalence, test_backward_compat, test_update_result,
        test_m1_order, test_gate_unchanged, test_concurrency,
        test_no_lock_state_and_missing_lock, test_render_empty_and_bad_args,
        test_evidence_write_back, test_production_call_point,
    ]
    for fn in tests:
        try:
            fn()
        except Exception as exc:  # keep running the remaining cases
            import traceback
            traceback.print_exc()
            check(fn.__name__ + " (unexpected exception)", False,
                  f"{type(exc).__name__}: {exc}")
    fails = [n for n, ok in RESULTS if not ok]
    print("")
    print(f"TEST-RECEIPT-V2: {len(RESULTS) - len(fails)}/{len(RESULTS)} PASS, {len(fails)} FAIL")
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
