# -*- coding: utf-8 -*-
"""5 组影子 workflow 样例：验证规则路由 + 参数微调 + LLM + scope + 四态。"""
import json

TOOLS = [
    {"name": "select_skill", "parameters": {"type": "object", "properties": {"skill_id": {"type": "string"}}}},
    {"name": "build", "parameters": {"type": "object", "properties": {"unit": {"type": "string"}}}},
    {"name": "train", "parameters": {"type": "object", "properties": {"unit": {"type": "string"}}}},
    {"name": "attack_move", "parameters": {"type": "object", "properties": {"x": {"type": "number"}, "y": {"type": "number"}}}},
    {"name": "note", "parameters": {"type": "object", "properties": {"message": {"type": "string"}}}},
]
SYS = ("You are B11 commander. Pick a skill via select_skill from the RULE ROUTING candidates. "
       "Then issue at most 2 actions allowed for that skill. Return only JSON with tool_calls.")

# atoms 契约：引擎真值（Python 侧 observe 算好喂进来，Dify 侧只做规则判定）
def atoms(**kw):
    base = {
        "credits": 2000.0, "progress": 0.5, "extractors_n": 4, "factories_n": 2,
        "free_spots_n": 2, "idle_builders_n": 1, "idle_factories_n": 1,
        "min_building_hp_ratio": 1.0, "nearest_enemy_building_dist": 2000.0,
        "nearest_enemy_idle_combat_dist": 2000.0, "menu_upgrade_present": False,
        "recon_gap_frames": 100.0, "recon_units_n": 2,
    }
    base.update(kw)
    return base

SAMPLES = [
    {
        "id": "S1_emergency", "desc": "P0 建筑危急",
        "params": {},
        "atoms": atoms(min_building_hp_ratio=0.3, nearest_enemy_building_dist=250.0),
        "expect_skill": "90_emergency",
    },
    {
        "id": "S2_defense", "desc": "P1 敌近建筑",
        "params": {},
        "atoms": atoms(nearest_enemy_building_dist=200.0, min_building_hp_ratio=0.9),
        "expect_skill": "60_defense",
    },
    {
        "id": "S3_expand", "desc": "P5 扩张（默认阈值）",
        "params": {},
        "atoms": atoms(progress=0.3, credits=3000.0, free_spots_n=3, extractors_n=4, factories_n=2),
        "expect_skill": "20_expansion",
    },
    {
        "id": "S4_param_tune", "desc": "参数微调：EXPAND_MIN 抬到 5000，扩张候选应消失→转生产",
        "params": {"EXPAND_MIN": 5000.0},
        "atoms": atoms(progress=0.3, credits=3000.0, free_spots_n=3, extractors_n=4, factories_n=2),
        "expect_skill": "40_production",
    },
    {
        "id": "S5_fallback", "desc": "P9 无候选降级",
        "params": {"EXPAND_MIN": 99999.0, "PRODUCE_MIN": 99999.0, "TECH_MIN": 99999.0,
                   "ENGAGE_RANGE": 1.0, "DEFENSE_RADIUS": 1.0, "REPAIR_HP_RATIO": 0.0},
        "atoms": atoms(progress=0.9, credits=100.0, free_spots_n=0, extractors_n=4,
                       factories_n=2, idle_factories_n=0, recon_units_n=2),
        "expect_skill": "99_fallback",
    },
]

def input_for(s):
    return {
        "request_id": f"b11-{s['id']}-1",
        "atoms_json": json.dumps(s["atoms"], ensure_ascii=False),
        "params_json": json.dumps(s["params"], ensure_ascii=False),
        "battlefield_facts": f"Scenario: {s['desc']}. Credits={s['atoms']['credits']:.0f}. "
                             f"Progress={s['atoms']['progress']}. Act prudently.",
        "tool_specs_json": json.dumps(TOOLS, ensure_ascii=False),
        "system_prompt": SYS,
    }

if __name__ == "__main__":
    out = r"D:\rwrts_recovery\analysis\_dify_shadow_samples_20261214.json"
    data = {"samples": SAMPLES, "inputs": {s["id"]: input_for(s) for s in SAMPLES}}
    with open(out, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    print("SAVED", out, "samples:", len(SAMPLES))
    for s in SAMPLES:
        print(s["id"], "->expect", s["expect_skill"])
