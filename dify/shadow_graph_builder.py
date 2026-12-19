# -*- coding: utf-8 -*-
"""构造 B11 完整决策链可视化 workflow 的 draft graph（影子 app，不碰生产）。

节点链：
  Start(可编辑参数+战场原子真值+提示词)
    -> params(阈值归一, 用户可在代码里改默认)
    -> rule_view(P0-P9 规则梯求值, 参数微调真实影响候选)
    -> decision(LLM, system_prompt 可编辑)
    -> scope(validate_skill_scope, P1 已验证)
    -> response(DecisionResponse 四态组装)
    -> End

设计原则（对齐用户 2026-12-14 澄清）：
  * 可视化监督 = 每个决策环节是画布上的一个节点
  * 提示词微调 = LLM 节点 system_prompt 通过 Start 变量暴露
  * 规则参数微调 = 阈值通过 params 节点暴露，rule_view 用真值 atoms 重算候选
  * 流程结构微调 = 节点/连线在画布上可增删
  * 运行可追溯 = Dify 自带运行历史 + response 输出 events/trace
  * Dify 不接管热路径：Python 侧只做"感知"(observe->atoms) 与协议闭环

所有 Code 节点对 str/list/dict 入参兼容，避免 1.21 变量类型差异导致失败。
"""
import json

# ---- 公共解析 helper（内联进每个 Code，Code 节点不能 import 本地模块） ----
HELPER = r'''
def _j(x, default):
    if x is None or x == "": return default
    if isinstance(x, str):
        try: return json.loads(x)
        except Exception: return default
    return x
def _list(x):
    v = _j(x, [])
    return v if isinstance(v, list) else []
def _obj(x):
    v = _j(x, {})
    return v if isinstance(v, dict) else {}
'''

# ---- 1) params：阈值归一（用户微调点：改这里或 Start 的 params_json） ----
CODE_PARAMS = r'''import json
''' + HELPER + r'''
DEFAULTS = {
  "EMERGENCY_HP_RATIO": 0.5, "EMERGENCY_ENEMY_DIST": 400.0,
  "DEFENSE_RADIUS": 300.0, "RETREAT_HP_RATIO": 0.15,
  "ENGAGE_RANGE": 700.0, "REPAIR_HP_RATIO": 0.9,
  "FIRST_ATTACK_DEADLINE_PROGRESS": 0.08,
  "EXPAND_MIN": 1500.0, "PRODUCE_MIN": 300.0, "TECH_MIN": 2000.0,
  "RECON_GAP_FRAMES": 7500.0,
}
def main(params_json: str) -> dict:
    p = dict(DEFAULTS)
    user = _obj(params_json)
    for k in list(p.keys()):
        if k in user and isinstance(user[k], (int, float)) and not isinstance(user[k], bool):
            p[k] = float(user[k])
    return {"profile_json": json.dumps(p, ensure_ascii=False)}
'''

# ---- 2) rule_view：P0-P9 规则梯求值（参数真实生效） ----
CODE_RULE = r'''import json
''' + HELPER + r'''
ORDER = ["90_emergency","60_defense","70_combat_attack","80_logistics",
         "10_opening_economy","20_expansion","40_production","30_tech_upgrade","50_recon"]
LABEL = {
 "90_emergency":"P0 建筑危急", "60_defense":"P1 防守", "70_combat_attack":"P2 交战",
 "80_logistics":"P3 后勤", "10_opening_economy":"P4 开局", "20_expansion":"P5 扩张",
 "40_production":"P6 生产", "30_tech_upgrade":"P7 科技", "50_recon":"P8 侦察",
}
def main(atoms_json: str, profile_json: str) -> dict:
    a = _obj(atoms_json)
    p = _obj(profile_json)
    def num(k, d=0.0):
        v = a.get(k, d)
        return float(v) if isinstance(v, (int, float)) else d
    def par(k, d=0.0):
        v = p.get(k, d)
        return float(v) if isinstance(v, (int, float)) else d

    cands = []
    def add(sid, score, reason):
        cands.append({"skill_id": sid, "score": score, "reason": reason})

    # P0 90_emergency:building hp ratio 低于阈值 且 敌距建筑 < 阈值
    if num("min_building_hp_ratio", 1.0) < par("EMERGENCY_HP_RATIO") and \
       num("nearest_enemy_building_dist", 1e9) < par("EMERGENCY_ENEMY_DIST"):
        add("90_emergency", 100, "建筑受损且敌迫近(L0)")
    # P1 60_defense:敌距任一建筑 < DEFENSE_RADIUS
    if num("nearest_enemy_building_dist", 1e9) < par("DEFENSE_RADIUS"):
        sub = "retreat" if num("min_building_hp_ratio", 1.0) < par("RETREAT_HP_RATIO") else "hold"
        add("60_defense", 90, "敌近建筑/%s(L1)" % sub)
    # P2 70_combat_attack:敌距 idle 战斗单位 < ENGAGE_RANGE
    if num("nearest_enemy_idle_combat_dist", 1e9) < par("ENGAGE_RANGE"):
        add("70_combat_attack", 80, "敌近 idle 战斗单位(L2)")
    # P3 80_logistics:建筑受损需修 + idle builder
    if num("min_building_hp_ratio", 1.0) < par("REPAIR_HP_RATIO") and num("idle_builders_n") > 0:
        add("80_logistics", 70, "待修建筑+idle builder(L3)")
    # P4 10_opening_economy
    if num("progress", 1.0) < par("FIRST_ATTACK_DEADLINE_PROGRESS") or \
       num("extractors_n", 99) < 2 or num("factories_n", 99) < 1:
        add("10_opening_economy", 60, "开局/采集或工厂不足(L4)")
    # P5 20_expansion
    if num("free_spots_n") >= 1 and num("credits") > par("EXPAND_MIN"):
        add("20_expansion", 50, "空矿点+credits 充足(L5)")
    # P6 40_production
    if num("idle_factories_n") >= 1 and num("credits") > par("PRODUCE_MIN"):
        add("40_production", 40, "idle 工厂+credits 充足(L6)")
    # P7 30_tech_upgrade
    if a.get("menu_upgrade_present") is True and num("credits") > par("TECH_MIN"):
        add("30_tech_upgrade", 30, "菜单有升级+credits 充足(L7)")
    # P8 50_recon
    if num("recon_gap_frames") > par("RECON_GAP_FRAMES") and num("recon_units_n", 99) < 1:
        add("50_recon", 20, "长时间无视野+无侦察单位(L8)")
    # P9 fallback（显式）
    if not cands:
        add("99_fallback", 0, "候选集为空,显式降级(P9)")

    order_idx = {s: i for i, s in enumerate(ORDER)}
    cands.sort(key=lambda c: (c["score"], -order_idx.get(c["skill_id"], 99)), reverse=True)
    view = [{"rank": i+1, "skill_id": c["skill_id"], "label": LABEL.get(c["skill_id"], c["skill_id"]),
             "score": c["score"], "reason": c["reason"]} for i, c in enumerate(cands)]
    return {
      "candidates_json": json.dumps([c["skill_id"] for c in cands], ensure_ascii=False),
      "candidates_full_json": json.dumps(cands, ensure_ascii=False),
      "rules_view_json": json.dumps(view, ensure_ascii=False),
    }
'''

# ---- 3) scope：P1 已验证的 validate_skill_scope（逐字等价） ----
CODE_SCOPE = r'''import json
''' + HELPER + r'''
SKILL_ROUTE_ORDER = ["90_emergency","60_defense","70_combat_attack","80_logistics","10_opening_economy","20_expansion","40_production","30_tech_upgrade","50_recon"]
ROUTE_ID_ALIASES = {"30_tech":"30_tech_upgrade","70_combat":"70_combat_attack"}
FORBIDDEN_TOOLS = set(["reclaim","load_into","load_up","rally"])
SCOPES = {
 "10_opening_economy":["build","train","move","note","query"],
 "20_expansion":["build","move","note","query"],
 "30_tech_upgrade":["upgrade","note","query"],
 "40_production":["train","note","query"],
 "50_recon":["train","move","attack_move","patrol","note","query"],
 "60_defense":["build","move","attack_move","stop","set_attack_mode","guard","note","query"],
 "70_combat_attack":["attack_unit","attack_move","move","stop","set_attack_mode","note","query"],
 "80_logistics":["repair","move","stop","note","query"],
 "90_emergency":["build","train","move","attack_move","stop","guard","note","query"],
 "99_fallback":["note","query","move"],
}
def main(tool_calls, candidates_json: str) -> dict:
    tool_calls = _list(tool_calls)
    if not tool_calls and isinstance(tool_calls, str):
        tool_calls = _list(tool_calls)
    candidate_ids = set(_list(candidates_json) or ())
    select_calls = [tc for tc in tool_calls if isinstance(tc,dict) and tc.get("name") == "select_skill"]
    action_calls = [tc for tc in tool_calls if isinstance(tc,dict) and tc.get("name") != "select_skill"]
    events, rejected = [], []
    known = set(SKILL_ROUTE_ORDER) | set(["99_fallback"])
    ordered = [sid for sid in SKILL_ROUTE_ORDER if sid in candidate_ids]
    if "99_fallback" in candidate_ids: ordered.append("99_fallback")
    chosen = None
    if select_calls:
        args = select_calls[0].get("args") or {}
        selected = str(args.get("skill_id", ""))
        normalized = ROUTE_ID_ALIASES.get(selected, selected)
        if normalized in known:
            chosen = normalized
            if selected != normalized:
                events.append({"type":"skill_id_alias_used","from":selected,"to":normalized})
            if chosen not in candidate_ids and not (chosen == "99_fallback" and not candidate_ids):
                events.append({"type":"skill_not_in_candidates_allowed","skill_id":chosen})
        else:
            events.append({"type":"unknown_skill_attributed","skill_id":selected})
    else:
        events.append({"type":"missing_select_skill_allowed","action_count":len(action_calls)})
    if chosen is None:
        names = [tc.get("name","?") for tc in action_calls]
        chosen = next((sid for sid in ordered if any(n in scopes_of(sid) for n in names)), None)
        if chosen is None and ordered: chosen = ordered[0]
        if chosen is None: chosen = "99_fallback"
        events.append({"type":"skill_attribution_inferred","skill_id":chosen})
    allowed = []
    for tc in action_calls:
        name = tc.get("name","?")
        if name in FORBIDDEN_TOOLS:
            rejected.append({"call":tc,"reason":"structurally_unsupported_tool:"+name})
            events.append({"type":"structurally_unsupported_tool","skill_id":chosen,"tool":name})
            continue
        allowed.append(tc)
        if name not in SCOPES.get(chosen,[]):
            events.append({"type":"tool_out_of_scope_allowed","skill_id":chosen,"tool":name})
    return {
      "chosen_skill": chosen,
      "allowed_calls_json": json.dumps(allowed, ensure_ascii=False),
      "rejected_calls_json": json.dumps(rejected, ensure_ascii=False),
      "events_json": json.dumps(events, ensure_ascii=False),
    }

def scopes_of(sid):
    return SCOPES.get(sid, [])
'''

# ---- 4) response：DecisionResponse 四态组装（监督用 trace/events） ----
CODE_RESPONSE = r'''import json
''' + HELPER + r'''
def main(allowed_calls_json: str, rejected_calls_json: str, events_json: str,
         chosen_skill: str, request_id: str, rules_view_json: str) -> dict:
    allowed = _list(allowed_calls_json)
    rejected = _list(rejected_calls_json)
    events = _list(events_json)
    rules_view = _list(rules_view_json)
    status = "ok" if allowed else "empty_decision"
    resp = {
      "schema_version": "1.0",
      "request_id": request_id or "",
      "status": status,
      "tool_calls": allowed,
      "chosen_skill": chosen_skill or "",
      "validation_events": events,
      "rejected_calls": rejected,
      "rule_trace": rules_view,
    }
    return {
      "status": status,
      "decision_response_json": json.dumps(resp, ensure_ascii=False),
      "call_count": str(len(allowed)),
    }
'''

NODES = [
    {
        "id": "start", "type": "custom", "position": {"x": 60, "y": 240},
        "data": {
            "type": "start", "title": "1. 输入 / DecisionRequest",
            "variables": [
                {"variable": "request_id", "label": "request_id", "type": "text-input", "required": False},
                {"variable": "atoms_json", "label": "atoms_json (引擎真值)", "type": "paragraph", "required": True,
                 "max_length": 20000},
                {"variable": "params_json", "label": "params_json (规则阈值-可微调)", "type": "paragraph", "required": False,
                 "max_length": 10000},
                {"variable": "battlefield_facts", "label": "battlefield_facts", "type": "paragraph", "required": True,
                 "max_length": 50000},
                {"variable": "tool_specs_json", "label": "tool_specs_json", "type": "paragraph", "required": True,
                 "max_length": 24000},
                {"variable": "system_prompt", "label": "system_prompt (提示词-可微调)", "type": "paragraph", "required": True,
                 "max_length": 12000},
            ],
        },
    },
    {
        "id": "params", "type": "custom", "position": {"x": 360, "y": 120},
        "data": {
            "type": "code", "title": "2. 规则参数归一 (可微调)",
            "code": CODE_PARAMS, "code_language": "python3",
            "variables": [{"variable": "params_json", "value_selector": ["start", "params_json"]}],
            "outputs": {"profile_json": {"type": "string"}},
        },
    },
    {
        "id": "rule_view", "type": "custom", "position": {"x": 660, "y": 240},
        "data": {
            "type": "code", "title": "3. 规则路由 P0-P9 (可视化)",
            "code": CODE_RULE, "code_language": "python3",
            "variables": [
                {"variable": "atoms_json", "value_selector": ["start", "atoms_json"]},
                {"variable": "profile_json", "value_selector": ["params", "profile_json"]},
            ],
            "outputs": {
                "candidates_json": {"type": "string"},
                "candidates_full_json": {"type": "string"},
                "rules_view_json": {"type": "string"},
            },
        },
    },
    {
        "id": "decision", "type": "custom", "position": {"x": 960, "y": 240},
        "data": {
            "type": "llm", "title": "4. LLM 决策 (提示词可微调)",
            "model": {
                "provider": "langgenius/openai_api_compatible/openai_api_compatible",
                "name": "deepseek-chat", "mode": "chat",
                "completion_params": {"temperature": 0.1},
            },
            "prompt_template": [
                {"id": "sys", "role": "system", "text":
                 "{{#start.system_prompt#}}\n\nReturn only a JSON object with key tool_calls. "
                 "Each item is {\"name\": string, \"args\": object}. Choose skill via select_skill "
                 "with skill_id from the RULE ROUTING candidates below. Use only tool names/arg "
                 "shapes from tool_specs. No prose."},
                {"id": "usr", "role": "user", "text":
                 "RULE ROUTING candidates (already computed, ordered by priority):\n"
                 "{{#rule_view.rules_view_json#}}\n\n"
                 "Battlefield facts, receipts, skill instructions:\n"
                 "{{#start.battlefield_facts#}}\n\n"
                 "Authoritative tool schemas:\n{{#start.tool_specs_json#}}"},
            ],
            "context": {"enabled": False, "variable_selector": []},
            "vision": {"enabled": False, "configs": {"variable_selector": []}},
            "structured_output_enabled": True,
            "structured_output": {"schema": {
                "type": "object",
                "properties": {"tool_calls": {"type": "array", "items": {
                    "type": "object",
                    "properties": {
                        "name": {"type": "string", "enum": ["select_skill","move","attack_move","attack_unit","stop",
                            "set_attack_mode","patrol","guard","repair","build","train","upgrade","expand","note","query"]},
                        "args": {"type": "object"}},
                    "required": ["name","args"]}}},
                "required": ["tool_calls"], "additionalProperties": False}},
        },
    },
    {
        "id": "scope", "type": "custom", "position": {"x": 1260, "y": 240},
        "data": {
            "type": "code", "title": "5. Scope 校验 (P1 已验证)",
            "code": CODE_SCOPE, "code_language": "python3",
            "variables": [
                {"variable": "tool_calls", "value_selector": ["decision", "structured_output", "tool_calls"]},
                {"variable": "candidates_json", "value_selector": ["rule_view", "candidates_json"]},
            ],
            "outputs": {
                "chosen_skill": {"type": "string"},
                "allowed_calls_json": {"type": "string"},
                "rejected_calls_json": {"type": "string"},
                "events_json": {"type": "string"},
            },
        },
    },
    {
        "id": "response", "type": "custom", "position": {"x": 1560, "y": 240},
        "data": {
            "type": "code", "title": "6. 响应组装 / 四态",
            "code": CODE_RESPONSE, "code_language": "python3",
            "variables": [
                {"variable": "allowed_calls_json", "value_selector": ["scope", "allowed_calls_json"]},
                {"variable": "rejected_calls_json", "value_selector": ["scope", "rejected_calls_json"]},
                {"variable": "events_json", "value_selector": ["scope", "events_json"]},
                {"variable": "chosen_skill", "value_selector": ["scope", "chosen_skill"]},
                {"variable": "request_id", "value_selector": ["start", "request_id"]},
                {"variable": "rules_view_json", "value_selector": ["rule_view", "rules_view_json"]},
            ],
            "outputs": {
                "status": {"type": "string"},
                "decision_response_json": {"type": "string"},
                "call_count": {"type": "string"},
            },
        },
    },
    {
        "id": "end", "type": "custom", "position": {"x": 1860, "y": 240},
        "data": {
            "type": "end", "title": "7. 输出 / DecisionResponse",
            "outputs": [
                {"variable": "status", "value_selector": ["response", "status"]},
                {"variable": "decision_response_json", "value_selector": ["response", "decision_response_json"]},
                {"variable": "chosen_skill", "value_selector": ["scope", "chosen_skill"]},
                {"variable": "rules_view_json", "value_selector": ["rule_view", "rules_view_json"]},
                {"variable": "events_json", "value_selector": ["scope", "events_json"]},
            ],
        },
    },
]

EDGES = []
seq = [("start","params"),("params","rule_view"),("rule_view","decision"),
       ("decision","scope"),("scope","response"),("response","end")]
type_map = {"start":"start","params":"code","rule_view":"code","decision":"llm",
            "scope":"code","response":"code","end":"end"}
for s, t in seq:
    EDGES.append({
        "id": f"{s}-{t}", "source": s, "sourceHandle": "source", "target": t, "targetHandle": "target",
        "type": "custom", "data": {"sourceType": type_map[s], "targetType": type_map[t],
                                   "isInIteration": False, "isInLoop": False}, "zIndex": 0,
    })

graph = {"nodes": NODES, "edges": EDGES, "viewport": {"x": 0, "y": 0, "zoom": 0.6}}
payload = {"graph": graph, "features": {}}
out = r"D:\rwrts_recovery\analysis\_dify_shadow_draft_payload_20261214.json"
with open(out, "w", encoding="utf-8") as f:
    json.dump(payload, f, ensure_ascii=False)
print("SAVED shadow graph payload:", out)
print("nodes:", len(NODES), "edges:", len(EDGES))
print("node types:", [(n["id"], n["data"]["type"]) for n in NODES])
