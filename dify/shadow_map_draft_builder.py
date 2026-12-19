# -*- coding: utf-8 -*-
"""构造影子 app 的 v2 draft graph：在原 7 节点决策链上并行接入「判图/告警」旁路节点。

不改主决策链（start→params→rule_view→decision→scope→response→end），
只做三处增量：
  1) start 新增可编辑变量 map_meta_json
  2) 新增 Code 节点 map_classify（内联 classify_map 逻辑 + 告警可读化）
  3) end 新增判图输出；加边 start→map_classify→end
基于「当前 live draft」增量修改，保留画布上任何已有微调。
"""
import json

LIVE = r"D:\rwrts_recovery\analysis\_dify_shadow_live_draft_20261214.json"
OUT = r"D:\rwrts_recovery\analysis\_dify_shadow_map_draft_payload_20261214.json"

HELPER = r'''
def _j(x, default):
    if x is None or x == "": return default
    if isinstance(x, str):
        try: return json.loads(x)
        except Exception: return default
    return x
def _obj(x):
    v = _j(x, {})
    return v if isinstance(v, dict) else {}
'''

# 判图/告警 Code 节点：与 opening_plan.py 的 classify_map 逐字等价（Dify Code 不能 import）
CODE_MAPCLASSIFY = r'''import json
''' + HELPER + r'''
LAND="land"; SEA="sea"; AIR="air"
MODE_FIELD_VALUES=("skirmish","basic","mission","survival","challenge")

def normalize_kind(kind):
    if not kind: return LAND
    k=str(kind).strip().lower()
    alias={"land":LAND,"陆图":LAND,"陆":LAND,"ground":LAND,
           "sea":SEA,"海图":SEA,"海":SEA,"water":SEA,"island":SEA,
           "air":AIR,"空图":AIR,"空":AIR,"sky":AIR}
    return alias.get(k,LAND)

_LAND_SEQUENCE=[
 {"at":"T+0s","priority":1000,"action":"open_mine","detail":"第一个 builder 立刻开矿（优先级最高）","source":"§9.3"},
 {"at":"T+0~20s","priority":1000,"action":"build_extractor_t1","detail":"首个 extractor 落地：700 金 / 800 HP / +8 金每周期，回本约 87 周期","source":"§9.3"},
 {"at":"T+20s+","priority":910,"action":"allow_land_factory","detail":"2 矿后放行 landFactory（选址走落点搜索，禁止固定偏移盲建）","source":"§9.3 + A07[V]"},
 {"at":"T+60s+","priority":860,"action":"first_units","detail":"首批兵：坦克350 / 火炮900 / 防空；火力门：机甲≥4 或 武直≥3 才斩首","source":"§9.3"},
 {"at":"T+240s","priority":940,"action":"t2_target","detail":"T2 目标：机甲厂 T2 = 4000","source":"§9.3"},
]
_LAND_FORBIDDEN=[
 "陆图上建 seaFactory / 出 builderShip / 登陆 = 纯浪费",
 "见水即判海图 = 已废；陆路可达就走陆图路线，即使地图有水",
]
_ECON={"mine_priority":1000,
 "new_mine_over_upgrade":"新矿700换+8/周期 vs 矿T2 1400换+4=350/金，约4倍差；无空矿才升级",
 "builder_healthy":"2–6；<2 不许进攻，>6 浪费",
 "funds_healthy":"500–3000；>5000 视为漏产，立即转化"}

def mk(kind,evidence,authoritative,signals,warnings,note):
    return {"kind":kind,"evidence":evidence,"authoritative":authoritative,
            "signals":signals,"warnings":warnings,"note":note}

def classify_map(meta):
    meta=meta or {}; warnings=[]; signals={}
    if "map_type" in meta:
        mt=meta.get("map_type"); signals["map_type_ignored"]=mt
        if mt in MODE_FIELD_VALUES:
            warnings.append("map_info.type=%s 是游戏模式(skirmish/basic/mission)，非地形档，已排除不作判据"%mt)
    reachable=meta.get("land_reachable")
    if reachable is True:
        return mk(LAND,"L2-到达性权威",True,signals,warnings,"陆军可从己方走到敌方 → 陆图（§9.3 权威口径）")
    if reachable is False:
        return mk(SEA,"L2-到达性权威",True,signals,warnings,"陆军不可达敌方 → 海图（§9.3 权威口径）")
    name=str(meta.get("name") or meta.get("map_name") or ""); nl=name.lower(); signals["name"]=name or None
    if "陆图" in name or "land" in nl:
        return mk(LAND,"L1-地图名信号",False,signals,warnings,"地图名含「陆图/land」→ 陆图（L1，待真机到达性确认）")
    if "海图" in name or "sea" in nl:
        return mk(SEA,"L1-地图名信号",False,signals,warnings,"地图名含「海图/sea」→ 海图（L1，待真机到达性确认）")
    comps=meta.get("connected_components")
    if isinstance(comps,int) and comps>1:
        signals["connected_components"]=comps
        warnings.append("检测到 %d 个陆军连通域：己敌是否同域未确认，需上层给 land_reachable 权威判定"%comps)
    wt=meta.get("water_tiles"); wr=meta.get("water_ratio")
    if isinstance(wt,int) and wt>0: signals["water_tiles"]=wt
    if isinstance(wr,(int,float)) and wr>0: signals["water_ratio"]=wr
    if signals.get("water_tiles") or signals.get("water_ratio"):
        warnings.append("检测到水域信号，但「见水即海图」口径已废(§0错判表15)；陆路可达仍走陆图，不以水判档")
    warnings.insert(0,"无权威到达性信号，缺省落陆图（规则最厚、唯一正式档）；建议上层传 land_reachable 或在画布人工复核")
    return mk(LAND,"L1-缺省落陆图",False,signals,warnings,"缺省落陆图（L1，非权威；真机以到达性为准）")

def opening_plan(norm):
    seq=[]; forb=[]; econ={}
    if norm==LAND:
        seq=[dict(s) for s in _LAND_SEQUENCE]; forb=list(_LAND_FORBIDDEN); econ=dict(_ECON)
    return {"kind":norm,"implemented":norm==LAND,"sequence":seq,"forbidden":forb,"econ":econ}

def main(map_meta_json: str) -> dict:
    meta=_obj(map_meta_json)
    cls=classify_map(meta)
    plan=opening_plan(cls["kind"])
    warn_lines="\n".join("%d. %s"%(i+1,w) for i,w in enumerate(cls["warnings"])) or "(无告警)"
    review={"判图结论":cls["kind"],"证据等级":cls["evidence"],"是否权威":cls["authoritative"],
            "信号":cls["signals"],"告警数":len(cls["warnings"]),"说明":cls["note"],
            "复核提示":"authoritative=false 或告警数>0 时请人工复核；权威档需上层传 land_reachable"}
    return {"map_kind":cls["kind"],"map_evidence":cls["evidence"],
            "map_authoritative":"true" if cls["authoritative"] else "false",
            "map_warn_count":str(len(cls["warnings"])),
            "map_warnings_md":warn_lines,
            "map_review_json":json.dumps(review,ensure_ascii=False),
            "opening_plan_json":json.dumps(plan,ensure_ascii=False)}
'''

NODE_MAPCLASSIFY = {
    "id": "map_classify", "type": "custom", "position": {"x": 360, "y": -40},
    "data": {
        "type": "code", "title": "1b. 判图 / 告警 (到达性第一·可复核)",
        "code": CODE_MAPCLASSIFY, "code_language": "python3",
        "variables": [{"variable": "map_meta_json", "value_selector": ["start", "map_meta_json"]}],
        "outputs": {
            "map_kind": {"type": "string"},
            "map_evidence": {"type": "string"},
            "map_authoritative": {"type": "string"},
            "map_warn_count": {"type": "string"},
            "map_warnings_md": {"type": "string"},
            "map_review_json": {"type": "string"},
            "opening_plan_json": {"type": "string"},
        },
    },
}

NEW_START_VAR = {
    "variable": "map_meta_json", "label": "map_meta_json (判图元数据-可微调)",
    "type": "paragraph", "required": False, "max_length": 5000,
}

NEW_END_OUTPUTS = [
    ("map_kind", ["map_classify", "map_kind"]),
    ("map_evidence", ["map_classify", "map_evidence"]),
    ("map_authoritative", ["map_classify", "map_authoritative"]),
    ("map_warn_count", ["map_classify", "map_warn_count"]),
    ("map_warnings_md", ["map_classify", "map_warnings_md"]),
    ("map_review_json", ["map_classify", "map_review_json"]),
    ("opening_plan_json", ["map_classify", "opening_plan_json"]),
]


def make_edge(src, tgt, stype, ttype):
    return {
        "id": f"{src}-{tgt}", "source": src, "sourceHandle": "source",
        "target": tgt, "targetHandle": "target", "type": "custom",
        "data": {"sourceType": stype, "targetType": ttype, "isInIteration": False, "isInLoop": False},
        "zIndex": 0,
    }


d = json.load(open(LIVE, encoding="utf-8"))
graph = d["graph"]
nodes = graph["nodes"]
edges = graph["edges"]
ids = [n["id"] for n in nodes]
assert "map_classify" not in ids, "map_classify already present"
start = next(n for n in nodes if n["id"] == "start")
end = next(n for n in nodes if n["id"] == "end")

# 1) start 新增变量（幂等）
if not any(v.get("variable") == "map_meta_json" for v in start["data"]["variables"]):
    start["data"]["variables"].append(dict(NEW_START_VAR))

# 2) 插入 map_classify 节点（放在 start 之后、params 之前）
idx = ids.index("start") + 1
nodes.insert(idx, dict(NODE_MAPCLASSIFY))

# 3) end 新增输出（幂等）
existing = {o.get("variable") for o in end["data"]["outputs"]}
for var, sel in NEW_END_OUTPUTS:
    if var not in existing:
        end["data"]["outputs"].append({"variable": var, "value_selector": sel})

# 4) 边：start→map_classify→end（旁路，不改主链）
if not any(e["id"] == "start-map_classify" for e in edges):
    edges.append(make_edge("start", "map_classify", "start", "code"))
if not any(e["id"] == "map_classify-end" for e in edges):
    edges.append(make_edge("map_classify", "end", "code", "end"))

# Dify draft sync 有乐观锁：必须带当前 hash，否则 409 draft_workflow_not_sync
payload = {"graph": graph, "features": d.get("features", {}), "hash": d.get("hash")}
json.dump(payload, open(OUT, "w", encoding="utf-8"), ensure_ascii=False)
print("hash carried:", d.get("hash"))

print("SAVED", OUT)
print("nodes:", [n["id"] for n in nodes])
print("edges:", len(edges))
print("start vars:", [v.get("variable") for v in start["data"]["variables"]])
print("end outputs:", [o.get("variable") for o in end["data"]["outputs"]])

# 本地自测内联逻辑（exec Code，跑四个用例）
ns = {"json": json}
exec(CODE_MAPCLASSIFY, ns)
main_fn = ns["main"]
for meta in [
    {"land_reachable": True, "map_type": "skirmish"},
    {"land_reachable": False},
    {"water_tiles": 400, "map_type": "skirmish"},
    {"name": "铁锈战争混战联赛：30p湖陆图"},
]:
    r = main_fn(json.dumps(meta, ensure_ascii=False))
    print("TEST", meta, "->", r["map_kind"], r["map_evidence"],
          "warn=", r["map_warn_count"])
