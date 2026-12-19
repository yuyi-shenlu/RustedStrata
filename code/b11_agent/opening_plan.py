# -*- coding: utf-8 -*-
"""开局快路脚本（混编分支 · 判图层 + 陆图档）。

定位：确定性、毫秒级、无状态。判图 + 开局全在脚本里算完，
不进 Dify、不进 LLM、不提交游戏指令；判图追溯信息透传给画布供人工复核。

判图口径（服务器 /root/rw 文档，逐条照抄，不自创）：
  - b11_project/docs/knowledge/铁锈战争终极知识文档.md §3.1(:228) / §9.3(:594)
    / §0 错判表第15条(:472)：「到达性第一」——陆军能否从己方走到敌方，
    能→陆图，不能→海图；旧「按临水判海图」口径已废 [实测]，新口径权威。
  - §3.1 地形字符图 `.`陆 `~`水 `=`桥 `L`岩浆 `^`崖 `#`高崖 ` `空；
    陆军拒水、8 方向邻居；冰岛 2p 标 6 连通域——判图本质是己敌是否同陆军连通域。
  - parse_gamesave_v2.py:397 的 map_info.type = skirmish/basic/mission（游戏模式），
    **不是**地形档，绝不作陆海空判据。
  - 运行时 SDK /v1/map 只给尺寸/矿点，connectivity: UNKNOWN（c04_evidence.py）——
    无现成字段直接吐陆/海，故权威到达性需上层传入，否则用 L1 粗判 + 告警。

开局脚本出处：
  - 铁锈战争终极知识文档.md §9.3 标准开局脚本（陆图 2p）
  - handoff_20261210_session_9c438c90/skill/references/macro-layout.md §2.1 / §1
  - b09_probe/sdk/b11_agent/skills/10_opening_economy/build_order.md
证据等级：L0/L1 先验（非已证明最优）；海图/空图档暂不实现（用户指示先管路图）。
"""
from __future__ import annotations

from typing import Any

# --- 判图档：可插拔 ------------------------------------------------------
LAND = "land"
SEA = "sea"
AIR = "air"
KNOWN_KINDS = (LAND, SEA, AIR)

# map_info.type（地图 TMX 的权威字段）取值是游戏模式，不是地形；
# 只登记其存在，明确排除其作为陆海空判据。
MODE_FIELD_VALUES = ("skirmish", "basic", "mission", "survival", "challenge")

# 判图证据等级
EV_AUTHORITATIVE = "L2-到达性权威"   # 上层传入真实到达性结论（对应文档口径）
EV_NAME = "L1-地图名信号"            # 地图名带「陆图/海图」字样
EV_TERRAIN = "L1-地形弱信号"         # 水/桥/连通域等地形提示（仅弱提示，见水不判海）
EV_DEFAULT = "L1-缺省落陆图"         # 无信号时保守落陆图（规则最厚、唯一正式档）


def normalize_kind(kind: str | None) -> str:
    """把入参归一到陆/海/空三档；缺省按陆图（规则最厚、当前唯一正式档）。"""
    if not kind:
        return LAND
    k = str(kind).strip().lower()
    alias = {
        "land": LAND, "陆图": LAND, "陆": LAND, "ground": LAND,
        "sea": SEA, "海图": SEA, "海": SEA, "water": SEA, "island": SEA,
        "air": AIR, "空图": AIR, "空": AIR, "sky": AIR,
    }
    return alias.get(k, LAND)  # 未知档保守落陆图


def classify_map(meta: dict | None = None) -> dict[str, Any]:
    """按「到达性第一」口径粗判地图档。纯函数、无 IO、无状态、毫秒级。

    信号优先级（严格按文档，见水即海图的旧口径已废，绝不使用）：
      1. 权威到达性：meta['land_reachable']（陆军能否从己方走到敌方）
         —— 文档 §9.3 判图原文的直接编码。True→陆图，False→海图。
      2. 地图名强信号：name/map_name 含「陆图」「海图」字样（L1）。
      3. 地形弱信号：water_tiles/water_ratio/connected_components 等（L1），
         仅作提示与告警，**不单独定海图**（陆路可达即使有水仍走陆图）。
      4. 缺省：落陆图 + 告警（L1）。

    Args:
        meta: 地图元数据。可含 land_reachable(bool|None)、name/map_name、
              connected_components(int)、water_tiles(int)、water_ratio(float)、
              width/height/metalSpots/map_type（后者仅透传，不作判据）。
    Returns:
        {schema, kind, evidence, authoritative, signals, warnings, note}
    """
    meta = meta or {}
    warnings: list[str] = []
    signals: dict[str, Any] = {}

    # map_type 是游戏模式，明确排除，且在结果里标注防止后人误用
    if "map_type" in meta:
        mt = meta.get("map_type")
        signals["map_type_ignored"] = mt
        if mt in MODE_FIELD_VALUES:
            warnings.append(
                "map_info.type=%s 是游戏模式（skirmish/basic/mission），非地形档，已排除不作判据" % mt
            )

    # --- 1) 权威到达性（文档口径的直接实现） -----------------------------
    reachable = meta.get("land_reachable")
    if reachable is True:
        return _classified(LAND, EV_AUTHORITATIVE, True, signals, warnings,
                           "陆军可从己方走到敌方 → 陆图（§9.3 权威口径）")
    if reachable is False:
        return _classified(SEA, EV_AUTHORITATIVE, True, signals, warnings,
                           "陆军不可达敌方 → 海图（§9.3 权威口径）")

    # --- 2) 地图名强信号（L1） ------------------------------------------
    name = str(meta.get("name") or meta.get("map_name") or "")
    name_lower = name.lower()
    signals["name"] = name or None
    if "陆图" in name or "land" in name_lower:
        return _classified(LAND, EV_NAME, False, signals, warnings,
                           "地图名含「陆图/land」→ 陆图（L1，待真机到达性确认）")
    if "海图" in name or "sea" in name_lower:
        return _classified(SEA, EV_NAME, False, signals, warnings,
                           "地图名含「海图/sea」→ 海图（L1，待真机到达性确认）")

    # --- 3) 地形弱信号（L1，仅提示，见水不判海图） -----------------------
    comps = meta.get("connected_components")
    if isinstance(comps, int) and comps > 1:
        signals["connected_components"] = comps
        warnings.append(
            "检测到 %d 个陆军连通域：己敌是否同域未确认，需上层给 land_reachable 权威判定" % comps
        )
    water_tiles = meta.get("water_tiles")
    water_ratio = meta.get("water_ratio")
    if isinstance(water_tiles, int) and water_tiles > 0:
        signals["water_tiles"] = water_tiles
    if isinstance(water_ratio, (int, float)) and water_ratio > 0:
        signals["water_ratio"] = water_ratio
    if signals.get("water_tiles") or signals.get("water_ratio"):
        warnings.append(
            "检测到水域信号，但「见水即海图」口径已废（§0 错判表15）；"
            "陆路可达仍走陆图，不以水判档"
        )

    # --- 4) 缺省：落陆图 + 告警 -----------------------------------------
    warnings.insert(
        0, "无权威到达性信号，缺省落陆图（规则最厚、唯一正式档）；"
           "建议上层传 land_reachable 或在画布人工复核"
    )
    return _classified(LAND, EV_DEFAULT, False, signals, warnings,
                       "缺省落陆图（L1，非权威；真机以到达性为准）")


def _classified(kind, evidence, authoritative, signals, warnings, note) -> dict[str, Any]:
    return {
        "schema": "b11-hybrid-map-classify/1",
        "kind": kind,
        "evidence": evidence,
        "authoritative": authoritative,
        "signals": signals,
        "warnings": warnings,
        "note": note,
    }


# --- 陆图标准开局序列（§9.3 原文时序） ----------------------------------
# 每条：at（相对时序）、priority、action、detail、source
_LAND_SEQUENCE = [
    {
        "at": "T+0s", "priority": 1000, "action": "open_mine",
        "detail": "第一个 builder 立刻开矿（优先级最高）",
        "source": "§9.3",
    },
    {
        "at": "T+0~20s", "priority": 1000, "action": "build_extractor_t1",
        "detail": "首个 extractor 落地：700 金 / 800 HP / +8 金每周期，回本约 87 周期",
        "source": "§9.3",
    },
    {
        "at": "T+20s+", "priority": 910, "action": "allow_land_factory",
        "detail": "2 矿后放行 landFactory（工厂选址必须走落点搜索，禁止固定偏移盲建）",
        "source": "§9.3 + A07[V]",
    },
    {
        "at": "T+60s+", "priority": 860, "action": "first_units",
        "detail": "首批兵：坦克350 / 火炮900 / 防空；火力门：机甲≥4 或 武直≥3 才斩首",
        "source": "§9.3",
    },
    {
        "at": "T+240s", "priority": 940, "action": "t2_target",
        "detail": "T2 目标：机甲厂 T2 = 4000",
        "source": "§9.3",
    },
]

# 陆图禁止项（§9.3 海图禁止项反向 + macro-layout §0 常见错判）
_LAND_FORBIDDEN = [
    "陆图上建 seaFactory / 出 builderShip / 登陆 = 纯浪费",
    "见水即判海图 = 已废；陆路可达就走陆图路线，即使地图有水",
]

# 经济护栏（§9.4 / macro-layout §1.2）
_ECON_GUARDRAILS = {
    "mine_priority": 1000,
    "new_mine_over_upgrade": "新矿700换+8/周期≈87.5成本/金 vs 矿T2 1400换+4=350/金，性价比约4倍；无空矿才升级",
    "builder_healthy": "2–6；<2 不许进攻，>6 浪费",
    "funds_healthy": "500–3000；>5000 视为漏产，立即转化",
}


def opening_plan(kind: str | None = None, meta: dict | None = None) -> dict[str, Any]:
    """给定地图档返回陆图开局计划。纯函数、无 IO、无状态。

    Args:
        kind: 判图结论（land/sea/air 或中文别名）；缺省按陆图。
        meta: 可选地图元数据（width/height/metalSpots/map_type），
              仅透传到结果里供追溯，当前不参与开局序列判定。
    Returns:
        {schema, kind, implemented, sequence, forbidden, econ, evidence, note}
    """
    norm = normalize_kind(kind)
    plan: dict[str, Any] = {
        "schema": "b11-hybrid-opening-plan/1",
        "kind": norm,
        "implemented": norm == LAND,
        "sequence": [],
        "forbidden": [],
        "econ": {},
        "evidence": "L0/L1 先验（规则实现与静态推导，非已证明最优开局）",
        "note": "",
    }
    if meta:
        plan["map_meta"] = {
            k: meta.get(k) for k in ("width", "height", "metalSpots", "map_type")
            if k in meta
        }
    if norm == LAND:
        plan["sequence"] = [dict(s) for s in _LAND_SEQUENCE]
        plan["forbidden"] = list(_LAND_FORBIDDEN)
        plan["econ"] = dict(_ECON_GUARDRAILS)
    else:
        plan["note"] = (
            "%s 档暂未实现（用户指示先管路图）；接口保留，判图结论可透传到画布上下文。"
            % norm
        )
    return plan


def opening_plan_from_map(meta: dict | None = None) -> dict[str, Any]:
    """判图 + 开局一步到位：先 classify_map，再按结论出开局计划。

    这是混编分支的快路入口：给一份地图元数据，毫秒级返回
    「判图结论（含追溯/告警） + 开局序列」，全程脚本、不进画布。
    """
    cls = classify_map(meta)
    plan = opening_plan(cls["kind"], meta=meta)
    return {
        "schema": "b11-hybrid-opening/2",
        "classification": cls,
        "plan": plan,
        "decision_source": "script-fastpath",  # 决策源头在脚本，非 Dify/LLM
    }


if __name__ == "__main__":
    import json
    print("=== 判图层用例 ===")
    cases = [
        {"land_reachable": True, "name": "[p2]Small_Island", "map_type": "skirmish"},
        {"land_reachable": False, "water_tiles": 400},
        {"name": "铁锈战争混战联赛：30p湖陆图"},
        {"name": "苏海图"},
        {"connected_components": 6, "water_tiles": 120, "map_type": "skirmish"},
        {"width": 4000, "height": 4000, "map_type": "skirmish", "metalSpots": 6},
    ]
    for m in cases:
        c = classify_map(m)
        print(c["kind"], "|", c["evidence"], "| auth=", c["authoritative"],
              "| warns=", len(c["warnings"]))
    print("\n=== 快路一步到位（权威陆图） ===")
    out = opening_plan_from_map({"land_reachable": True, "map_type": "skirmish"})
    print(out["decision_source"], "|", out["classification"]["kind"],
          "| steps=", len(out["plan"]["sequence"]))
    print("\n=== 完整输出样例 ===")
    print(json.dumps(opening_plan_from_map({"connected_components": 6}),
                     ensure_ascii=False, indent=2))
