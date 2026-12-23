# -*- coding: utf-8 -*-
"""离线单测：机制事实库 / 对手信念 / 战略状态机 / rule_agent 接入（不启动游戏）。"""
import json
import os
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
# 本地布局: <patch>/test_layers.py + <patch>/player + <patch>/test_stubs
# 服务器布局: /root/rw/rule_agent/tests/test_layers.py + /root/rw/rule_agent/player
ROOT = HERE if (HERE / "player" / "mechanism_facts.json").is_file() else HERE.parent
PLAYER = ROOT / "player"
if (HERE / "test_stubs" / "client.py").is_file():
    STUBS = HERE / "test_stubs"
elif (HERE / "client.py").is_file():
    STUBS = HERE
else:
    STUBS = None  # 服务器：用真实 agent-sdk 默认路径
os.environ.setdefault("RULE_AGENT_ROOT", str(ROOT))
if STUBS is not None:
    os.environ.setdefault("AGENT_SDK_PATH", str(STUBS))
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(PLAYER))

import mechanism  # noqa: E402
import belief  # noqa: E402
import strategy  # noqa: E402
import rule_agent  # noqa: E402


FACTS = PLAYER / "mechanism_facts.json"


def mk_mech():
    return mechanism.MechanismDB(FACTS)


def test_mechanism_facts():
    m = mk_mech()
    assert len(m.units) >= 150
    assert m.has_role("gunShip", "air_combat") and not m.has_role("gunShip", "anti_air")
    assert m.has_role("mechMissile", "anti_air")
    assert m.has_role("c_antiAirTurret", "anti_air")
    assert m.has_role("plasmaTank", "anti_armor")
    assert not m.has_role("mechGun", "anti_air")
    assert m.norm("extractorT3_reinforced_0") == "extractorT3"
    assert m.norm("extractorT3_reinforced") == "extractorT3_reinforced"  # pedia 精确单位名保留
    # 生产者 / 升级前置
    own_t1 = [{"type": "mechFactory", "complete": 1}]
    assert m.can_produce_now("mechGun", own_t1) is True
    assert m.can_produce_now("mechMinigun", own_t1) is False
    own_t2 = [{"type": "mechFactoryT2", "complete": 1}]
    assert m.can_produce_now("mechMinigun", own_t2) is True
    assert m.can_upgrade_now("extractorT2", [{"type": "extractorT1", "complete": 1}]) is True
    assert m.can_upgrade_now("extractorT2", [{"type": "mechFactory", "complete": 1}]) is False
    assert m.can_upgrade_now("mechFactoryT2", [{"type": "mechFactory", "complete": 1}]) is True
    # 只能升级得到的建筑不能直接 build
    assert m.can_build_now("c_turret_t2_flame", [{"type": "builder", "complete": 1}]) is False
    assert m.can_build_now("c_turret_t1", [{"type": "builder", "complete": 1}]) is True
    assert m.can_build_now("c_turret_t1", []) is False
    # 反制候选：T1 机甲厂对空可出 mechMissile
    assert "mechMissile" in m.aa_candidates(own_t1, funds=2000)
    assert "mechMissile" not in m.aa_candidates(own_t1, funds=100)
    # 空军厂可造
    own_air = [{"type": "airFactory", "complete": 1}]
    airs = m.air_factory_units(own_air, funds=3000,
                               preferred=("amphibiousJet", "gunShip", "heavyInterceptor"))
    assert "gunShip" in airs and "gunShip" in airs[:2]
    # 防空覆盖
    aa = m.anti_air_coverage([{"type": "mechMissile", "complete": 1}, {"type": "scout", "complete": 1}])
    assert aa["units"] == 1 and aa["dps"] > 0
    print("[PASS] mechanism facts")


def test_belief():
    m = mk_mech()
    b = belief.EnemyBelief(m, halflife=25.0, ttl=90.0)
    b.update(0.0, [{"type": "gunShip", "x": 1000, "y": 400}])
    assert b.enemy_air() == 1.0
    assert b.push_point() is None
    b.update(25.0, [])
    assert 0.4 < b.enemy_air() < 0.6
    b.update(80.0, [])
    assert b.enemy_air() == 0.0  # 过期裁剪
    b.update(100.0, [{"type": "commandCenter", "x": 1390, "y": 430},
                     {"type": "extractorT1", "x": 1300, "y": 430},
                     {"type": "mechFactory", "x": 1250, "y": 500}])
    assert b.cc_pos is not None and b.push_point() == (1390.0, 430.0)
    assert b.extractor_count() == 1.0
    assert b.factory_count() >= 1.0
    assert b.enemy_tech_level() == 1
    b.update(101.0, [{"type": "commandCenter", "x": 1390, "y": 430},
                     {"type": "mechFactoryT2", "x": 1250, "y": 500}])
    assert b.enemy_tech_level() >= 2
    # 情报证据标志：见过才算 known（0 计数不等于“没有”）
    assert b.summary().get("fac_known") is True and b.summary().get("ext_known") is True
    b2 = belief.EnemyBelief(m)
    b2.update(10.0, [])
    assert b2.summary().get("fac_known") is False and b2.summary().get("ext_known") is False \
        and b2.summary().get("army_known") is False
    b2.update(11.0, [{"type": "mechGun", "x": 1, "y": 2}])
    assert b2.summary().get("army_known") is True and b2.summary().get("fac_known") is False
    # 情报时效：30s 内没再看到也不再当“已知为空”
    b3 = belief.EnemyBelief(m)
    b3.update(0.0, [{"type": "extractorT1", "x": 1, "y": 2}])
    assert b3.summary().get("ext_known") is True
    b3.update(31.0, [])
    assert b3.summary().get("ext_known") is False and b3.summary().get("ext_seen_ever") is True
    print("[PASS] belief")


def test_strategy():
    mech = mk_mech()
    fsm = strategy.StrategyFSM()
    base = {"t": 30.0, "funds": 2000.0, "army_n": 1, "factories": 0, "extractors": 1,
            "enemy_air": 0.0, "enemy_heavy": 0.0, "enemy_extractors": 0.0, "enemy_factories": 0.0,
            "enemy_cc_seen": False, "enemy_visible_army": 0, "aa_units": 0, "aa_dps": 0.0,
            "anti_armor_units": 0, "base_threat": False, "base_threat_n": 0, "has_air_factory": False}
    st = fsm.update(dict(base))
    assert st.state == strategy.OPENING
    # 开局→中盘（需确认 6s + 驻留）
    c = dict(base, t=200.0, army_n=5, factories=3, extractors=4)
    st = fsm.update(c)
    assert st.state == strategy.OPENING  # 第一次只记 pending
    st = fsm.update(dict(c, t=207.0))
    assert st.state == strategy.EXPAND, st.state
    # 基地被压：立即进入 DEFEND
    st = fsm.update(dict(c, t=210.0, base_threat=True, base_threat_n=2, army_n=4))
    assert st.state == strategy.DEFEND and st.hold and not st.push
    assert st.gap_factor == 0.5  # 兵少时加快补兵
    # 解除威胁需确认后退出
    st = fsm.update(dict(c, t=212.0, base_threat=False, army_n=5))
    assert st.state == strategy.DEFEND
    st = fsm.update(dict(c, t=219.0, base_threat=False, army_n=5))
    assert st.state != strategy.DEFEND
    # 对手空军且己方无对空 → TECHSWITCH，偏置 anti_air，加强制补兵
    st = fsm.update(dict(c, t=230.0, army_n=5, enemy_air=1.0, aa_units=0))
    assert st.state == strategy.DEFEND or st.state == strategy.EXPAND  # 第二次确认窗口
    st = fsm.update(dict(c, t=237.0, army_n=5, enemy_air=1.0, aa_units=0))
    assert st.state == strategy.TECHSWITCH and "anti_air" in st.prefer_roles
    # 溃兵期：CONSERVE + gap_factor 0.5
    fsm2 = strategy.StrategyFSM()
    st2 = fsm2.update(dict(base, t=200.0, army_n=2, factories=3, extractors=3, funds=2500.0))
    assert st2.state == strategy.CONSERVE and st2.gap_factor == 0.5 and st2.hold
    # 残局
    fsm3 = strategy.StrategyFSM()
    st3 = fsm3.update(dict(base, t=300.0, army_n=11, factories=6, extractors=5,
                           enemy_extractors=0.0, enemy_cc_seen=True, enemy_visible_army=1))
    assert st3.state == strategy.ENDGAME and st3.push
    # 情报证据门：从未见过敌方建筑/部队时，enemy_* = 0 不得判残局；army=10 只能进 ATTACK
    fsm4 = strategy.StrategyFSM()
    c4 = dict(base, t=300.0, army_n=10, factories=5, extractors=4)
    st4 = fsm4.update(c4)
    assert st4.state == strategy.ATTACK, st4.state
    # 曾见过工厂且现在为 0 + 兵力优势 → 才可进残局
    fsm5 = strategy.StrategyFSM()
    c5 = dict(base, t=300.0, army_n=11, factories=5, extractors=4,
              enemy_fac_known=True, enemy_factories=0.0,
              enemy_ext_known=True, enemy_extractors=0.0, enemy_army_known=True, enemy_visible_army=0)
    st5 = fsm5.update(c5)
    assert st5.state == strategy.ENDGAME, st5.state
    # 闲钱转化：资金≥1500 且有闲置产能 → 生产意图置顶（offset<=-8）
    fsm6 = strategy.StrategyFSM()
    st6 = fsm6.update(dict(base, t=200.0, army_n=5, factories=3, extractors=3, funds=5000.0,
                           idle_factories=2))
    assert st6.offset("生产") <= -8.0, st6.offset("生产")
    st7 = fsm6.update(dict(base, t=210.0, army_n=5, factories=3, extractors=3, funds=5000.0,
                           idle_factories=0))
    assert st7.offset("生产") > -8.0
    print("[PASS] strategy")


class Reply:
    def __init__(self, data, status=200):
        self.data = data
        self.status = status


class FakeClient:
    def __init__(self, menus, epoch="e1"):
        self.menus = menus
        self.epoch = epoch
        self.submits = []

    def actions(self, uid):
        return Reply({"worldEpoch": self.epoch, "actions": self.menus.get(uid, [])})

    def prepare(self, route, body):
        return dict(body, _route=route)

    def submit(self, prepared):
        self.submits.append(prepared)
        return Reply({"requestId": prepared["requestId"], "result": "effect_confirmed"})


class FakeTree:
    def __init__(self, probs):
        self.probs = probs

    def predict_probs(self, x):
        return list(self.probs)

    def predict(self, x):
        return self.probs[0] if self.probs else ("?", 0.0)


def q_action(unit):
    return {"displayType": "queueUnit", "producedType": unit, "supported": True, "visible": True,
            "locked": False, "available": True, "actionId": "q_" + unit,
            "parameters": {"point": "none"}, "cost": 600}


def unit(uid, utype, x=1400, y=2550, complete=1, pid=1, hp=None, maxhp=None, queue=None):
    return {"id": uid, "type": utype, "playerId": pid, "x": x, "y": y,
            "hp": hp if hp is not None else 100, "maxHp": maxhp if maxhp is not None else 100,
            "complete": complete, "productionQueue": queue or [], "waypoints": []}


def mk_player(trees, menus, tmp):
    p = rule_agent.RulePlayer(FakeClient(menus), trees, {"mechGun": 600, "mechMissile": 900},
                              {}, Path(tmp), volcano_trees=trees)
    p.player_id, p.epoch, p.nonce = 1, "e1", "n1"
    p.pending, p.latest = {}, {}
    return p


def obs_of(units, enemies=None, credits=2000, t=200.0):
    return {"ownedUnits": units, "visibleEnemies": enemies or [], "visibleAllies": [],
            "resources": {"credits": credits}, "gameTimeMs": int(t * 1000)}


def decide(p, units, enemies=None, credits=2000, t=200.0, frame=12000):
    return p.decide(obs_of(units, enemies, credits, t),
                    {"map": "assets/maps/skirmish/Volcano (8p).tmx"}, {"width": 3000, "height": 3000},
                    int(t * 1000), frame)


def test_rule_player_mechanism():
    tmp = tempfile.mkdtemp(prefix="rule_test_")
    trees = {
        "intent_tree": FakeTree([("生产", 0.9), ("建造", 0.5)]),
        "choice_produce_tree": FakeTree([("mechMinigun", 0.6), ("mechGun", 0.4)]),
        "choice_build_tree": FakeTree([("extractorT1", 0.6)]),
        "choice_upgrade_tree": FakeTree([("extractorT2", 0.6)]),
        "attack_target_tree": FakeTree([("army", 0.6)]),
    }
    menus = {
        3: [q_action("mechGun"), q_action("mechMinigun"), q_action("mechMissile")],
        4: [q_action("gunShip"), q_action("amphibiousJet"), q_action("mechGun")],
    }
    own = [unit(1, "commandCenter"), unit(2, "builder"), unit(3, "mechFactory"),
           unit(5, "mechGun")]
    # 1) 无 T2 厂：mechMinigun 被机制层过滤，回落到 mechGun
    p = mk_player(trees, menus, tmp)
    rec = decide(p, own)
    assert rec.get("cmd") == "produce" and rec.get("choice") == "mechGun", rec
    assert rec.get("state") == strategy.CONSERVE, rec.get("state")
    assert rec.get("belief", {}).get("air") == 0

    # 2) 对手有空军且己方 0 对空：TECHSWITCH，机制层强制先出 mechMissile（对空）
    p2 = mk_player(trees, menus, tempfile.mkdtemp(prefix="rule_test_"))
    enemy_air = [unit(9, "gunShip", x=1400, y=400, pid=2, hp=200, maxhp=260)]
    rec2 = decide(p2, own, enemies=enemy_air, credits=2500, t=210.0)
    assert rec2.get("state") == strategy.TECHSWITCH, rec2
    assert rec2.get("choice") == "mechMissile" and rec2.get("cmd") == "produce", rec2

    # 3) 空军厂 0 空军：首调不加，8s 后机制层强制先出 1 架（无空中威胁→gunShip）
    p3 = mk_player(trees, menus, tempfile.mkdtemp(prefix="rule_test_"))
    own_air = own + [unit(4, "airFactory")]
    rec3a = decide(p3, own_air, credits=3000, t=200.0)
    assert rec3a.get("choice") == "mechGun", rec3a
    p3.last_cmd["produce"] = time.time() - 60.0
    rec3b = decide(p3, own_air, credits=3000, t=209.0, frame=12540)
    assert rec3b.get("choice") == "gunShip" and rec3b.get("cmd") == "produce", rec3b

    # 4) 机制层合法性：只能升级/前置不满足时不提交
    assert p3.try_build("c_turret_t2_flame", own, {"width": 3000, "height": 3000}, 13000, 130000)[0] is None
    assert p3.try_upgrade("mechFactoryT2", [unit(1, "commandCenter")], 13000, 130000)[0] is None

    # 5) 关闭开关时回到旧行为（不加载新层）
    os.environ["RULE_MECHANISM"] = "0"
    os.environ["RULE_BELIEF"] = "0"
    os.environ["RULE_STRATEGY"] = "0"
    try:
        p4 = mk_player(trees, menus, tempfile.mkdtemp(prefix="rule_test_"))
        assert p4.mech is None and p4.belief is None and p4.strategy is None
        rec4 = decide(p4, own)
        assert rec4.get("cmd") == "produce" and rec4.get("choice") in ("mechMinigun", "mechGun")
        assert "state" not in rec4
    finally:
        for k in ("RULE_MECHANISM", "RULE_BELIEF", "RULE_STRATEGY"):
            os.environ.pop(k, None)
    print("[PASS] rule_agent integration")


def test_rule_player_stress():
    """连续模拟 120 个决策周期（随时间变化的兵力/资金/敌情），确认不抛异常、状态与日志字段稳定。"""
    import random
    rng = random.Random(7)
    tmp = tempfile.mkdtemp(prefix="rule_stress_")
    trees = {
        "intent_tree": FakeTree([("生产", 0.8), ("建造", 0.6), ("进攻", 0.5), ("升级", 0.4), ("微操", 0.2)]),
        "choice_produce_tree": FakeTree([("mechGun", 0.55), ("mechMinigun", 0.25), ("plasmaTank", 0.1),
                                         ("gunShip", 0.1)]),
        "choice_build_tree": FakeTree([("extractorT1", 0.5), ("mechFactory", 0.4), ("c_turret_t1", 0.2),
                                       ("c_turret_t2_flame", 0.2), ("airFactory", 0.2)]),
        "choice_upgrade_tree": FakeTree([("extractorT2", 0.5), ("mechFactoryT2", 0.4), ("extractorT3", 0.3)]),
        "attack_target_tree": FakeTree([("army", 0.5), ("extractor", 0.3), ("factory", 0.2)]),
    }
    menus = {3: [q_action(u) for u in ("mechGun", "mechMinigun", "mechMissile", "plasmaTank")],
             4: [q_action(u) for u in ("gunShip", "amphibiousJet", "heavyInterceptor")],
             1: [q_action("builder"), q_action("scout")]}
    p = mk_player(trees, menus, tmp)
    own = [unit(1, "commandCenter"), unit(2, "builder"), unit(3, "mechFactory")]
    enemies = []
    last_state = None
    for i in range(120):
        t = 20.0 + i * 5.0
        if i % 6 == 0:
            own.append(unit(100 + i, rng.choice(["mechGun", "mechGun", "mechMinigun", "plasmaTank"]),
                            x=1400 + rng.randint(-200, 200), y=2550 + rng.randint(-200, 200)))
        if i == 30:
            own.append(unit(4, "airFactory"))
        if i == 50:
            own.append(unit(6, "mechFactoryT2"))
        if i > 40 and i % 4 == 0:
            own = own[:-1] if len(own) > 4 else own  # 模拟死亡
        if i in (25, 26, 27, 70):
            enemies = [unit(900 + i * 10 + k, rng.choice(["gunShip", "mechGun", "tank"]),
                            x=1450, y=2400, pid=2, hp=80, maxhp=150) for k in range(2)]
        elif i in (60, 61, 62):
            enemies = [unit(7000, "plasmaTank", x=1200, y=2500, pid=2, hp=100, maxhp=220)]
        else:
            enemies = []
        rec = decide(p, own, enemies=enemies, credits=1000 + (i % 7) * 800, t=t, frame=int(t * 60))
        assert "state" in rec and rec["state"] in (
            strategy.OPENING, strategy.EXPAND, strategy.CONSERVE, strategy.ATTACK,
            strategy.DEFEND, strategy.TECHSWITCH, strategy.ENDGAME), rec
        assert "belief" in rec
        if rec.get("cmd"):
            last_state = rec["state"]
    # 状态切换不应每 5 秒抖一次：历史条数远小于 120
    assert len(p.strategy.history) <= 24, len(p.strategy.history)
    print("[PASS] rule_agent stress (states=%d switches=%d)" % (1, len(p.strategy.history)))


def test_strategy_v2_gates():
    """v2 新增：TTL 到期强制重评估；value_head p_win 进攻闸门；转移原因记录。"""
    mech = mk_mech()
    base = {"t": 30.0, "funds": 2000.0, "army_n": 1, "factories": 0, "extractors": 1,
            "enemy_air": 0.0, "enemy_heavy": 0.0, "enemy_extractors": 0.0, "enemy_factories": 0.0}
    # value 闸门：army=8（不受自由兵力豁免），p_win 低 → 不进 ATTACK；p_win 高 → 进 ATTACK
    fsm = strategy.StrategyFSM()
    st = fsm.update(dict(base, t=200.0, army_n=8, factories=3, extractors=4, p_win=0.15))
    assert st.state == strategy.EXPAND, st.state
    assert "value_gate" in st.note, st.note
    fsm2 = strategy.StrategyFSM()
    st2 = fsm2.update(dict(base, t=200.0, army_n=8, factories=3, extractors=4, p_win=0.55))
    assert st2.state == strategy.ATTACK, st2.state
    # 高兵力 >=10 豁免 p_win 闸门
    fsm3 = strategy.StrategyFSM()
    st3 = fsm3.update(dict(base, t=200.0, army_n=10, factories=3, extractors=4, p_win=0.05))
    assert st3.state == strategy.ATTACK, st3.state
    # p_win 缺失 → 退回旧行为（能进 ATTACK）
    fsm4 = strategy.StrategyFSM()
    st4 = fsm4.update(dict(base, t=200.0, army_n=8, factories=3, extractors=4))
    assert st4.state == strategy.ATTACK, st4.state
    # TTL：confirm/min_dwell 调大模拟“滞回卡住”，CONSERVE 驻留 41s>=ttl40 → 到期跳过 confirm 切 ATTACK
    fsm5 = strategy.StrategyFSM(min_dwell=1000.0, confirm=1000.0)
    s5 = fsm5.update(dict(base, t=200.0, army_n=2, factories=3, extractors=3, funds=2500.0))
    assert s5.state == strategy.CONSERVE, s5.state
    s5b = fsm5.update(dict(base, t=241.0, army_n=8, factories=3, extractors=3, funds=500.0, p_win=0.6))
    assert s5b.state == strategy.ATTACK, s5b.state
    assert any(tr[3] == "ttl_expired" for tr in fsm5.transitions), fsm5.transitions
    # 未到期且 confirm 未满足 → 保持 CONSERVE（滞回仍生效）
    fsm6 = strategy.StrategyFSM(min_dwell=1000.0, confirm=1000.0)
    fsm6.update(dict(base, t=200.0, army_n=2, factories=3, extractors=3, funds=2500.0))
    s6 = fsm6.update(dict(base, t=210.0, army_n=8, factories=3, extractors=3, funds=500.0, p_win=0.6))
    assert s6.state == strategy.CONSERVE, s6.state
    assert s6.ttl_left == 30.0, s6.ttl_left
    print("[PASS] strategy v2 gates (value+ttl)")


def test_gbdt_runtime_and_abstain():
    """gbdt_v1 / gbdt_bin_v1 导出格式的纯 Python 运行时推理 + 弃权门控。"""
    tmp = tempfile.mkdtemp(prefix="rule_gbdt_")
    feats = ["funds", "own_army"]
    leaf1 = {"f": [-1], "t": [0.0], "l": [-1], "r": [-1], "v": [1.0]}
    kick = {"f": [0, -1, -1], "t": [1000.0, 0.0, 0.0], "l": [1, -1, -1], "r": [2, -1, -1],
            "v": [0.0, 1.0, 0.0]}
    m = {"format": "gbdt_v1", "classes": ["生产", "进攻"], "features": feats, "n_classes": 2,
         "temperature": 2.0, "trees": [kick, {"f": [-1], "t": [0.0], "l": [-1], "r": [-1], "v": [0.0]}]}
    mp = Path(tmp) / "intent_tree.tree.json"
    mp.write_text(json.dumps(m), encoding="utf-8")
    t = rule_agent.Tree(mp)
    assert t.calibrated is True and t.fmt == "gbdt_v1"
    pr = t.predict_probs({"funds": 500.0, "own_army": 2})
    # raw=[1.0,0.0], T=2 → softmax=[e^0.5, e^0]/(sum)
    import math
    e0, e1 = math.exp(0.5), math.exp(0.0)
    exp0 = e0 / (e0 + e1)
    assert pr[0][0] == "生产" and abs(pr[0][1] - exp0) < 1e-4, pr
    # funds=5000 > 1000 → 走右枝（叶子 v=0.0）→ 两路 raw 都是 0 → 0.5/0.5
    pr2 = t.predict_probs({"funds": 5000.0, "own_army": 2})
    assert abs(pr2[0][1] - 0.5) < 1e-4 and abs(pr2[1][1] - 0.5) < 1e-4, pr2
    # 缺省特征按 -1.0（与训练一致）：funds 缺失 → <=1000 → 走左枝
    pr3 = t.predict_probs({"own_army": 2})
    assert abs(pr3[0][1] - exp0) < 1e-4, pr3
    # 回归：split_feature 是列号，必须映射成特征名再查 x（曾因直接拿列号当 key 导致 GBDT 输出退化成常数）
    # 用第二维 own_army 分裂的树：army=10 必须走右枝（概率变高），army=1 走左枝
    m2 = {"format": "gbdt_v1", "classes": ["生产", "进攻"], "features": feats, "n_classes": 2,
          "temperature": 1.0,
          "trees": [{"f": [1, -1, -1], "t": [5.0, 0.0, 0.0], "l": [1, -1, -1], "r": [2, -1, -1],
                     "v": [0.0, 0.0, 4.0]}]}
    mp2 = Path(tmp) / "intent_tree2.tree.json"
    mp2.write_text(json.dumps(m2), encoding="utf-8")
    t2 = rule_agent.Tree(mp2)
    # 第 0 类（生产）的树在 own_army>5 时 +4 → 生产概率 >0.9；army=1 走左枝 → 0.5/0.5
    low = dict(t2.predict_probs({"funds": 0.0, "own_army": 1}))
    high = dict(t2.predict_probs({"funds": 0.0, "own_army": 10}))
    assert abs(low["生产"] - 0.5) < 1e-4 and high["生产"] > 0.9, (low, high)
    # value head：raw=-1.0, T=0.5 → sigmoid(-2)
    vm = {"format": "gbdt_bin_v1", "features": feats, "temperature": 0.5,
          "trees": [{"f": [-1], "t": [0.0], "l": [-1], "r": [-1], "v": [-1.0]}]}
    vp = Path(tmp) / "value_head.tree.json"
    vp.write_text(json.dumps(vm), encoding="utf-8")
    vh = rule_agent.ValueHead(vp)
    p = vh.predict({"funds": 1.0})
    assert abs(p - 1.0 / (1.0 + math.exp(2.0))) < 1e-6, p
    # 弃权门控：已校准 top1=0.1 < 0.20 → 弃权；非校准 FakeTree → 不弃权；开关关闭 → 不弃权
    assert rule_agent._choice_abstained(t, [("生产", 0.1), ("进攻", 0.9)]) is True
    assert rule_agent._choice_abstained(t, [("生产", 0.6), ("进攻", 0.4)]) is False
    assert rule_agent._choice_abstained(FakeTree([("生产", 0.1)]), [("生产", 0.1)]) is False
    os.environ["RULE_ABSTAIN"] = "0"
    try:
        assert rule_agent._choice_abstained(t, [("生产", 0.1)]) is False
    finally:
        os.environ.pop("RULE_ABSTAIN", None)
    assert rule_agent._feat_val({}, "funds") == -1.0 and rule_agent._feat_val({"funds": None}, "funds") == -1.0
    # value head 启用三重门：val_auc 达标但 val_n/val_groups 不足 → 不加载
    _old_dir = rule_agent.MODEL_DIR
    try:
        rule_agent.MODEL_DIR = Path(tmp)
        (Path(tmp) / "intent_tree.tree.json").write_text(json.dumps(m), encoding="utf-8")
        vm_bad = dict(vm, val_auc=0.9, val_n=100, val_groups=1)
        vp.write_text(json.dumps(vm_bad), encoding="utf-8")
        tr, _, _, _ = rule_agent.load_models()
        assert "value_head" not in tr, "val_n 不足时不应启用 value_head"
        vm_ok = dict(vm, val_auc=0.9, val_n=400, val_groups=5)
        vp.write_text(json.dumps(vm_ok), encoding="utf-8")
        tr, _, _, _ = rule_agent.load_models()
        assert "value_head" in tr, "val_n/val_groups 达标时应启用 value_head"
    finally:
        rule_agent.MODEL_DIR = _old_dir
    print("[PASS] gbdt runtime + abstain gate")


if __name__ == "__main__":
    test_mechanism_facts()
    test_belief()
    test_strategy()
    test_strategy_v2_gates()
    test_gbdt_runtime_and_abstain()
    test_rule_player_mechanism()
    test_rule_player_stress()
    print("ALL TESTS PASSED")
