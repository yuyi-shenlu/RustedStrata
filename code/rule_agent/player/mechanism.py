# -*- coding: utf-8 -*-
"""机制事实库（Mechanism Layer / L1）。

数据来自 `mechanism_facts.json`（由 `gen_mechanism_facts.py` 从游戏 pedia 导出，可复现）：
单位造价/科技/血量/攻击属性/角色标签、生产者→可造单位、升级前置链。

定位（2026-12-22 人类定调）：
  - 机制是确定性事实，不靠 kNN 从 10 局样本“猜”；
  - 本层只回答：这个单位/建筑现在合不合法、谁能造、被什么克制、该补什么反制；
  - 选兵/建造/升级的“分布”仍由 kNN/决策树采样决定，本层只做候选约束与反制插入；
  - 任何未知单位/缺失事实一律 fail-open（不阻断原逻辑），不改变既有可用性。
"""
from __future__ import annotations

import json
from pathlib import Path

EXTRACTOR_BASES = ("extractorT3", "extractorT2", "extractorT1")


class MechanismDB:
    def __init__(self, path):
        self.path = str(path)
        d = json.load(open(path, encoding="utf-8"))
        self.schema_version = d.get("schema_version") or "mechanism-v0"
        self.source = d.get("source") or ""
        self.units = d.get("units") or {}
        self._norm_cache = {}

    # ---------------- 基础查询 ----------------
    def norm(self, t):
        """把运行期类型名归一到 pedia 名称；未知类型原样返回。

        观察里 extractor 升级后的变体可能带后缀（extractorT3_reinforced 等），
        与 rule_agent.feat_type 同口径归回基础矿；其它类型先精确匹配 pedia。
        """
        if not t:
            return ""
        tl = str(t)
        hit = self._norm_cache.get(tl)
        if hit is not None:
            return hit
        out = tl
        if tl not in self.units:
            for base in EXTRACTOR_BASES:
                if tl.startswith(base) and tl != base:
                    out = base
                    break
            else:
                # 常见运行期别名/大小写差异
                low = tl.lower()
                for name in self.units:
                    if name.lower() == low:
                        out = name
                        break
        self._norm_cache[tl] = out
        return out

    def record(self, t):
        if not t:
            return None
        return self.units.get(self.norm(t))

    def known(self, t):
        return self.record(t) is not None

    def roles(self, t):
        r = self.record(t)
        return set(r.get("roles") or []) if r else set()

    def has_role(self, t, role):
        return role in self.roles(t)

    def price(self, t):
        r = self.record(t)
        return float(r.get("price") or 0.0) if r else None

    def tech(self, t):
        r = self.record(t)
        return r.get("tech") if r else None

    def atk(self, t):
        r = self.record(t)
        return dict(r.get("atk") or {}) if r else {}

    def builds_of(self, producer):
        r = self.record(producer)
        return list(r.get("builds") or []) if r else []

    # ---------------- 合法性与前置 ----------------
    def _own_complete_types(self, own):
        types = set()
        for u in own or []:
            if u.get("complete", 1) < 1:
                continue
            types.add(self.norm(u.get("type")))
        return types

    def can_produce_now(self, unit, own):
        """当前己方是否有完整工厂/基地能产该单位（事实层可用性）。

        返回 None 表示事实库无记录、交回原逻辑（fail-open）。
        """
        rec = self.record(unit)
        if rec is None or rec.get("building") or rec.get("builder"):
            return None
        prods = set(rec.get("produced_by") or [])
        if not prods:
            return None
        for p in prods:
            if self.has_role(p, "factory") or self.has_role(p, "cc"):
                if p in self._own_complete_types(own):
                    return True
        # 生产者的生产者（例如 mechEngineer）不当作常规产兵建筑
        return False

    def can_build_now(self, btype, own):
        """当前是否有己方建造者能造该建筑（只做粗粒度事实检查，具体合法性仍看菜单）。"""
        rec = self.record(btype)
        if rec is None or not rec.get("building"):
            return None
        builders = set(rec.get("produced_by") or [])
        if not builders:
            return False  # 只能由升级得到的建筑（如 c_turret_t2_flame）
        own_types = self._own_complete_types(own)
        for b in builders:
            if self.has_role(b, "builder") and b in own_types:
                return True
        return False

    def can_upgrade_now(self, target, own):
        """升级前置：己方必须已有可升级的基础建筑；未知/非升级目标 fail-open。"""
        rec = self.record(target)
        if rec is None:
            return None
        bases = set(rec.get("upgrade_from") or [])
        if not bases:
            return None
        own_types = self._own_complete_types(own)
        # 基础建筑可能已完成升级而被同名替换：只要 base 存在即可
        return any(b in own_types for b in bases)

    def has_upgrade_base(self, base_type, target, own=None):
        """给已定位到的具体建筑用：该建筑类型是否允许升级到 target。"""
        rec = self.record(target)
        if rec is None:
            return None
        bases = set(rec.get("upgrade_from") or [])
        if not bases:
            return None
        return self.norm(base_type) in bases

    # ---------------- 威胁 / 反制 ----------------
    def anti_air_coverage(self, own):
        """己方对空覆盖：完整军队/防空塔（不含 scout/cc 的弱对空）。"""
        n = 0
        dps = 0.0
        for u in own or []:
            if u.get("complete", 1) < 1:
                continue
            t = self.norm(u.get("type"))
            if "anti_air" not in self.roles(t):
                continue
            if "scout" in self.roles(t) or "cc" in self.roles(t):
                continue
            n += 1
            dps += float(self.atk(t).get("dps") or 0.0)
        return {"units": n, "dps": round(dps, 1), "ok": n > 0}

    def army_air_units(self, own):
        n = 0
        for u in own or []:
            if u.get("complete", 1) < 1:
                continue
            if "air_combat" in self.roles(u.get("type")):
                n += 1
        return n

    def enemy_air_threat(self, enemy_counts):
        """敌方可威胁我方的空中作战单位数（belief 的衰减计数）。"""
        total = 0.0
        for t, c in (enemy_counts or {}).items():
            if "air_combat" in self.roles(t):
                total += float(c or 0.0)
        return total

    def enemy_heavy_threat(self, enemy_counts):
        total = 0.0
        for t, c in (enemy_counts or {}).items():
            if "heavy" in self.roles(t) and ("anti_ground" in self.roles(t) or "anti_armor" in self.roles(t)):
                total += float(c or 0.0)
        return total

    def own_counters(self, own, roles_needed, funds=None):
        """己方现有工厂能造、具备指定角色的候选单位（按可负担/价格排序）。"""
        need = set(roles_needed or [])
        if not need:
            return []
        cands = {}
        for ptype in self._own_complete_types(own):
            if not (self.has_role(ptype, "factory") or self.has_role(ptype, "cc")):
                continue
            for u in self.builds_of(ptype):
                rec = self.record(u)
                if rec is None or rec.get("building") or rec.get("builder"):
                    continue
                if not (need & set(rec.get("roles") or [])):
                    continue
                if "scout" in (rec.get("roles") or []):
                    continue  # 侦察兵带弱对空（20dps），不算反制兵种
                cost = float(rec.get("price") or 0.0)
                if funds is not None and cost > float(funds):
                    continue
                prev = cands.get(u)
                if prev is None or cost < prev[0]:
                    cands[u] = (cost, ptype)
        return [u for u, _ in sorted(cands.items(), key=lambda kv: kv[1][0])]

    def aa_candidates(self, own, funds=None):
        return self.own_counters(own, {"anti_air"}, funds=funds)

    def air_factory_units(self, own, funds=None, preferred=None):
        """己方有完整空军厂时，按（神鹿偏好优先、价格从低到高）给出可造空军。"""
        own_types = self._own_complete_types(own)
        if "airFactory" not in own_types:
            return []
        cands = []
        for u in self.builds_of("airFactory"):
            rec = self.record(u)
            if rec is None or rec.get("building") or rec.get("builder"):
                continue
            if "air" not in (rec.get("roles") or []):
                continue
            cost = float(rec.get("price") or 0.0)
            if funds is not None and cost > float(funds):
                continue
            pref_rank = 0 if (preferred and u in preferred) else 1
            cands.append((pref_rank, cost, u))
        cands.sort()
        return [u for _, _, u in cands]

    def aa_building_candidates(self, own, funds=None):
        """有 builder 且买得起时，可补的防空塔建筑（按价格）。"""
        own_types = self._own_complete_types(own)
        if "builder" not in own_types:
            return []
        out = []
        for name, rec in self.units.items():
            if not rec.get("building") or "anti_air" not in (rec.get("roles") or []):
                continue
            if not any(b == "builder" for b in (rec.get("produced_by") or [])):
                continue
            cost = float(rec.get("price") or 0.0)
            if funds is not None and cost > float(funds):
                continue
            out.append((cost, name))
        out.sort()
        return [n for _, n in out]
