# -*- coding: utf-8 -*-
"""Runtime SDK-only feature adapter for the v2 temporal MLP policy prior.

Computes the exact 609-dim input vector used by the offline training script
`work_obs_sdk/export_obs_sdk_features_v2.py` + `train_probe_sdk_v2.py`:

  base  (302 active of 361 raw)  -- static aggregates from SDK /v1/observe
  delta (302 active + has_prev)  -- causal lag-1 difference vs previous frame
  time  (4)                      -- frame index and frame delta

Only official `/v1/observe` fields are read:
  frame, resources.credits, ownedUnits[].{type,complete,hp,maxHp,x,y,tasks,waypoints,productionQueue},
  visibleEnemies[].{type,hp,maxHp,x,y}
No `_extra`, no act strings, no fog/map/hidden state.

Fail-visible: malformed / missing required fields raise FeatureAdapterError
(callers map that to `mlp_prior.status = "degraded"` with empty scores).
"""
from __future__ import annotations

import json
import os
import threading

import numpy as np

# full 48-type vocab (same order as work_mlp/p5_types_meta own_types)
TYPE_VOCAB = [
    "c_tank", "builder", "extractorT1", "landFactory", "commandCenter",
    "c_turret_t1", "scout", "plasmaTank", "heavyInterceptor", "heavyTank",
    "c_interceptor", "airFactory", "mechGun", "gunShip", "extractorT2",
    "c_mammothTank", "lightGunship", "repairbay", "mechFactory",
    "c_antiAirTurret", "hoverTank", "battleShip", "mechArtillery",
    "combatEngineer", "amphibiousJet", "c_turret_t2_gun", "mechMissile",
    "extractorT3", "c_turret_t2_flame", "laserDefence", "seaFactory",
    "c_helicopter", "c_laserTank", "fabricatorT1", "heavyArtillery",
    "hovercraft", "c_antiAirTurretT2", "mechMinigun", "mechFactoryT2",
    "extractorT3_overclocked", "heavyHoverTank", "spyDrone", "missileTank",
    "outpostT2", "dropship", "missileShip", "c_artillery", "attackSubmarine",
]
TYPE_IDX = {t: i for i, t in enumerate(TYPE_VOCAB)}
N_TYPE = len(TYPE_VOCAB)  # 48 (+1 other)

BUILD_TYPE_VOCAB = [
    "airFactory", "amphibiousJet", "c_antiAirTurret", "c_turret_t1",
    "c_turret_t1_lightning", "c_turret_t2_gun", "extractorT1", "extractorT2",
    "fabricatorT1", "heavyTank", "landFactory", "laserDefence", "mechFactory",
    "outpostT1", "repairbay", "seaFactory",
]
BUILD_IDX = {t: i for i, t in enumerate(BUILD_TYPE_VOCAB)}

TASK_KINDS = ["build", "attack", "guard", "repair", "stop", "reclaim"]
WP_KINDS = ["move", "attack", "patrol", "build", "reclaim", "repair"]
TASK_IDX = {t: i for i, t in enumerate(TASK_KINDS)}
WP_IDX = {t: i for i, t in enumerate(WP_KINDS)}

LABELS = [
    "attack", "attack_move", "build", "guard", "load_into", "load_up",
    "move", "patrol", "produce", "reclaim", "repair", "unknown", "upgrade",
]

REQUIRED_OBS_KEYS = ("frame", "gameTimeMs", "playerId", "worldEpoch",
                     "resources", "ownedUnits", "visibleEnemies")


class FeatureAdapterError(ValueError):
    """Raised when an observe payload cannot legally produce a feature vector."""


def feature_names():
    names = [
        "credits", "n_owned", "n_owned_complete", "n_owned_incomplete", "n_enemies",
        "own_hp_total", "own_hp_frac_mean", "own_damaged_n",
        "own_queue_units_n", "own_queue_items_n", "own_tasks_units_n",
        "own_waypoints_units_n", "own_idle_n",
    ]
    names += ["own_task_%s_n" % k for k in TASK_KINDS] + ["own_task_other_n"]
    names += ["own_wp_%s_n" % k for k in WP_KINDS] + ["own_wp_other_n"]
    names += ["own_x_mean", "own_y_mean", "own_x_std", "own_y_std"]
    names += ["own_type_" + t for t in TYPE_VOCAB] + ["own_type_other"]
    names += ["build_type_" + t for t in BUILD_TYPE_VOCAB] + ["build_type_other"]
    names += ["enemy_hp_total", "enemy_hp_frac_mean", "enemy_x_mean", "enemy_y_mean"]
    names += ["enemy_type_" + t for t in TYPE_VOCAB] + ["enemy_type_other"]
    # ---- v2 extensions (all from SDK observe fields) ----
    names += ["own_hp_frac_min", "own_hp_frac_std", "own_hp_low_n"]
    for kind in ("attack", "guard", "repair"):
        names += ["task_%s_target_%s" % (kind, t) for t in TYPE_VOCAB]
        names += ["task_%s_target_other" % kind]
    names += ["queue_type_" + t for t in TYPE_VOCAB] + ["queue_type_other"]
    names += ["queue_total_units_n", "queue_prog_sum", "queue_prog_active_n", "queue_prog_max"]
    names += ["wp_rel_dx_mean", "wp_rel_dy_mean", "wp_rel_dist_mean"]
    names += ["task_rel_dx_mean", "task_rel_dy_mean", "task_rel_dist_mean"]
    names += ["centroid_dist_to_enemy", "enemy_hp_frac_max"]
    return names


FEATURE_NAMES = feature_names()
C_RAW = len(FEATURE_NAMES)  # 361


def _f(v, default=0.0):
    if v is None:
        return default
    try:
        return float(v)
    except Exception:
        return default


def row_features(o):
    """Return list length 361 built strictly from SDK observe fields.

    Must stay byte-equivalent in arithmetic with
    work_obs_sdk/export_obs_sdk_features_v2.py::row_features.
    """
    f = [0.0] * C_RAW
    res = o.get("resources") or {}
    f[0] = _f(res.get("credits"))
    own = o.get("ownedUnits") or []
    ene = o.get("visibleEnemies") or []
    f[1] = float(len(own))
    f[4] = float(len(ene))

    complete_n = incomplete_n = damaged_n = 0
    hp_total = hp_frac_sum = 0.0
    queue_units_n = queue_items_n = tasks_units_n = wp_units_n = idle_n = 0
    task_c = [0] * (len(TASK_KINDS) + 1)
    wp_c = [0] * (len(WP_KINDS) + 1)
    build_c = [0] * (len(BUILD_TYPE_VOCAB) + 1)
    own_type_c = [0] * (N_TYPE + 1)
    atk_t_c = [0] * (N_TYPE + 1)
    grd_t_c = [0] * (N_TYPE + 1)
    rep_t_c = [0] * (N_TYPE + 1)
    q_type_c = [0] * (N_TYPE + 1)
    q_total = q_prog_sum = q_prog_max = 0.0
    q_active = 0
    hp_fracs = []
    sx = sy = sxx = syy = 0.0
    wp_dx = wp_dy = wp_dist = 0.0
    wp_n = 0
    tk_dx = tk_dy = tk_dist = 0.0
    tk_n = 0

    for u in own:
        c = int(u.get("complete") or 0)
        if c >= 1:
            complete_n += 1
        else:
            incomplete_n += 1
        hp = _f(u.get("hp"))
        mhp = _f(u.get("maxHp"))
        hp_total += hp
        if mhp > 0:
            fr = hp / mhp
            hp_fracs.append(fr)
            hp_frac_sum += fr
            if hp < mhp:
                damaged_n += 1
        pq = u.get("productionQueue") or []
        if pq:
            queue_units_n += 1
            queue_items_n += len(pq)
            for q in pq:
                name = q.get("t")
                q_type_c[TYPE_IDX.get(name, N_TYPE)] += 1
                q_total += _f(q.get("n"), 1.0)
                pv = q.get("prog")
                if pv is not None:
                    pf = _f(pv)
                    q_prog_sum += pf
                    if pf > 0:
                        q_active += 1
                    if pf > q_prog_max:
                        q_prog_max = pf
        tasks = u.get("tasks") or []
        wps = u.get("waypoints") or []
        if tasks:
            tasks_units_n += 1
        if wps:
            wp_units_n += 1
        if not tasks and not wps:
            idle_n += 1
        ux = _f(u.get("x"))
        uy = _f(u.get("y"))
        for t in tasks:
            k = t.get("kind") if isinstance(t, dict) else None
            task_c[TASK_IDX.get(k, len(TASK_KINDS))] += 1
            if isinstance(t, dict):
                if k == "build":
                    bt = t.get("buildType")
                    if bt in BUILD_IDX:
                        build_c[BUILD_IDX[bt]] += 1
                    elif bt is not None:
                        build_c[len(BUILD_TYPE_VOCAB)] += 1
                elif k in ("attack", "guard", "repair"):
                    tt = t.get("targetType")
                    if tt is not None:
                        idx = TYPE_IDX.get(tt, N_TYPE)
                        if k == "attack":
                            atk_t_c[idx] += 1
                        elif k == "guard":
                            grd_t_c[idx] += 1
                        else:
                            rep_t_c[idx] += 1
                tx = t.get("x")
                ty = t.get("y")
                if tx is not None and ty is not None:
                    dx = _f(tx) - ux
                    dy = _f(ty) - uy
                    tk_dx += dx
                    tk_dy += dy
                    tk_dist += (dx * dx + dy * dy) ** 0.5
                    tk_n += 1
        for w in wps:
            k = w.get("kind") if isinstance(w, dict) else None
            wp_c[WP_IDX.get(k, len(WP_KINDS))] += 1
            if isinstance(w, dict):
                dx = _f(w.get("x")) - ux
                dy = _f(w.get("y")) - uy
                wp_dx += dx
                wp_dy += dy
                wp_dist += (dx * dx + dy * dy) ** 0.5
                wp_n += 1
        sx += ux
        sy += uy
        sxx += ux * ux
        syy += uy * uy
        own_type_c[TYPE_IDX.get(u.get("type"), N_TYPE)] += 1

    n = len(own)
    f[2] = float(complete_n)
    f[3] = float(incomplete_n)
    f[5] = hp_total
    f[6] = hp_frac_sum / n if n else 0.0
    f[7] = float(damaged_n)
    f[8] = float(queue_units_n)
    f[9] = float(queue_items_n)
    f[10] = float(tasks_units_n)
    f[11] = float(wp_units_n)
    f[12] = float(idle_n)
    j = 13
    for k in range(len(TASK_KINDS) + 1):
        f[j + k] = float(task_c[k])
    j += len(TASK_KINDS) + 1
    for k in range(len(WP_KINDS) + 1):
        f[j + k] = float(wp_c[k])
    j += len(WP_KINDS) + 1
    if n:
        mx = sx / n
        my = sy / n
        vx = max(sxx / n - mx * mx, 0.0)
        vy = max(syy / n - my * my, 0.0)
        f[j] = mx / 1000.0
        f[j + 1] = my / 1000.0
        f[j + 2] = vx ** 0.5 / 1000.0
        f[j + 3] = vy ** 0.5 / 1000.0
    j += 4
    for k in range(N_TYPE + 1):
        f[j + k] = float(own_type_c[k])
    j += N_TYPE + 1
    for k in range(len(BUILD_TYPE_VOCAB) + 1):
        f[j + k] = float(build_c[k])
    j += len(BUILD_TYPE_VOCAB) + 1
    # enemies
    e_hp = e_hpfrac = e_hpfrac_max = 0.0
    e_xs = e_ys = 0.0
    etype_c = [0] * (N_TYPE + 1)
    for u in ene:
        hp = _f(u.get("hp"))
        mhp = _f(u.get("maxHp"))
        e_hp += hp
        if mhp > 0:
            fr = hp / mhp
            e_hpfrac += fr
            if fr > e_hpfrac_max:
                e_hpfrac_max = fr
        e_xs += _f(u.get("x"))
        e_ys += _f(u.get("y"))
        etype_c[TYPE_IDX.get(u.get("type"), N_TYPE)] += 1
    ne = len(ene)
    f[j] = e_hp
    f[j + 1] = e_hpfrac / ne if ne else 0.0
    f[j + 2] = (e_xs / ne / 1000.0) if ne else 0.0
    f[j + 3] = (e_ys / ne / 1000.0) if ne else 0.0
    j += 4
    for k in range(N_TYPE + 1):
        f[j + k] = float(etype_c[k])
    j += N_TYPE + 1
    # ---- v2 extensions ----
    if hp_fracs:
        f[j] = min(hp_fracs)
        m = sum(hp_fracs) / len(hp_fracs)
        f[j + 1] = (sum((x - m) ** 2 for x in hp_fracs) / len(hp_fracs)) ** 0.5
        f[j + 2] = float(sum(1 for x in hp_fracs if x < 0.5))
    else:
        f[j] = 0.0
        f[j + 1] = 0.0
        f[j + 2] = 0.0
    j += 3
    for arr in (atk_t_c, grd_t_c, rep_t_c):
        for k in range(N_TYPE + 1):
            f[j + k] = float(arr[k])
        j += N_TYPE + 1
    for k in range(N_TYPE + 1):
        f[j + k] = float(q_type_c[k])
    j += N_TYPE + 1
    f[j] = q_total
    f[j + 1] = q_prog_sum
    f[j + 2] = float(q_active)
    f[j + 3] = q_prog_max
    j += 4
    f[j] = wp_dx / wp_n / 1000.0 if wp_n else 0.0
    f[j + 1] = wp_dy / wp_n / 1000.0 if wp_n else 0.0
    f[j + 2] = wp_dist / wp_n / 1000.0 if wp_n else 0.0
    j += 3
    f[j] = tk_dx / tk_n / 1000.0 if tk_n else 0.0
    f[j + 1] = tk_dy / tk_n / 1000.0 if tk_n else 0.0
    f[j + 2] = tk_dist / tk_n / 1000.0 if tk_n else 0.0
    j += 3
    if n and ne:
        ox, oy = sx / n, sy / n
        ex, ey = e_xs / ne, e_ys / ne
        f[j] = ((ox - ex) ** 2 + (oy - ey) ** 2) ** 0.5 / 1000.0
    f[j + 1] = e_hpfrac_max
    return f


def validate_observe(observe):
    """Fail-visible structural checks for the SDK observe payload."""
    if not isinstance(observe, dict):
        raise FeatureAdapterError("observe_not_dict")
    missing = [k for k in REQUIRED_OBS_KEYS if k not in observe]
    if missing:
        raise FeatureAdapterError("missing_field:" + ",".join(missing))
    if not isinstance(observe.get("resources"), dict):
        raise FeatureAdapterError("bad_field:resources")
    if "credits" not in observe["resources"]:
        raise FeatureAdapterError("missing_field:resources.credits")
    if not isinstance(observe.get("ownedUnits"), list):
        raise FeatureAdapterError("bad_field:ownedUnits")
    if not isinstance(observe.get("visibleEnemies"), list):
        raise FeatureAdapterError("bad_field:visibleEnemies")
    try:
        int(observe.get("frame"))
    except Exception:
        raise FeatureAdapterError("bad_field:frame")
    return True


def _obs_tick(observe, frame=None):
    v = observe.get("frame") if observe.get("frame") is not None else frame
    if v is None:
        raise FeatureAdapterError("missing_field:frame")
    try:
        return int(v)
    except Exception:
        raise FeatureAdapterError("bad_field:frame")


def _obs_key(observe, game_key=None):
    if game_key is not None:
        return game_key
    return (observe.get("worldEpoch"), observe.get("playerId"))


class FeatureAdapter:
    """Stateful per-game lag-1 feature adapter (thread-safe).

    Call `step(observe, frame=None, game_key=None)` in chronological order.
    Returns `(vector_float32_609, meta)`.
    """

    def __init__(self, spec_path=None, spec=None):
        if spec is None:
            if spec_path is None:
                raise FeatureAdapterError("spec_path_required")
            with open(spec_path, "r", encoding="utf-8") as fh:
                spec = json.load(fh)
        self.spec = spec
        self.feature_version = str(spec.get("feature_version", ""))
        self._input_dim = int(spec["input_dim"])
        self._base_cols = np.asarray(spec["base_cols"], dtype=np.int64)
        self._base_means = np.asarray(spec["base_means"], dtype=np.float32)
        self._base_stds = np.asarray(spec["base_stds"], dtype=np.float32)
        self._delta_cols = np.asarray(spec["delta_cols"], dtype=np.int64)
        self._delta_means = np.asarray(spec["delta_means"], dtype=np.float32)
        self._delta_stds = np.asarray(spec["delta_stds"], dtype=np.float32)
        self._hp_mean = np.float32(spec["has_prev_mean"])
        self._hp_std = np.float32(spec["has_prev_std"])
        self._time_means = np.asarray(spec["time_means"], dtype=np.float32)
        self._time_stds = np.asarray(spec["time_stds"], dtype=np.float32)
        if (len(self._base_cols), len(self._delta_cols)) != (302, 302):
            raise FeatureAdapterError("bad_spec_dims")
        if self._input_dim != len(self._base_cols) + len(self._delta_cols) + 1 + 4:
            raise FeatureAdapterError("bad_spec_input_dim")
        self._lock = threading.Lock()
        self._prev_key = None
        self._prev_raw = None
        self._prev_tick = None
        self._last_key = None
        self._last_tick = None
        self._last_vec = None
        self._last_meta = None

    def reset(self):
        with self._lock:
            self._prev_key = None
            self._prev_raw = None
            self._prev_tick = None
            self._last_key = None
            self._last_tick = None
            self._last_vec = None
            self._last_meta = None

    def _compute(self, observe, frame, key):
        validate_observe(observe)
        tick = _obs_tick(observe, frame)
        cur_raw = np.asarray(row_features(observe), dtype=np.float32)
        if cur_raw.shape != (C_RAW,):
            raise FeatureAdapterError("bad_feature_row")

        if self._prev_key == key and self._prev_raw is not None:
            valid = True
            delta_raw = cur_raw - self._prev_raw
            dt = max(float(tick) - float(self._prev_tick), 0.0)
        else:
            valid = False
            delta_raw = np.zeros(C_RAW, dtype=np.float32)
            dt = 0.0

        # base static block: active cols standardized + clipped
        b = (cur_raw[self._base_cols] - self._base_means) / self._base_stds
        b = np.clip(b, np.float32(-5.0), np.float32(5.0)).astype(np.float32, copy=False)

        # delta block: standardized diff when valid, else 0; then has_prev (no clip)
        if valid:
            dz = (delta_raw[self._delta_cols] - self._delta_means) / self._delta_stds
            dz = np.clip(dz, np.float32(-5.0), np.float32(5.0)).astype(np.float32, copy=False)
        else:
            dz = np.zeros(len(self._delta_cols), dtype=np.float32)
        hp_raw = np.float32(1.0 if valid else 0.0)
        hp_col = np.asarray([(hp_raw - self._hp_mean) / self._hp_std], dtype=np.float32)

        # time block: frame / dt raw shape, standardized + clipped
        tk = float(tick)
        t_raw = np.asarray([
            np.float32(np.clip(tk / 30000.0, 0.0, 2.0)),
            np.float32(np.log1p(max(tk, 0.0)) / 10.0),
            np.float32(np.log1p(dt) / 5.0),
            np.float32(np.clip(dt / 100.0, 0.0, 3.0)),
        ], dtype=np.float32)
        tz = (t_raw - self._time_means) / self._time_stds
        tz = np.clip(tz, np.float32(-5.0), np.float32(5.0)).astype(np.float32, copy=False)

        vec = np.concatenate([b, dz, hp_col, tz]).astype(np.float32, copy=False)
        if vec.shape != (self._input_dim,):
            raise FeatureAdapterError("bad_output_dim")
        if not np.isfinite(vec).all():
            raise FeatureAdapterError("non_finite_feature")

        # state advance (only for genuinely new frames)
        self._prev_key = key
        self._prev_raw = cur_raw
        self._prev_tick = tick
        meta = {
            "status": "ok",
            "feature_version": self.feature_version,
            "obs_frame": tick,
            "prev_valid": bool(valid),
            "dt": float(dt),
        }
        return vec, meta

    def step(self, observe, frame=None, game_key=None):
        """Compute vector for one observe payload; duplicate same-frame calls are idempotent."""
        with self._lock:
            # cheap structural pre-check before key/tick
            validate_observe(observe)
            tick = _obs_tick(observe, frame)
            key = _obs_key(observe, game_key)
            if (self._last_key == key and self._last_tick == tick
                    and self._last_vec is not None):
                return self._last_vec.copy(), dict(self._last_meta or {})
            vec, meta = self._compute(observe, frame, key)
            self._last_key = key
            self._last_tick = tick
            self._last_vec = vec
            self._last_meta = meta
            return vec.copy(), dict(meta)

    def vector_for_observe(self, observe, frame=None, game_key=None):
        """Convenience: returns just the 609-d float32 vector (or raises)."""
        vec, _ = self.step(observe, frame=frame, game_key=game_key)
        return vec


def default_spec_path(weights_dir=None):
    if weights_dir is None:
        weights_dir = os.environ.get(
            "B11_POLICY_PRIOR_WEIGHTS_DIR",
            os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                          "..", "..", "policy_prior_weights")),
        )
    return os.path.join(weights_dir, "adapter_spec.json")
