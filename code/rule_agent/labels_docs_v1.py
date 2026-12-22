#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""labels_docs_v1.py — 按经验文档定义的玩家级意图标签（2026-12-22 用户拍板，重训前实验模块）。

文档依据（服务器原文档）：
  - rusted-warfare-llm-pilot-main/docs/note/铁锈流派.md（7 大流派）
  - rusted-warfare-llm-pilot-main/docs/成为铁锈战争高手.md（进攻要写目标 / 多线牵制 / 偷矿/偷工厂 / 切增援 / 撤退保存）
  - RustedStrata/docs/knowledge/铁锈战争终极知识文档.md §9（进攻门槛 assault_ratio / 不足只骚扰不开战 / 熔断 0.6 / 回防条件）
  - b11_live/agent_deepseek/b11_agent/skills/75_raid/SKILL.md（偷矿独立战术：1-2 机动单位；优先级 builder>矿>T2矿>产兵厂>CC>战斗单位）

与旧 intent_of 的区别：旧版按 action_type 硬分（attack→进攻、move→机动被剔除）；
新版按“目标类别 + 敌我侧 + 兵力规模 + 单位角色”分玩家级意图（偷矿/偷厂/骚扰/推线/侦察/撤退走位…）。
本模块不改旧模型；供新标签重训使用。
"""
from __future__ import annotations

TURRET_HINTS = ("turret", "antiair", "laser", "defence", "defense", "repairbay")

# 窗口级标签优先级（数字小=更“战术”，窗口内取最优先的一条）
WINDOW_PRIO = {
    "偷矿": 1, "骚扰/偷建造者": 1, "偷厂/拆厂": 1, "压基地/斩首": 1, "拆防御": 1,
    "正面交战": 2, "正面推进": 2,
    "建塔防守": 3, "建厂": 3, "开矿/扩张": 4, "建造": 5,
    "升科技": 6,
    "补兵": 7, "补建造者": 8,
    "侦察": 9, "小股骚扰/偷矿": 9, "小股机动": 10, "主力机动/走位": 10,
    "巡逻/守卫": 11, "维修/回收": 12, "运输": 13, "其他": 99,
}


def squad_size(row):
    args = row.get("args") or {}
    ids = args.get("actor_unit_ids") or []
    if isinstance(ids, (list, tuple)):
        return len(ids)
    try:
        return int(ids)
    except Exception:
        return 0


def action_label(row):
    """单条回放命令 → 玩家级动作标签（文档口径）。"""
    act = row.get("action_type")
    args = row.get("args") or {}
    ac = (row.get("actor_class") or "").lower()
    at = (row.get("actor_type") or "").lower()
    tc = (row.get("target_class") or "").lower()
    ts = (row.get("target_side") or "").lower()
    tt = (row.get("target_type") or "").lower()

    if act == "produce":
        u = (args.get("train_unit_type") or "").lower()
        return "补建造者" if "builder" in u else "补兵"
    if act == "build":
        u = (args.get("build_unit_type") or "").lower()
        if "extractor" in u:
            return "开矿/扩张"
        if "factory" in u:
            return "建厂"
        if any(k in u for k in TURRET_HINTS):
            return "建塔防守"
        return "建造"
    if act == "upgrade":
        return "升科技"
    if act in ("repair", "reclaim"):
        return "维修/回收"
    if act in ("loadInto", "load_into", "loadUp", "load_up"):
        return "运输"
    if act in ("patrol", "guard"):
        return "巡逻/守卫"
    if act in ("attack", "attackMove", "attack_move"):
        if "scout" in at:
            return "侦察"
        if act == "attack":
            if ts in ("enemy", ""):
                if tc == "extractor" or "extractor" in tt:
                    return "偷矿"
                if tc == "builder" or "builder" in tt:
                    return "骚扰/偷建造者"
                if tc == "factory" or "factory" in tt:
                    return "偷厂/拆厂"
                if tc == "cc":
                    return "压基地/斩首"
                if tc == "turret":
                    return "拆防御"
                if tc == "army":
                    return "正面交战"
        n = squad_size(row)
        if 0 < n <= 2:
            return "小股骚扰/偷矿"
        return "正面推进"
    if act == "move":
        if "scout" in at:
            return "侦察"
        if "builder" in ac or "builder" in at:
            return "建造走位"
        n = squad_size(row)
        if 0 < n <= 2:
            return "小股机动"
        return "主力机动/走位"
    return "其他"


def window_label(rows):
    """5 秒窗口级意图：窗口内按 WINDOW_PRIO 取最优先的一条动作标签。"""
    best = None
    bp = 999
    for r in rows:
        lab = action_label(r)
        p = WINDOW_PRIO.get(lab, 50)
        if p < bp:
            bp = p
            best = lab
    return best or "其他"
