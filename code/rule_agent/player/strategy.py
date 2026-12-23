# -*- coding: utf-8 -*-
"""战略意图层（Strategy Layer / L6）—— 显式分层状态机 v2（2026-12-23）。

按 game-ai skill 的分层原则：感知（awareness/belief 只写一次事实）→ 决策（本文件：状态 +
进入/退出条件）→ 执行（rule_agent 的动作脚本）。本层不读快照、不提交指令，只输出一个
StrategyDecision 给下层做意图排序与开关。

状态：OPENING / EXPAND / CONSERVE / ATTACK / DEFEND / TECHSWITCH / ENDGAME。
每个状态在 STRATEGY_SPECS 里有显式的：
  - priority：高到低匹配进入条件（DEFEND 为紧急立即切换）
  - enter(ctx)：进入条件（纯函数，可单测）
  - 退出/驻留：切换需候选状态持续 `confirm` 秒且当前状态驻留 `min_dwell` 秒（滞回，防抖动）
  - ttl：状态最长驻留时限；超时且愿景已变时允许立即重评估（跳过 confirm），避免卡死
    （OPENING 由时间条件自然约束，ttl=0 不启用）
  - value gate：来自 value_head 的 p_win 低于阈值时，禁止从 EXPAND 进入 ATTACK（不送兵），
    高兵力（>=10）时不受限；p_win 缺失时退回旧规则行为。
其余字段（priority_offsets / allow_build / allow_upgrade / gap_factor / prefer_roles /
hold / push / target_bias / budget）沿用上一版，保证行为与旧接口兼容。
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

VALUE_ATTACK_MIN = 0.35  # p_win 低于此值时不在均势兵力(6~9)下进入 ATTACK
VALUE_ATTACK_FREE_ARMY = 10  # 兵力 >= 此值时忽略 p_win 闸门（避免大优浪战被误拦）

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


def _g(c, k, d=0.0):
    v = c.get(k)
    try:
        return float(v) if v is not None else d
    except Exception:
        return d


# ---------------- 各状态进入条件（纯函数） ----------------
def _enter_opening(c):
    return _g(c, "t") < 150.0 and (int(_g(c, "factories")) == 0 or int(_g(c, "army_n")) < 2)


def _enter_defend(c):
    return bool(c.get("base_threat"))


def _enter_techswitch(c):
    t = _g(c, "t")
    return t >= 150.0 and ((_g(c, "enemy_air") >= 1.0 and int(_g(c, "aa_units")) == 0) or
                           (_g(c, "enemy_heavy") >= 4.0 and int(_g(c, "anti_armor_units")) < 2))


def _enter_endgame(c):
    army = int(_g(c, "army_n"))
    if army < 10:
        return False
    ext_known = bool(c.get("enemy_ext_known"))
    fac_known = bool(c.get("enemy_fac_known"))
    army_known = bool(c.get("enemy_army_known"))
    return ((ext_known and _g(c, "enemy_extractors") <= 1.0) or
            (bool(c.get("enemy_cc_seen")) and int(_g(c, "enemy_visible_army")) <= 2) or
            (_g(c, "t") >= 240.0 and fac_known and _g(c, "enemy_factories") == 0.0 and
             army_known and int(_g(c, "enemy_visible_army")) <= 1))


def _enter_conserve(c):
    return _g(c, "t") >= 180.0 and int(_g(c, "army_n")) <= 3 and _g(c, "funds") >= 1200.0


def _value_attack_ok(c):
    """value_head 闸门：p_win 缺失=True（旧行为）；高兵力自由；否则需 >= VALUE_ATTACK_MIN。"""
    if int(_g(c, "army_n")) >= VALUE_ATTACK_FREE_ARMY:
        return True
    p = c.get("p_win")
    if p is None:
        return True
    try:
        return float(p) >= VALUE_ATTACK_MIN
    except Exception:
        return True


def _enter_attack(c):
    if not _value_attack_ok(c):
        return False
    army = int(_g(c, "army_n"))
    if army >= 8:
        return True
    fac_known = bool(c.get("enemy_fac_known"))
    army_known = bool(c.get("enemy_army_known"))
    return army >= 6 and ((fac_known and _g(c, "enemy_factories") <= 1.0) or
                          (army_known and int(_g(c, "enemy_visible_army")) <= 2))


def _enter_expand(c):
    return True


def _note_opening(c):
    return "t=%.0f fac=%d army=%d" % (_g(c, "t"), int(_g(c, "factories")), int(_g(c, "army_n")))


def _note_defend(c):
    return "base_threat=%d" % int(_g(c, "base_threat_n"))


def _note_techswitch(c):
    return "air=%.1f aa=%d heavy=%.1f anti_armor=%d" % (
        _g(c, "enemy_air"), int(_g(c, "aa_units")), _g(c, "enemy_heavy"), int(_g(c, "anti_armor_units")))


def _note_endgame(c):
    return "army=%d enemy_ext=%.1f(known=%d) enemy_fac=%.1f(known=%d) field=%d" % (
        int(_g(c, "army_n")), _g(c, "enemy_extractors"), int(bool(c.get("enemy_ext_known"))),
        _g(c, "enemy_factories"), int(bool(c.get("enemy_fac_known"))), int(_g(c, "enemy_visible_army")))


def _note_conserve(c):
    return "army=%d funds=%.0f" % (int(_g(c, "army_n")), _g(c, "funds"))


def _note_attack(c):
    s = "army=%d enemy_fac=%.1f(known=%d) field=%d" % (
        int(_g(c, "army_n")), _g(c, "enemy_factories"), int(bool(c.get("enemy_fac_known"))),
        int(_g(c, "enemy_visible_army")))
    if c.get("p_win") is not None:
        s += " p_win=%.2f" % _g(c, "p_win")
    return s


def _note_expand(c):
    return "t=%.0f army=%d fac=%d ext=%d funds=%.0f" % (
        _g(c, "t"), int(_g(c, "army_n")), int(_g(c, "factories")), int(_g(c, "extractors")), _g(c, "funds"))


@dataclass(frozen=True)
class StateSpec:
    state: str
    priority: int
    enter: object
    describe: object
    ttl: float = 0.0          # 0 = 不设时限
    urgent: bool = False      # True = 进入条件满足立即切换，不等 confirm/min_dwell
    confirm: float = None     # None = 用全局 confirm
    min_dwell: float = None   # None = 用全局 min_dwell


# 优先级：OPENING(100) > DEFEND(90) > TECHSWITCH(70) > ENDGAME(60) > CONSERVE(50) > ATTACK(40) > EXPAND(10)
STRATEGY_SPECS = (
    StateSpec(OPENING, 100, _enter_opening, _note_opening, ttl=0.0, urgent=True),
    StateSpec(DEFEND, 90, _enter_defend, _note_defend, ttl=30.0, urgent=True, min_dwell=6.0),
    StateSpec(TECHSWITCH, 70, _enter_techswitch, _note_techswitch, ttl=45.0),
    StateSpec(ENDGAME, 60, _enter_endgame, _note_endgame, ttl=120.0),
    StateSpec(CONSERVE, 50, _enter_conserve, _note_conserve, ttl=40.0),
    StateSpec(ATTACK, 40, _enter_attack, _note_attack, ttl=60.0),
    StateSpec(EXPAND, 10, _enter_expand, _note_expand, ttl=90.0),
)
SPEC_BY_STATE = {s.state: s for s in STRATEGY_SPECS}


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
    ttl_left: float = 20.0

    def offset(self, intent):
        return float(self.priority_offsets.get(intent, 0.0))

    def to_dict(self):
        return {"state": self.state, "since": round(self.since, 1), "goal": self.goal,
                "note": self.note, "hold": self.hold, "push": self.push,
                "target_bias": self.target_bias, "gap_factor": self.gap_factor,
                "budget": self.budget, "ttl_left": round(self.ttl_left, 1)}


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
        self.transitions = []  # [(t, from, to, reason)] 最多 50 条，供评估 TTL/紧急转移

    def _enter(self, state, t, note="", reason="initial"):
        if state != self.state:
            prev = self.state
            self.state = state
            self.since = t
            self._pending = None
            self._pending_since = None
            self.history.append((round(t, 1), state))
            if len(self.history) > 20:
                self.history = self.history[-20:]
            self.transitions.append((round(t, 1), prev, state, reason))
            if len(self.transitions) > 50:
                self.transitions = self.transitions[-50:]
        self._last_note = note

    def _desired(self, c):
        for spec in STRATEGY_SPECS:
            try:
                if spec.enter(c):
                    return spec.state, spec.describe(c)
            except Exception:
                continue
        return EXPAND, "fallback"

    def update(self, ctx):
        t = float(ctx.get("t") or 0.0)
        desired, note = self._desired(ctx)
        if self.state is None:
            self._enter(desired, t, note, "initial")
        elif desired != self.state:
            sp = SPEC_BY_STATE[desired]
            cur_spec = SPEC_BY_STATE.get(self.state)
            age = t - self.since
            expired = bool(cur_spec is not None and cur_spec.ttl > 0 and age >= cur_spec.ttl)
            confirm = self.confirm if sp.confirm is None else sp.confirm
            min_dwell = self.min_dwell if sp.min_dwell is None else sp.min_dwell
            if sp.urgent:
                self._enter(desired, t, note, "urgent")
            elif expired:
                # TTL 到期：愿景确已改变，跳过 confirm 直接重评估
                self._enter(desired, t, note, "ttl_expired")
            else:
                if self._pending != desired:
                    self._pending = desired
                    self._pending_since = t
                if (t - (self._pending_since if self._pending_since is not None else t) >= confirm and
                        age >= min_dwell):
                    self._enter(desired, t, note, "confirm")
        else:
            self._pending = None
            self._pending_since = None
            self._last_note = note

        st = self.state
        spec = SPEC_BY_STATE.get(st)
        ttl = float(spec.ttl) if spec is not None else 0.0
        ttl_left = max(0.0, ttl - (t - self.since)) if ttl > 0 else float("inf")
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
        # 闲钱转化（反攒钱）：资金≥1500 且存在未排满的生产建筑/基地时，把 生产 意图提到最前
        offsets = dict(PRIORITY_OFFSETS.get(st, {}))
        idle_fac = int(ctx.get("idle_factories") or 0)
        if funds >= 1500.0 and idle_fac > 0:
            offsets["生产"] = min(float(offsets.get("生产", 0.0)), -8.0)
        note_out = getattr(self, "_last_note", "")
        # 记录 value gate 拦截（否则 ATTACK 被闸门拦下时表面看只是 EXPAND，无解释）
        if desired == EXPAND and _enter_attack(dict(ctx, p_win=None)) and not _value_attack_ok(ctx) \
                and ctx.get("p_win") is not None:
            note_out = (note_out + " | value_gate: p_win=%.2f<%.2f army=%d" % (
                float(ctx.get("p_win") or 0.0), VALUE_ATTACK_MIN, army))
        return StrategyDecision(
            state=st, since=self.since, goal=GOALS.get(st, ""),
            priority_offsets=offsets,
            allow_build=allow_build, allow_upgrade=allow_upgrade,
            gap_factor=gap_factor, prefer_roles=prefer_roles,
            hold=hold, push=push, target_bias=target_bias,
            budget=BUDGETS.get(st, {}), note=note_out,
            ttl=(ttl if ttl > 0 else 0.0), ttl_left=(ttl_left if ttl > 0 else 0.0),
        )
