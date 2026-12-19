# -*- coding: utf-8 -*-
"""Offline tests for POLICY_PRIOR_MODE=drive (MLP picks skill, LLM executes)."""
from __future__ import annotations

import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
RESULTS = []


def check(name, cond, detail=""):
    RESULTS.append((name, bool(cond), detail))
    print(("PASS " if cond else "FAIL ") + name + ((" | " + str(detail)) if detail and not cond else ""))


def main():
    import numpy as np
    fake_sdk = tempfile.mkdtemp(prefix="fake_sdk_")
    with open(os.path.join(fake_sdk, "client.py"), "w", encoding="utf-8") as fh:
        fh.write("API_VERSION = \"0.2.0\"\nSDK_VERSION = \"0.2.0\"\nclass Client:\n    pass\n")
    os.environ["AGENT_SDK_PATH"] = fake_sdk
    import config
    import agent
    import mlp_scorer as ms
    weights = os.path.normpath(os.path.join(HERE, "..", "..", "policy_prior_weights"))
    scorer = ms.PriorScorer(weights_dir=weights)
    o1 = {
        "frame": 1000, "gameTimeMs": 26000, "playerId": "0", "worldEpoch": "probe_0_rw",
        "resources": {"credits": 500.0},
        "ownedUnits": [{"id": 1, "type": "builder", "playerId": "0", "complete": 1,
                        "hp": 100.0, "maxHp": 100.0, "x": 1000.0, "y": 1000.0,
                        "tasks": [], "waypoints": [], "productionQueue": []}],
        "visibleEnemies": [{"id": 9, "type": "c_tank", "playerId": "1",
                            "hp": 100.0, "maxHp": 100.0, "x": 1300.0, "y": 1000.0}],
    }
    fr = scorer.score_frame(o1, frame=1000, game_key="d1")
    cands = [{"skill_id": "10_opening_economy", "score": 58.0, "reason": "r1"},
             {"skill_id": "70_combat_attack", "score": 33.0, "reason": "r2"},
             {"skill_id": "40_production", "score": 12.0, "reason": "r3"}]
    orig = (config.DECISION_SHADOW_ENABLED, config.POLICY_PRIOR_MODE)
    try:
        config.DECISION_SHADOW_ENABLED = True
        config.POLICY_PRIOR_MODE = "drive"
        check("mode drive recognised", agent._policy_prior_mode() == "drive")
        check("drive + shadow -> active", agent._policy_prior_active() is True)
        config.DECISION_SHADOW_ENABLED = False
        check("drive without shadow -> inactive (double gate)",
              agent._policy_prior_active() is False)
        config.DECISION_SHADOW_ENABLED = True
        st = {"_mlp_frame": fr}
        pr = agent._policy_prior_cycle_prior(st, cands)
        check("drive cycle prior ok with aligned candidates",
              pr and pr["status"] == "ok" and pr["candidate_ids"] == [c["skill_id"] for c in cands]
              and len(pr["scores"]) == 3, pr)
        pick = agent._drive_choose_skill(pr)
        best = cands[max(range(3), key=lambda i: pr["scores"][i])]["skill_id"]
        check("drive pick = argmax mlp score", pick == best, (pick, best, pr["scores"]))
        check("drive pick None on skipped/degraded",
              agent._drive_choose_skill({"status": "skipped", "candidate_ids": ["a"], "scores": []}) is None
              and agent._drive_choose_skill({"status": "ok", "candidate_ids": ["a", "b"], "scores": [0.5]}) is None
              and agent._drive_choose_skill(None) is None)
        st_none = {}
        check("drive without frame cache -> skipped (daemon idles, not guess)",
              agent._drive_choose_skill(agent._policy_prior_cycle_prior(st_none, cands)) is None)
        tcs = [
            {"name": "select_skill", "args": {"skill_id": "70_combat_attack", "step_intent": "x"}},
            {"name": "build", "args": {"builder": "1"}},
            {"name": "attack_move", "args": {"subjects": ["1"]}},
            {"name": "note", "args": {"text": "hi"}},
        ]
        kept, dropped = agent._drive_filter_tool_calls(tcs, "10_opening_economy")
        names = [tc["name"] for tc in kept]
        check("filter: select_skill forced to mlp skill first",
              kept[0]["name"] == "select_skill" and kept[0]["args"]["skill_id"] == "10_opening_economy")
        check("filter: in-scope build + meta note kept, out-of-scope attack_move dropped",
              "build" in names and "note" in names and "attack_move" not in names
              and dropped == ["attack_move"], (names, dropped))
        kept2, dropped2 = agent._drive_filter_tool_calls(tcs, "70_combat_attack")
        names2 = [tc["name"] for tc in kept2]
        check("filter: 70 scope keeps attack_move drops build",
              "attack_move" in names2 and "build" not in names2 and dropped2 == ["build"], (names2, dropped2))
        ctx = {"skill_candidates": [c["skill_id"] for c in cands], "mlp_prior": pr}
        rec = {"schema": "decision-shadow/1", "intent_id": "i-1"}
        out = agent._attach_mlp_prior(dict(rec), ctx)
        check("drive mode shadow record carries mlp_prior",
              out.get("mlp_prior") == pr and {k: v for k, v in out.items() if k != "mlp_prior"} == rec)
        config.POLICY_PRIOR_MODE = "tiebreak"
        prt = agent._policy_prior_cycle_prior(st, cands)
        check("tiebreak still explicit not-implemented",
              prt["status"] == "skipped" and prt["reasons"] == ["tiebreak_not_implemented"])
    finally:
        config.DECISION_SHADOW_ENABLED, config.POLICY_PRIOR_MODE = orig
        shutil.rmtree(fake_sdk, ignore_errors=True)

    fails = [r for r in RESULTS if not r[1]]
    print("SELF-CHECK(MLP-DRIVE): %d/%d PASS, %d FAIL" % (
        len(RESULTS) - len(fails), len(RESULTS), len(fails)))
    raise SystemExit(1 if fails else 0)


if __name__ == "__main__":
    main()
