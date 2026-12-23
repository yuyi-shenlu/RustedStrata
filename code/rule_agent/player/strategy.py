# -*- coding: utf-8 -*-
"""战略意图层（Strategy Layer / L6）。

显式 FSM：OPENING / EXPAND / CONSERVE / ATTACK / DEFEND / TECHSWITCH / ENDGAME。
每个状态带：
  - goal（当前 60s 目标，仅用于日志与解释）
  - priority_offsets（对 rule_agent “最久没做过优先”的意图排序加偏置，不替换 kNN 选项）
  - allow_build / allow_upgrade（危机状态下保兵优先，钱少时不乱盖）
  - gap_factor（溃兵时加快补兵，解决“240s 后兵 14→2、钱 1.5 万补不上”的产能节拍问题）
  - prefer_roles（TECHSWITCH → anti_air 等，交给机制层给候选）
  - hold / push（DEFEND 不远离基地；ENDGAME/ATTACK 主动压基地）
  - target_bias（进攻目标倾向，叠加到 kNN 目标类别分布上）

滞回：除进入 DEFEND 是紧急立即切换外，其余切换需候选状态持续 `confirm` 秒且当前状态已驻留
`min_dwell` 秒，避免镜像局/攻防边界反复抖动。
"""
from __future__ import annotations

from dataclasses import dataclass, field

OPENING = "OPENING"
EXPAND = "EXPAND"
CONSERVE = "CONSERVE"
ATTACK = "ATTACK"
DEFEND = "DEFEND"
TECHSWITCH = "TECHSWITCH"
ENDGAME = "ENDGAME"

GOALS = {
    OPENING: "开矿/开厂/首兵，建立经济与产能",
    EXPAND: "稳步扩张矿与产能，保持兵力不送兵",
    CONSERVE: "溃兵期：守住前线集结位，加速补兵，先攒够 6 兵",
    ATTACK: "主力成型：压前线/经济/基地，扩大优势",
    DEFEND: "基地受威胁：就地防守，不远离基地，优先补兵",
    TECHSWITCH: "对手出空军/重甲：切换反制兵种（防空/反甲），补齐覆盖",
    ENDGAME: "残局：对方经济/军队崩溃，持续压基地收尾",
}

PRIORITY_OFFSETS = {
    OPENING: {"建造": -2.0, "升级": -1.0, "生产": 0.0, "巡逻/守卫": 0.0, "维修/回收": 0.0,
              "微操": 1.0, "进攻": 2.0},
    EXPAND: {"建造": -1.0, "升级": -0.5, "生产": 0.0, "巡逻/守卫": 0.0, "微操": 0.0,
             "维修/回收": 0.0, "进攻": 1.5},
    CONSERVE: {"生产": -3.0, "维修/回收": -1.0, "微操": 0.0, "巡逻/守卫": 1.0,
               "建造": 3.0, "升级": 3.0, "进攻": 5.0},
    ATTACK: {"进攻": -3.0, "生产": 0.0, "微操": 0.0, "巡逻/守卫": 2.0, "维修/回收": 2.0,
             "建造": 4.0, "升级": 4.0},
    DEFEND: {"进攻": -3.0, "生产": -1.0, "维修/回收": 0.0, "微操": 0.0, "巡逻/守卫": 3.0,
             "建造": 5.0, "升级": 5.0},
    TECHSWITCH: {"生产": -3.0, "升级": -2.0, "建造": 0.0, "维修/回收": 0.0, "微操": 0.0,
                 "巡逻/守卫": 2.0, "进攻": 3.0},
    ENDGAME: {"进攻": -4.0, "生产": 0.0, "微操": 1.0, "维修/回收": 3.0, "巡逻/守卫": 3.0,
              "建造": 6.0, "升级": 6.0},
}

# 状态内 60 秒资源分配倾向（仅记录+调试/评估，不硬卡每笔花费）
BUDGETS = {
    OPENING: {"army": 0.35, "build": 0.45, "upgrade": 0.20},
    EXPAND: {"army": 0.45, "build": 0.30, "upgrade": 0.25},
    CONSERVE: {"army": 0.80, "build": 0.10, "upgrade": 0.10},
    ATTACK: {"army": 0.60, "build": 0.25, "upgrade": 0.15},
    DEFEND: {"army": 0.80, "build": 0.10, "upgrade": 0.10},
    TECHSWITCH: {"army": 0.70, "build": 0.15, "upgrade": 0.15},
    ENDGAME: {"army": 0.60, "build": 0.25, "upgrade": 0.15},
}


@dataclass
class StrategyDecision:
    state: str
    since: float
    goal: str
    priority_offsets: dict = field(default_factory=dict)
    allow_build: bool = True
    allow_upgrade: bool = True
    gap_factor: float = 1.0
    prefer_roles: tuple = ()
    hold: bool = False
    push: bool = False
    target_bias: str = ""
    budget: dict = field(default_factory=dict)
    note: str = ""
    ttl: float = 20.0

    def offset(self, intent):
        return float(self.priority_offsets.get(intent, 0.0))

    def to_dict(self):
        return {"state": self.state, "since": round(self.since, 1), "goal": self.goal,
                "note": self.note, "hold": self.hold, "push": self.push,
                "target_bias": self.target_bias, "gap_factor": self.gap_factor,
                "budget": self.budget}


class StrategyFSM:
    def __init__(self, min_dwell=8.0, confirm=6.0, reinforce=True):
        self.min_dwell = float(min_dwell)
        self.confirm = float(confirm)
        self.reinforce = bool(reinforce)
        self.state = None
        self.since = 0.0
        self._pending = None
        self._pending_since = None
        self.history = []  # [(t, state)] 仅保留最近 20 条，用于日志/诊断抖动

    def _enter(self, state, t, note=""):
        if state != self.state:
            self.state = state
            self.since = t
            self._pending = None
            self._pending_since = None
            self.history.append((round(t, 1), state))
            if len(self.history) > 20:
                self.history = self.history[-20:]
        self._last_note = note

    def _desired(self, c):
        t = float(c.get("t") or 0.0)
        funds = float(c.get("funds") or 0.0)
        army = int(c.get("army_n") or 0)
        factories = int(c.get("factories") or 0)
        extractors = int(c.get("extractors") or 0)
        enemy_air = float(c.get("enemy_air") or 0.0)
        enemy_heavy = float(c.get("enemy_heavy") or 0.0)
        enemy_ext = float(c.get("enemy_extractors") or 0.0)
        enemy_fac = float(c.get("enemy_factories") or 0.0)
        enemy_cc = bool(c.get("enemy_cc_seen"))
        enemy_field_army = int(c.get("enemy_visible_army") or 0)
        aa_units = int(c.get("aa_units") or 0)
        anti_armor = int(c.get("anti_armor_units") or 0)
        # 证据门：0 计数只有在“曾观测过该类目标”时才算对手虚弱，否则视为情报缺失（没探到≠没有）
        fac_known = bool(c.get("enemy_fac_known"))
        ext_known = bool(c.get("enemy_ext_known"))
        army_known = bool(c.get("enemy_army_known"))

        # 1) 开局：还没厂或还没兵的前 150 秒
        if t < 150.0 and (factories == 0 or army < 2):
            return OPENING, "t=%.0f fac=%d army=%d" % (t, factories, army)
        # 2) 基地受威胁（紧急，立即进入）
        if c.get("base_threat"):
            return DEFEND, "base_threat=%d" % int(c.get("base_threat_n") or 0)
        # 3) 转兵种：对手空军而己方 0 对空；或对手重甲成群而己方缺反甲
        if t >= 150.0 and ((enemy_air >= 1.0 and aa_units == 0) or
                           (enemy_heavy >= 4.0 and anti_armor < 2)):
            return TECHSWITCH, "air=%.1f aa=%d heavy=%.1f anti_armor=%d" % (enemy_air, aa_units, enemy_heavy, anti_armor)
        # 4) 残局：兵力优势且“有情报证据”证明对手经济/产能/兵力崩溃
        #    （未观测过敌方建筑/部队时 enemy_* 恒为 0，不能据此宣布残局——smoke36 曾因此在 t=170 误判 ENDGAME）
        if army >= 10 and ((ext_known and enemy_ext <= 1.0) or (enemy_cc and enemy_field_army <= 2) or
                           (t >= 240.0 and fac_known and enemy_fac == 0.0 and
                            army_known and enemy_field_army <= 1)):
            return ENDGAME, "army=%d enemy_ext=%.1f(known=%d) enemy_fac=%.1f(known=%d) field=%d" % (
                army, enemy_ext, int(ext_known), enemy_fac, int(fac_known), enemy_field_army)
        # 5) 溃兵期：兵少且有钱，先守集结位加速补兵
        if t >= 180.0 and army <= 3 and funds >= 1200.0:
            return CONSERVE, "army=%d funds=%.0f" % (army, funds)
        # 6) 进攻：主力 8+；或 6+ 且有情报证据显示对面产能弱/前线兵力少（情报缺失时宁可再等兵）
        if army >= 8 or (army >= 6 and ((fac_known and enemy_fac <= 1.0) or
                                        (army_known and enemy_field_army <= 2))):
            return ATTACK, "army=%d enemy_fac=%.1f(known=%d) field=%d" % (
                army, enemy_fac, int(fac_known), enemy_field_army)
        # 7) 扩张
        return EXPAND, "t=%.0f army=%d fac=%d ext=%d funds=%.0f" % (t, army, factories, extractors, funds)

    def update(self, ctx):
        t = float(ctx.get("t") or 0.0)
        desired, note = self._desired(ctx)
        if self.state is None:
            self._enter(desired, t, note)
        elif desired != self.state:
            if desired == DEFEND:
                self._enter(desired, t, note)
            else:
                if self._pending != desired:
                    self._pending = desired
                    self._pending_since = t
                if (t - (self._pending_since or t) >= self.confirm and
                        t - self.since >= self.min_dwell):
                    self._enter(desired, t, note)
        else:
            self._pending = None
            self._pending_since = None
            self._last_note = note

        st = self.state
        funds = float(ctx.get("funds") or 0.0)
        army = int(ctx.get("army_n") or 0)
        allow_build = not (st in (DEFEND, CONSERVE) and funds < 2000.0)
        allow_upgrade = not (st in (DEFEND, CONSERVE) and funds < 2000.0)
        gap_factor = 1.0
        prefer_roles = ()
        hold = st in (DEFEND, CONSERVE)
        push = st in (ATTACK, ENDGAME)
        target_bias = ""
        if st == TECHSWITCH:
            prefer_roles = ("anti_air",)
        if st in (ENDGAME, ATTACK):
            target_bias = "economy" if float(ctx.get("enemy_extractors") or 0.0) <= 2.0 else ""
        if st == DEFEND:
            target_bias = "defend"
        if self.reinforce and army <= 4 and st in (CONSERVE, DEFEND, TECHSWITCH):
            gap_factor = 0.5  # 溃兵/被压/转兵种期间把 8s 造兵间隔缩短到 4s（补兵速度）
        # 闲钱转化（反攒钱）：资金≥1500 且存在未排满的生产建筑/基地时，把 生产 意图提到最前；
        # 只在确实有闲置产能时生效（队列满时不浪费轮次），对应 smoke36 出现的 1.9万/4.7万 闲钱。
        offsets = dict(PRIORITY_OFFSETS.get(st, {}))
        idle_fac = int(ctx.get("idle_factories") or 0)
        if funds >= 1500.0 and idle_fac > 0:
            offsets["生产"] = min(float(offsets.get("生产", 0.0)), -8.0)
        return StrategyDecision(
            state=st, since=self.since, goal=GOALS.get(st, ""),
            priority_offsets=offsets,
            allow_build=allow_build, allow_upgrade=allow_upgrade,
            gap_factor=gap_factor, prefer_roles=prefer_roles,
            hold=hold, push=push, target_bias=target_bias,
            budget=BUDGETS.get(st, {}), note=getattr(self, "_last_note", ""),
        )
