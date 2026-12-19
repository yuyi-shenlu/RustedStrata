"""Unit tests for minimal long-horizon scheduling args (T-20261219-001).

defer_sec -> bundle.defer_until_game_ms ; append -> intent.queuePolicy=append.
Run: PYTHONDONTWRITEBYTECODE=1 python3 -B test_schedule_args.py
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
for _cand in ("/root/rw/b09_probe/sdk/agent-sdk",):
    if os.path.isdir(_cand) and os.path.isfile(os.path.join(_cand, "client.py")):
        os.environ["AGENT_SDK_PATH"] = _cand
        break
os.environ["B11_SKILLS_DIR"] = os.path.join(HERE, "skills")
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import strategy as sm
import tools as tm

FAILS = []


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + ((" -- " + str(detail)) if detail and not ok else ""))
    if not ok:
        FAILS.append(name)


WM = {"width": 4000, "height": 4000}


def unit(uid, utype, x=1000, y=1000):
    return {"id": uid, "type": utype, "x": x, "y": y, "hp": 500, "maxHp": 500,
            "playerId": "0", "complete": 1, "waypoints": []}


OBS = {
    "playerId": "0", "credits": 500, "frame": 3200, "gameTimeMs": 51200,
    "ownedUnits": [unit("3", "commandCenter"), unit("135", "builder", 990, 1730),
                   unit("10", "landFactory", 850, 1700), unit("7", "extractorT1")],
}
MENUS = {
    "135": [{"actionId": "b_extractorT1", "actionType": "placeBuilding",
             "buildType": "extractorT1"}],
    "10": [{"actionId": "u_c_tank", "displayType": "queueUnit", "supported": True}],
}

# --- schema coverage ---
tools_by_name = {t["function"]["name"]: t["function"] for t in tm.tools_for_skills()}
legacy_by_name = {t["function"]["name"]: t["function"] for t in tm.TOOLS}
for name in ("move", "attack_move", "attack_unit", "repair", "build"):
    props = tools_by_name[name]["parameters"]["properties"]
    check("active schema %s has defer_sec+append" % name,
          "defer_sec" in props and "append" in props, sorted(props))
for name in ("train", "upgrade"):
    props = tools_by_name[name]["parameters"]["properties"]
    check("active schema %s has defer_sec only" % name,
          "defer_sec" in props and "append" not in props, sorted(props))
for name in ("stop", "set_attack_mode", "patrol", "guard"):
    props = tools_by_name[name]["parameters"]["properties"]
    check("active schema %s unchanged (no defer/append)" % name,
          "defer_sec" not in props and "append" not in props, sorted(props))
# legacy W7 TOOLS list stays untouched (rollback / self-check C7b golden)
leaked = [name for name, fn in legacy_by_name.items()
          if "defer_sec" in fn["parameters"]["properties"]
          or "append" in fn["parameters"]["properties"]]
check("legacy TOOLS list carries no schedule fields", not leaked, leaked)
# select_skill active schema: replan_after_sec; legacy SKILL_TOOL untouched
sk_active = tools_by_name["select_skill"]["parameters"]["properties"]
check("active select_skill has replan_after_sec",
      "replan_after_sec" in sk_active, sorted(sk_active))
check("legacy SKILL_TOOL unchanged (no replan_after_sec)",
      "replan_after_sec" not in tm.SKILL_TOOL["function"]["parameters"]["properties"])

# --- translators: default behaviour unchanged ---
b = sm.translate_tool_call("move", {"subjects": ["135"], "point": {"x": 100, "y": 100}},
                           MENUS, OBS, WM)
check("move default replace/no-defer",
      len(b) == 1 and b[0]["intent"]["queuePolicy"] == "replace"
      and "defer_until_game_ms" not in b[0], b)

b = sm.translate_tool_call("move", {"subjects": ["135"], "point": {"x": 100, "y": 100},
                                    "append": True, "defer_sec": 10},
                           MENUS, OBS, WM)
check("move append+defer", b[0]["intent"]["queuePolicy"] == "append"
      and b[0].get("defer_until_game_ms") == 61200, b)

b = sm.translate_tool_call("attack_move", {"subjects": ["135"], "point": {"x": 100, "y": 100},
                                           "append": "true"}, MENUS, OBS, WM)
check("attack_move append string", b[0]["intent"]["queuePolicy"] == "append"
      and "defer_until_game_ms" not in b[0], b)

b = sm.translate_tool_call("attack_unit", {"subjects": ["135"], "target_id": "999",
                                           "append": 1, "defer_sec": 0}, MENUS, OBS, WM)
check("attack_unit append, defer 0 = none",
      b[0]["intent"]["queuePolicy"] == "append" and "defer_until_game_ms" not in b[0], b)

b = sm.translate_tool_call("build", {"action": "b_extractorT1", "builder": "135",
                                     "x": 1200, "y": 1300, "append": True, "defer_sec": 5},
                           MENUS, OBS, WM)
check("build append+defer", b[0]["intent"]["queuePolicy"] == "append"
      and b[0].get("defer_until_game_ms") == 56200
      and b[0]["intent"]["buildType"] == "extractorT1", b)

b = sm.translate_tool_call("build", {"action": "b_extractorT1", "builder": "135",
                                     "x": 1200, "y": 1300}, MENUS, OBS, WM)
check("build default replace", b[0]["intent"]["queuePolicy"] == "replace"
      and "defer_until_game_ms" not in b[0], b)

b = sm.translate_tool_call("train", {"action": "u_c_tank", "factory": "10", "defer_sec": 12.5},
                           MENUS, OBS, WM)
check("train defer", b[0]["route"] == "actions" and b[0].get("defer_until_game_ms") == 63700, b)

b = sm.translate_tool_call("train", {"action": "u_c_tank", "factory": "10"}, MENUS, OBS, WM)
check("train default no-defer", "defer_until_game_ms" not in b[0], b)

# repair: target must be owned
OBS_REP = dict(OBS)
OBS_REP["ownedUnits"] = OBS["ownedUnits"] + [
    dict(unit("7", "extractorT1"), hp=200, maxHp=800)]
b = sm.translate_tool_call("repair", {"subjects": ["135"], "target_id": "7",
                                      "append": True, "defer_sec": 3}, MENUS, OBS_REP, WM)
check("repair append+defer", b[0]["intent"]["queuePolicy"] == "append"
      and b[0].get("defer_until_game_ms") == 54200, b)

b = sm.translate_tool_call("repair", {"subjects": ["135"], "target_id": "7"}, MENUS, OBS_REP, WM)
check("repair default replace", b[0]["intent"]["queuePolicy"] == "replace", b)

# upgrade
MENUS_UP = {"10": [{"actionId": "u_c_tank", "displayType": "queueUnit", "supported": True},
                   {"actionId": "upgradeT2", "displayType": "upgrade",
                    "supported": True, "visible": True, "locked": False, "available": True}]}
b = sm.translate_tool_call("upgrade", {"action": "upgradeT2", "actor": "10", "defer_sec": 20},
                           MENUS_UP, OBS, WM)
check("upgrade defer", b[0]["route"] == "actions"
      and b[0].get("defer_until_game_ms") == 71200, b)

b = sm.translate_tool_call("upgrade", {"action": "upgradeT2", "actor": "10"},
                           MENUS_UP, OBS, WM)
check("upgrade default no-defer", "defer_until_game_ms" not in b[0], b)

# clamp upper bound
b = sm.translate_tool_call("train", {"action": "u_c_tank", "factory": "10", "defer_sec": 200},
                           MENUS, OBS, WM)
check("defer clamp 90s", b[0].get("defer_until_game_ms") == 51200 + 90000, b)

# --- T-20261219-002 auto-defer shortfall (funds < menu cost, no explicit defer) ---
MENUS_COST = {
    "135": [{"actionId": "b_extractorT1", "actionType": "placeBuilding",
             "buildType": "extractorT1",
             "cost": {"known": True, "credits": 900}}],
    "10": [{"actionId": "u_c_tank", "displayType": "queueUnit", "supported": True,
            "visible": True, "locked": False, "available": True,
            "cost": {"known": True, "credits": 900}},
           {"actionId": "upgradeT2", "displayType": "upgrade", "supported": True,
            "visible": True, "locked": False, "available": True,
            "cost": {"known": True, "credits": 2000}}],
}
LEDGER = {"credits_ring": [(0, 1000.0), (100, 2000.0)]}  # income_rate=3749/s
OBS_POOR = dict(OBS)  # credits 500 < 900/2000
OBS_RICH = dict(OBS); OBS_RICH["credits"] = 5000

b = sm.translate_tool_call("train", {"action": "u_c_tank", "factory": "10"},
                           MENUS_COST, OBS_POOR, WM, ledger=LEDGER)
check("auto-defer train when credits<cost",
      b[0].get("auto_defer_reason") == "insufficient_credits"
      and b[0].get("defer_until_game_ms") == 51200 + 1000
      and b[0].get("defer_sec") == 1.0, b)

b = sm.translate_tool_call("train", {"action": "u_c_tank", "factory": "10"},
                           MENUS_COST, OBS_RICH, WM, ledger=LEDGER)
check("no auto-defer when credits>=cost",
      "defer_until_game_ms" not in b[0] and "auto_defer_reason" not in b[0], b)

b = sm.translate_tool_call("upgrade", {"action": "upgradeT2", "actor": "10"},
                           MENUS_COST, OBS_POOR, WM, ledger=LEDGER)
check("auto-defer upgrade when credits<cost",
      b[0].get("auto_defer_reason") == "insufficient_credits"
      and 51200 < b[0].get("defer_until_game_ms", 0) <= 51200 + 90000, b)

b = sm.translate_tool_call("build", {"action": "b_extractorT1", "builder": "135",
                                     "x": 1200, "y": 1300},
                           MENUS_COST, OBS_POOR, WM, ledger=LEDGER)
check("auto-defer build when credits<cost",
      b[0].get("auto_defer_reason") == "insufficient_credits"
      and 51200 < b[0].get("defer_until_game_ms", 0) <= 51200 + 90000, b)

b = sm.translate_tool_call("train", {"action": "u_c_tank", "factory": "10", "defer_sec": 7},
                           MENUS_COST, OBS_POOR, WM, ledger=LEDGER)
check("explicit defer wins over auto-defer",
      b[0].get("defer_until_game_ms") == 51200 + 7000
      and "auto_defer_reason" not in b[0] and b[0].get("defer_sec") == 7.0, b)

b = sm.translate_tool_call("move", {"subjects": ["135"], "point": {"x": 100, "y": 100},
                                    "defer_sec": 10}, MENUS, OBS, WM)
check("explicit defer carries defer_sec for deposit rebase",
      b[0].get("defer_sec") == 10 and b[0].get("defer_until_game_ms") == 61200, b)

# invalid defer_sec -> ToolValidationError (no crash)
for bad in ("abc", True, None):
    if bad is None:
        continue
    try:
        sm.translate_tool_call("train", {"action": "u_c_tank", "factory": "10", "defer_sec": bad},
                               MENUS, OBS, WM)
        check("invalid defer_sec %r rejected" % (bad,), False, "no exception")
    except sm.ToolValidationError:
        check("invalid defer_sec %r rejected" % (bad,), True)

# wire intent body stays inside whitelist keys (no schedule keys leak into body)
ALLOWED = {"subjects", "kind", "queuePolicy", "point", "targetId", "buildType",
           "actorId", "actionId", "cancel", "target"}
leaks = []
for name, args in (
    ("move", {"subjects": ["135"], "point": {"x": 100, "y": 100}, "append": True, "defer_sec": 5}),
    ("build", {"action": "b_extractorT1", "builder": "135", "x": 1200, "y": 1300,
               "append": True, "defer_sec": 5}),
    ("train", {"action": "u_c_tank", "factory": "10", "defer_sec": 5}),
    ("upgrade", {"action": "upgradeT2", "actor": "10", "defer_sec": 5}),
):
    b = sm.translate_tool_call(name, args, MENUS_UP if name == "upgrade" else MENUS, OBS_REP, WM)
    extra = set(b[0]["intent"].keys()) - ALLOWED
    if extra:
        leaks.append((name, sorted(extra)))
check("intent body keys stay inside wire whitelist", not leaks, leaks)

print("\nSUMMARY: %d failed" % len(FAILS) + (": " + ",".join(FAILS) if FAILS else ""))
sys.exit(1 if FAILS else 0)
