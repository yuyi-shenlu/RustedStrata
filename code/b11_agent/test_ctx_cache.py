#!/usr/bin/env python3
"""TDD assertions for DESIGN-20261218-B11-CTX-CACHE (run: python3 -B)."""
import sys

failures = []

def check(name, cond, detail=""):
    tag = "PASS" if cond else "FAIL"
    msg = f"{tag} {name}" + (f"  ({detail})" if detail else "")
    print(msg)
    if not cond:
        failures.append(name)

import prompt as p

# C1: prefix builds once and is byte-stable
a1 = p.build_static_prefix()
a2 = p.build_static_prefix()
check("prefix_byte_stable", a1 == a2, f"len={len(a1)}")
check("prefix_is_str_big", isinstance(a1, str) and len(a1) > 10000,
      f"len={len(a1)}")

# C2: prefix contains version tag and protocol anchor
check("prefix_has_version", "CTX_PREFIX=static/ctx-v1" in a1)
check("prefix_has_protocol_anchor",
      ("Skill 协议" in a1 or "按 Skill 体系办事" in a1),
      "protocol marker present")

# C3: prefix must NOT contain dynamic battlefield markers
for bad in ("frame=", "credits=", "progress=", "owned_count="):
    check(f"prefix_no_dynamic_{bad.strip('=')}", bad not in a1)

# --- receipts ---
rc = p.render_last_receipt([
    {"daemon": "A", "kind": "train", "fp": "train:u_c_tank:37",
     "status": "ok", "reason": None, "detail": "u_c_tank factory=37"},
    {"daemon": "B", "kind": "train", "fp": "train:u_c_tank:37",
     "status": "ok", "reason": None, "detail": "u_c_tank factory=37"},
    {"daemon": "A", "kind": "build", "fp": "build:b_extractorT1:1590,1050",
     "status": "rejected", "reason": "duplicate_build_target",
     "detail": "b_extractorT1 (1590,1050)"},
])
check("receipt_has_global_header", "-- last receipts" in rc)
check("receipt_groups_dup", "u_c_tank factory=37 x2" in rc,
      "same fp grouped")
check("receipt_rejected_reason", "duplicate_build_target" in rc)
check("receipt_empty_ok", "no recent submissions"
      in p.render_last_receipt([]))
check("receipt_max_rows", len(p.render_last_receipt(
    [{"daemon": "A", "kind": "k", "fp": f"f{i}", "status": "ok",
      "reason": None, "detail": f"d{i}"} for i in range(20)],
    max_rows=3).splitlines()) <= 5)

# --- dynamic context ---
ledger_min = {
    "current_skill": "99_fallback",
    "step_no": 1,
    "last_receipts": [],
    "cooldowns": {},
    "no_effect_blacklist": [],
}
dc = p.build_dynamic_context([], observe={"ownedUnits": [], "playerId": "p0",
                                          "resources": {"credits": 1000}},
                             world_map={"mineral_spots": []}, menus_dict={},
                             ledger=ledger_min,
                             rejections=[], player_id="p0",
                             frame=1, total_frames=1000.0)
check("dynamic_has_slices", "-- dynamic battlefield facts" in dc)
check("dynamic_no_skill_docs", "Skill instructions" not in dc,
      "skill docs live in static prefix now")

# --- tools ---
import tools as t
tk1 = t.tools_for_skills()
tk2 = t.tools_for_skills()
check("tools_byte_stable", tk1 == tk2, f"n={len(tk1)}")
check("tools_no_forbidden", all(x["function"]["name"]
      not in t.FORBIDDEN_TOOLS for x in tk1))
check("tools_has_skill_tool", any(x["function"]["name"] == "select_skill"
      for x in tk1))

if failures:
    print(f"\n{len(failures)} FAILURES: {failures}")
    sys.exit(1)
print("\nALL PASS")
