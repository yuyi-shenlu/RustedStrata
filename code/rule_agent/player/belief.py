# -*- coding: utf-8 -*-
"""对手模型（Opponent / Belief Layer）。

只使用 `GET /v1/observe` 的可见情报（visibleEnemies），不读全图/对手队列：
  - 每个兵种/建筑记录“最后可见数量”，按半衰期衰减（默认 25s），超时裁剪；
  - 记录敌方基地/工厂/矿/进攻兵团的最后已知位置（带时间戳，可被侦察更新）；
  - 输出对手空中威胁、重甲威胁、经济估计、科技等级、可压点，供机制层反制与战略层时机判断。

2026-12-22 人类定调：意识问题 = 缺对手模型。侦察/视野看到的东西必须写进这里并进入决策，
而不是只存在两个坐标字段或直接丢弃。
"""
from __future__ import annotations

from collections import Counter


class EnemyBelief:
    def __init__(self, mech=None, halflife=25.0, ttl=90.0, min_count=0.35, fresh=30.0):
        self.mech = mech
        self.halflife = float(halflife)
        self.ttl = float(ttl)
        self.min_count = float(min_count)
        self.fresh = float(fresh)   # 情报时效：超过该秒数没再看到该类目标，则“0 计数”不再被当作虚弱证据
        self.t = None
        self.units = {}          # type -> {"count": decayed estimate, "obs": last observed n, "last_seen": t}
        self.buildings = {}      # type -> {"count": ..., "last_seen": t}
        self.cc_pos = None       # (x, y, t)
        self.base_guess = None   # (x, y, t)
        self.factories = {}      # type -> (x, y, t)
        self.extractors = {}     # type -> (x, y, t)
        self.army_pos = None     # (x, y, t, n)
        self.last_visible_army = []  # last frame's visible enemy military units (not remembered)
        # 「曾观测到」证据标志：0 计数既可能是真没有，也可能只是没探到；战略层不能把“没看见”当成“没有”
        self.cc_seen_ever = False
        self.fac_seen_ever = False
        self.ext_seen_ever = False
        self.unit_seen_ever = False
        self.cc_last_t = None
        self.fac_last_t = None
        self.ext_last_t = None
        self.army_last_t = None

    def _decay(self, last_t, now):
        if last_t is None or now is None:
            return 1.0
        dt = max(0.0, float(now) - float(last_t))
        return 0.5 ** (dt / self.halflife) if self.halflife > 0 else 0.0

    def _roles(self, t):
        return self.mech.roles(t) if self.mech is not None else set()

    def update(self, t, enemies, own=None):
        """每个决策周期调用一次：写入/衰减当前可见敌人（enemies 为可见列表，非全图）。"""
        now = float(t or 0.0)
        self.t = now
        enemies = list(enemies or [])
        obs_units = Counter()
        obs_bld = Counter()
        army_xy = []
        saw_cc = saw_fac = saw_ext = saw_unit = False
        if enemies:
            saw_unit = True
        for e in enemies:
            et = str(e.get("type") or "")
            if not et:
                continue
            roles = self._roles(et)
            is_bld = ("building" in roles) or bool(e.get("bld"))
            x, y = e.get("x"), e.get("y")
            if is_bld:
                obs_bld[et] += 1
                if "cc" in roles:
                    saw_cc = True
                elif "factory" in roles:
                    saw_fac = True
                elif "extractor" in roles:
                    saw_ext = True
                if x is not None and y is not None:
                    if "cc" in roles:
                        self.cc_pos = (float(x), float(y), now)
                        self.base_guess = (float(x), float(y), now)
                    elif "factory" in roles:
                        self.factories[et] = (float(x), float(y), now)
                        if self.base_guess is None or now - self.factories[et][2] < 0:
                            self.base_guess = (float(x), float(y), now)
                    elif "extractor" in roles:
                        self.extractors[et] = (float(x), float(y), now)
            else:
                obs_units[et] += 1
                if roles & {"ground", "air", "naval"} and roles & {"anti_ground", "anti_air", "anti_armor", "cheap"}:
                    if x is not None and y is not None:
                        army_xy.append((float(x), float(y)))
                if x is not None and y is not None and ("cc" in roles):
                    self.cc_pos = (float(x), float(y), now)

        self.cc_seen_ever = self.cc_seen_ever or saw_cc
        if saw_cc:
            self.cc_last_t = now
        if saw_fac:
            self.fac_last_t = now
        if saw_ext:
            self.ext_last_t = now
        if saw_unit:
            self.army_last_t = now
        self.fac_seen_ever = self.fac_seen_ever or saw_fac
        self.ext_seen_ever = self.ext_seen_ever or saw_ext
        self.unit_seen_ever = self.unit_seen_ever or saw_unit

        # 1) 衰减旧估计后再与当前可见数量取大（看到 1 个不代表只有 1 个）
        for store, obs in ((self.units, obs_units), (self.buildings, obs_bld)):
            for k in list(store):
                rec = store[k]
                rec["count"] = rec["count"] * self._decay(rec.get("last_seen"), now)
            for k, n in obs.items():
                rec = store.setdefault(k, {"count": 0.0, "obs": 0, "last_seen": now})
                rec["count"] = max(float(n), rec["count"])
                rec["obs"] = int(n)
                rec["last_seen"] = now
            for k in list(store):
                rec = store[k]
                if rec["count"] < self.min_count or (now - rec.get("last_seen", now)) > self.ttl:
                    store.pop(k, None)

        # 2) 位置记忆过期清理（cc 保留更久，作为压基地坐标）
        for store, ttl in ((self.factories, 150.0), (self.extractors, 150.0)):
            for k in list(store):
                if now - store[k][2] > ttl:
                    store.pop(k, None)
        if self.cc_pos is not None and now - self.cc_pos[2] > 300.0:
            self.cc_pos = None
        if self.base_guess is not None and now - self.base_guess[2] > 300.0:
            self.base_guess = None
        if army_xy:
            n = len(army_xy)
            self.army_pos = (sum(p[0] for p in army_xy) / n, sum(p[1] for p in army_xy) / n, now, n)
        # 保留当前帧可见敌人列表，供调用方复用（避免重复解析）
        self.last_visible_army = enemies

    # ---------------- 输出给机制/战略层 ----------------
    def counts(self, include_buildings=False):
        src = dict(self.units)
        if include_buildings:
            for k, v in self.buildings.items():
                src[k] = {"count": max(src.get(k, {}).get("count", 0.0), v["count"])}
        return {k: float(v.get("count") or 0.0) for k, v in src.items()}

    def enemy_air(self):
        if self.mech is None:
            return 0.0
        return self.mech.enemy_air_threat(self.counts(include_buildings=False))

    def enemy_heavy(self):
        if self.mech is None:
            return 0.0
        return self.mech.enemy_heavy_threat(self.counts(include_buildings=False))

    def extractor_count(self):
        total = 0.0
        for k, v in self.buildings.items():
            if self.mech is not None:
                if "extractor" in self.mech.roles(k):
                    total += float(v.get("count") or 0.0)
            elif "extractor" in k.lower():
                total += float(v.get("count") or 0.0)
        return total

    def factory_count(self):
        total = 0.0
        for k, v in self.buildings.items():
            if self.mech is not None:
                if "factory" in self.mech.roles(k):
                    total += float(v.get("count") or 0.0)
            elif "factory" in k.lower():
                total += float(v.get("count") or 0.0)
        return total

    def enemy_tech_level(self):
        lvl = 1
        if self.mech is None:
            return lvl
        for store in (self.units, self.buildings):
            for k in store:
                if "mechFactoryT2" in k or "airFactory" in k or "experimental" in k.lower():
                    lvl = max(lvl, 2)
                if "T3" in k or "t3" in k:
                    lvl = max(lvl, 3)
        return lvl

    def enemy_income_estimate(self, base_income=18.0, per_extractor=8.0):
        return base_income + per_extractor * self.extractor_count()

    def push_point(self, own_base=None):
        """进攻推进点：优先最近看到的敌方 CC，其次基地/厂区记忆，最后矿。"""
        if self.cc_pos is not None:
            return self.cc_pos[0], self.cc_pos[1]
        if self.factories:
            best = max(self.factories.values(), key=lambda p: p[2])
            return best[0], best[1]
        if self.base_guess is not None:
            return self.base_guess[0], self.base_guess[1]
        if self.extractors:
            best = max(self.extractors.values(), key=lambda p: p[2])
            return best[0], best[1]
        return None

    def _fresh(self, ts):
        return ts is not None and self.t is not None and (self.t - ts) <= self.fresh

    def summary(self):
        return {
            "air": round(self.enemy_air(), 1),
            "heavy": round(self.enemy_heavy(), 1),
            "extractors": round(self.extractor_count(), 1),
            "factories": round(self.factory_count(), 1),
            "tech": self.enemy_tech_level(),
            "cc_seen": bool(self.cc_pos),
            "fac_known": self._fresh(self.fac_last_t),
            "ext_known": self._fresh(self.ext_last_t),
            "army_known": self._fresh(self.army_last_t),
            "fac_seen_ever": self.fac_seen_ever, "ext_seen_ever": self.ext_seen_ever,
            "known_unit_types": len(self.units),
        }
