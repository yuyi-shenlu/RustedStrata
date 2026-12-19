# -*- coding: utf-8 -*-
"""Offline unit/integration tests for MLP policy-prior shadow (T-20261218-004).

Covers: FeatureAdapter dims/lag-1/idempotency/fail-visible; PriorScorer load,
SHA check, candidate score mapping, degraded/skip paths; agent hooks off/shadow/
tiebreak invariants (default off adds no field, shadow adds only mlp_prior to
shadow records, never mutates candidates); decision_shadow append integration.
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import shutil
import sys
import tempfile

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
BRANCH = os.path.normpath(os.path.join(HERE, "..", ".."))
WEIGHTS = os.path.join(BRANCH, "policy_prior_weights")
sys.path.insert(0, HERE)

RESULTS = []


def check(name, cond, detail=""):
    RESULTS.append((name, bool(cond), detail))
    print(("PASS " if cond else "FAIL ") + name + ((" | " + str(detail)) if detail and not cond else ""))


def sample_obs(frame=1000, credits=500.0, n_units=2):
    own = []
    for i in range(n_units):
        own.append({
            "id": 10 + i, "type": "c_tank" if i == 0 else "builder",
            "playerId": "0", "complete": 1, "hp": 200.0 - i * 20, "maxHp": 200.0,
            "x": 1000.0 + i * 35.0, "y": 1200.0 - i * 10.0,
            "tasks": [{"kind": "attack", "targetType": "c_tank", "targetId": "77",
                       "x": 1400.0, "y": 900.0}] if i == 0 else [],
            "waypoints": [{"kind": "move", "x": 1300.0, "y": 1100.0}] if i == 1 else [],
            "productionQueue": [{"t": "c_tank", "n": 1, "prog": 0.25}] if i == 1 else [],
        })
    return {
        "frame": frame, "gameTimeMs": frame * 26, "playerId": "0",
        "worldEpoch": "probe_0_rw", "resources": {"credits": credits},
        "ownedUnits": own,
        "visibleEnemies": [{"id": 77, "type": "c_tank", "playerId": "1",
                            "hp": 150.0, "maxHp": 200.0, "x": 1400.0, "y": 900.0}],
    }


def main():
    import mlp_feature_adapter as fa
    import mlp_scorer as ms

    spec_path = os.path.join(WEIGHTS, "adapter_spec.json")
    spec = json.load(open(spec_path, encoding="utf-8"))
    check("weights dir has spec + model + SHA256SUMS",
          os.path.isfile(spec_path) and os.path.isfile(os.path.join(WEIGHTS, "mlp_probe_sdk_v2.pt"))
          and os.path.isfile(os.path.join(WEIGHTS, "SHA256SUMS")), spec_path)

    # --- FeatureAdapter: lag-1 state, idempotency, fail-visible ---
    ad = fa.FeatureAdapter(spec=spec)
    o1 = sample_obs(1000)
    o2 = sample_obs(1030, credits=520.0)
    v1, m1 = ad.step(o1, frame=1000, game_key="g1")
    check("adapter output dim=609 float32 finite", v1.shape == (609,) and v1.dtype == np.float32
          and bool(np.isfinite(v1).all()), (v1.shape, v1.dtype))
    check("adapter first frame prev_valid=False", m1.get("prev_valid") is False)
    v1b, _ = ad.step(o1, frame=1000, game_key="g1")
    check("adapter duplicate same-frame idempotent", bool(np.array_equal(v1, v1b)))
    v2, m2 = ad.step(o2, frame=1030, game_key="g1")
    check("adapter second frame prev_valid=True and has_prev col consistent",
          m2.get("prev_valid") is True and abs(float(v2[604]) - float(
              (np.float32(1.0) - np.float32(spec["has_prev_mean"])) / np.float32(spec["has_prev_std"]))) < 1e-5)
    # next frame after duplicate must equal delta from o1->o2 (not zeroed by duplicate call)
    ad2 = fa.FeatureAdapter(spec=spec)
    ad2.step(o1, frame=1000, game_key="g1")
    ad2.step(o1, frame=1000, game_key="g1")
    v2b, _ = ad2.step(o2, frame=1030, game_key="g1")
    check("duplicate call does not corrupt lag-1 delta", bool(np.array_equal(v2, v2b)))
    # new game key resets prev
    v3, m3 = ad.step(o2, frame=1030, game_key="g2")
    check("game key change resets prev_valid", m3.get("prev_valid") is False)
    # malformed observe -> FeatureAdapterError
    bad = dict(o1); bad.pop("ownedUnits")
    try:
        ad.step(bad, frame=1040, game_key="g1")
        raised = False
    except fa.FeatureAdapterError:
        raised = True
    check("missing ownedUnits raises FeatureAdapterError", raised)
    bad2 = dict(o1); bad2["resources"] = {}
    raised2 = False
    try:
        ad.step(bad2, frame=1040, game_key="g1")
    except fa.FeatureAdapterError:
        raised2 = True
    check("missing resources.credits raises FeatureAdapterError", raised2)

    # --- PriorScorer: load, sha, scores mapping, degraded/skip ---
    scorer = ms.PriorScorer(weights_dir=WEIGHTS)
    check("scorer model sha matches spec and load_mode recorded",
          scorer.model_sha256 == spec["model_sha256"] and scorer.load_mode in ("weights_only=True", "weights_only=False"),
          scorer.load_mode)
    sc_ad = ms.PriorScorer(weights_dir=WEIGHTS)
    sr1 = sc_ad.score_frame(o1, frame=1000, game_key="s1")
    sr2 = sc_ad.score_frame(o2, frame=1030, game_key="s1")
    check("score_frame ok with 13 probs", sr1["status"] == "ok" and len(sr1["probs"]) == 13
          and sr2["status"] == "ok")
    cands = [{"skill_id": "10_opening_economy", "score": 58.0},
             {"skill_id": "70_combat_attack", "score": 33.0},
             {"skill_id": "20_expansion", "score": 59.0}]
    cands_before = copy.deepcopy(cands)
    prior = sc_ad.prior_from_candidates(sr2, cands)
    check("prior schema/status/candidate alignment",
          prior["schema"] == "mlp-prior-shadow/1" and prior["status"] == "ok"
          and prior["candidate_ids"] == ["10_opening_economy", "70_combat_attack", "20_expansion"]
          and prior["rule_scores"] == [58.0, 33.0, 59.0]
          and len(prior["scores"]) == 3 and prior["model_sha256"] == spec["model_sha256"]
          and cands == cands_before, prior)
    probs = np.asarray(sr2["probs"], dtype=np.float64)
    li = {n: i for i, n in enumerate(spec["labels"])}
    exp10 = sum(float(probs[li[a]]) for a in spec["skill_actions"]["10_opening_economy"])
    check("mlp score = sum probs over skill action types",
          abs(prior["scores"][0] - exp10) < 1e-5, (prior["scores"][0], exp10))
    # no candidates -> skipped
    p0 = sc_ad.prior_from_candidates(sr2, [])
    check("empty candidates -> skipped/no_candidates",
          p0["status"] == "skipped" and p0["reasons"] == ["no_candidates"] and p0["scores"] == [])
    # degraded frame -> scores empty, status propagated
    bad_frame = {"status": "degraded", "reasons": ["missing_field:ownedUnits"], "latency_ms": 0.1}
    pd = sc_ad.prior_from_candidates(bad_frame, cands)
    check("degraded frame -> degraded + empty scores",
          pd["status"] == "degraded" and pd["scores"] == [] and pd["reasons"] == ["missing_field:ownedUnits"])
    sbad = scorer.score_frame(bad, frame=1040, game_key="s1")
    check("score_frame malformed -> degraded never raises",
          sbad["status"] == "degraded" and sbad["reasons"] and "probs" not in sbad, sbad)
    # tampered checkpoint -> PriorError
    tmpd = tempfile.mkdtemp(prefix="ppw_tamper_")
    try:
        for fn in ("adapter_spec.json", "mlp_probe_sdk_v2.pt", "SHA256SUMS"):
            shutil.copyfile(os.path.join(WEIGHTS, fn), os.path.join(tmpd, fn))
        with open(os.path.join(tmpd, "mlp_probe_sdk_v2.pt"), "ab") as fh:
            fh.write(b"\0")
        tamper_ok = False
        try:
            ms.PriorScorer(weights_dir=tmpd)
        except ms.PriorError as exc:
            tamper_ok = "sha256" in str(exc)
        check("tampered model rejected by SHA check", tamper_ok)
    finally:
        shutil.rmtree(tmpd, ignore_errors=True)

    # --- agent.py hooks: needs import agent (fake SDK sufficient; no network) ---
    fake_sdk = tempfile.mkdtemp(prefix="fake_sdk_")
    with open(os.path.join(fake_sdk, "client.py"), "w", encoding="utf-8") as fh:
        fh.write("API_VERSION = \"0.2.0\"\nSDK_VERSION = \"0.2.0\"\nclass Client:\n    pass\n")
    os.environ["AGENT_SDK_PATH"] = fake_sdk
    import config
    import agent
    orig = (config.DECISION_SHADOW_ENABLED, config.POLICY_PRIOR_MODE)
    try:
        agent._reset_policy_prior_scorer_cache()
        config.DECISION_SHADOW_ENABLED = False
        config.POLICY_PRIOR_MODE = "off"
        check("default/off: _policy_prior_active False", agent._policy_prior_active() is False)
        rec = {"schema": "decision-shadow/1", "intent_id": "i-1"}
        out_off = agent._attach_mlp_prior(dict(rec), {"skill_candidates": ["10_opening_economy"]})
        check("mode off: shadow record has no mlp_prior key", "mlp_prior" not in out_off and out_off == rec)
        config.DECISION_SHADOW_ENABLED = True
        config.POLICY_PRIOR_MODE = "off"
        check("shadow-log on + prior off: inactive; cycle prior None",
              agent._policy_prior_active() is False and agent._policy_prior_cycle_prior({}, cands) is None)
        config.POLICY_PRIOR_MODE = "shadow"
        check("shadow mode active", agent._policy_prior_active() is True)
        state = {"_mlp_frame": sr2}
        pr = agent._policy_prior_cycle_prior(state, cands)
        check("agent cycle prior ok + candidates untouched",
              pr and pr["status"] == "ok" and pr["scores"] == prior["scores"] and cands == cands_before, pr)
        state_none = {}
        pr_none = agent._policy_prior_cycle_prior(state_none, cands)
        check("agent cycle prior without frame cache -> skipped",
              pr_none["status"] == "skipped" and pr_none["reasons"] == ["no_frame_cache"])
        ctx = {"skill_candidates": [c["skill_id"] for c in cands], "mlp_prior": pr}
        rec_before = copy.deepcopy(rec)
        out_on = agent._attach_mlp_prior(dict(rec), ctx)
        check("shadow record gains mlp_prior only; base fields unchanged",
              out_on.get("mlp_prior") == pr and {k: v for k, v in out_on.items() if k != "mlp_prior"} == rec_before)
        # pure no-cache attach fallback
        out_nc = agent._attach_mlp_prior(dict(rec), {"skill_candidates": ["10_opening_economy"]})
        check("attach without daemon prior -> skipped stub",
              out_nc["mlp_prior"]["status"] == "skipped"
              and out_nc["mlp_prior"]["reasons"] == ["no_daemon_prior"]
              and out_nc["mlp_prior"]["candidate_ids"] == ["10_opening_economy"])
        config.POLICY_PRIOR_MODE = "tiebreak"
        pr_t = agent._policy_prior_cycle_prior({}, cands)
        check("tiebreak mode -> skipped/tiebreak_not_implemented (not implemented)",
              pr_t["status"] == "skipped" and pr_t["reasons"] == ["tiebreak_not_implemented"]
              and pr_t["scores"] == [])
        # end-to-end append_decision_shadow with mlp_prior
        config.POLICY_PRIOR_MODE = "shadow"
        tmp_out = tempfile.mkdtemp(prefix="shadow_out_")
        try:
            cfg = {"DECISION_SHADOW_ENABLED": True, "DECISION_SHADOW_MAX_BYTES": 20971520}
            st = agent.append_decision_shadow(out_on, tmp_out, cfg)
            lines = open(os.path.join(tmp_out, "decision_shadow.jsonl"), encoding="utf-8").read().splitlines()
            row = json.loads(lines[0])
            check("append_decision_shadow writes mlp_prior block",
                  st.get("written") is True and row.get("mlp_prior") == pr
                  and row.get("schema") == "decision-shadow/1")
        finally:
            shutil.rmtree(tmp_out, ignore_errors=True)
    finally:
        config.DECISION_SHADOW_ENABLED, config.POLICY_PRIOR_MODE = orig
        shutil.rmtree(fake_sdk, ignore_errors=True)

    fails = [r for r in RESULTS if not r[1]]
    print("SELF-CHECK(MLP-SHADOW-V2): %d/%d PASS, %d FAIL" % (
        len(RESULTS) - len(fails), len(RESULTS), len(fails)))
    raise SystemExit(1 if fails else 0)


if __name__ == "__main__":
    main()
