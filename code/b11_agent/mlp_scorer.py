# -*- coding: utf-8 -*-
"""SDK-only v2 MLP policy-prior scorer (shadow-only, CPU, torch).

Loads policy_prior_weights/{adapter_spec.json, mlp_probe_sdk_v2.pt}, verifies
SHA256 identity, computes per-frame 13-class action probabilities via
mlp_feature_adapter.FeatureAdapter, and maps rule_router skill candidates to
`mlp_prior` score blocks (sum of class probability mass over the skill's
allowed action types, same proxy definition used offline).

Never raises to caller-facing helpers: `score_frame` / `prior_from_candidates`
return status dicts (`ok|skipped|degraded|error`) with reasons.
"""
from __future__ import annotations

import hashlib
import json
import os
import time
import threading

import numpy as np
import torch
import torch.nn as nn

import mlp_feature_adapter as _fa

PRIOR_SCHEMA = "mlp-prior-shadow/1"


class PriorError(RuntimeError):
    pass


class MLP(nn.Module):
    """Architecture must stay identical to train_probe_sdk_v2.py::MLP."""

    def __init__(self, in_dim, hidden=256, n_classes=13, dropout=0.1):
        super().__init__()
        self.fc1 = nn.Linear(in_dim, hidden)
        self.fc2 = nn.Linear(hidden, hidden // 2)
        self.fc3 = nn.Linear(hidden // 2, n_classes)
        self.drop = dropout

    def forward(self, x):
        import torch.nn.functional as F
        x = F.relu(self.fc1(x))
        x = F.dropout(x, p=self.drop, training=self.training)
        x = F.relu(self.fc2(x))
        x = F.dropout(x, p=self.drop, training=self.training)
        return self.fc3(x)


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def stub_prior(status, reasons, candidates=None):
    """Minimal schema-conformant prior block for error/tiebreak/skip paths."""
    cands = list(candidates or [])
    return {
        "schema": PRIOR_SCHEMA,
        "model_sha256": None,
        "feature_version": "sdk-v2-temporal-609d/1",
        "status": str(status),
        "reasons": [str(r) for r in (reasons or [])],
        "candidate_ids": [str(c.get("skill_id")) for c in cands if isinstance(c, dict)],
        "scores": [],
        "rule_scores": [float(c.get("score") or 0.0) for c in cands if isinstance(c, dict)],
        "latency_ms": 0.0,
    }


class PriorScorer:
    def __init__(self, weights_dir=None, spec_path=None):
        if weights_dir is None:
            weights_dir = os.environ.get(
                "B11_POLICY_PRIOR_WEIGHTS_DIR",
                os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                              "..", "..", "policy_prior_weights")),
            )
        self.weights_dir = os.path.abspath(weights_dir)
        spec_path = spec_path or os.path.join(self.weights_dir, "adapter_spec.json")
        if not os.path.isfile(spec_path):
            raise PriorError("missing_adapter_spec:" + spec_path)
        with open(spec_path, "r", encoding="utf-8") as fh:
            self.spec = json.load(fh)
        self.feature_version = str(self.spec.get("feature_version", ""))
        model_file = str(self.spec.get("model_file", "mlp_probe_sdk_v2.pt"))
        model_path = os.path.join(self.weights_dir, model_file)
        if not os.path.isfile(model_path):
            raise PriorError("missing_model_file:" + model_path)
        self.model_path = model_path
        actual_sha = sha256_file(model_path)
        expect_sha = str(self.spec.get("model_sha256", "")).lower()
        if not expect_sha or actual_sha.lower() != expect_sha:
            raise PriorError("model_sha256_mismatch:actual=%s expect=%s" % (actual_sha[:16], expect_sha[:16]))
        # verify SHA256SUMS if present (tamper-evident packaging)
        sums_path = os.path.join(self.weights_dir, "SHA256SUMS")
        if os.path.isfile(sums_path):
            with open(sums_path, "r", encoding="utf-8") as fh:
                for ln in fh:
                    parts = ln.strip().split()
                    if len(parts) >= 2 and parts[1] == model_file and parts[0].lower() != expect_sha:
                        raise PriorError("sha256sums_mismatch:" + model_file)
        self.model_sha256 = actual_sha
        self.labels = [str(x) for x in self.spec["labels"]]
        self._label_idx = {n: i for i, n in enumerate(self.labels)}
        self._skill_actions = {str(k): list(v) for k, v in (self.spec.get("skill_actions") or {}).items()}
        self._skill_label_idx = {}
        for sid, acts in self._skill_actions.items():
            self._skill_label_idx[sid] = sorted({self._label_idx[a] for a in acts if a in self._label_idx})
        self.adapter = _fa.FeatureAdapter(spec=self.spec)
        ckpt = None
        try:
            ckpt = torch.load(model_path, map_location="cpu", weights_only=True)
            self.load_mode = "weights_only=True"
        except Exception:
            ckpt = torch.load(model_path, map_location="cpu", weights_only=False)
            self.load_mode = "weights_only=False"
        if not isinstance(ckpt, dict) or "state_dict" not in ckpt:
            raise PriorError("bad_checkpoint")
        if int(ckpt.get("in_dim", -1)) != int(self.spec["input_dim"]):
            raise PriorError("checkpoint_in_dim_mismatch")
        if int(ckpt.get("hidden", -1)) != int(self.spec["hidden"]):
            raise PriorError("checkpoint_hidden_mismatch")
        if list(ckpt.get("labels") or []) != self.labels:
            raise PriorError("checkpoint_labels_mismatch")
        self.model = MLP(
            int(self.spec["input_dim"]),
            hidden=int(self.spec["hidden"]),
            n_classes=len(self.labels),
            dropout=float(self.spec.get("dropout", 0.1)),
        )
        self.model.load_state_dict(ckpt["state_dict"])
        self.model.eval()
        self._infer_lock = threading.Lock()

    def _probs_from_vector(self, vec):
        with self._infer_lock:
            with torch.no_grad():
                x = torch.from_numpy(np.ascontiguousarray(vec, dtype=np.float32)).unsqueeze(0)
                logits = self.model(x)
                probs = torch.softmax(logits, dim=1)[0].numpy().astype(np.float32)
        return probs

    def score_frame(self, observe, frame=None, game_key=None):
        """Step adapter + forward one observe; returns frame result dict, never raises."""
        t0 = time.perf_counter()
        obs_frame = None
        try:
            vec, meta = self.adapter.step(observe, frame=frame, game_key=game_key)
            obs_frame = meta.get("obs_frame")
            probs = self._probs_from_vector(vec)
            latency_ms = round((time.perf_counter() - t0) * 1000.0, 3)
            return {
                "status": "ok",
                "probs": probs,
                "latency_ms": latency_ms,
                "obs_frame": obs_frame,
                "prev_valid": bool(meta.get("prev_valid", False)),
                "model_sha256": self.model_sha256,
                "feature_version": self.feature_version,
            }
        except _fa.FeatureAdapterError as exc:
            return {
                "status": "degraded",
                "reasons": [str(exc)],
                "latency_ms": round((time.perf_counter() - t0) * 1000.0, 3),
                "obs_frame": obs_frame if obs_frame is not None else frame,
                "model_sha256": self.model_sha256,
                "feature_version": self.feature_version,
            }
        except Exception as exc:
            return {
                "status": "error",
                "reasons": ["%s:%s" % (type(exc).__name__, str(exc)[:120])],
                "latency_ms": round((time.perf_counter() - t0) * 1000.0, 3),
                "obs_frame": obs_frame if obs_frame is not None else frame,
                "model_sha256": self.model_sha256,
                "feature_version": self.feature_version,
            }

    def prior_from_candidates(self, frame_result, candidates):
        """Build mlp_prior block for the current rule_router candidates."""
        cands = [c for c in (candidates or []) if isinstance(c, dict)]
        cids = [str(c.get("skill_id")) for c in cands]
        rule_scores = [round(float(c.get("score") or 0.0), 4) for c in cands]
        base = {
            "schema": PRIOR_SCHEMA,
            "model_sha256": self.model_sha256,
            "feature_version": self.feature_version,
            "candidate_ids": cids,
        }
        if not isinstance(frame_result, dict):
            base.update({"status": "skipped", "reasons": ["no_frame_cache"],
                         "scores": [], "rule_scores": rule_scores, "latency_ms": 0.0})
            return base
        latency = round(float(frame_result.get("latency_ms") or 0.0), 3)
        if frame_result.get("status") != "ok":
            base.update({
                "status": str(frame_result.get("status") or "error"),
                "reasons": list(frame_result.get("reasons") or ["frame_unavailable"]),
                "scores": [],
                "rule_scores": rule_scores,
                "latency_ms": latency,
            })
            if frame_result.get("obs_frame") is not None:
                base["obs_frame"] = frame_result.get("obs_frame")
            return base
        if not cands:
            base.update({"status": "skipped", "reasons": ["no_candidates"],
                         "scores": [], "rule_scores": rule_scores, "latency_ms": latency})
            if frame_result.get("obs_frame") is not None:
                base["obs_frame"] = frame_result.get("obs_frame")
            return base
        probs = frame_result.get("probs")
        if probs is None:
            base.update({"status": "degraded", "reasons": ["missing_probs"],
                         "scores": [], "rule_scores": rule_scores, "latency_ms": latency})
            return base
        probs = np.asarray(probs, dtype=np.float64)
        scores = []
        for c in cands:
            sid = str(c.get("skill_id"))
            idx = self._skill_label_idx.get(sid)
            if idx:
                scores.append(round(float(probs[idx].sum()), 6))
            else:
                scores.append(0.0)
        base.update({"status": "ok", "reasons": [], "scores": scores,
                     "rule_scores": rule_scores, "latency_ms": latency})
        if frame_result.get("obs_frame") is not None:
            base["obs_frame"] = frame_result.get("obs_frame")
        if frame_result.get("prev_valid") is not None:
            base["prev_valid"] = bool(frame_result.get("prev_valid"))
        return base
