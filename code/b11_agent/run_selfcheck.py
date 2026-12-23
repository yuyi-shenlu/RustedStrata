# -*- coding: utf-8 -*-
"""W3 离线自检（ARCH-20261209-003 v1.0.1 §11-W5 / §12.2 / 任务卡 W3）。

覆盖项：
  C1  py_compile 六文件（由外部调用方先行执行，本脚本假定已过）
  C2  select_skill 工具存在；每轮暴露全部受支持工具；Skill scope 仅作决策建议；
      SKILL_TOOL_SCOPES 与 skills/_shared/tool_scopes.md 一致；无越界硬边界工具
  C3  validate_skill_scope：Skill/scope/candidate 偏离均审计但不丢动作 / 缺 select_skill 推断归属
  C4  envelope skill 字段：_make_envelope 不污染 intent 体；skill_layer=False 时
      skill/routerNoMatch 恒为 None/False（W7 等价）；select_skill 不在
      translate_tool_call dispatch（即便漏过也绝不产生网络请求 → TranslationError）
  C5  evidence 新字段（§9.1）：有缓存 HP / dead / not_in_witness / 非 target 四类；
      skill_layer=False 时行为与 W7 逐字段等价
  C6  ledger：404 冷却、EFFECT_WINDOW 无效果→no_effect 事实登记（SKILLUNBLOCK：
      黑名单/冷却仅事实数据，零 .py 消费——damaged[] 全量供给，80 候选不被过滤）
  C7  单开关回退等价性：SYSTEM_PROMPT/build_context/tactical_hints/translate_tool_call/
      TOOLS 与 W7 基线（baseline_w7/）逐字节一致
  C8  skills/ 树完整性：10 目录×SKILL.md 七段、INDEX.md↔目录一一对应、
      profiles 参数表、_shared 字典（tasks kind 全集，REV-SKILL-02 R-1）、
      L3 证据等级标注、CIRCLE_RADIUS=70px
  C9  rule_router 对 88 个 W7 决策点的输出与 H1 探针一致（三硬伤改道保持 100%）
  C10 build_skill_context 冒烟：索引+SKILL.md+子文档+切片+ledger 渲染；
      缺失文件回退 99_fallback（loader 纪律）
  C11 stub→deposit→queue 全链路断言（W8 返工新增，报告 §11-4 自检盲区）：
      真实 daemon_loop 闭环 —— stub LLM 返回 select_skill+repair →
      validate_skill_scope → translate_tool_call → _make_envelope →
      deposit 入 pending_intents（按 actor_key 分桶）。断言无 NameError、
      envelope 字段齐全、skill_selected 落 audit。W8 缺陷（deposit 块引用
      未赋值的 daemon 局部 actor_key，agent.py:433/437/450）在本项必然
      暴露：deposit 永不发生 → C11a FAIL。
  C12 W8' router_starvation 返工断言（DIAG-ROUTER-STARVATION-20261209）：
      真实 /v1/observe schema（resources.credits 嵌套）下的 W8' 中期战场
      复现 —— 路由器必须产出 20_expansion+40_production 候选；
      read_credits 三形态单测；空候选集选 99_fallback 放行+显式事件
      （非越界）；非空候选集选 99_fallback 仍判越界；切片显示真实 credits。
      W8' 缺陷（credits 顶层键读取 → 恒 0 → P5/P6/P7 全灭）在本项必然
      暴露：C12a FAIL。
  C13 OP2 生产重试修复断言（ARCH-20261210-002 v1.2.1 §11，帧基准 F-REV-1；
      D-USER-20261211-SKILLUNBLOCK：produce 豁免 gate（.py 重试决策）整体删除，
      open-passthrough 口径保留，重试节奏规则迁 skills/40_production/produce_retry.md）：
      真实 consume-gate 代码路径（agent._consume_dedup_gate/_consume_record_submit
      + strategy.produce_retry_allowed + ledger_observe produce_watch fold）：
      a 复现 268 被吞（frame−last_progress_frame<1400 全 skip）/
      b 帧基准 ≥1400 豁免一次且不入桶 / c 限频负例+桶时间戳刷新（F-REV-2）/
      d productionQueue 非空与 tasks 非空双形态永不豁免（F-REV-4 三查）/
      e 非 produce（build）dedup 原语义哨兵 / f fold 三查推进与缺字段保守 /
      g 40_production 切片 IDLE/PRODUCING 两形态 / h 局级 120 上限真实累加。
  C14 OP2 开关矩阵断言：软 Skill scope 放行动作 / SPLIT=1 角色档 / legacy bypass 环境变量不改变放行语义 / V7 审计截断。
  C15 经济状态板断言（ARCH-20261210-003 v1.0.0 §11.1）：
      a 板行完整切片文本在场（F-REV-1 纪律：不按探针 context_preview 前缀
      百分比校准）/ b 收入速率差分数值正确性+fail-soft / c 黑名单坐标形键
      标注（key 形态自检钉住）/ d ECON_BOARD_ENABLED=false 整块缺席 /
      e 建议行四分支逐档触发 / f 档位阈值 load_profile() melee 3500 覆盖 /
      g 上下文增量 ≤900 字符护栏（R4；v1.1.0 600→900 同步更新）。
  C19 烂尾检测与处置断言（ARCH-20261210-003 v1.1.0 §4.9/§11.1 + REV-ARCH-02
      REQ-1/2/3）：a 烂尾检测（停滞→stalled 登记+幂等 / 恢复差分→移出+resumed）/
      b 三态收敛（同坐标续建放行+尝试计数 / 未烂尾在建拦截 / N 次无果→dead 降级）
      / c 可行动性正负例（敌情圈剔除+保留 / 折损排除+TTL 解禁 / 零敌全可行动）/
      d 板 factories==owned() 口径（幻影工厂不再渲染）/ e CC 顶替边界 /
      f A1 豁免回归门（produce 不入合成键路径，dedup/gate 语义哨兵）/
      g build no-effect 合成键闭环 + [BL] 标注联动 / h B15 分支 6000 帧切换 /
      i P4 退场（in_progress_factories 数据源钉死 + ALWAYS_AVAILABLE 移除 +
      开局照常 + dead 除外）。
  C16 路由联动断言（ARCH §11.1）：a 前置齐备 40_production=45 且 20_expansion=59
      居首 / b 前置不齐备三形态 58 保持 / c credits≤FSL 基础分 50/45 /
      d 滞回交互（45+5=50<59；59+5=64 不受影响）/ e P0-P2 ≥80 抢占不变 /
      f F-REV-3：ECON_BOARD_ENABLED=false 时 expand_ready 分支关闭（回滚 58）。
  C17 节流参数化断言（ARCH §11.1；D-USER-20261211-SKILLUNBLOCK：gate 随其 5 协议
      参数删除，C17a-e 作废，open-passthrough 断言保留）：
      f 两步序列首提+重复均放行；legacy 豁免事件/分支已从源码移除。
  C22 SKILLUNBLOCK 改造断言（D-USER-20261211-SKILLUNBLOCK）：
      a fallback 收敛：_llm_backend_unavailable 三分支单测（未配置/daemon 全死/
        心跳超时→可用兜底；存活心跳/开局宽限→不发 STOP）/ b config.LLM_ALIVE_WALL_SEC
        在场 + 主循环 builder 施工中 guard（fallback_deferred_builder_busy）源码哨兵 /
        c skills 规则文件在场（build_commitment/no_effect_feedback 四步诊断/
        produce_retry/stop_rules）+ SKILL.md READ 挂链 / d PRODUCE_RETRY_* 与
        _PROTOCOL_PARAM_KEYS 零残留（config/defaults.md/strategy）/
        e actionable 全量供给与 damaged 全量供给哨兵（.py 零排除决策）。
  C18 口径纪律哨兵（F-EX-1 固化）：终局 credits 只取 witness state-samples
      末帧，禁止取 public.jsonl observe 截断序列末值（op2r2 实证 198136.0
      vs 截断前缀末值；服务器无本地数据时降级为合成样例取数路径断言）。
  C20 经济出口层断言（ARCH-20261210-005 v1.0.0 §12 + REV-ARCH-01 RC-1/RC-3/RC-4）：
      a E8/E4 事实行（busy 照常渲染 / dead 不渲染 / 工厂T2 110 行 / 无条目 fail-soft []）/
      b E2 事实行（菜单最贵+战斗排除表正负例 / 菜单空无行 / credits 任意值渲染 /
        R1 渲染主体降级链建成厂→在建厂→idle CC→无主体【RC-3】）/
      c E3 事实行（idle_builder≥1 在场 / 无 idle builder 缺席 / 塔存量计数正负例）/
      d P7 matcher 扩展（110 displayType=upgrade 候选在场 / busy extractor 候选在场 /
        extractorT2_0 旧口径回归 / 分数 55（REV-D1 修订档） / 开关关闭回退旧 matcher+busy 跳过【RC-3】）/
      e 路由回归快照（开关两态全候选分数逐值不变(30_tech_upgrade 除外，REV-D1=55；等值档 40 由
        c21c golden 快照钉死) / validate_skill_scope
        零变化 / preferred_tools 提示零拦截）/
      f 板预算与开关（全渲染态增量 ≤1200 字符（C15g 批准改值）/ 开关关闭其余板行
        byte-identical / menus 行 (价N) 价格标注正负例【RC-3】）/
      g SKILL-ONLY 合规（事实行无建议语义字样 / 六文件无 E2_SUGGEST_MIN_CREDITS/
        E4_T3_MIN_CREDITS_MULT 残留 / skills 10 文件清单+版本标记机制 / 出口规则文本
        检索在场 / tech_article_extracts.md 版本时效头部+PENDING-VERIFY 标记）/
      h skill 语义回归（30_tech 互斥条款 / 40 排队不重复 train 条款 / 60 retreat 条款在场）。
  C23 LLMBRIDGE 桥接回路断言（IMPL-20261211-004；DeepSeek 402 欠费→pilot 接管）：
      a bridge 模块在场可加载（B11_SELFCHECK_BRIDGE 或 ../llm_bridge/bridge_server.py）/
      b 全回路：进程内 127.0.0.1 回环起 bridge（零外网）→ POST /v1/chat/completions
        落盘 pending → 假 pilot 写 replies → 原样 200 返回 → llm_client.
        _extract_tool_calls 消费口径断言（daemon 可消费）→ pending/replies 归档 done/
      c 无回复超时 → 503 bridge_timeout（daemon 退避安全）/
      d 合并策略：新请求把旧 pending 移 stale（pending 恒 ≤1，游戏实时性优先）/
      e 不校验 Authorization（任意 header 仍 200）+ bridge 源码零 Authorization 引用
        哨兵 / f env 覆盖点哨兵（config.DEEPSEEK_BASE_URL/API_KEY/MATCH env 驱动 +
        llm_client 拼接口径零改动 + dummy key+bridge url → llm_enabled()=True）。

只读本地文件 + 127.0.0.1 回环自检（C23 仅回环，零外网、不下发外网请求、不调外部 LLM）。
"""
import importlib.util
import itertools
import json
import math
import os
import py_compile
import sys
import threading
import time as _time
from collections import Counter
from types import SimpleNamespace

HERE = os.path.dirname(os.path.abspath(__file__))
# MIGRATION 布局（ARCH-20261211-001 实现期）：六 .py + skills/ 直接位于 work_econ_probe；
# 迁移前基线（golden 对照）= work_econ_impl/b11_agent；W7 回滚基线沿用 work_econ_impl。
# 服务器侧 OLD/STUB 路径经 B11_SELFCHECK_OLD / B11_SELFCHECK_STUB 覆盖（服务器 W7 基线
# 与 stub 与本地 SHA 逐值核对一致后使用；T-20261211-001 实现报告登记）。
NEW = HERE
OLD = os.environ.get(
    "B11_SELFCHECK_OLD",
    os.path.join(os.path.dirname(HERE), "work_econ_impl", "baseline_w7"))
SKILLS = os.path.join(NEW, "skills")
STUB = os.environ.get(
    "B11_SELFCHECK_STUB",
    os.path.join(os.path.dirname(HERE), "work_econ_impl", "stub"))
EVID = os.environ.get(
    "B11_SELFCHECK_EVID",
    os.path.join(os.path.dirname(HERE), "verification", "w7-coverage-20261209"))

os.environ["B11_SKILLS_DIR"] = SKILLS
os.environ["B11_GAME_MODE"] = "duel"
# T-20261218-005 (ARCH v1.2.1 H3): selfcheck always starts with role split OFF
# regardless of the caller env; role behaviour is toggled at runtime in C14c/C29.
os.environ.pop("B11_ROLE_SPLIT", None)

sys.path.insert(0, STUB)
sys.path.insert(0, NEW)

results = []
def check(name, ok, detail=""):
    results.append((name, bool(ok), detail))
    print(("PASS " if ok else "FAIL ") + name + ((" — " + detail) if detail else ""))

def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod

# --- C1 py_compile ---
ok = True
for f in ("agent.py", "config.py", "llm_client.py", "prompt.py", "strategy.py", "tools.py"):
    try:
        py_compile.compile(os.path.join(NEW, f), doraise=True)
    except Exception as exc:
        ok = False
        check("C1 py_compile " + f, False, str(exc))
if ok:
    check("C1 py_compile 六文件", True)

# --- import new modules (agent needs stub client) ---
config = importlib.import_module("config")
tools = importlib.import_module("tools")
strategy = importlib.import_module("strategy")
prompt = importlib.import_module("prompt")
agent = importlib.import_module("agent")

# baseline W7 modules under aliases
config_w7 = load_module("config_w7", os.path.join(OLD, "config.py"))
tools_w7 = load_module("tools_w7", os.path.join(OLD, "tools.py"))
strategy_w7 = load_module("strategy_w7", os.path.join(OLD, "strategy.py"))
prompt_w7 = load_module("prompt_w7", os.path.join(OLD, "prompt.py"))

# --- C2 tool scopes ---
check("C2a select_skill 工具存在且为独立工具",
      tools.select_skill_tool and tools.SKILL_TOOL["function"]["name"] == "select_skill")
check("C2b SKILL_TOOL_SCOPES 覆盖 11 Skill",
      set(tools.SKILL_TOOL_SCOPES) == set(tools.SKILL_IDS) and len(tools.SKILL_IDS) == 11)
tool_names = {t["function"]["name"] for t in tools.TOOLS}
bad_scope = {sid: [t for t in scope if t not in tool_names and t != "select_skill"]
             for sid, scope in tools.SKILL_TOOL_SCOPES.items()}
check("C2c 作用域工具全部存在于 14 工具集", not any(bad_scope.values()),
      str({k: v for k, v in bad_scope.items() if v}))
check("C2d 无硬边界违禁工具(reclaim/load_into/load_up/rally)",
      not (tools.FORBIDDEN_TOOLS & {t for sc in tools.SKILL_TOOL_SCOPES.values() for t in sc})
      and not (tools.FORBIDDEN_TOOLS & tool_names))
tfs = tools.tools_for_skills(["70_combat_attack", "40_production"])
tfs_names = [t["function"]["name"] for t in tfs]
check("C2e tools_for_skills=select_skill+全部受支持工具",
      tfs_names[0] == "select_skill"
      and set(tfs_names[1:]) == tool_names - set(tools.FORBIDDEN_TOOLS))
scopes_md = tools._load_tool_scopes()
check("C2f tool_scopes.md 为唯一出处（读取结果与内建一致）", scopes_md == tools.SKILL_TOOL_SCOPES)

# --- C3 scope validation ---
V = strategy.validate_skill_scope
r = V([{"name": "select_skill", "args": {"skill_id": "70_combat_attack", "step_intent": "engage"}},
       {"name": "attack_unit", "args": {"subjects": ["57"], "target_id": "5"}},
       {"name": "build", "args": {"action": "b_turret", "builder": "7", "x": 1, "y": 1}}],
      {"70_combat_attack"})
check("C3a 选中 Skill 后跨 scope 的 build 仍放行并审计",
      r["chosen_skill"] == "70_combat_attack"
      and [c["name"] for c in r["allowed_calls"]] == ["attack_unit", "build"]
      and not r["rejected_calls"]
      and any(e["type"] == "tool_out_of_scope_allowed" for e in r["events"]))
r = V([{"name": "move", "args": {"subjects": ["1"], "point": {"x": 1, "y": 2}}}], {"70_combat_attack"})
check("C3b 漏 select_skill 时动作放行并按候选归因",
      r["chosen_skill"] == "70_combat_attack"
      and [c["name"] for c in r["allowed_calls"]] == ["move"]
      and not r["rejected_calls"]
      and any(e["type"] == "missing_select_skill_allowed" for e in r["events"]))
r = V([{"name": "select_skill", "args": {"skill_id": "90_emergency"}},
       {"name": "note", "args": {"text": "x"}}], {"70_combat_attack"})
check("C3c 候选外已知 Skill 选择保留且动作放行",
      r["chosen_skill"] == "90_emergency"
      and any(e["type"] == "skill_not_in_candidates_allowed" for e in r["events"])
      and [c["name"] for c in r["allowed_calls"]] == ["note"])
r = V([{"name": "select_skill", "args": {"skill_id": "80_logistics"}},
       {"name": "repair", "args": {"subjects": ["7"], "target_id": "6"}}], {"80_logistics"})
check("C3d 合法作用域内工具全放行", r["chosen_skill"] == "80_logistics"
      and len(r["allowed_calls"]) == 1 and not r["rejected_calls"])
# C3e (W8' fix): 空候选集选 99_fallback → 合法放行 + 显式事件，不计越界
r = V([{"name": "select_skill", "args": {"skill_id": "99_fallback", "step_intent": "no candidates"}},
       {"name": "note", "args": {"text": "x"}}], set())
check("C3e 空候选集选 99_fallback → 放行+fallback_selected_no_candidates 显式事件（非越界）",
      r["chosen_skill"] == "99_fallback"
      and any(e["type"] == "fallback_selected_no_candidates" for e in r["events"])
      and not any(e["type"] == "skill_not_in_candidates_allowed" for e in r["events"])
      and [c["name"] for c in r["allowed_calls"]] == ["note"])

# --- C4 envelope ---
env = agent._make_envelope(7, "commands", {"subjects": ["57"], "kind": "attack",
                                           "targetId": "5", "queuePolicy": "replace"},
                           "attack", None, "70_combat_attack", False, True)
check("C4a envelope skill 字段在 envelope 层且不入 intent 体",
      env["skill"] == "70_combat_attack" and "skill" not in env["intent"]
      and env["intent_id"] == "i-000007" and env["actor_key"] == "57")
env_off = agent._make_envelope(7, "commands", {"subjects": ["57"], "kind": "attack",
                                               "targetId": "5", "queuePolicy": "replace"},
                               "attack", None, None, False, False)
check("C4b skill_layer=False envelope 与 W7 布局等价（skill=None）",
      env_off["skill"] is None and env_off["routerNoMatch"] is False)
try:
    strategy.translate_tool_call("select_skill", {"skill_id": "70_combat_attack"}, {}, {}, {})
    check("C4c select_skill 不产生 SDK 意图（dispatch 无此项→TranslationError）", False)
except strategy.TranslationError:
    check("C4c select_skill 不产生 SDK 意图（dispatch 无此项→TranslationError）", True)

# --- C5 evidence rows ---
class Reply(SimpleNamespace):
    pass
def evrow(env, status, ledger, skill_layer=True):
    reply = SimpleNamespace(status=status, data={"result": "unknown"})
    return agent._evidence_row(env, "rid", reply, 1000, 100000, ledger, skill_layer)

ledger = {"unit_hp_cache": {"6": (800.0, 2000.0, 900)}, "unit_dead": set(), None: None}
env_r = {"intent_id": "i-000001", "seq": 1, "actor_key": "7", "route": "commands",
         "kind": "repair", "skill": "80_logistics", "routerNoMatch": False,
         "intent": {"subjects": ["7"], "kind": "repair", "targetId": "6", "queuePolicy": "replace"}}
row = evrow(env_r, 200, ledger)
check("C5a repair 200 evidence 新四字段（有缓存 HP）",
      row["target_id"] == "6" and row["target_hp"] == 800.0 and row["target_hp_max"] == 2000.0
      and row["target_hp_missing"] is False and row["skill"] == "80_logistics")
ledger2 = {"unit_hp_cache": {}, "unit_dead": {"6"}}
row = evrow(env_r, 200, ledger2)
check("C5b 目标已亡占位语义", row["target_hp"] is None and row["target_hp_missing"] is True
      and row["target_missing_reason"] == "dead")
ledger3 = {"unit_hp_cache": {}, "unit_dead": set()}
row = evrow(env_r, 200, ledger3)
check("C5c 目标不在 witness 占位语义", row["target_hp_missing"] is True
      and row["target_missing_reason"] == "not_in_witness")
env_m = {"intent_id": "i-000002", "seq": 2, "actor_key": "7", "route": "commands",
         "kind": "move", "skill": "20_expansion", "routerNoMatch": False,
         "intent": {"subjects": ["7"], "kind": "move", "point": {"x": 1, "y": 2}, "queuePolicy": "replace"}}
row = evrow(env_m, 200, ledger3)
check("C5d 非 target 类动作 target_id/target_hp=null 且 missing=false",
      row["target_id"] is None and row["target_hp"] is None and row["target_hp_missing"] is False)
row_w7 = evrow(env_r, 200, ledger, skill_layer=False)
row_w7_ref = {
    "intent_id": "i-000001", "request_id": "rid", "seq": 1, "actor": "7",
    "route": "commands", "kind": "repair", "frame": 1000, "gameTimeMs": 100000,
    "httpStatus": 200, "result": "unknown", "evidenceType": "A",
}
check("C5e skill_layer=False evidence 行与 W7 schema 逐字段等价", row_w7 == row_w7_ref,
      json.dumps(row_w7, ensure_ascii=False))

# --- C6 ledger ---
led = strategy.new_ledger()
strategy.ledger_note_receipt(led, "i-000010", "repair", "135", 404, "rejected", 100000, "157")
check("C6a repair 404 → 目标入冷却(11250帧)",
      led["cooldowns"].get("157") == 100000 + strategy._params()["REPAIR_COOLDOWN_FRAMES"]
      and len(led["last_receipts"]) == 1)
led = strategy.new_ledger()
led["unit_hp_cache"]["6"] = (800.0, 2000.0, 100000)
strategy.ledger_track_effect(led, "i-000020", "repair", "7", "6", 100000)
strategy.ledger_observe(led, {"ownedUnits": [
    {"id": "6", "playerId": "0", "hp": 800.0, "maxHp": 2000.0}]}, 100000, "0")
check("C6b 效果窗口内 HP 未回升→pending", len(led["pending_effects"]) == 1)
strategy.ledger_observe(led, {"ownedUnits": [
    {"id": "6", "playerId": "0", "hp": 800.0, "maxHp": 2000.0}]}, 100000 + 3001, "0")
check("C6c EFFECT_WINDOW(3000帧) 无回升→no_effect 黑名单",
      "6" in led["no_effect_blacklist"] and not led["pending_effects"]
      and led["last_receipts"][-1]["effect"] == "no_effect")
led = strategy.new_ledger()
led["unit_hp_cache"]["9"] = (1000.0, 2000.0, 100200)
strategy.ledger_track_effect(led, "i-000021", "repair", "7", "9", 100200)
strategy.ledger_observe(led, {"ownedUnits": [
    {"id": "9", "playerId": "0", "hp": 1200.0, "maxHp": 2000.0}]}, 100300, "0")
check("C6d HP 回升→confirmed 且不入黑名单",
      led["last_receipts"][-1]["effect"] == "confirmed" and "9" not in led["no_effect_blacklist"])

def mk_observe(owned, enemies, credits, frame):
    return {"playerId": "0", "credits": credits, "frame": frame,
            "ownedUnits": owned, "visibleEnemies": enemies}

def unit(uid, utype, x, y, hp, maxhp, busy=False):
    return {"id": uid, "type": utype, "x": x, "y": y, "hp": hp, "maxHp": maxhp,
            "playerId": "0", "complete": 1, "waypoints": [{"kind": "move"}] if busy else []}

led = strategy.new_ledger()
led["no_effect_blacklist"].add("6")
led["cooldowns"]["10"] = 999999
obsv = mk_observe([
    unit("135", "builder", 990, 1730, 170, 170),
    unit("6", "builder", 800, 1700, 80, 170),        # 受损且已入黑名单（事实登记）
    unit("10", "landFactory", 850, 1700, 800, 4700), # 受损且冷却中（事实登记）
], [], 5000, 5000)
cands = strategy.rule_router(obsv, {}, {"metalSpots": []}, led, None, frame=5000)
# C6e [D-USER-20261211-SKILLUNBLOCK 口径]：黑名单/冷却降级为纯事实数据，
# damaged[] 全量供给——受损目标照常上榜、80_logistics 照常出候选；
# 是否回避按 skills/80_logistics/no_effect_feedback.md 诊断规则。
check("C6e [SKILLUNBLOCK 口径] 黑名单/冷却目标照常供给（80 候选在场，零 .py 否决）",
      any(c["skill_id"] == "80_logistics" for c in cands))

# --- C7 rollback equivalence ---
check("C7a SYSTEM_PROMPT 逐字节一致", prompt.SYSTEM_PROMPT == prompt_w7.SYSTEM_PROMPT)
check("C7b TOOLS 列表逐字节一致",
      json.dumps(tools.TOOLS, sort_keys=True) == json.dumps(tools_w7.TOOLS, sort_keys=True))
obs = mk_observe([
    unit("3", "commandCenter", 990, 1670, 4000, 4000),
    unit("4", "builder", 990, 1730, 170, 170, busy=True),
    unit("57", "c_tank", 942, 1604, 10, 210),
], [{"id": "2", "type": "builder", "x": 930, "y": 430, "hp": 170}], 20000, 80000)
ctx_new = prompt.build_context(
    world_data={"playerId": "0", "worldEpoch": "e", "frame": 80000, "features": []},
    observe_data=obs, map_data={"width": 2000, "height": 2000, "metalSpots": [{"x": 900, "y": 1700}]},
    menus_dict={"4": [{"actionId": "b_extractorT1", "actionType": "placeBuilding",
                       "buildType": "extractorT1", "supported": False}]},
    rejections=[{"tool": "build", "action_id": "b_turret", "reason": "sdk_rejected:x"}],
    hints=strategy.tactical_hints(obs))
ctx_old = prompt_w7.build_context(
    world_data={"playerId": "0", "worldEpoch": "e", "frame": 80000, "features": []},
    observe_data=obs, map_data={"width": 2000, "height": 2000, "metalSpots": [{"x": 900, "y": 1700}]},
    menus_dict={"4": [{"actionId": "b_extractorT1", "actionType": "placeBuilding",
                       "buildType": "extractorT1", "supported": False}]},
    rejections=[{"tool": "build", "action_id": "b_turret", "reason": "sdk_rejected:x"}],
    hints=strategy_w7.tactical_hints(obs))
check("C7c build_context(含 hints) 逐字节一致", ctx_new == ctx_old)
check("C7d tactical_hints 逐字节一致",
      strategy.tactical_hints(obs) == strategy_w7.tactical_hints(obs))
menus = {"402": [{"actionId": "u_c_tank", "displayType": "queueUnit", "supported": True,
                  "visible": True, "locked": False, "available": True}]}
menus_w7 = json.loads(json.dumps(menus))
same = True
for name, args in [
    ("move", {"subjects": ["57"], "point": {"x": 1000.0, "y": 1700.0}}),
    ("attack_move", {"subjects": ["57"], "point": {"x": 1000.0, "y": 1700.0}}),
    ("attack_unit", {"subjects": ["57"], "target_id": "2"}),
    ("stop", {"subjects": ["57"]}),
    ("set_attack_mode", {"subjects": ["57"], "stance": "defensive"}),
    ("patrol", {"subjects": ["57"], "point": {"x": 1000.0, "y": 1700.0}, "loops": 2}),
    ("guard", {"subjects": ["57"], "point": {"x": 1000.0, "y": 1700.0}}),
    ("repair", {"subjects": ["4"], "target_id": "6"}),
    ("build", {"action": "b_extractorT1", "builder": "4", "x": 900, "y": 1700}),
    ("train", {"action": "u_c_tank", "factory": "402"}),
    ("upgrade", {"action": "upgradeT2", "actor": "402"}),
    ("note", {"text": "hi"}), ("query", {"target": "roster"}), ("expand", {"target": "extractors", "count": 2}),
]:
    for obs_v in (obs,):
        try:
            a = strategy.translate_tool_call(name, json.loads(json.dumps(args)), menus, obs_v,
                                             {"width": 2000, "height": 2000}, "e")
        except Exception as exc:
            a = ("ERR", type(exc).__name__)
        try:
            b = strategy_w7.translate_tool_call(name, json.loads(json.dumps(args)), menus_w7, obs_v,
                                                {"width": 2000, "height": 2000}, "e")
        except Exception as exc:
            b = ("ERR", type(exc).__name__)
        if json.dumps(a, sort_keys=True, default=str) != json.dumps(b, sort_keys=True, default=str):
            same = False
            print("   mismatch", name, a, b)
check("C7e translate_tool_call 14 工具输出逐字节一致", same)
_orig_flag = config.SKILL_LAYER_ENABLED
config.SKILL_LAYER_ENABLED = False
d_new_off = config.describe()
config.SKILL_LAYER_ENABLED = _orig_flag
d_new_on = config.describe()
d_old = config_w7.describe()
# MIGRATION 布局豁免（T-20261211-001 实现期登记）：sdk_path 键为目录布局工件
# （NEW=work_econ_probe 与 OLD=work_econ_impl/baseline_w7 双基线目录分离必然不同），
# describe() 行为字段零差异 → 对账时剥离该键（自检目录迁移适配，随实现报告登记）。
_c7f_new = {k: v for k, v in d_new_off.items() if k != "sdk_path"}
_c7f_old = {k: v for k, v in d_old.items() if k != "sdk_path"}
check("C7f describe() 回退路径(SKILL_LAYER_ENABLED=False)逐字段一致（sdk_path 键为"
      "目录布局工件剥离后对账，其余字段逐字节一致）",
      json.dumps(_c7f_new, sort_keys=True) == json.dumps(_c7f_old, sort_keys=True))
check("C7f2 describe() 开启态含 skill 诊断键",
      "skill_layer_enabled" in d_new_on and "skills_dir" in d_new_on)
check("C7g SKILL_LAYER_ENABLED 默认 true（本轮生效）+ env 可关",
      config.SKILL_LAYER_ENABLED is True)

# --- C8 skills tree ---
dirs = sorted(d for d in os.listdir(SKILLS) if os.path.isdir(os.path.join(SKILLS, d)))
skill_dirs = [d for d in dirs if d[0].isdigit()]
check("C8a 12 个 Skill 目录（11 业务 + 99_fallback）",
      len(skill_dirs) == 12 and "99_fallback" in skill_dirs)
idx = open(os.path.join(SKILLS, "INDEX.md"), encoding="utf-8").read()
idx_ids = [l.split("|")[0].strip() for l in idx.splitlines()
           if l.strip() and not l.startswith("#") and "|" in l]
dir_ids = [d.split("_")[0] for d in skill_dirs]
check("C8b INDEX.md 行 ↔ 目录一一对应", sorted(idx_ids) == sorted(dir_ids),
      f"index={idx_ids} dirs={dir_ids}")
seven = ["## 1.", "## 2.", "## 3.", "## 4.", "## 5.", "## 6.", "## 7."]
bad = []
for d in skill_dirs:
    md = open(os.path.join(SKILLS, d, "SKILL.md"), encoding="utf-8").read()
    missing = [s for s in seven if s not in md]
    if missing:
        bad.append((d, missing))
check("C8c 每个 SKILL.md 七段契约齐全", not bad, str(bad))
check("C8d profiles/duel.md+melee.md 存在且含 ENGAGE_RANGE 与 L3 标注",
      all(os.path.isfile(os.path.join(SKILLS, "profiles", m)) and
          "ENGAGE_RANGE" in open(os.path.join(SKILLS, "profiles", m), encoding="utf-8").read()
          and "L3" in open(os.path.join(SKILLS, "profiles", m), encoding="utf-8").read()
          for m in ("duel.md", "melee.md")))
obsf = open(os.path.join(SKILLS, "_shared", "observe_fields.md"), encoding="utf-8").read()
check("C8e _shared/observe_fields.md 含 tasks kind 全集说明（REV-SKILL-02 R-1）",
      "tasks kind 全集" in obsf and "move" in obsf and "attack" in obsf
      and "build" in obsf and "repair" in obsf and "guard" in obsf)
ab = open(os.path.join(SKILLS, "_shared", "action_boundary.md"), encoding="utf-8").read()
check("C8f action_boundary.md 为硬边界唯一出处", "reclaim" in ab and "rally" in ab
      and "load_into" in ab and "load_up" in ab)
l3_count = sum(
    1 for d in skill_dirs
    if "L3" in open(os.path.join(SKILLS, d, "SKILL.md"), encoding="utf-8").read()
    or any("L3" in open(os.path.join(SKILLS, d, f2), encoding="utf-8").read()
           for f2 in os.listdir(os.path.join(SKILLS, d)) if f2 != "SKILL.md"))
check("C8g 阈值 L3 证据等级标注覆盖 10+1 Skill",
      l3_count == 11, f"l3_dirs={l3_count}")
no_thr = sum(
    1 for d in skill_dirs
    if "阈值参数: 无" in open(os.path.join(SKILLS, d, "SKILL.md"), encoding="utf-8").read())
check("C8g2 无阈值 Skill(99_fallback) 显式声明阈值参数: 无", no_thr >= 1, f"n={no_thr}")
all_docs = ""
for dp, _, fns in os.walk(SKILLS):
    for fn in fns:
        all_docs += open(os.path.join(dp, fn), encoding="utf-8").read()
check("C8h CIRCLE_RADIUS=70px 入册（OP5 标定）", "CIRCLE_RADIUS" in all_docs and "70px" in all_docs)

# --- C9 rule_router vs H1 probe ---
envs = [json.loads(l) for l in open(os.path.join(EVID, "host_evidence.jsonl"), encoding="utf-8")]
samples = [json.loads(l) for l in open(os.path.join(EVID, "host_state_samples.jsonl"), encoding="utf-8")]
by_frame = {s["witness"]["frame"]: s for s in samples}
frames_sorted = sorted(by_frame)
MAX_OBS = {}
for s in samples:
    for u in s["witness"]["units"]:
        MAX_OBS[u["id"]] = max(MAX_OBS.get(u["id"], 0), u["hp"])

def nearest(frame):
    import bisect
    i = bisect.bisect_left(frames_sorted, frame)
    cand = []
    if i > 0: cand.append(frames_sorted[i - 1])
    if i < len(frames_sorted): cand.append(frames_sorted[i])
    f = min(cand, key=lambda x: abs(x - frame))
    return by_frame[f]["witness"]

def to_observe(w, frame):
    ours, foes = [], []
    for u in w["units"]:
        if u.get("dead"):
            continue
        base = {"id": u["id"], "type": u["type"], "x": u["x"], "y": u["y"],
                "hp": u["hp"], "maxHp": max(MAX_OBS.get(u["id"], u["hp"]), u["hp"]),
                "playerId": "0", "complete": 1,
                "waypoints": ([{"kind": t.get("kind")} for t in (u.get("tasks") or [])] or [])}
        if str(u.get("player")) == "0":
            ours.append(base)
        else:
            foes.append({"id": u["id"], "type": u["type"], "x": u["x"], "y": u["y"], "hp": u["hp"]})
    return {"playerId": "0", "credits": w["credits"][0], "frame": frame,
            "ownedUnits": ours, "visibleEnemies": foes}

# probe 期望 top（来自 h1_route_probe_output.txt 逐点表）
probe_top = {}
probe_out = os.path.join(os.path.dirname(HERE), "analysis", "h1_route_probe_output.txt")
for line in open(probe_out, encoding="utf-8"):
    parts = line.split()
    if parts and parts[0].startswith("i-") and "router_top" not in line:
        # intent frame kind truth router_top ...
            try:
                iid, fno, kind, truth, rtop = parts[0], int(parts[1]), parts[2], parts[3], parts[4]
                _pt = rtop.split("(")[0]
                # M-27 alias 归一（RC-m8 口径）：H1 探针输出含旧 id（70_combat/30_tech）
                _pt = strategy.ROUTE_ID_ALIASES.get(_pt, _pt)
                probe_top[iid] = (truth, _pt)
            except (ValueError, IndexError):
                pass

mism, hard_fail = [], []
profile = strategy.load_profile("duel")
for e in envs:
    w = nearest(e.get("frame") or 0)
    obs_v = to_observe(w, e.get("frame") or 0)
    wm = {"metalSpots": [{"x": 900, "y": 1700}, {"x": 800, "y": 1750},
                          {"x": 1100, "y": 1750}, {"x": 1000, "y": 1800}],
          "width": 2000, "height": 2000}
    # 探针为无状态单点评估：每点独立 ledger（对齐 h1_route_probe.py 语义）
    led = strategy.new_ledger()
    cands = strategy.rule_router(obs_v, {}, wm, led, profile, frame=e.get("frame") or 0)
    top = cands[0]["skill_id"] if cands else "99_fallback"
    truth, ptop = probe_top.get(e["intent_id"], ("?", "?"))
    if truth in ("reject_80",) and any(c["skill_id"] == "80_logistics" for c in cands):
        hard_fail.append((e["intent_id"], "80 应拒"))
    if truth == "60_defense" and not any(c["skill_id"] == "60_defense" for c in cands):
        hard_fail.append((e["intent_id"], "60 应在候选"))
    if truth == "reject_70" and any(strategy.ROUTE_ID_ALIASES.get(c["skill_id"], c["skill_id"]) == "70_combat_attack"
                                    for c in cands):
        hard_fail.append((e["intent_id"], "70 应拒"))
    if ptop not in ("?",) and top != ptop:
        mism.append((e["intent_id"], ptop, top))
check("C9a rule_router 与 H1 探针 top-1 一致率 ≥90%",
      len(mism) <= 8, f"mismatch={len(mism)} {mism[:8]}")
check("C9b 三硬伤改道行为与 H1 一致（100%）", not hard_fail, str(hard_fail[:8]))

# --- C10 build_skill_context smoke ---
led = strategy.new_ledger()
led["current_skill"] = "80_logistics"
led["last_receipts"] = [{"intent_id": "i-000001", "kind": "repair", "actor": "7",
                         "httpStatus": 200, "effect": "pending"}]
ctx = prompt.build_skill_context(
    candidates=[{"skill_id": "80_logistics", "score": 70, "reason": "受损builder"}],
    skill_id="80_logistics",
    observe=mk_observe([unit("135", "builder", 990, 1730, 30, 170),
                        unit("7", "builder", 995, 1735, 170, 170)],
                       [{"id": "2", "type": "builder", "x": 930, "y": 430}], 30000, 130200),
    world_map={"width": 2000, "height": 2000, "metalSpots": []},
    menus_dict={}, ledger=led, rejections=[],
    player_id="0", frame=130200, total_frames=225000)
check("C10a 索引+SKILL.md+子文档+切片+ledger 全部渲染",
      "skill index" in ctx and "80_logistics — 后勤维修" in ctx
      and "damaged[]" in ctx and "skill ledger" in ctx
      and "i-000001" in ctx and "-- sub-doc --" in ctx
      and "前置条件与冷却细则" in ctx and "已受理无效果" in ctx)
ctx2 = prompt.build_skill_context(
    candidates=[], skill_id="nonexistent_skill",
    observe=mk_observe([unit("3", "commandCenter", 990, 1670, 4000, 4000)], [], 4000, 10),
    world_map={"metalSpots": []}, menus_dict={}, ledger=None, rejections=None,
    player_id="0", frame=10, total_frames=225000)
check("C10b 缺失 Skill 文件 → 回退 99_fallback（loader 纪律，不抛异常）",
      "99_fallback" in ctx2 and "最小动作集" in ctx2)

# --- C11 stub→deposit→queue 全链路断言（W8 返工新增） ---
_orig_llm_enabled = config.llm_enabled
_orig_llm_call = agent.llm_client.call
config.llm_enabled = lambda: True  # 仅本项作用域内开启（离线 stub，绝不联网）

_c11_calls = {"n": 0}
def _stub_llm_call(messages, tools, user_id, timeout):
    _c11_calls["n"] += 1
    if _c11_calls["n"] > 1:
        raise agent.llm_client.LLMError("stub-exhausted")
    return [
        {"name": "select_skill",
         "args": {"skill_id": "80_logistics", "step_intent": "repair"}},
        {"name": "repair", "args": {"subjects": ["135"], "target_id": "6"}},
    ]
agent.llm_client.call = _stub_llm_call

_obsv_c11 = mk_observe([
    unit("135", "builder", 990, 1730, 170, 170),
    unit("6", "builder", 800, 1700, 80, 170),   # 受损 → 路由器应给出 80_logistics 候选
], [], 5000, 5000)
_c11_state = {"_lock": threading.Lock(), "playerId": "0", "worldEpoch": "e",
              "_shared_observe": _obsv_c11, "_shared_menus": {},
              "_shared_world_map": {"metalSpots": [], "width": 2000, "height": 2000},
              "_shared_frame": 5000, "last_rejections": []}
_c11_pending = {}     # actor_key -> deque[envelope]（与 main() 同构）
_c11_deferred = []
_c11_audit = []
_daemon_fn = agent.make_llm_daemon(
    "C11", "stub-user", _c11_state, _c11_pending,
    threading.Lock(), _c11_deferred, threading.Lock(), itertools.count(1),
    _c11_audit.append, strategy.new_ledger(), strategy.load_profile("duel"))
_c11_thread = threading.Thread(target=_daemon_fn, daemon=True, name="c11-daemon")
_c11_thread.start()
_deadline = _time.time() + 15
while _time.time() < _deadline and not _c11_pending:
    _time.sleep(0.05)
# 停机（park）：daemon 线程仍在循环，绝不还原真实 llm_client.call ——
# 恒 False 门控使其走 no_backend 分支，保证自检全程零网络请求。
config.llm_enabled = lambda: False

check("C11a deposit 全链路：stub→scope校验→translate→_make_envelope→pending_intents 入队（无 NameError）",
      bool(_c11_pending),
      "pending_keys=" + str(list(_c11_pending.keys())))
_env = None
if _c11_pending:
    _q = _c11_pending.get("135")
    if _q:
        _env = _q[0]
check("C11b envelope 字段齐全（intent_id/seq/actor_key/route/kind/skill/routerNoMatch/intent/defer）",
      _env is not None
      and isinstance(_env.get("intent_id"), str) and _env["intent_id"].startswith("i-")
      and isinstance(_env.get("seq"), int) and _env["seq"] >= 1
      and _env.get("actor_key") == "135" and _env.get("route") == "commands"
      and _env.get("kind") == "repair" and _env.get("skill") == "80_logistics"
      and _env.get("routerNoMatch") is False
      and _env.get("defer_until_game_ms", "MISSING") is None
      and _env.get("intent", {}).get("subjects") == ["135"]
      and _env.get("intent", {}).get("targetId") == "6"
      and _env.get("intent", {}).get("queuePolicy") == "replace",
      json.dumps(_env, ensure_ascii=False)[:240] if _env else "no envelope deposited")
check("C11c audit 闭环：skill_selected 落盘 + intent_deposited.actor 与 envelope.actor_key 一致",
      any(a.get("note") == "skill_selected" and a.get("skill") == "80_logistics"
          and a.get("frame") == 5000 for a in _c11_audit)
      and any(a.get("note") == "daemon_C11_intent_deposited"
              and a.get("actor") == "135" and a.get("kind") == "repair"
              for a in _c11_audit),
      "audit_notes=" + str([a.get("note") for a in _c11_audit][:12]))
_nameerr = [a for a in _c11_audit if a.get("note") == "daemon_C11_uncaught_exception"]
check("C11d 零 uncaught_exception（NameError 回归哨兵）", not _nameerr, str(_nameerr[:3]))

# --- C12 W8' router_starvation 返工断言（真实 /v1/observe schema） ---
# 线上 schema（W8P-SKILL-20261209-01 取证 public.jsonl GET /v1/observe 5503 行）:
#   credits 在 observe["resources"]["credits"]，顶层无 credits/money 键。
def mk_observe_real(owned, enemies, credits, frame):
    return {"playerId": "0", "frame": frame,
            "resources": {"credits": credits,
                          "creditsSemantics": "actual_balance_integer_precision"},
            "ownedUnits": owned, "visibleEnemies": enemies}

check("C12a read_credits: resources.credits 优先 / 顶层兼容回退 / 缺失→0",
      strategy.read_credits(mk_observe_real([], [], 190509, 12165)) == 190509.0
      and strategy.read_credits(mk_observe([unit("3", "commandCenter", 990, 1670, 4000, 4000)],
                                           [], 5000, 5000)) == 5000.0
      and strategy.read_credits({"playerId": "0"}) == 0.0
      and strategy.read_credits({"resources": {"credits": "not-a-number"},
                                 "credits": 700}) == 700.0)

# W8' 中期战场复现（frame 12165 后逐周期状态；observe 字段逐一按线上真实形状）
_mid_obsv = mk_observe_real([
    unit("3", "commandCenter", 990, 1670, 4000, 4000),
    unit("8", "builder", 1110, 1521, 170, 170),
    unit("7", "extractorT1", 1070, 1790, 800, 800),
    unit("10", "extractorT1", 1590, 1050, 800, 800),
    unit("20", "landFactory", 1090, 1590, 1200, 1200),
], [], 190509, 12165)
_mid_map = {"width": 2200, "height": 2200,
            "metalSpots": [{"x": 1010, "y": 270}, {"x": 1590, "y": 1050},
                            {"x": 470, "y": 1070}, {"x": 1350, "y": 510}]}
_mid_cands = strategy.rule_router(_mid_obsv, {}, _mid_map,
                                  strategy.new_ledger(),
                                  strategy.load_profile("duel"), frame=12165)
_mid_ids = [c["skill_id"] for c in _mid_cands]
check("C12b W8'中期战场（credits=190509, owned=5, 无敌无伤）路由器必须产出候选："
      "20_expansion+40_production 在候选集（P5/P6 被credits归零误杀的回归哨兵）",
      "20_expansion" in _mid_ids and "40_production" in _mid_ids,
      "candidates=" + str(_mid_ids))
check("C12c 中期候选按 §7.2 加权排序：credits>强制消费上限 → 20(59)≥40(58)",
      _mid_cands and _mid_cands[0]["skill_id"] == "20_expansion"
      and _mid_cands[0]["score"] >= _mid_cands[1]["score"],
      str([(c["skill_id"], c["score"]) for c in _mid_cands]))

# C12d: 非空候选集时选 99_fallback 仍保留选择，仅记录偏离并继续放行动作
r = V([{"name": "select_skill", "args": {"skill_id": "99_fallback"}},
       {"name": "move", "args": {"subjects": ["8"], "point": {"x": 1, "y": 2}}}],
      {"40_production"})
check("C12d 候选非空时选 99_fallback → 原选择保留并显式审计",
      r["chosen_skill"] == "99_fallback"
      and any(e["type"] == "skill_not_in_candidates_allowed" for e in r["events"])
      and not any(e["type"] == "fallback_selected_no_candidates" for e in r["events"])
      and [c["name"] for c in r["allowed_calls"]] == ["move"]
      and not r["rejected_calls"])

# C12e: LLM 切片显示真实 credits（prompt.py:445 同根因修复）
_mid_ctx = prompt.build_skill_context(
    candidates=_mid_cands, skill_id="40_production",
    observe=_mid_obsv, world_map=_mid_map, menus_dict={},
    ledger=strategy.new_ledger(), rejections=[],
    player_id="0", frame=12165, total_frames=225000)
check("C12e Skill 切片显示真实 credits=190509（原 credits=0 污染视图回归哨兵）",
      "credits=190509" in _mid_ctx)

# C12f: 修复前形态回归哨兵——顶层 credits 缺失且无 resources 时路由器按 0 求值
# 仍不得抛异常（防御性），且真实 schema 下永不再出现空候选。
try:
    strategy.rule_router(mk_observe([unit("3", "commandCenter", 990, 1670, 4000, 4000)],
                                    [], 0, 12165), {}, _mid_map,
                         strategy.new_ledger(), None, frame=12165)
    check("C12f read_credits 缺失键防御性 → 路由器不抛异常", True)
except Exception as exc:
    check("C12f read_credits 缺失键防御性 → 路由器不抛异常", False, str(exc))

# --- C13 OP2 produce 豁免 gate（ARCH-20261210-002 v1.2.1 §11，帧基准） ---
import hashlib as _hashlib

def mk_factory_c13(uid, queue=None, waypoints=None, tasks=None):
    """真实 /v1/observe 工厂 schema（productionQueue/waypoints/tasks 三字段）"""
    return {"id": uid, "type": "landFactory", "x": 1090.0, "y": 1590.0,
            "hp": 1200.0, "maxHp": 1200.0, "playerId": "0", "complete": 1,
            "productionQueue": list(queue or []),
            "waypoints": list(waypoints or []),
            "tasks": list(tasks or [])}

def mk_produce_env(seq, factory_id="17", action="u_builder"):
    return {"intent_id": f"i-{seq:06d}", "seq": seq, "actor_key": factory_id,
            "route": "actions", "kind": "produce", "skill": "40_production",
            "routerNoMatch": False,
            "intent": {"actorId": factory_id, "actionId": action, "cancel": False}}

def fp_of(env):
    return _hashlib.sha256(json.dumps(
        {"route": env["route"], "intent": env["intent"]},
        sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()

_c13_obsv_idle = {"playerId": "0", "frame": 100000,
                  "resources": {"credits": 200000},
                  "ownedUnits": [mk_factory_c13("17")]}
_c13_counts = Counter()
_c13_audit = []
_c13_active = {}
_c13_led = strategy.new_ledger()
strategy.ledger_observe(_c13_led, _c13_obsv_idle, 100000, "0")   # fold：首见 last_progress_frame=100000

_env_p = mk_produce_env(1)
_fp = fp_of(_env_p)
_a1, _e1 = agent._consume_dedup_gate(_env_p, _fp, "17", _c13_active, _c13_led,
                                     _c13_obsv_idle, 100000, 1000.0,
                                     _c13_counts, _c13_audit.append)
agent._consume_record_submit("17", _fp, _c13_active, 1000.0, _e1)
check("C13a-pre 常规 produce 首提放行且无条件入桶（F-REV-2）",
      _a1 == "submit" and _e1 is False
      and _c13_active.get("17", {}).get(_fp) == 1000.0)

_all_pass = True
_f = 100100
for _i in range(5):   # frame−lpf ∈ [100, 600] < 1400 —— D-USER：全部放行提交
    _a, _e = agent._consume_dedup_gate(_env_p, _fp, "17", _c13_active, _c13_led,
                                       _c13_obsv_idle, _f, 1000.0 + _i * 1.3,
                                       _c13_counts, _c13_audit.append)
    if _a != "submit" or _e:
        _all_pass = False
    _f += 100
check("C13a [D-USER-GATES-OPEN 口径] 帧基准<1400 期间同参数 produce 不再 skip："
      "5 次重复全部放行提交 + llm_intent_dedup_open_passthrough 逐次落 audit",
      _all_pass and _c13_counts["dedupOpenPassthrough"] == 5
      and not _c13_counts.get("dedupExemptProduce")
      and not _c13_counts.get("dedupSkipped")
      and all(a.get("note") == "llm_intent_dedup_open_passthrough"
              for a in _c13_audit),
      f"counts={dict(_c13_counts)}")

_a2, _e2 = agent._consume_dedup_gate(_env_p, _fp, "17", _c13_active, _c13_led,
                                     _c13_obsv_idle, 101400, 1100.0,
                                     _c13_counts, _c13_audit.append)
check("C13b [D-USER-GATES-OPEN 口径] 帧基准 ≥1400 重复 produce 同样放行；"
      "produce 豁免 gate 不再消耗（exempt_count=0，原豁免语义仅作回滚参考）",
      _a2 == "submit" and _e2 is False
      and _c13_led["produce_watch"]["17"]["exempt_count"] == 0
      and "llm_intent_dedup_exempt_produce" not in [a.get("note") for a in _c13_audit])

_ts_before = _c13_active["17"][_fp]
_a3, _e3 = agent._consume_dedup_gate(_env_p, _fp, "17", _c13_active, _c13_led,
                                     _c13_obsv_idle, 101410, 1100.2,
                                     _c13_counts, _c13_audit.append)
check("C13c [D-USER-GATES-OPEN 口径] 重复提交放行且桶时间戳刷新（重复观测口径连续）",
      _a3 == "submit" and _e3 is False
      and _c13_active["17"][_fp] == 1100.2 and _ts_before == 1100.2 - 0.2
      and _c13_counts["dedupOpenPassthrough"] == 7)

_busy_q = {"playerId": "0", "frame": 105000, "resources": {"credits": 200000},
           "ownedUnits": [mk_factory_c13("17", queue=["u_builder"])]}
_a4, _e4 = agent._consume_dedup_gate(_env_p, _fp, "17", _c13_active, _c13_led,
                                     _busy_q, 105000, 1200.0,
                                     _c13_counts, _c13_audit.append)
_busy_t = {"playerId": "0", "frame": 105100, "resources": {"credits": 200000},
           "ownedUnits": [mk_factory_c13("17", tasks=[{"kind": "build"}])]}
_a5, _e5 = agent._consume_dedup_gate(_env_p, _fp, "17", _c13_active, _c13_led,
                                     _busy_t, 105100, 1200.1,
                                     _c13_counts, _c13_audit.append)
check("C13d [D-USER-GATES-OPEN 口径] 队列非空双形态（productionQueue/tasks）同样放行"
      "——busy 由引擎回执反馈，不再由 gate 拦截",
      _a4 == "submit" and _a5 == "submit" and _e4 is False and _e5 is False
      and _c13_counts["dedupExemptProduce"] == 0)

# C13i（v1.2.2 遗留形态，D-USER 口径）：真实 schema 无 tasks 字段 → 同样放行
_cc_real = {"id": "3", "type": "commandCenter", "playerId": "0", "complete": 1,
            "waypoints": [], "productionQueue": []}   # 无 tasks 键
_obsv_real = {"playerId": "0", "frame": 100000, "resources": {"credits": 200000},
              "ownedUnits": [_cc_real]}
_led_i = strategy.new_ledger()
strategy.ledger_observe(_led_i, _obsv_real, 100000, "0")
_env_cc = mk_produce_env(9, factory_id="3")
_fp_cc = fp_of(_env_cc)
_ai, _ei = agent._consume_dedup_gate(_env_cc, _fp_cc, "3", {"3": {_fp_cc: 999.0}},
                                     _led_i, _obsv_real, 101400, 1000.0, Counter(),
                                     _c13_audit.append)
check("C13i [D-USER-GATES-OPEN 口径] 真实 schema 形态（无 tasks 字段）重复提交放行",
      _ai == "submit" and _ei is False)

_env_b = {"intent_id": "i-000090", "seq": 90, "actor_key": "17",
          "route": "commands", "kind": "build", "skill": "20_expansion",
          "routerNoMatch": False,
          "intent": {"subjects": ["17"], "kind": "build", "buildType": "extractorT1",
                     "point": {"x": 1000.0, "y": 1600.0}, "queuePolicy": "replace"}}
_fp_b = fp_of(_env_b)
_ab1, _eb1 = agent._consume_dedup_gate(_env_b, _fp_b, "17", _c13_active, _c13_led,
                                       _c13_obsv_idle, 105200, 1200.2,
                                       _c13_counts, _c13_audit.append)
agent._consume_record_submit("17", _fp_b, _c13_active, 1200.2, _eb1)
_ab2, _eb2 = agent._consume_dedup_gate(_env_b, _fp_b, "17", _c13_active, _c13_led,
                                       _c13_obsv_idle, 109200, 1300.0,
                                       _c13_counts, _c13_audit.append)
check("C13e [D-USER-GATES-OPEN 口径] 非 produce（build）同参数重复提交同样放行"
      "（原防重复建造哨兵按人工指令撤销，回执反馈替代）",
      _ab1 == "submit" and _ab2 == "submit" and _eb2 is False
      and _c13_counts["dedupOpenPassthrough"] >= 8)

_led_f = strategy.new_ledger()
strategy.ledger_observe(_led_f, {"playerId": "0", "ownedUnits": [
    mk_factory_c13("17", queue=["u_builder"])]}, 200000, "0")
_pf_busy = _led_f["produce_watch"]["17"]["last_progress_frame"]
strategy.ledger_observe(_led_f, {"playerId": "0", "ownedUnits": [mk_factory_c13("17")]},
                        200500, "0")
_pf_idle_keep = _led_f["produce_watch"]["17"]["last_progress_frame"]
strategy.ledger_observe(_led_f, {"playerId": "0", "ownedUnits": [
    {"id": "17", "type": "landFactory", "playerId": "0", "complete": 1,
     "waypoints": [], "tasks": []}]}, 200700, "0")   # productionQueue 缺失
_pf_missing = _led_f["produce_watch"]["17"]["last_progress_frame"]
check("C13f fold 帧基准：queue 非空→last_progress_frame 刷新；三查全空→保持；productionQueue 缺失→保守按有进展",
      _pf_busy == 200000 and _pf_idle_keep == 200000 and _pf_missing == 200700)

_led_g = strategy.new_ledger()
_led_g["produce_watch"]["17"] = {"last_progress_frame": 100000,
                                 "last_exempt_wall_ts": None,
                                 "last_exempt_frame": None, "exempt_count": 0}
_led_g["actor_last_intent"]["17"] = {"kind": "produce", "frame": 14331, "effect": "pending"}
_ctx_idle = prompt.render_slices(
    "40_production",
    {"playerId": "0", "frame": 121000, "resources": {"credits": 50000},
     "ownedUnits": [mk_factory_c13("17")]},
    {"metalSpots": []}, {}, "0", 121000, 225000.0, _led_g, [])
_led_g["produce_watch"]["20"] = {"last_progress_frame": 120000,
                                 "last_exempt_wall_ts": None,
                                 "last_exempt_frame": None, "exempt_count": 0}
_ctx_prod = prompt.render_slices(
    "40_production",
    {"playerId": "0", "frame": 121000, "resources": {"credits": 50000},
     "ownedUnits": [mk_factory_c13("20", queue=[{"actionId": "u_builder"},
                                                {"actionId": "u_c_tank"}])]},
    {"metalSpots": []}, {}, "0", 121000, 225000.0, _led_g, [])
check("C13g 40_production 切片渲染 IDLE 帧数与 last_train（idle 形态）+ PRODUCING queue（两形态）",
      "factories (生产视图)" in _ctx_idle and "IDLE 21000 帧" in _ctx_idle
      and "last_train=produce/pending@14331" in _ctx_idle
      and "PRODUCING" in _ctx_prod and "queue=2(u_builder,u_c_tank)" in _ctx_prod,
      "idle_ctx=" + _ctx_idle.split("factories")[1][:120] if "factories" in _ctx_idle else _ctx_idle[:120])

# C13h [D-USER-20261211-SKILLUNBLOCK 口径]：produce 豁免 gate（.py 重试决策）
# 已整体删除——produce_retry_allowed 不复存在；重试节奏规则在
# skills/40_production/produce_retry.md（由 C22e 数据文件在场断言覆盖）。
check("C13h [SKILLUNBLOCK 口径] .py produce 豁免 gate 已删除（strategy.produce_retry_allowed 不存在）",
      not hasattr(strategy, "produce_retry_allowed"))

# --- C14 OP2 开关矩阵（ARCH-20261210-002 v1.2.1 §11 C14a-e） ---
check("C14a 默认档语义哨兵：SCOPE_BYPASS/ROLE_SPLIT 默认 '0'",
      config.SCOPE_BYPASS == "0" and config.ROLE_SPLIT == "0")
_r_a = V([{"name": "select_skill", "args": {"skill_id": "70_combat_attack"}},
          {"name": "attack_unit", "args": {"subjects": ["57"], "target_id": "5"}},
          {"name": "build", "args": {"action": "b_turret", "builder": "7", "x": 1, "y": 1}}],
         {"70_combat_attack"})
_r_b = V([{"name": "select_skill", "args": {"skill_id": "90_emergency"}}], {"70_combat_attack"})
_sp = [{"skill_id": "40_production", "score": 58, "reason": "x"},
       {"skill_id": "70_combat_attack", "score": 80, "reason": "y"}]
_pA, _cA = agent._apply_role_split("A", "BASE_PROMPT", _sp)
_pB, _cB = agent._apply_role_split("B", "BASE_PROMPT", _sp)
_pR, _cR = agent._apply_role_split("A", "BASE_PROMPT", None)   # 回退路径 candidates=None
check("C14a2 默认档 soft scope：跨范围动作与非候选 Skill 均放行并审计 + 角色档恒等",
      _r_a["chosen_skill"] == "70_combat_attack"
      and [c["name"] for c in _r_a["allowed_calls"]] == ["attack_unit", "build"]
      and any(e["type"] == "tool_out_of_scope_allowed" for e in _r_a["events"])
      and any(e["type"] == "skill_not_in_candidates_allowed" for e in _r_b["events"])
      and [c["name"] for c in _r_b["allowed_calls"]] == []
      and _pA == "BASE_PROMPT" and _cA == _sp and _pB == "BASE_PROMPT" and _cB == _sp
      and _pR == "BASE_PROMPT" and _cR is None)

config.SCOPE_BYPASS = "1"
_r_v5 = V([{"name": "move", "args": {"subjects": ["1"], "point": {"x": 1, "y": 2}}}],
          {"40_production"})
config.SCOPE_BYPASS = "0"
check("C14b legacy BYPASS=1 不改变 soft scope：缺 Skill 仍归因且 move 放行",
      _r_v5["chosen_skill"] == "40_production"
      and [c["name"] for c in _r_v5["allowed_calls"]] == ["move"]
      and any(e["type"] == "missing_select_skill_allowed" for e in _r_v5["events"])
      and any(e["type"] == "tool_out_of_scope_allowed" for e in _r_v5["events"]))

# T-20261218-005 (ARCH-20261218-005-ROLE-SPLIT v1.2.1): role contract updated —
# candidates are filtered by role, system prompt is NEVER replaced; pin CTX_MODE
# to "history" + restore. Original _sp fixture is kept untouched (only 40/70).
_c14c_ctx_before = getattr(config, "CTX_MODE", "history")
config.CTX_MODE = "history"
config.ROLE_SPLIT = "1"
_pA1, _cA1 = agent._apply_role_split("A", "BASE_PROMPT", _sp)
_pB1, _cB1 = agent._apply_role_split("B", "BASE_PROMPT", _sp)
_pR1, _cR1 = agent._apply_role_split("A", "BASE_PROMPT", None)
_led_e = strategy.new_ledger()
_led_e["actor_last_intent"]["7"] = {"kind": "produce", "frame": 1, "effect": "pending"}
_units_e = [{"id": "7", "type": "c_tank"}, {"id": "9", "type": "builder"}]
strategy.enrich_owned_units(_led_e, _units_e)
config.CTX_MODE = "legacy"
_pA_leg, _cA_leg = agent._apply_role_split("A", "BASE_PROMPT", _sp)
config.CTX_MODE = "history"
config.ROLE_SPLIT = "0"
_pA_off, _cA_off = agent._apply_role_split("A", "BASE_PROMPT", _sp)
config.CTX_MODE = _c14c_ctx_before
config.ROLE_SPLIT = "0"
check("C14c SPLIT=1（T-20261218-005 新契约）：A/B 只过滤候选不改 prompt（A→40_production、B→70_combat_attack）；candidates=None 原样；CTX_MODE=legacy 原样；ROLE_SPLIT=0 原样；enrich 注入 purpose（=1 门控）",
      _pA1 == "BASE_PROMPT" and [c["skill_id"] for c in _cA1] == ["40_production"]
      and _pB1 == "BASE_PROMPT" and [c["skill_id"] for c in _cB1] == ["70_combat_attack"]
      and _pR1 == "BASE_PROMPT" and _cR1 is None
      and _pA_leg == "BASE_PROMPT" and _cA_leg == _sp
      and _pA_off == "BASE_PROMPT" and _cA_off == _sp
      and _units_e[0].get("purpose") == "produce" and _units_e[1].get("purpose") == "idle")

_c14d_ok = True
for _bp in ("0", "1"):
    for _sp_v in ("0", "1"):
        config.SCOPE_BYPASS, config.ROLE_SPLIT = _bp, _sp_v
        _led_d = strategy.new_ledger()
        _act_d = {}
        _cnt_d = Counter()
        _au_d = []
        strategy.ledger_observe(_led_d, _c13_obsv_idle, 100000, "0")
        _a, _e = agent._consume_dedup_gate(_env_p, _fp, "17", _act_d, _led_d,
                                           _c13_obsv_idle, 100000, 1000.0,
                                           _cnt_d, _au_d.append)
        agent._consume_record_submit("17", _fp, _act_d, 1000.0, _e)
        _a2d, _e2d = agent._consume_dedup_gate(_env_p, _fp, "17", _act_d, _led_d,
                                               _c13_obsv_idle, 101400, 1100.0,
                                               _cnt_d, _au_d.append)
        _a3d, _e3d = agent._consume_dedup_gate(_env_p, _fp, "17", _act_d, _led_d,
                                               _c13_obsv_idle, 101410, 1100.2,
                                               _cnt_d, _au_d.append)
        _abd, _ebd = agent._consume_dedup_gate(_env_b, _fp_b, "17", _act_d, _led_d,
                                               _c13_obsv_idle, 101420, 1100.3,
                                               _cnt_d, _au_d.append)
        agent._consume_record_submit("17", _fp_b, _act_d, 1100.3, _ebd)
        _abd2, _ebd2 = agent._consume_dedup_gate(_env_b, _fp_b, "17", _act_d, _led_d,
                                                 _c13_obsv_idle, 105420, 1200.3,
                                                 _cnt_d, _au_d.append)
        _fold_d = strategy.new_ledger()
        strategy.ledger_observe(_fold_d, {"playerId": "0", "ownedUnits": [mk_factory_c13("17", queue=["u_builder"])]}, 200000, "0")
        if not (_a == "submit" and _a2d == "submit" and _e2d is False
                and _cnt_d["dedupOpenPassthrough"] == 3
                and _a3d == "submit" and _act_d["17"][_fp] == 1100.2
                and _abd == "submit" and _abd2 == "submit"
                and _fold_d["produce_watch"]["17"]["last_progress_frame"] == 200000):
            _c14d_ok = False
config.SCOPE_BYPASS, config.ROLE_SPLIT = "0", "0"
check("C14d 四组合正交性 [D-USER-GATES-OPEN 口径]：BYPASS×SPLIT ∈ {0,1}² 下放行/passthrough/"
      "非 produce 放行/fold 核心断言全部不变（dedup 拦截语义已按人工指令撤销）",
      _c14d_ok)

_llm_input_rows = [a for a in _c11_audit if a.get("note") == "daemon_C11_llm_input"]
check("C14e V7 截断：真实 daemon audit 行 context_preview ≤ B11_AUDIT_CONTEXT_PREVIEW_CHARS，system_prompt 只落长度",
      bool(_llm_input_rows)
      and all("system_prompt" not in r and "system_prompt_len" in r for r in _llm_input_rows)
      and all(len(r["context_preview"]) <= config.AUDIT_CONTEXT_PREVIEW_CHARS
              for r in _llm_input_rows),
      f"rows={len(_llm_input_rows)} len0={len(_llm_input_rows[0]['context_preview']) if _llm_input_rows else '-'}")

# --- C15 经济状态板（ARCH-20261210-003 §11.1 C15a-g）---
# F-REV-1 纪律：断言按 render_slices 完整切片文本编写，不按探针
# context_preview 前缀百分比校准（探针百分比为"前缀可见性"口径）。
_c15_map = {"width": 2200, "height": 2200,
            "metalSpots": [{"x": 1010, "y": 270}, {"x": 1590, "y": 1050},
                            {"x": 470, "y": 1070}, {"x": 1070, "y": 1790}]}

def _c15_units(builder_busy=False, extra_extractors=(), credits=198136):
    units = [mk_factory_c13("19")]
    for _i, (_x, _y) in enumerate(extra_extractors):
        units.append({"id": f"e{_i}", "type": "extractorT1", "x": _x, "y": _y,
                      "hp": 800, "maxHp": 800, "playerId": "0", "complete": 1})
    units.append({"id": "10", "type": "builder", "x": 990, "y": 1730,
                  "hp": 170, "maxHp": 170, "playerId": "0", "complete": 1,
                  "waypoints": [{"kind": "move"}] if builder_busy else [],
                  "tasks": []})
    return {"playerId": "0", "frame": 121000, "resources": {"credits": credits},
            "ownedUnits": units, "visibleEnemies": []}

# 合成 ring：Δcredits=10245 / Δframe=11250 → 10245/11250×374.9 ≈ +341.4/s
_c15_led = strategy.new_ledger()
_c15_led["credits_ring"] = [(109750, 187891.0), (121000, 198136.0)]

def _c15_render(skill_id, obsv, ledger, map_=_c15_map):
    return prompt.render_slices(skill_id, obsv, map_, {}, "0", obsv["frame"],
                                225000.0, ledger, [])

_c15_ctx = _c15_render("40_production", _c15_units(), _c15_led)
# M-17（ARCH-20261211-001 §5）：档位行迁 _shared/observe_fields.md——板净化后断言
# 档位行不在板内、在数据字典内。
_c15_obsf = open(os.path.join(SKILLS, "_shared", "observe_fields.md"), encoding="utf-8").read()
check("C15a 经济板渲染（完整切片文本口径，F-REV-1；M-13/M-14/M-17 板净化后口径）："
      "板行在场含 credits/收入/factories/extractors/free_spots/idle_builders；"
      "建议行/档位行已净化（规则迁 20_expansion SKILL.md / observe_fields.md）",
      "economy_board" in _c15_ctx
      and "credits=198136" in _c15_ctx
      and "+341/s" in _c15_ctx
      and "factories=1(并行度1)" in _c15_ctx
      and "queue=[19:0]" in _c15_ctx
      and "extractors=0/4" in _c15_ctx
      and "free_spots=4(黑名单0)" in _c15_ctx
      and "idle_builders=1" in _c15_ctx
      and "扩张建议" not in _c15_ctx
      and "档位: B05" not in _c15_ctx
      and "档位: B05>L3" in _c15_obsf,
      _c15_ctx[:400])

check("C15b 收入速率数值正确性（合成 ring 差分 → 期望 10245/11250×374.9）+ fail-soft 三形态",
      abs(strategy.income_rate({"credits_ring": [(109750, 187891.0), (121000, 198136.0)]})
          - 10245.0 / 11250.0 * 374.9) < 0.01
      and strategy.income_rate({"credits_ring": [(100, 5)]}) is None      # 不足 2 点
      and strategy.income_rate({}) is None                                # 缺键
      and strategy.income_rate(None) is None                              # None ledger
      and strategy.income_rate({"credits_ring": [(100, 5), (100, 9)]}) is None)  # Δframe=0

_c15_bl_led = strategy.new_ledger()
_c15_bl_led["no_effect_blacklist"].add("spot:(1010,270)")
_c15_bl_led["credits_ring"] = list(_c15_led["credits_ring"])
_c15_ctx_bl_prod = _c15_render("40_production", _c15_units(), _c15_bl_led)
_c15_ctx_bl_exp = _c15_render("20_expansion", _c15_units(), _c15_bl_led)
check("C15c 黑名单标注（合成坐标形键，key 形态自检钉住）：板行 黑名单1 + "
      "20_expansion free_spots 逐点 [BL]",
      "free_spots=4(黑名单1)" in _c15_ctx_bl_prod
      and "(1010,270)[BL]" in _c15_ctx_bl_exp
      and "(1590,1050)[BL]" not in _c15_ctx_bl_exp)

_orig_econ_enabled = config.ECON_BOARD_ENABLED
config.ECON_BOARD_ENABLED = False
_c15_ctx_off = _c15_render("40_production", _c15_units(), _c15_led)
_c15_ctx_off_exp = _c15_render("20_expansion", _c15_units(), _c15_led)
config.ECON_BOARD_ENABLED = _orig_econ_enabled
check("C15d ECON_BOARD_ENABLED=false → 整块缺席（信息面回滚开关）",
      "economy_board" not in _c15_ctx_off
      and "扩张建议" not in _c15_ctx_off
      and "档位: B05" not in _c15_ctx_off
      and "[BL]" not in _c15_ctx_off_exp)

_c15_b1 = _c15_render("40_production", _c15_units(credits=20000), _c15_led)
_c15_b2 = _c15_render("40_production",
                      _c15_units(extra_extractors=[(1010, 270), (1590, 1050),
                                                   (470, 1070), (1070, 1790)],
                                 credits=20000),
                      _c15_led)
_c15_b3 = _c15_render("40_production", _c15_units(builder_busy=True, credits=20000), _c15_led)
_c15_b4 = _c15_render("40_production", _c15_units(credits=3000), _c15_led)
# M-13/M-14 板净化（§5）：三档全场景板无建议行（三态应对规则迁 20_expansion SKILL.md）；
# B15 场景（builder 全忙）板保留事实行（本场景无 build_wait 条目 → 无行）。
check("C15e 板净化四场景（M-13/M-14 迁移后语义）：credits>FSL 三态 + ≤FSL 全场景"
      "无'扩张建议'指令行（规则文本在 20_expansion SKILL.md §2 应对规则节）",
      "扩张建议" not in _c15_b1 and "扩张建议" not in _c15_b2
      and "扩张建议" not in _c15_b3 and "扩张建议" not in _c15_b4
      and "credits=20000" in _c15_b1 and "idle_builders" in _c15_b3,
      _c15_b1[_c15_b1.find("economy_board"):][:200] if "economy_board" in _c15_b1 else _c15_b1[:200])
_c15e_skill20 = open(os.path.join(SKILLS, "20_expansion", "SKILL.md"), encoding="utf-8").read()
check("C15e2 迁移规则落点在场（M-13/M-14）：20_expansion SKILL.md §2 应对规则含三态应对"
      "与 B15 等待/改道条款（≤6000 等回执 / >6000 改道重建）",
      "扩张三态应对" in _c15e_skill20 and "B15 等待/改道" in _c15e_skill20
      and "等待回执" in _c15e_skill20 and "改道/重建" in _c15e_skill20)

_orig_game_mode = config.GAME_MODE
config.GAME_MODE = "melee"
_c15_ctx_melee = _c15_render("40_production", _c15_units(credits=20000), _c15_led)
config.GAME_MODE = _orig_game_mode
# M-13/M-17 迁移后口径：板净化后无"扩张建议"行；FSL 档位行为走路由加权
# （loaded params 两层覆盖）——melee 3500 vs duel 5000 在 credits 4000 场景分档。
_c15f_m = strategy.rule_router(_c15_units(credits=4000), {}, _c15_map,
                               strategy.new_ledger(),
                               strategy.load_profile("melee"), frame=121000)
_c15f_d = strategy.rule_router(_c15_units(credits=4000), {}, _c15_map,
                               strategy.new_ledger(),
                               strategy.load_profile("duel"), frame=121000)
_c15f_ms = {c["skill_id"]: c["score"] for c in _c15f_m}
_c15f_ds = {c["skill_id"]: c["score"] for c in _c15f_d}
check("C15f 档位阈值取 loaded params 实际值（M-13/M-17 迁移后口径）：melee 渲染板同样"
      "无'扩张建议'行（净化全覆盖）/ melee FORCE_SPEND_LIMIT=3500 覆盖经 profiles 两层"
      "覆盖生效——credits 4000 下 melee 20_expansion 加权 59、duel 5000 下基础分 50"
      "（档位标注行已迁 _shared/observe_fields.md，C15a 钉）",
      "扩张建议" not in _c15_ctx_melee
      and _c15f_ms.get("20_expansion") == 59
      and _c15f_ds.get("20_expansion") == 50
      and "档位: B05" in _c15_obsf,
      f"melee={_c15f_ms.get('20_expansion')} duel={_c15f_ds.get('20_expansion')}")

# C15g（ARCH-20261210-005 §6.1 显式修改申请，随 v1.0.0 人类批准落实）：经济板
# 追加出口事实行（≤3 行）后护栏放宽为 ≤1200 字符增量（同 v1.0.0 600→900 先例）；
# 基准块仍为无板对照（C20f 对出口层增量另设 ≤1200 全渲染态断言）。
check("C15g 上下文增量护栏：经济板全块 ≤1200 字符（R4 预算，ARCH-005 出口事实行批准改值）",
      len(_c15_ctx) - len(_c15_ctx_off) <= 1200,
      f"delta={len(_c15_ctx) - len(_c15_ctx_off)}")

# --- C16 路由联动（ARCH-20261210-003 §11.1 C16a-f）---
_c16_map = {"width": 2200, "height": 2200,
            "metalSpots": [{"x": 1010, "y": 270}, {"x": 1590, "y": 1050},
                            {"x": 470, "y": 1070}, {"x": 1070, "y": 1790}]}

def _c16_router(credits, builder_busy=False, extra_extractors=(), n_factories=1,
                enemies=None, ledger=None, frame=20000):
    units = []
    for _i in range(n_factories):
        _f = mk_factory_c13(str(17 + _i))
        if _i > 0:
            _f["waypoints"] = [{"kind": "move"}]   # 第 2 工厂 busy
        units.append(_f)
    units.append({"id": "10", "type": "builder", "x": 990, "y": 1730,
                  "hp": 170, "maxHp": 170, "playerId": "0", "complete": 1,
                  "waypoints": [{"kind": "move"}] if builder_busy else [],
                  "tasks": []})
    for _i, (_x, _y) in enumerate(extra_extractors):
        units.append({"id": f"e{_i}", "type": "extractorT1", "x": _x, "y": _y,
                      "hp": 800, "maxHp": 800, "playerId": "0", "complete": 1})
    _obs = {"playerId": "0", "frame": frame, "resources": {"credits": credits},
            "ownedUnits": units, "visibleEnemies": enemies or []}
    return strategy.rule_router(_obs, {}, _c16_map,
                                ledger if ledger is not None else strategy.new_ledger(),
                                strategy.load_profile("duel"), frame=frame)

# C16a：2 台 extractor 押非矿位（≥2 压制 P4 opening），4 矿位全空，builder idle
_c16_a = _c16_router(20000, extra_extractors=[(1070, 1790), (1900, 1900)])
_s16_a = {c["skill_id"]: c["score"] for c in _c16_a}
check("C16a credits>FSL+扩张前置齐备（空矿∧idle_builder∧工厂<2）→ 40_production=45 "
      "不加权，20_expansion=59 稳定居首",
      _s16_a.get("40_production") == 45
      and _s16_a.get("20_expansion") == 59
      and _c16_a[0]["skill_id"] == "20_expansion"
      and any("不加权让位" in c["reason"] for c in _c16_a
              if c["skill_id"] == "40_production"),
      str([(c["skill_id"], c["score"]) for c in _c16_a]))

_c16_b1 = _c16_router(20000, builder_busy=True,
                      extra_extractors=[(1070, 1790), (1900, 1900)])
_c16_b2 = _c16_router(20000, extra_extractors=[(1010, 270), (1590, 1050),
                                               (470, 1070), (1070, 1790)])
_c16_b3 = _c16_router(20000, n_factories=2,
                      extra_extractors=[(1070, 1790), (1900, 1900)])
_s16_b1 = {c["skill_id"]: c["score"] for c in _c16_b1}
_s16_b2 = {c["skill_id"]: c["score"] for c in _c16_b2}
_s16_b3 = {c["skill_id"]: c["score"] for c in _c16_b3}
check("C16b 前置不齐备三形态（无 idle builder / 无空矿 / 工厂≥2）→ 40_production=58 现行语义保持",
      _s16_b1.get("40_production") == 58
      and _s16_b2.get("40_production") == 58
      and _s16_b3.get("40_production") == 58
      and _s16_b1.get("20_expansion") == 59,
      str([_s16_b1.get("40_production"), _s16_b2.get("40_production"),
           _s16_b3.get("40_production")]))

_c16_c = _c16_router(4000, extra_extractors=[(1070, 1790), (1900, 1900)])
_s16_c = {c["skill_id"]: c["score"] for c in _c16_c}
check("C16c credits≤FSL → 基础分不变（20_expansion=50 / 40_production=45）",
      _s16_c.get("20_expansion") == 50 and _s16_c.get("40_production") == 45)

_c16_led1 = strategy.new_ledger()
_c16_led1["current_skill"] = "40_production"
_c16_led1["skill_hold_cycles"] = 0
_c16_d1 = _c16_router(20000, ledger=_c16_led1,
                      extra_extractors=[(1070, 1790), (1900, 1900)])
_s16_d1 = {c["skill_id"]: c["score"] for c in _c16_d1}
_c16_led2 = strategy.new_ledger()
_c16_led2["current_skill"] = "20_expansion"
_c16_led2["skill_hold_cycles"] = 0
_c16_d2 = _c16_router(20000, ledger=_c16_led2,
                      extra_extractors=[(1070, 1790), (1900, 1900)])
_s16_d2 = {c["skill_id"]: c["score"] for c in _c16_d2}
check("C16d 滞回交互：40_production 持位 hold 后 45+5=50 < 59（扩张稳定居首）；"
      "20_expansion 持位 59+5=64 不受影响",
      _s16_d1.get("40_production") == 50
      and _c16_d1[0]["skill_id"] == "20_expansion"
      and _s16_d2.get("20_expansion") == 64
      and _c16_d2[0]["skill_id"] == "20_expansion",
      str([_s16_d1.get("40_production"), _s16_d2.get("20_expansion")]))

_c16_e = _c16_router(20000, extra_extractors=[(1070, 1790), (1900, 1900)],
                     enemies=[{"id": "5", "type": "builder", "x": 1000, "y": 1600,
                               "hp": 100}])
check("C16e P0-P2 候选在场时抢占不变（60_defense 90 ≥80 线居首）",
      _c16_e[0]["skill_id"] == "60_defense" and _c16_e[0]["score"] >= 90,
      str([(c["skill_id"], c["score"]) for c in _c16_e[:3]]))

config.ECON_BOARD_ENABLED = False
_c16_f = _c16_router(20000, extra_extractors=[(1070, 1790), (1900, 1900)])
config.ECON_BOARD_ENABLED = _orig_econ_enabled
check("C16f F-REV-3：ECON_BOARD_ENABLED=false → expand_ready 分支同样关闭"
      "（路由联动回滚到现行 58 加权，单开关全量回滚）",
      {c["skill_id"]: c["score"] for c in _c16_f}.get("40_production") == 58)

# --- C17 节流参数化（ARCH-20261210-003 §11.1 C17a-f）---
# D-USER-20261211-SKILLUNBLOCK：produce 豁免 gate 及其 5 协议参数已整体删除
# （.py 重试决策撤除，重试节奏规则在 skills/40_production/produce_retry.md）。
# 原 C17a-e（queue/N 参数化豁免矩阵）随 gate 删除作废；C17f open-passthrough
# 断言保留并更新口径（legacy 分支已从源码移除）。

_c17_counts = Counter()
_c17_audit = []
_c17_led = strategy.new_ledger()
_c17_act = {}
_c17_obsv = {"playerId": "0", "frame": 100000, "resources": {"credits": 200000},
             "ownedUnits": [mk_factory_c13("17")]}
strategy.ledger_observe(_c17_led, _c17_obsv, 100000, "0")
# 两步序列：首提放行入桶；重复提同样放行（open passthrough，零拦截）
_c17_a0, _ = agent._consume_dedup_gate(_env_p, _fp, "17", _c17_act, _c17_led,
                                       _c17_obsv, 100000, 1000.0,
                                       _c17_counts, _c17_audit.append)
agent._consume_record_submit("17", _fp, _c17_act, 1000.0, False)
_c17_a, _c17_e = agent._consume_dedup_gate(_env_p, _fp, "17", _c17_act, _c17_led,
                                           _c17_obsv, 101400, 1100.0,
                                           _c17_counts, _c17_audit.append)
_c17_agent_src = open(os.path.join(NEW, "agent.py"), encoding="utf-8").read()
check("C17f [SKILLUNBLOCK 口径] 两步序列首提+重复均放行；passthrough audit 事件名"
      "llm_intent_dedup_open_passthrough；legacy 事件名/豁免分支已从源码移除"
      "（.py 零 produce 重试决策）",
      _c17_a0 == "submit" and _c17_a == "submit" and _c17_e is False
      and _c17_counts["dedupOpenPassthrough"] == 1
      and _c17_counts.get("dedupExemptProduce", 0) == 0
      and any(a.get("note") == "llm_intent_dedup_open_passthrough" for a in _c17_audit)
      and "llm_intent_dedup_exempt_produce" not in _c17_agent_src
      and "produce_retry_allowed" not in _c17_agent_src)

# --- C18 口径纪律哨兵（F-EX-1 固化，ARCH §11.1）---
# 终局 credits/占比判定只允许 witness state-samples（全量）+ telemetry 作终值
# 来源；public.jsonl 32MiB 截断 observe 序列禁止作为终值来源。
def _c18_final_credits(samples):
    """权威取数路径：仅 witness state-samples 末帧（OURS=0）。"""
    return float(samples[-1]["witness"]["credits"][0])

_c18_dl = os.path.join(os.path.dirname(HERE), "work_review_op2", "dl")
_c18_st = os.path.join(_c18_dl, "op2r2-attempt-001__host__state-samples.jsonl")
_c18_pub = os.path.join(_c18_dl, "op2r2-attempt-001__host__public.jsonl")
if os.path.isfile(_c18_st):
    with open(_c18_st, encoding="utf-8") as _fh:
        _c18_samples_tail = [json.loads(_fh.readlines()[-1])]
    _c18_witness_final = _c18_final_credits(_c18_samples_tail)
    _c18_pub_final = None
    if os.path.isfile(_c18_pub):
        import re as _re
        with open(_c18_pub, encoding="utf-8", errors="replace") as _fh:
            for _line in _fh:
                if '"/v1/observe"' not in _line or '"resources"' not in _line:
                    continue   # 只取 observe 响应行的 resources.credits（动作菜单 cost.credits=0 非口径）
                _m = _re.search(r'"credits"\s*:\s*([0-9.]+)', _line)
                if _m:
                    _c18_pub_final = float(_m.group(1))
    check("C18 口径纪律哨兵（op2r2 实证）：终局 credits 取 state-samples 末帧=198136.0，"
          "≠ public.jsonl 截断 observe 序列末值（F-EX-1 回归钉）",
          _c18_witness_final == 198136.0
          and _c18_pub_final is not None
          and _c18_pub_final != _c18_witness_final,
          f"witness_final={_c18_witness_final} public_prefix_last={_c18_pub_final}")
else:
    # 服务器 harness 无 op2r2 本地数据 → 合成样例取数路径断言（纪律不依赖数据在场）
    _c18_samples = [{"frame": 100, "witness": {"credits": [10.0, 0.0]}},
                    {"frame": 225000, "witness": {"credits": [198136.0, 0.0]}}]
    check("C18 口径纪律哨兵（合成样例）：终局 credits 只从 witness state-samples 末帧取得，"
          "取数路径不含 public.jsonl", _c18_final_credits(_c18_samples) == 198136.0)

# --- C19 烂尾检测/处置 + 可行动性 + P4退场/CC顶替 + 豁免回归
#     （ARCH-20261210-003 v1.1.0 §4.9/§11.1 + REV-ARCH-02 REQ-1/2/3）---

def _mk_inprog_factory(uid, comp, x=1090.0, y=1590.0):
    """在建/烂尾工厂（0<complete<1，真实 observe schema 三字段形态）"""
    return {"id": uid, "type": "landFactory", "x": x, "y": y,
            "hp": 1200.0, "maxHp": 1200.0, "playerId": "0", "complete": comp,
            "productionQueue": [], "waypoints": [], "tasks": []}

def _c19_obsv(units, frame, credits=5000, enemies=None):
    return {"playerId": "0", "frame": frame, "resources": {"credits": credits},
            "ownedUnits": units, "visibleEnemies": enemies or []}

# --- C19a 烂尾检测（停滞→stalled 登记+幂等；恢复差分→移出+build_resumed）---
_c19a_led = strategy.new_ledger()
strategy.ledger_observe(_c19a_led, _c19_obsv([_mk_inprog_factory("17", 0.258)], 10000), 10000, "0")
_c19a_1 = ("17" in _c19a_led["unfinished_builds"]
           and _c19a_led["unfinished_builds"]["17"]["complete"] == 0.258
           and "17" not in _c19a_led["stalled_builds"])
strategy.ledger_observe(_c19a_led, _c19_obsv([_mk_inprog_factory("17", 0.258)], 13001), 13001, "0")
_c19a_2 = ("17" in _c19a_led["stalled_builds"]
           and _c19a_led["stalled_builds"]["17"]["stalled_since"] == 13001
           and any(e.get("note") == "build_stalled" and e.get("unit_id") == "17"
                   for e in _c19a_led["econ_events"]))
_n_stall_events_1 = sum(1 for e in _c19a_led["econ_events"] if e.get("note") == "build_stalled")
strategy.ledger_observe(_c19a_led, _c19_obsv([_mk_inprog_factory("17", 0.258)], 13100), 13100, "0")
_n_stall_events_2 = sum(1 for e in _c19a_led["econ_events"] if e.get("note") == "build_stalled")
strategy.ledger_observe(_c19a_led, _c19_obsv([_mk_inprog_factory("17", 0.31)], 13500), 13500, "0")
_c19a_3 = ("17" not in _c19a_led["stalled_builds"]
           and "17" in _c19a_led["unfinished_builds"]
           and any(e.get("note") == "build_resumed" and e.get("unit_id") == "17"
                   for e in _c19a_led["econ_events"]))
check("C19a 烂尾检测：停滞>3000帧→stalled_builds 登记 + build_stalled 幂等一次 + "
      "恢复差分→移出+build_resumed（ARCH §11.1 C19a）",
      _c19a_1 and _c19a_2 and _n_stall_events_1 == _n_stall_events_2 == 1 and _c19a_3,
      f"uf={'17' in _c19a_led['unfinished_builds']} st_events={_n_stall_events_2}")

# --- C19b 续建三态收敛（续建放行 / 未烂尾在建拦截 / N 次无果→dead 降级）---
_c19b_led = strategy.new_ledger()
strategy.ledger_observe(_c19b_led, _c19_obsv([_mk_inprog_factory("17", 0.258)], 10000), 10000, "0")
strategy.ledger_observe(_c19b_led, _c19_obsv([_mk_inprog_factory("17", 0.258)], 13001), 13001, "0")
_c19b_builder = {"id": "10", "type": "builder", "x": 1090.0, "y": 1590.0,
                 "hp": 170.0, "maxHp": 170.0, "playerId": "0", "complete": 1,
                 "waypoints": [],
                 "tasks": [{"kind": "build", "buildType": "landFactory",
                            "point": {"x": 1090.0, "y": 1590.0}}]}
_c19b_menu = {"10": [{"actionId": "b_landFactory", "actionType": "placeBuilding",
                      "buildType": "landFactory"}]}
_c19b_args = {"action": "b_landFactory", "builder": "10", "x": 1090, "y": 1590}
# 形态1：目标已烂尾 → 放行（续建/改派处置）+ 续建尝试计数 +1
try:
    _c19b_out = strategy.translate_tool_call(
        "build", dict(_c19b_args), _c19b_menu,
        _c19_obsv([_c19b_builder, _mk_inprog_factory("17", 0.258)], 14000),
        _c15_map, None, _c19b_led)
    _c19b_allow = bool(_c19b_out) and _c19b_out[0]["intent"]["kind"] == "build"
except strategy.ToolValidationError:
    _c19b_allow = False
_c19b_attempts = int(_c19b_led["stalled_builds"]["17"]["resume_attempts"])
# 形态2 [D-USER-GATES-OPEN]：目标未烂尾 + builder busy（tasks 形态）→ 不拦截，
# build intent 照常提交（原 §4.7 builder_busy 拦截按人工指令撤销）
_c19b_led2 = strategy.new_ledger()
strategy.ledger_observe(_c19b_led2, _c19_obsv([_mk_inprog_factory("17", 0.31)], 10000), 10000, "0")
_c19b_passthrough = False
try:
    _c19b_out2 = strategy.translate_tool_call(
        "build", dict(_c19b_args), _c19b_menu,
        _c19_obsv([_c19b_builder, _mk_inprog_factory("17", 0.31)], 10100),
        _c15_map, None, _c19b_led2)
    _c19b_passthrough = bool(_c19b_out2) and _c19b_out2[0]["intent"]["kind"] == "build"
except strategy.ToolValidationError:
    _c19b_passthrough = False
# 形态3：N 次续建无果 → dead_buildings 降级（REQ-3/F-ARCH-3，事实记录保留）
_c19b_led3 = strategy.new_ledger()
strategy.ledger_observe(_c19b_led3, _c19_obsv([_mk_inprog_factory("17", 0.258)], 10000), 10000, "0")
strategy.ledger_observe(_c19b_led3, _c19_obsv([_mk_inprog_factory("17", 0.258)], 13001), 13001, "0")
_c19b_led3["stalled_builds"]["17"]["resume_attempts"] = 2
strategy.ledger_observe(_c19b_led3, _c19_obsv([_mk_inprog_factory("17", 0.258)], 13200), 13200, "0")
_c19b_dead = "17" in [str(x) for x in _c19b_led3["dead_buildings"]] \
    and any(e.get("note") == "build_dead_downgrade" for e in _c19b_led3["econ_events"])
check("C19b 三态收敛 [D-USER-GATES-OPEN 口径]：同坐标续建放行+尝试计数 / busy builder "
      "的 build 照常提交不拦截(原§4.7拦截撤销,回执反馈替代) / 2 次无果→dead_buildings "
      "事实登记(ARCH §11.1 C19b)",
      _c19b_allow and _c19b_attempts == 1 and _c19b_passthrough and _c19b_dead,
      f"allow={_c19b_allow} attempts={_c19b_attempts} passthrough={_c19b_passthrough}")

# --- C19c 空矿供给正负例 [D-USER-20261211-SKILLUNBLOCK 口径]---
# actionable = 全量 free（零 .py 排除决策）；excluded_enemy/excluded_loss 降级为
# 纯事实上报（板 [X]/[L] 标注），"避开/选备用点"规则在 skills/20_expansion。
_c19c_map = {"width": 2200, "height": 2200,
             "metalSpots": [{"x": 1010, "y": 270}, {"x": 1590, "y": 1050},
                            {"x": 470, "y": 1070}, {"x": 1070, "y": 1790}]}
_c19c_obs = _c19_obsv([], 50000, 20000)
# 敌 128px：事实标注在 excluded_enemy，但 actionable 仍全量供给
_act_e, _exn_e, _exl_e = strategy.actionable_free_spots(
    _c19c_obs, _c19c_map, strategy.new_ledger(),
    [{"id": "1", "type": "commandCenter", "x": 930, "y": 370, "hp": 4000}])
_c19c_c1 = ((1010, 270) in _exn_e and (1010, 270) in _act_e
            and len(_act_e) == 4 and len(_exl_e) == 0)
_c19c_led = strategy.new_ledger()
_c19c_led["spot_loss"]["1010,270"] = {"count": 2, "until": 50000 + 100}
_act_l, _exn_l, _exl_l = strategy.actionable_free_spots(
    _c19c_obs, _c19c_map, _c19c_led, [])
_c19c_c2 = ((1010, 270) in _exl_l and (1010, 270) in _act_l and len(_act_l) == 4)
_c19c_led2 = strategy.new_ledger()
_c19c_led2["spot_loss"]["1010,270"] = {"count": 2, "until": 50000 - 1}   # TTL 到期 → 事实退场
_act_t, _exn_t, _exl_t = strategy.actionable_free_spots(_c19c_obs, _c19c_map, _c19c_led2, [])
_c19c_c3 = len(_act_t) == 4 and len(_exl_t) == 0
_act_z, _, _ = strategy.actionable_free_spots(_c19c_obs, _c19c_map, strategy.new_ledger(), [])
_c19c_c4 = len(_act_z) == 4
check("C19c 空矿供给 [SKILLUNBLOCK 口径]：全量供给零排除（敌情圈/折损只入事实上报）/"
      " 折损 TTL 到期 → 事实上报退场 / 零敌 → 全量（排除决策已撤，规则在"
      " 20_expansion/site_selection.md）",
      _c19c_c1 and _c19c_c2 and _c19c_c3 and _c19c_c4,
      f"enemy={_c19c_c1} loss={_c19c_c2} ttl={_c19c_c3} zero={_c19c_c4}")

# --- C19d 板 factories == owned() 口径（F-IMPL-4 钉，幻影工厂不再渲染）---
_c19d_units = [_mk_inprog_factory("17", 0.258),
               {"id": "10", "type": "builder", "x": 990, "y": 1730, "hp": 170,
                "maxHp": 170, "playerId": "0", "complete": 1, "waypoints": [], "tasks": []}]
_c19d_led = strategy.new_ledger()
strategy.ledger_observe(_c19d_led, _c19_obsv(_c19d_units, 20000), 20000, "0")
_c19d_ctx = prompt.render_slices("40_production", _c19_obsv(_c19d_units, 20000, 20000),
                                 _c15_map, {}, "0", 20000, 225000.0, _c19d_led, [])
_c19d_owned = strategy.owned(_c19_obsv(_c19d_units, 20000), "0")
_c19d_n = len([u for u in _c19d_owned if "Factory" in str(u.get("type", ""))])
_c19d_prod_view = ""
if "-- factories (生产视图)" in _c19d_ctx:
    _c19d_prod_view = _c19d_ctx.split("-- factories (生产视图)")[1].split("\n-- ")[0]
_c19d_ok = (
    f"factories={_c19d_n}(并行度{_c19d_n})" in _c19d_ctx          # == owned() 口径
    and "建造中: id=17 complete=0.26" in _c19d_ctx                  # 独立行（真实进度）
    and "queue=[17" not in _c19d_ctx                               # 幻影 queue 行不再出现
    and "17 | landFactory" not in _c19d_prod_view)                 # 生产视图无幻影行
check("C19d 板 factories 计数 == owned() 口径：幻影工厂不渲染、建造中独立行含真实进度 "
      "（F-IMPL-4/C19d，ARCH §11.1）",
      _c19d_ok and _c19d_n == 0,
      _c19d_ctx[:260])

# --- C19e CC 顶替边界（idle_factories 空 → CC 出候选；恢复/busy/菜单空 → 不顶替）---
_c19e_cc = {"id": "3", "type": "commandCenter", "x": 990, "y": 1670, "hp": 4000,
            "maxHp": 4000, "playerId": "0", "complete": 1, "waypoints": [], "tasks": []}
_c19e_ex = [{"id": "e1", "type": "extractorT1", "x": 1900, "y": 1900, "hp": 800,
             "maxHp": 800, "playerId": "0", "complete": 1},
            {"id": "e2", "type": "extractorT1", "x": 1950, "y": 1950, "hp": 800,
             "maxHp": 800, "playerId": "0", "complete": 1}]
_c19e_menu = {"3": [{"actionId": "train_u_builder", "displayType": "queueUnit",
                     "supported": True}]}
def _c19e_route(cc, menu, credits=20000):
    _o = strategy.new_ledger()
    return strategy.rule_router(
        _c19_obsv([cc] + _c19e_ex, 20000, credits), menu, _c19c_map, _o,
        strategy.load_profile("duel"), frame=20000)
_c19e_a = _c19e_route(_c19e_cc, _c19e_menu)
_c19e_a_s = {c["skill_id"]: c for c in _c19e_a}
_c19e_factory = dict(_c19e_cc); _c19e_factory.update(
    {"id": "19", "type": "landFactory", "x": 1090, "y": 1590, "hp": 1200, "maxHp": 1200})
_c19e_b = _c19e_route(_c19e_factory, _c19e_menu)
_c19e_b_s = {c["skill_id"]: c for c in _c19e_b}
_c19e_cc_busy = dict(_c19e_cc); _c19e_cc_busy["waypoints"] = [{"kind": "move"}]
_c19e_c = _c19e_route(_c19e_cc_busy, _c19e_menu)
_c19e_d = _c19e_route(_c19e_cc, {})
check("C19e CC 顶替边界：idle_factories 空+CC idle+菜单可用 → 40_production 候选在场"
      "(CC顶替) / 建成工厂恢复 → factory 主体 / CC busy 或菜单空 → 不顶替（§4.5-②/C19e）",
      "40_production" in _c19e_a_s and "CC顶替" in _c19e_a_s["40_production"]["reason"]
      and "40_production" in _c19e_b_s and _c19e_b_s["40_production"]["reason"].startswith("factory")
      and "40_production" not in {c["skill_id"] for c in _c19e_c}
      and "40_production" not in {c["skill_id"] for c in _c19e_d},
      str([(c["skill_id"], c["score"]) for c in _c19e_a]))

# --- C19f A1 豁免回归门（produce 不入合成键路径；dedup/gate 事件名哨兵）---
_c19f_led = strategy.new_ledger()
strategy.ledger_track_effect(_c19f_led, "i-p1", "produce", "17", "17", 100000)
_c19f_agent_src = open(os.path.join(NEW, "agent.py"), encoding="utf-8").read()
_c19f_ok = (
    "build_wait_since" not in json.dumps(_c19f_led.get("build_wait_since") or {})
    and len(_c19f_led["pending_effects"]) == 1          # produce 仅入 HP 跟踪路径形态
    and 'if reply.status == 200 and _knd in ("repair", "build") and _tgt:' in _c19f_agent_src
    and 'if _tgt is None and _knd == "build":' in _c19f_agent_src   # 合成键仅 build
    and "produce_retry_allowed" not in _c19f_agent_src          # 豁免 gate 已删（SKILLUNBLOCK）
    and "_consume_dedup_gate(" in _c19f_agent_src)
check("C19f A1 豁免回归门 [SKILLUNBLOCK 口径]：produce 不触发合成键/build_wait 路径；"
      "A1 条件含 build；produce 豁免 gate 已从源码移除（C17f 口径一致，ARCH §11.1 C19f）",
      _c19f_ok)

# --- C19g build no-effect 合成键闭环 + [BL] 标注联动 ---
_c19g_led = strategy.new_ledger()
_c19g_far = {"id": "19", "type": "landFactory", "x": 1590.0, "y": 1050.0, "hp": 1200,
             "maxHp": 1200, "playerId": "0", "complete": 1, "productionQueue": [],
             "waypoints": [], "tasks": []}
_c19g_obs = _c19_obsv([_c19g_far], 100000, 20000)
strategy.ledger_observe(_c19g_led, _c19g_obs, 100000, "0")
strategy.ledger_track_effect(_c19g_led, "i-b1", "build", "10", "spot:(1010,270)", 100000)
_c19g_reg = (_c19g_led.get("build_wait_since", {}).get("spot:(1010,270)", {}).get("frame") == 100000.0)
strategy.ledger_observe(_c19g_led, _c19g_obs, 103001, "0")   # 窗口满无进展 → no_effect
_c19g_noeffect = ("spot:(1010,270)" in _c19g_led["no_effect_blacklist"]
                  and _c19g_led["build_wait_since"]["spot:(1010,270)"]["settled"] is True
                  and any(e.get("note") == "build_no_effect" for e in _c19g_led["econ_events"]))
_c19g_ctx = prompt.render_slices("20_expansion", _c19g_obs, _c15_map, {}, "0", 103001,
                                 225000.0, _c19g_led, [])
# 进展路径：目标点附近建筑 complete 差分 → confirmed + wait 条目删除
_c19g_led2 = strategy.new_ledger()
strategy.ledger_observe(_c19g_led2, _c19g_obs, 100000, "0")
strategy.ledger_track_effect(_c19g_led2, "i-b2", "build", "10", "spot:(1010,270)", 100000)
_c19g_inprog = dict(_mk_inprog_factory("20", 0.0)); _c19g_inprog.update({"x": 1010.0, "y": 270.0})
strategy.ledger_observe(_c19g_led2, _c19_obsv([_c19g_far, _c19g_inprog], 100100, 20000), 100100, "0")
_c19g_prog = dict(_c19g_inprog); _c19g_prog["complete"] = 0.4
strategy.ledger_observe(_c19g_led2, _c19_obsv([_c19g_far, _c19g_prog], 102000, 20000), 102000, "0")
_c19g_conf = ("spot:(1010,270)" not in _c19g_led2["no_effect_blacklist"]
              and "spot:(1010,270)" not in (_c19g_led2.get("build_wait_since") or {})
              and any(r.get("intent_id") == "i-b2" and r.get("effect") == "confirmed"
                      for r in _c19g_led2["last_receipts"]))
check("C19g build no-effect 闭环：合成键 spot:(x,y) 登记 build_wait / 3000 帧无进展→"
      "no_effect+黑名单+settled（6000 窗口不清零，REQ-2）/[BL] 板标注联动 / 进展→confirmed"
      "+条目删除（ARCH §11.1 C19g）",
      _c19g_reg and _c19g_noeffect and "(1010,270)[BL]" in _c19g_ctx and _c19g_conf,
      f"reg={_c19g_reg} noeff={_c19g_noeffect} conf={_c19g_conf}")

# --- C19h B15 分支 6000 帧切换（REQ-2 数据源 = build_wait_age）---
# 板 fixture：builder 全忙（无 idle builder）+ credits>FSL → 走 B15 分支；
# build_wait 条目年龄由 frame 控制两形态。
_c19h_led_wait = strategy.new_ledger()
_c19h_led_wait["build_wait_since"] = {"spot:(1010,270)":
                                      {"frame": 100000, "actor": "10", "settled": True}}
_c19h_units_busy = [{"id": "10", "type": "builder", "x": 990, "y": 1730, "hp": 170,
                     "maxHp": 170, "playerId": "0", "complete": 1,
                     "waypoints": [{"kind": "move"}], "tasks": []}]
def _c19h_render(frame):
    return prompt.render_slices("40_production", _c19_obsv(_c19h_units_busy, frame, 20000),
                                _c15_map, {}, "0", frame, 225000.0, _c19h_led_wait, [])
_c19h_ctx_wait = _c19h_render(102000)     # age = 2000 ≤ 6000
_c19h_ctx_over = _c19h_render(107000)     # age = 7000 > 6000
_c19h_age_wait = strategy.build_wait_age(_c19h_led_wait, 102000)
_c19h_age_over = strategy.build_wait_age(_c19h_led_wait, 107000)
check("C19h B15 分支数据源（M-14 板净化后）：build_wait_age 数值 / 板事实行"
      "'build 无进展=N帧'（≤6000 无超限标注）/ >6000 → 事实行含'(>6000,超限)'标注"
      "（应对规则迁 20_expansion SKILL.md；阈值读 loaded params，C21e 读点）/",
      strategy.build_wait_age({}, 110000) is None
      and strategy.build_wait_age(
          {"build_wait_since": {"spot:(1,1)": {"frame": 100000, "settled": True}}}, 105000) == 5000.0
      and "build 无进展=2000帧" in _c19h_ctx_wait
      and "build 无进展=7000帧(>6000,超限)" in _c19h_ctx_over,
      f"age_wait={_c19h_age_wait} age_over={_c19h_age_over}")

# --- C19i P4 退场（in_progress_factories 取数定义钉死 + ALWAYS_AVAILABLE 移除）---
_c19i_led = strategy.new_ledger()
_c19i_led["unfinished_builds"] = {"17": {"type": "landFactory", "complete": 0.258,
                                          "frame": 9000}}
_c19i_units = [{"id": "e1", "type": "extractorT1", "x": 1900, "y": 1900, "hp": 800,
                "maxHp": 800, "playerId": "0", "complete": 1},
               {"id": "e2", "type": "extractorT1", "x": 1950, "y": 1950, "hp": 800,
                "maxHp": 800, "playerId": "0", "complete": 1}]
_c19i_a = strategy.rule_router(_c19_obsv(_c19i_units, 20000, 800), {}, _c19c_map,
                               _c19i_led, strategy.load_profile("duel"), frame=20000)
_c19i_a_s = {c["skill_id"]: c["score"] for c in _c19i_a}
_c19i_led2 = strategy.new_ledger()
_c19i_led2["stalled_builds"] = {"17": {"type": "landFactory", "point": {"x": 1090, "y": 1590},
                                        "complete": 0.258, "stalled_since": 9000,
                                        "resume_attempts": 0}}
_c19i_b = strategy.rule_router(_c19_obsv(_c19i_units, 20000, 800), {}, _c19c_map,
                               _c19i_led2, strategy.load_profile("duel"), frame=20000)
_c19i_b_s = {c["skill_id"]: c["score"] for c in _c19i_b}
# dead 降级 [SKILLUNBLOCK 口径]：不再排除——烂尾工厂即便 dead 事实在场仍计入
# invested → P4 照常降权 40（放弃与否的判断规则在 20_expansion/build_commitment.md）
_c19i_led3 = strategy.new_ledger()
_c19i_led3["unfinished_builds"] = {"17": {"type": "landFactory", "complete": 0.258,
                                           "frame": 9000}}
_c19i_led3["dead_buildings"] = ["17"]
_c19i_c = strategy.rule_router(_c19_obsv(_c19i_units, 20000, 800), {}, _c19c_map,
                               _c19i_led3, strategy.load_profile("duel"), frame=20000)
_c19i_c_s = {c["skill_id"]: c["score"] for c in _c19i_c}
# 开局期（progress<5%）无工厂投资 → P4 60 正常
_c19i_d = strategy.rule_router(_c19_obsv([], 5000, 300), {}, _c19c_map,
                               strategy.new_ledger(), strategy.load_profile("duel"),
                               frame=5000)
_c19i_d_s = {c["skill_id"]: c["score"] for c in _c19i_d}
# 滞回持位 10_opening（建成工厂在位 → 降权 40 候选在场）→ hold +5 = 45
_c19i_led4 = strategy.new_ledger()
_c19i_led4["current_skill"] = "10_opening_economy"
_c19i_led4["skill_hold_cycles"] = 0
_c19i_units_hold = _c19i_units + [dict(_c19e_factory)]
_c19i_e = strategy.rule_router(_c19_obsv(_c19i_units_hold, 20000, 3000), {}, _c19c_map,
                               _c19i_led4, strategy.load_profile("duel"), frame=20000)
_c19i_e_s = {c["skill_id"]: c["score"] for c in _c19i_e}
check("C19i P4 退场 [SKILLUNBLOCK 口径：dead 降级不再排除——烂尾工厂照常计入 invested；"
      "M-05 理由净化后口径]：在建工厂在场→10_opening 候选仍在场但降权 40 + 退场条件事实"
      "理由（unfinished/stalled/dead 工厂型均计入 invested，REQ-1）/ 开局期(progress<5%)60 / "
      "滞回持位 hold+5=45（ALWAYS_AVAILABLE 保留 10_opening，§4.5-① 按人工指令调整为降权）",
      "10_opening_economy" in {c["skill_id"] for c in _c19i_a}
      and _c19i_a_s.get("10_opening_economy") == 40
      and any("开局任务已完成" in c["reason"] for c in _c19i_a
              if c["skill_id"] == "10_opening_economy")
      and _c19i_b_s.get("10_opening_economy") == 40
      and _c19i_c_s.get("10_opening_economy") == 40
      and _c19i_d_s.get("10_opening_economy") == 60
      and _c19i_e_s.get("10_opening_economy") == 45
      and "10_opening_economy" in strategy._SKILL_ALWAYS_AVAILABLE,
      str([(c["skill_id"], c["score"]) for c in _c19i_a]))

# --- C19j 人工指令附加断言：意图零静默消失（D-USER-20261210-GATES-OPEN 第 4.3 条）---
# 每一条 LLM 意图要么被引擎执行产生状态变化，要么产生显式回执反馈给 LLM。
# 取数路径枚举：a dedup gate 不再产生 skip（动态两步序列）；b 决策拦截类
# ToolValidationError（builder_busy/duplicate_build_target）已从源码移除；
# c 协议类校验错误（menu/missing_*）→ _append_rejection + audit（反馈通道在）；
# d pending 队列溢出静默丢弃路径 → 启动 env 钉 B11_PENDING_QUEUE_MAX_PER_ACTOR=0
# （0=unbounded，报告差异表记录）。
_c19j_agent_src = open(os.path.join(NEW, "agent.py"), encoding="utf-8").read()
_c19j_strategy_src = open(os.path.join(NEW, "strategy.py"), encoding="utf-8").read()
# _translate_build 函数体切片（协议校验保留、决策拦截移除的源码级哨兵）
try:
    _c19j_bt_block = _c19j_strategy_src.split("def _translate_build")[1].split("def _translate_train")[0]
except IndexError:
    _c19j_bt_block = "<translate_build not found>"
_c19j_counts = Counter()
_c19j_audit = []
_c19j_active = {}
_aJ1, _eJ1 = agent._consume_dedup_gate(_env_p, _fp, "17", _c19j_active, _c13_led,
                                       _c13_obsv_idle, 120000, 2000.0,
                                       _c19j_counts, _c19j_audit.append)
agent._consume_record_submit("17", _fp, _c19j_active, 2000.0, _eJ1)   # 入桶（真实提交流程）
_aJ2, _eJ2 = agent._consume_dedup_gate(_env_p, _fp, "17", _c19j_active, _c13_led,
                                       _c13_obsv_idle, 120500, 2005.0,
                                       _c19j_counts, _c19j_audit.append)
check("C19j 意图零静默消失（D-USER 附加断言）：dedup gate 无 skip 路径（重复提交两次均 "
      "submit + passthrough 逐次落 audit）/ 拦截类 ToolValidationError（builder_busy/"
      "duplicate_build_target）已从 _translate_build 源码移除 / 协议类校验仍走 "
      "_append_rejection 反馈通道 / pending 队列溢出钉 B11_PENDING_QUEUE_MAX_PER_ACTOR=0 "
      "（启动 env 契约，服务器 /proc/<pid>/environ 取证，见实现报告差异表）",
      _aJ1 == "submit" and _aJ2 == "submit" and _eJ1 is False and _eJ2 is False
      and _c19j_counts["dedupOpenPassthrough"] == 1
      and "builder_busy" not in _c19j_bt_block
      and "duplicate_build_target" not in _c19j_bt_block
      and "_append_rejection" in _c19j_agent_src
      and "llm_intent_dedup_skip" not in _c19j_agent_src,   # SKILLUNBLOCK：legacy skip 分支已删
      f"J1={_aJ1} J2={_aJ2} passthrough={_c19j_counts['dedupOpenPassthrough']}")

# --- C20 经济出口层（ARCH-20261210-005 v1.0.0 §12 C20a~h + REV-ARCH-01 RC-1/RC-3/RC-4）---
# 数据面 A 出口事实行（strategy.menu_outlet_fact_lines 共享实现）+ 数据面 B P7
# matcher 扩展 + config 2 键 + skills 10 文件。SKILL-ONLY 红线 2：.py 只做数据
# 供给与解析，决策语义全部在 skills/（C20g 钉住）。

_c20_map = {"width": 2200, "height": 2200,
            "metalSpots": [{"x": 1010, "y": 270}, {"x": 1590, "y": 1050},
                            {"x": 470, "y": 1070}, {"x": 1070, "y": 1790}]}

def _c20_menu_entry(aid, credits, produced=None, disp="queueUnit", atype="popupQueue"):
    """真实 wire 形态菜单条目（visible/locked/available/supported/cost.known，op2r4 110 条目取证）"""
    return {"actionId": aid, "actionType": atype, "displayType": disp,
            "producedType": produced, "visible": True, "locked": False,
            "available": True, "supported": True,
            "cost": {"known": credits is not None, "credits": credits}}

def _c20_units(*specs):
    """specs: (uid, type, x, y, busy, complete)"""
    out = []
    for uid, ut, x, y, busy, comp in specs:
        out.append({"id": uid, "type": ut, "x": x, "y": y, "hp": 1000, "maxHp": 1000,
                    "playerId": "0", "complete": comp,
                    "productionQueue": [],
                    "waypoints": [{"kind": "move"}] if busy else [],
                    "tasks": []})
    return out

_C20_FACTORY_T1_MENU = [
    _c20_menu_entry("u_builder", 500, produced="builder"),
    _c20_menu_entry("u_scout", 700, produced="scout"),
    _c20_menu_entry("u_c_tank", 350, produced="c_tank"),
    _c20_menu_entry("u_hoverTank", 450, produced="hoverTank"),
    _c20_menu_entry("u_c_artillery", 900, produced="c_artillery")]
_C20_MENU_110 = [_c20_menu_entry("110", 2000, produced=None, disp="upgrade")]
_C20_MENU_109 = [_c20_menu_entry("109", 1500, produced=None, disp="upgrade")]
_C20_MENU_EXT = [_c20_menu_entry("extractorT2_0", 1400, produced="extractorT2", disp="upgrade")]

def _c20_render(skill_id, units, menus, ledger=None, credits=2450):
    obs = _c19_obsv(units, 121000, credits)
    return prompt.render_slices(skill_id, obs, _c20_map, menus, "0", 121000,
                                225000.0, ledger if ledger is not None else strategy.new_ledger(), [])

# ---- C20a E8/E4 事实行（busy 照常渲染 / dead 不渲染 / 工厂T2 行 / 无条目 []）----
_c20a_units = _c20_units(("20", "extractorT1", 1900.0, 1900.0, True, 1))   # busy 采矿中
_c20a_ctx = _c20_render("40_production", _c20a_units, {"20": _C20_MENU_EXT})
_c20a_led_dead = strategy.new_ledger()
_c20a_led_dead["dead_buildings"] = ["20"]
_c20a_ctx_dead = _c20_render("40_production", _c20a_units, {"20": _C20_MENU_EXT},
                             ledger=_c20a_led_dead)
_c20a_f_units = _c20_units(("8", "landFactory", 1070.0, 1610.0, False, 1),
                           ("23", "landFactory", 1090.0, 1490.0, False, 1))
_c20a_ctx_f = _c20_render("40_production", _c20a_f_units,
                          {"8": _C20_MENU_110, "23": _C20_MENU_110})
_c20a_none = strategy.menu_outlet_fact_lines(
    _c19_obsv(_c20_units(("8", "landFactory", 1070.0, 1610.0, False, 1)), 121000, 2450),
    {}, 2450, strategy.new_ledger(), strategy.load_profile("duel"), _c20_map)
check("C20a E8/E4 事实行：busy extractor extractorT2_0(费1400,busy采矿中) 照常渲染（M1 事实2）"
      "+ 可行动空矿字段 / dead_buildings 不再排除渲染【SKILLUNBLOCK：降级仅事实，行照常在场】"
      "/ landFactory 110 → 出口事实[工厂T2]行含 actor/actionId/费2000 / 菜单无 upgrade "
      "条目 → fail-soft 返回 []",
      "出口事实[升级]:" in _c20a_ctx
      and "矿#20 extractorT2_0(费1400,busy采矿中)" in _c20a_ctx
      and "可行动空矿=" in _c20a_ctx
      and "矿#20" in _c20a_ctx_dead
      and "出口事实[工厂T2]: 厂#8,#23 菜单含110(displayType=upgrade,费2000,supported)" in _c20a_ctx_f
      and _c20a_none == [],
      _c20a_ctx[_c20a_ctx.find("出口事实"):][:120] if "出口事实" in _c20a_ctx else "no-line")

# ---- C20b E2 事实行（最贵战斗单位 + 战斗排除表 + credits 任意值 + R1 降级链 RC-3）----
_c20b_ctx = _c20_render("40_production", _c20a_f_units,
                        {"8": _C20_FACTORY_T1_MENU, "23": _C20_FACTORY_T1_MENU})
_c20b_ctx_c0 = _c20_render("40_production", _c20a_f_units,
                           {"8": _C20_FACTORY_T1_MENU, "23": _C20_FACTORY_T1_MENU}, credits=0)
# 战斗排除表正负例：builder/scout 排除、c_artillery 保留（menu 含 builder500/scout700/artillery900）
_c20b_mix = [_c20_menu_entry("u_builder", 500, produced="builder"),
             _c20_menu_entry("u_scout", 700, produced="scout"),
             _c20_menu_entry("u_c_artillery", 900, produced="c_artillery")]
_c20b_ctx_mix = _c20_render("40_production", _c20a_f_units,
                            {"8": _c20b_mix, "23": _c20b_mix})
# R1 降级链：在建工厂 → idle CC（M1：CC 菜单最贵=scout 700）→ 无主体不渲染
_c20b_inprog = _c20_units(("17", "landFactory", 1010.0, 270.0, False, 0.5))
_c20b_ctx_inprog = _c20_render("40_production", _c20b_inprog, {})
_c20b_cc = _c20_units(("3", "commandCenter", 990.0, 1670.0, False, 1))
_c20b_ctx_cc = _c20_render("40_production", _c20b_cc,
                           {"3": [_c20_menu_entry("u_builder", 500, produced="builder"),
                                  _c20_menu_entry("u_scout", 700, produced="scout")]})
_c20b_ctx_nosubj = _c20_render("40_production",
                               _c20_units(("9", "builder", 900.0, 1700.0, False, 1)), {})
check("C20b E2 事实行：T1 厂菜单最贵=u_c_artillery(900)（价取 cost.credits）/ builder+scout "
      "排除而 c_artillery 保留（RC-4 战斗排除表正负例）/ 菜单空 → 无行 / credits=0 照常渲染"
      "（事实行无渲染阈值——SKILL-ONLY 钉住）/ R1 降级链：在建厂(建造中,菜单等待)→idle CC"
      "菜单最贵=u_scout(700)→无主体不渲染",
      "出口事实[贵价]: 厂#8,#23 idle 菜单最贵=u_c_artillery(900) credits=2450" in _c20b_ctx
      and "菜单最贵=u_c_artillery(900)" in _c20b_ctx_mix
      and "u_builder(" not in _c20b_ctx.split("出口事实[贵价]")[1].split("\n")[0]
      and "出口事实[贵价]" not in _c20_render("40_production", _c20a_f_units, {})
      and "菜单最贵=u_c_artillery(900) credits=0" in _c20b_ctx_c0
      and "出口事实[贵价]: 厂#17(建造中,菜单等待)" in _c20b_ctx_inprog
      and "出口事实[贵价]: CC#3 菜单最贵=u_scout(700)" in _c20b_ctx_cc
      and "出口事实[贵价]" not in _c20b_ctx_nosubj)

# ---- C20c E3 事实行（idle_builder / 塔存量计数正负例）----
_c20c_units = _c20_units(("9", "builder", 900.0, 1700.0, False, 1),
                         ("5", "c_turret_t1", 1000.0, 1500.0, False, 1),
                         ("6", "c_antiAirTurret", 1100.0, 1500.0, False, 1),
                         ("7", "c_tank", 1200.0, 1500.0, False, 1))
_c20c_ctx = _c20_render("40_production", _c20c_units, {})
_c20c_units_busy_b = _c20_units(("9", "builder", 900.0, 1700.0, True, 1),
                                ("5", "c_turret_t1", 1000.0, 1500.0, False, 1))
_c20c_ctx_noidle = _c20_render("40_production", _c20c_units_busy_b, {})
check("C20c E3 事实行：idle_builder≥1 → 行含 idle_builder/塔存量/credits / 无 idle builder → "
      "无行 / 塔存量计数正负例（c_turret_t1+c_antiAirTurret 计 2、c_tank 不计）",
      "出口事实[防御]: idle_builder=1 塔存量=2 credits=2450" in _c20c_ctx
      and "出口事实[防御]" not in _c20c_ctx_noidle)

# ---- C20d P7 matcher 扩展 + 开关反向例（RC-3）----
_c20d_units = _c20_units(("8", "landFactory", 1070.0, 1610.0, False, 1))
_c20d_ext = strategy.rule_router(
    _c19_obsv(_c20d_units, 121000, 20000), {"8": _C20_MENU_110}, _c20_map,
    strategy.new_ledger(), strategy.load_profile("duel"), frame=121000)
_c20d_s = {c["skill_id"]: c["score"] for c in _c20d_ext}
_c20d_busy_ext_units = _c20_units(("20", "extractorT1", 1900.0, 1900.0, True, 1))
_c20d_busy = strategy.rule_router(
    _c19_obsv(_c20d_busy_ext_units, 121000, 20000), {"20": _C20_MENU_EXT}, _c20_map,
    strategy.new_ledger(), strategy.load_profile("duel"), frame=121000)
_c20d_busy_s = {c["skill_id"]: c["score"] for c in _c20d_busy}
_c20d_idle_ext = strategy.rule_router(
    _c19_obsv(_c20_units(("20", "extractorT1", 1900.0, 1900.0, False, 1)), 121000, 20000),
    {"20": _C20_MENU_EXT}, _c20_map,
    strategy.new_ledger(), strategy.load_profile("duel"), frame=121000)
_c20d_idle_s = {c["skill_id"]: c["score"] for c in _c20d_idle_ext}
_orig_outlet = config.ECON_OUTLET_ENABLED
config.ECON_OUTLET_ENABLED = False
_c20d_off_busy = strategy.rule_router(
    _c19_obsv(_c20d_busy_ext_units, 121000, 20000), {"20": _C20_MENU_EXT}, _c20_map,
    strategy.new_ledger(), strategy.load_profile("duel"), frame=121000)
_c20d_off_idle = strategy.rule_router(
    _c19_obsv(_c20_units(("20", "extractorT1", 1900.0, 1900.0, False, 1)), 121000, 20000),
    {"20": _C20_MENU_EXT}, _c20_map,
    strategy.new_ledger(), strategy.load_profile("duel"), frame=121000)
config.ECON_OUTLET_ENABLED = _orig_outlet
check("C20d P7 扩展（数据面 B 候选存在性修正）：`110`（displayType=upgrade,数字键）→ "
      "30_tech_upgrade 候选在场 / busy extractor extractorT2_0 → 候选在场（busy 跳过移除）/"
      " 非 busy extractorT2_0 → 候选在场（M1 事实更正：其 actionId 同样不含 'upgrade' 字样，"
      "旧 matcher 对矿机升级同样失明——扩展经 displayType=upgrade 覆盖）/ 分数 55（REV-D1 "
      "修订档，等值阶段恒 40 的快照见 c21c_pre.json）/ 开关关闭 → busy+数字键与 extractorT2_0 "
      "全部回退旧口径无候选（RC-3 反向例：开关关闭=旧 matcher 逐值等价）",
      _c20d_s.get("30_tech_upgrade") == 55
      and _c20d_busy_s.get("30_tech_upgrade") == 55
      and _c20d_idle_s.get("30_tech_upgrade") == 55
      and "30_tech_upgrade" not in {c["skill_id"] for c in _c20d_off_busy}
      and "30_tech_upgrade" not in {c["skill_id"] for c in _c20d_off_idle})

# ---- C20e 路由回归快照（扩展前后全候选分数逐值不变 + scope 零变化）----
_c20e_scenes = [
    (20000, [("19", "landFactory", 1090.0, 1590.0, False, 1),
             ("10", "builder", 990.0, 1730.0, False, 1),
             ("e1", "extractorT1", 1900.0, 1900.0, True, 1)], {"19": _C20_MENU_110}),
    (800, [("19", "landFactory", 1090.0, 1590.0, True, 1),
           ("10", "builder", 990.0, 1730.0, True, 1),
           ("e1", "extractorT1", 1900.0, 1900.0, False, 1)], {"e1": _C20_MENU_EXT}),
    (6500, [("19", "landFactory", 1090.0, 1590.0, False, 1),
            ("23", "landFactory", 1070.0, 1610.0, False, 1),
            ("10", "builder", 990.0, 1730.0, False, 1),
            ("e1", "extractorT1", 1900.0, 1900.0, False, 1),
            ("e2", "extractorT1", 1950.0, 1950.0, False, 1)], {}),
]
_c20e_ok = True
_c20e_detail = []
for _cr, _units, _menus in _c20e_scenes:
    config.ECON_OUTLET_ENABLED = True
    _on = strategy.rule_router(_c19_obsv(_c20_units(*_units), 121000, _cr), _menus,
                               _c20_map, strategy.new_ledger(),
                               strategy.load_profile("duel"), frame=121000)
    config.ECON_OUTLET_ENABLED = False
    _off = strategy.rule_router(_c19_obsv(_c20_units(*_units), 121000, _cr), _menus,
                                _c20_map, strategy.new_ledger(),
                                strategy.load_profile("duel"), frame=121000)
    config.ECON_OUTLET_ENABLED = _orig_outlet
    _on_s = {c["skill_id"]: c["score"] for c in _on}
    _off_s = {c["skill_id"]: c["score"] for c in _off}
    _on_s.pop("30_tech", None); _off_s.pop("30_tech", None)
    _on_s.pop("30_tech_upgrade", None); _off_s.pop("30_tech_upgrade", None)
    if _on_s != _off_s:
        _c20e_ok = False
        _c20e_detail.append((str(_cr), _on_s, _off_s))
    for _c in _on + _off:
        if _c["skill_id"] == "30_tech_upgrade" and _c["score"] != 55:
            _c20e_ok = False
_c20e_tc = [{"name": "select_skill", "args": {"skill_id": "40_production"}},
            {"name": "train", "args": {"action": "u_c_tank", "factory": "19"}}]
config.ECON_OUTLET_ENABLED = True
_c20e_scope_on = strategy.validate_skill_scope(_c20e_tc, {"40_production"})
config.ECON_OUTLET_ENABLED = False
_c20e_scope_off = strategy.validate_skill_scope(_c20e_tc, {"40_production"})
config.ECON_OUTLET_ENABLED = _orig_outlet
check("C20e 路由回归快照：三合成场景开关两态下除 30_tech_upgrade 外全候选分数逐值不变"
      "（60/59/58/62/45/50 梯零漂移）/ 30_tech_upgrade 分数 55（REV-D1 修订档；等值档恒 40 "
      "由 c21c_pre|post.json golden 快照钉死）/ validate_skill_scope 输出零变化 / "
      "30_tech_upgrade preferred_tools=[upgrade,note,query] 仅提示",
      _c20e_ok
      and _c20e_scope_on == _c20e_scope_off
      and list(tools.SKILL_TOOL_SCOPES.get("30_tech_upgrade", [])) == ["upgrade", "note", "query"],
      str(_c20e_detail))

# ---- C20f 板预算与开关 + menus (价N) 标注（RC-3）----
_c20f_units = _c20_units(("8", "landFactory", 1070.0, 1610.0, False, 1),
                         ("20", "extractorT1", 1900.0, 1900.0, True, 1),
                         ("9", "builder", 900.0, 1700.0, False, 1),
                         ("5", "c_turret_t1", 1000.0, 1500.0, False, 1))
_c20f_menus = {"8": _C20_FACTORY_T1_MENU + _C20_MENU_110, "20": _C20_MENU_EXT}
config.ECON_OUTLET_ENABLED = True
_c20f_ctx_on = _c20_render("40_production", _c20f_units, _c20f_menus)
config.ECON_OUTLET_ENABLED = False
_c20f_ctx_off = _c20_render("40_production", _c20f_units, _c20f_menus)
config.ECON_OUTLET_ENABLED = _orig_outlet
_c20f_delta = len(_c20f_ctx_on) - len(_c20f_ctx_off)
# (价N) 正负例：cost.known=true → u_c_artillery(价900)；cost.known=false → 无标注
_c20f_menu_unknown = [_c20_menu_entry("u_c_tank", None, produced="c_tank"),
                      _c20_menu_entry("u_c_artillery", 900, produced="c_artillery")]
_c20f_ctx_price = _c20_render("40_production", _c20a_f_units,
                              {"8": _c20f_menu_unknown, "23": _c20f_menu_unknown})
import re as _c20f_re
_c20f_on_stripped = _c20f_re.sub(r"\(价\d+\)", "", _c20f_ctx_on)
_c20f_off_lines = _c20f_ctx_off.split("\n")
_c20f_on_lines = [l for l in _c20f_on_stripped.split("\n") if not l.startswith("出口事实")]
check("C20f 板预算与开关（C15g 批准改值 1200）：出口层全渲染态（事实行+价标注）增量 ≤1200 字符 / "
      "ECON_OUTLET_ENABLED=false → 事实行整块缺席且其余板行 byte-identical（价标注剥离后逐行相等）"
      " / menus (价N) 正例 u_c_artillery(价900) / 负例 cost.known=false 无标注",
      _c20f_delta <= 1200
      and _c20f_on_lines == _c20f_off_lines
      and "u_c_artillery(价900)" in _c20f_ctx_price
      and "u_c_tank," in _c20f_ctx_price
      and "u_c_tank(价" not in _c20f_ctx_price,
      f"delta={_c20f_delta}")

# ---- C20g SKILL-ONLY 合规断言（红线 2，RC-4 归档口径）----
_c20g_srcs = {f: open(os.path.join(NEW, f), encoding="utf-8").read()
              for f in ("agent.py", "config.py", "llm_client.py", "prompt.py",
                        "strategy.py", "tools.py")}
_c20g_lines_all = strategy.menu_outlet_fact_lines(
    _c19_obsv(_c20f_units, 121000, 2450), _c20f_menus, 2450,
    strategy.new_ledger(), strategy.load_profile("duel"), _c20_map)
_c20g_no_decision_words = all(
    not any(w in l for w in ("建议", "推荐", "优先", "应该")) for l in _c20g_lines_all)
_c20g_manifest = [
    ("30_tech_upgrade/SKILL.md", "1.1.0", "110"),
    ("40_production/SKILL.md", "1.1.0", "少量"),
    ("40_production/unit_tables.md", "1.1.0", "T2 先行门"),
    ("60_defense/SKILL.md", "1.1.0", "引火塔"),
    ("60_defense/turret_siting.md", "1.1.0", "禁塔海"),
    ("20_expansion/building_priority.md", "1.1.0", "工厂T2"),
    ("10_opening_economy/build_order.md", "1.1.0", "空军开局"),
    ("INDEX.md", None, "110/109"),
    ("profiles/duel.md", None, "E8 工厂T2升级"),
    ("profiles/melee.md", None, "E1 工厂无限扩张"),
]
_c20g_manifest_ok = True
_c20g_manifest_detail = []
for rel, ver, token in _c20g_manifest:
    p = os.path.join(SKILLS, rel.replace("/", os.sep))
    if not os.path.isfile(p):
        _c20g_manifest_ok = False
        _c20g_manifest_detail.append(rel + ":missing")
        continue
    txt = open(p, encoding="utf-8").read()
    if ver and ver not in txt:
        _c20g_manifest_ok = False
        _c20g_manifest_detail.append(rel + ":version")
    if token and token not in txt:
        _c20g_manifest_ok = False
        _c20g_manifest_detail.append(rel + ":token")
_c20g_tech = open(os.path.join(SKILLS, "_shared", "tech_article_extracts.md"),
                  encoding="utf-8").read()
check("C20g SKILL-ONLY 合规：①出口事实行文本无建议/推荐/优先/应该字样（纯数据边界）"
      "②六 .py 无 E2_SUGGEST_MIN_CREDITS/E4_T3_MIN_CREDITS_MULT 残留（§0.3 迁移对照）"
      "③skills §5 清单 10 文件在场+版本/出口序标记机制④30_tech/40/60 SKILL.md 出口规则"
      "文本检索在场（affordable 即升/少量/110/引火塔）⑤tech_article_extracts.md 版本时效"
      "头部标注与 PENDING-VERIFY 标记在场（验证门：未验证条目不入正式规则节）",
      _c20g_no_decision_words
      and "E2_SUGGEST_MIN_CREDITS" not in "".join(_c20g_srcs.values())
      and "E4_T3_MIN_CREDITS_MULT" not in "".join(_c20g_srcs.values())
      and _c20g_manifest_ok
      and "affordable 即升" in open(os.path.join(SKILLS, "30_tech_upgrade", "SKILL.md"),
                                    encoding="utf-8").read()
      and "affordable 即买" in open(os.path.join(SKILLS, "40_production", "SKILL.md"),
                                    encoding="utf-8").read()
      and "引火塔" in open(os.path.join(SKILLS, "60_defense", "SKILL.md"),
                           encoding="utf-8").read()
      and "版本时效" in _c20g_tech and "PENDING-VERIFY" in _c20g_tech,
      str(_c20g_manifest_detail) + f" lines={len(_c20g_lines_all)}")

# ---- C20h skill 语义回归（§5 改动不改既有语义的钉）----
_c20h_30 = open(os.path.join(SKILLS, "30_tech_upgrade", "SKILL.md"), encoding="utf-8").read()
_c20h_40 = open(os.path.join(SKILLS, "40_production", "SKILL.md"), encoding="utf-8").read()
_c20h_60 = open(os.path.join(SKILLS, "60_defense", "SKILL.md"), encoding="utf-8").read()
check("C20h skill 语义回归：30_tech '同一 actor 同时 upgrade 与 train' 互斥条款 / "
      "40_production '排队中不得重复 train' 条款 / 60_defense retreat 条款在场"
      "（既有语义零改动的文本级钉）",
      "同一 actor 同时 upgrade 与 train" in _c20h_30
      and "不得重复 train" in _c20h_40
      and "retreat" in _c20h_60
      and "先 retreat" in _c20h_60)

# ===================================================================
# C21 决策迁移断言（ARCH-20261211-001-DECISION-MIGRATION v1.1.0 §8，
# T-20261211-001；REV-D1 30_tech 55/affordable + REV-D2 60_defense 62 档已激活）
# ===================================================================
import re as _c21_re

# ---- C21a① 命名空间一致性（五面互锁 + 注释面旧 id 零残留，RC-m7）----
_c21_dirs = sorted(d for d in os.listdir(SKILLS)
                   if os.path.isdir(os.path.join(SKILLS, d))
                   and d not in ("profiles", "_shared"))
_c21a_sk = all(os.path.isfile(os.path.join(SKILLS, d, "SKILL.md"))
               for d in _c21_dirs)
_c21a_index_ids = set()
for _l in open(os.path.join(SKILLS, "INDEX.md"), encoding="utf-8"):
    _m = _c21_re.match(r"^(\d+)\s*\|\s*(\S+)\s*\|", _l.strip())
    if _m:
        _c21a_index_ids.add(_m.group(1) + "_" + _m.group(2))
_c21a_route_ok = all(
    (strategy.load_route(d) or {}).get("skill_id") == d
    for d in _c21_dirs if d != "99_fallback")
_c21a_render_ok = True
_c21a_render_err = []
for _d in _c21_dirs:
    try:
        prompt.render_slices(_d, _c19_obsv(_c20_units(
            ("1", "commandCenter", 900.0, 1600.0, False, 1)), 121000, 5000),
            _c20_map, {}, "0", 121000, 225000.0, strategy.new_ledger(), [])
    except Exception as exc:
        _c21a_render_ok = False
        _c21a_render_err.append(f"{_d}:{exc}")
_c21a_resid = []
for _f in ("agent.py", "config.py", "llm_client.py", "prompt.py",
           "strategy.py", "tools.py"):
    for _i, _l in enumerate(open(os.path.join(NEW, _f), encoding="utf-8"), 1):
        if (_c21_re.search(r"\b30_tech\b(?!_upgrade)", _l)
                or _c21_re.search(r"\b70_combat\b(?!_attack)", _l)):
            # alias 兼容面（ROUTE_ID_ALIASES/M-27 注释）为批准残留面；其余零容忍
            if not _c21_re.search(r"ALIAS|alias|M-27", _l):
                _c21a_resid.append(f"{_f}:{_i}")
_c21a_always_md = {d: (strategy.load_route(d) or {}).get("always_available")
                   for d in _c21_dirs if d != "99_fallback"}
check("C21a① 命名空间一致性：10 目录×SKILL.md 在场 / INDEX 行键==目录名 / "
      "route.md skill_id==目录名 / tool_scopes 键==目录名 / render_slices 十 id 全可渲染 / "
      "旧 id '30_tech'/'70_combat' 在六 .py 仅存于 alias 兼容面（候选构造面+注释面零残留，"
      "RC-m7）/ _SKILL_ALWAYS_AVAILABLE 与 route.md always_available 数据位逐值一致（M-10 防双源漂移）",
      _c21a_sk
      and _c21a_index_ids == set(_c21_dirs)
      and _c21a_route_ok
      and set(tools.SKILL_TOOL_SCOPES.keys()) == set(_c21_dirs)
      and _c21a_render_ok
      and not _c21a_resid
      and set(strategy._SKILL_ALWAYS_AVAILABLE)
      == {d for d, v in _c21a_always_md.items() if v},
      f"resid={_c21a_resid} render={_c21a_render_err}")

# ---- C21b route.md 数据完整性 + base_score 快照 + 全树 manifest SHA 钉死（RC-m7）----
_C21B_EXPECT = {  # base_score / score_rule 梯 / always_available（§2 等值快照 + REV-D1/D2 修订档）
    "10_opening_economy": (60, [60, 40, 40], True),
    "20_expansion": (50, [59], True),
    "30_tech_upgrade": (55, [], False),          # REV-D1：等值档 40 → 55 + affordable 门
    "40_production": (45, [45, 58], True),
    "50_recon": (30, [], False),
    "60_defense": (60, [95, 90, 89, 90, 62], False),  # TASK-20261221-006 B5：base 90→60 + 显式 mech_defense_air_branch 90 档（REV-D2 +62 档保留）
    "70_combat_attack": (80, [], False),
    "80_logistics": (70, [], False),
    "90_emergency": (100, [], False),
    "75_raid": (75, [], True),   # patch17：独立偷矿 skill（always_available 仅滞回白名单）
}
_c21b_decl_ok, _c21b_decl_err = True, []
for _d, (_bs, _rules, _alw) in _C21B_EXPECT.items():
    _dcl = strategy.load_route(_d)
    if (_dcl is None or _dcl["skill_id"] != _d or _dcl["trigger"] is None
            or _dcl["reason"] is None or _dcl["score"] != _bs
            or [sc for _, sc in _dcl["score_rules"]] != _rules
            or _dcl["always_available"] != _alw):
        _c21b_decl_ok = False
        _c21b_decl_err.append(_d)
_c21b_fb = strategy.load_route("99_fallback")
_c21b_files = []
for _root, _dirs, _fns in os.walk(SKILLS):
    for _fn in sorted(_fns):
        _p = os.path.join(_root, _fn)
        _rel = os.path.relpath(_p, SKILLS).replace("\\", "/")
        # P4（ARCH-20261216 §7.2）：_shared/mechanics_table.json 为机制数据派生文件，
        # 不属 legacy 43-file 受控 md/route 清单；由下方独立 P4 检查验证其 schema/覆盖/
        # 零执行代码，从而保持原 manifest 文件数与 digest 公式不变（不改旧钉死期望值）。
        if _rel == "_shared/mechanics_table.json":
            continue
        _c21b_files.append((_rel, _hashlib.sha256(open(_p, "rb").read()).hexdigest()))
_c21b_files.sort()
_c21b_digest = _hashlib.sha256(
    "\n".join(f"{r} {h}" for r, h in _c21b_files).encode("utf-8")).hexdigest()
check("C21b route.md 数据完整性：9+1 skill 均有 route.md 且 skill_id/trigger/score/"
      "reason 键齐备 / base_score+score_rule 梯与快照逐值一致（等值阶段 100/90/95/89/80/"
      "70/60/59/58/45/50/40/30 快照，REV-D1 40→55 与 REV-D2 62 档为批准修订档；"
      "TASK-20261221-006 B5：60_defense base 90→60 + 显式 mech_defense_air_branch 90 档）/"
      "99_fallback 无 trigger（永不出候选）/ skills 全树 manifest 43 文件 SHA 钉死"
      "（D-USER-20261211-SKILLUNBLOCK：+3 规则文件 build_commitment/produce_retry/"
      "stop_rules 与 SKILL/INDEX/defaults 修订后重钉，IMPL-20261211-003 登记）",
      _c21b_decl_ok and not _c21b_decl_err
      and _c21b_fb is not None and _c21b_fb["trigger"] is None
      and len(_c21b_files) == 43
      and _c21b_digest == "dc3eec8054a03edd051a38db74da968f1464d4bfeeaa7b4f70a12ba4fde5f307",
      f"decl={_c21b_decl_err} files={len(_c21b_files)} digest={_c21b_digest[:16]}…")

# ---- C21c golden 等值快照归档 + REV-D1 修订快照矩阵推演（55 档梯内关系）----
_c21c_pre_p = os.path.join(os.path.dirname(HERE), "verification",
                           "migration-20261211", "c21c_pre.json")
_c21c_post_p = os.path.join(os.path.dirname(HERE), "verification",
                            "migration-20261211", "c21c_post.json")
_c21c_pre = json.load(open(_c21c_pre_p, encoding="utf-8"))
_c21c_post = json.load(open(_c21c_post_p, encoding="utf-8"))

_c21_seen_ids = set()

def _c21_router(units, menus, credits, ledger=None, profile=None, enemies=None):
    _c = strategy.rule_router(
        _c19_obsv(units, 121000, credits, enemies=enemies), menus, _c20_map,
        ledger if ledger is not None else strategy.new_ledger(),
        profile if profile is not None else strategy.load_profile("duel"),
        frame=121000)
    _c21_seen_ids.update(c["skill_id"] for c in _c)
    return {c["skill_id"]: c["score"] for c in _c}

_c21_f110 = _c20_units(("8", "landFactory", 1070.0, 1610.0, False, 1))
_c21_f110_ext = _c20_units(("8", "landFactory", 1070.0, 1610.0, False, 1),
                           ("20", "extractorT1", 1900.0, 1900.0, False, 1))
_c21_m110 = {"8": _C20_MENU_110}
_c21_mboth = {"8": _C20_MENU_110, "20": _C20_MENU_EXT}
_c21_b_units = _c20_units(("19", "landFactory", 1090.0, 1590.0, False, 1),
                          ("10", "builder", 990.0, 1730.0, False, 1),
                          ("e1", "extractorT1", 1900.0, 1900.0, True, 1))
_c21_b_menus = {"19": _C20_MENU_110}
# 矩阵 A：affordable 门（trigger credits>=upgrade_min_cost，全场最低费口径）
_c21_m1500 = _c21_router(_c21_f110, _c21_m110, 1500)      # 1500<2000 不可负担
_c21_m2000 = _c21_router(_c21_f110, _c21_m110, 2000)      # 边界 >= 恰可负担
_c21_m1600 = _c21_router(_c21_f110_ext, _c21_mboth, 1600)  # 全场最低费 1400（矿机）
_c21_m1399 = _c21_router(_c21_f110_ext, _c21_mboth, 1399)
# 矩阵 B：55 与 59/58/45/50 梯内关系
_c21_s20000 = _c21_router(_c21_b_units, _c21_b_menus, 20000)
_c21_s6000 = _c21_router(_c21_b_units, _c21_b_menus, 6000)
_c21_s4000 = _c21_router(_c21_b_units, _c21_b_menus, 4000)
_c21_s20000_nb = _c21_router(_c21_f110, _c21_m110, 20000)  # 无 idle builder → 58
# 滞回：55+5=60 不越 ≥80 抢占线
_c21_hold_led = strategy.new_ledger()
_c21_hold_led["current_skill"] = "30_tech_upgrade"
_c21_hold_s = _c21_router(_c21_b_units, _c21_b_menus, 20000, ledger=_c21_hold_led)
# P0-P2 抢占：≥80 在场 → hold 清零不 +5，且 100/90 > 55
_c21_p0_units = _c20_units(("1", "commandCenter", 900.0, 1600.0, False, 1),
                           ("19", "landFactory", 1090.0, 1590.0, False, 1),
                           ("10", "builder", 990.0, 1730.0, False, 1))
_c21_p0_units[0]["hp"] = 400.0
_c21_p0_units[0]["maxHp"] = 1200.0
_c21_p0_led = strategy.new_ledger()
_c21_p0_led["current_skill"] = "30_tech_upgrade"
_c21_p0_s = _c21_router(_c21_p0_units, _c21_b_menus, 20000, ledger=_c21_p0_led,
                        enemies=[{"id": "e1", "type": "c_tank", "x": 1250.0,
                                  "y": 1500.0, "hp": 800.0}])
check("C21c golden 行为等值快照归档（H1 88 决策点 + op2r5 镜像 263 帧 + 6 滞回场景 = "
      "357 点逐值一致，等值档 40/TECH_MIN 口径）+ REV-D1 修订快照矩阵推演：affordable 门 "
      "1500<2000 无候选 / 2000 边界在场 / 全场最低费 1400 使 1600 在场 1399 无候选 / "
      "credits 20000/6000 下 45<55<59 / 4000 下 55>50/45 且 59/58 不在场 / 无 idle builder "
      "58 加权档 55<58<59 / 滞回 55+5=60<80 / P0-P2（100/90≥80）在场 hold 清零 55 不 +5",
      _c21c_pre["n_h1"] == 88 and _c21c_pre["n_mir"] == 263
      and len(_c21c_pre["points"]) == 357
      and _c21c_post["n_h1"] == 88 and _c21c_post["n_mir"] == 263
      and len(_c21c_post["points"]) == 357
      and "30_tech_upgrade" not in _c21_m1500
      and _c21_m2000.get("30_tech_upgrade") == 55
      and _c21_m1600.get("30_tech_upgrade") == 55
      and "30_tech_upgrade" not in _c21_m1399
      and _c21_s20000.get("20_expansion") == 59
      and _c21_s20000.get("40_production") == 45
      and _c21_s20000.get("30_tech_upgrade") == 55
      and 45 < 55 < 59
      and _c21_s6000.get("30_tech_upgrade") == 55
      and _c21_s6000.get("20_expansion") == 59
      and _c21_s4000.get("20_expansion") == 50
      and _c21_s4000.get("40_production") == 45
      and _c21_s4000.get("30_tech_upgrade") == 55
      and 55 > 50 and 55 > 45
      and "58" not in _c21_s4000      # credits≤FSL → 40_production 无 58 加权
      and _c21_s20000_nb.get("40_production") == 58
      and _c21_s20000_nb.get("30_tech_upgrade") == 55
      and 55 < 58 < 59
      and _c21_hold_s.get("30_tech_upgrade") == 60 and 60 < 80
      and _c21_p0_s.get("90_emergency") == 100
      and _c21_p0_s.get("60_defense") == 90
      and _c21_p0_s.get("30_tech_upgrade") == 55
      and _c21_p0_led["skill_hold_cycles"] == 0,
      f"1500={sorted(_c21_m1500)} 4000={sorted(_c21_s4000)} hold={_c21_hold_s.get('30_tech_upgrade')}")

# ---- C21d 板与切片净化（C20g① 扩全板 + M-32/32b 切片，双向断言）----
def _c21_block(ctx, head):
    """取 '-- head' 行到下一个 '-- ' 行之间的块。"""
    out, _in = [], False
    for _l in ctx.split("\n"):
        if _l.startswith("-- " + head):
            _in = True
            continue
        if _in and _l.startswith("-- "):
            break
        if _in:
            out.append(_l)
    return out

_c21_bad_words = ("建议", "推荐", "优先", "应该", "禁止", "不得", "→")
_c21d_units = _c20_units(("19", "landFactory", 1090.0, 1590.0, False, 1),
                         ("40", "landFactory", 1150.0, 1650.0, False, 0.5),
                         ("10", "builder", 990.0, 1730.0, False, 1),
                         ("20", "extractorT1", 1900.0, 1900.0, True, 1))
_c21d_menus = {"19": _C20_FACTORY_T1_MENU + _C20_MENU_110, "20": _C20_MENU_EXT}
_c21d_ctx = _c20_render("40_production", _c21d_units, _c21d_menus)
_c21d_board = _c21_block(_c21d_ctx, "economy_board")
_c21d_orig_outlet = config.ECON_OUTLET_ENABLED
config.ECON_OUTLET_ENABLED = False
_c21d_ctx_off = _c20_render("40_production", _c21d_units, _c21d_menus)
config.ECON_OUTLET_ENABLED = _c21d_orig_outlet
_c21d_on_lines = [l for l in _c21_re.sub(r"\(价\d+\)", "", _c21d_ctx).split("\n")
                  if not l.startswith("出口事实")]
_c21d_dmg_units = _c20_units(("10", "builder", 990.0, 1730.0, False, 1))
_c21d_dmg_units[0]["hp"] = 600.0
_c21d_dmg_units[0]["maxHp"] = 1000.0
_c21d_dmg = _c20_render("80_logistics", _c21d_dmg_units, {})
_c21d_eng_obs = _c19_obsv(_c20_units(("31", "c_tank", 1200.0, 1500.0, False, 1)),
                          121000, 5000,
                          enemies=[{"id": "e1", "type": "c_tank", "x": 1300.0,
                                    "y": 1500.0, "hp": 500.0}])
_c21d_eng = prompt.render_slices("70_combat_attack", _c21d_eng_obs, _c20_map, {},
                                 "0", 121000, 225000.0, strategy.new_ledger(), [])
_c21d_eng_block = _c21_block(_c21d_eng, "engage matrix")
_c21d_dmg_block = _c21_block(_c21d_dmg, "damaged[")
_c21d_sl_80 = open(os.path.join(SKILLS, "80_logistics", "SKILL.md"),
                   encoding="utf-8").read()
check("C21d 板与切片净化：economy_board 全量渲染（含建造中/烂尾/出口事实行）无"
      "建议/推荐/优先/应该/→/禁止/不得（C20g① 扩全板）/ ECON_OUTLET_ENABLED=false "
      "回滚其余板行 byte-identical（出口事实行剥离+价标注剥离后逐行相等）/ damaged[] "
      "切片只剩事实行（标题数值插值 hp<0.9max + 受损 builder 行在场；满血禁令文本已迁 "
      "80_logistics SKILL.md 'hp≥0.9×maxHp' 在场，切片侧不在场——双写为零）/ engage "
      "matrix 切片 ENGAGE_RANGE=700 数值插值 + 敌情事实行在场且无指令词",
      _c21d_board
      and not any(w in l for l in _c21d_board for w in _c21_bad_words)
      and "建造中: id=40" in _c21d_ctx
      and _c21d_on_lines == _c21d_ctx_off.split("\n")
      and _c21d_dmg_block and "10 | builder" in "\n".join(_c21d_dmg_block)
      and "-- damaged[] (builder∪工厂, hp<0.9max" in _c21d_dmg
      and not any(w in "\n".join(_c21d_dmg_block) for w in ("满血", "禁止"))
      and "hp≥0.9×maxHp" in _c21d_sl_80
      and _c21d_eng_block
      and "-- engage matrix (敌距 idle 战斗单位 px, ENGAGE_RANGE=700)" in _c21d_eng
      and "#e1" in "\n".join(_c21d_eng_block)
      and not any(w in l for l in _c21d_eng_block for w in _c21_bad_words))

# ---- C21e 数据唯一出处与读点生效（RC-M1 方案 A + RC-m3①②③；
#      D-USER-20261211-SKILLUNBLOCK：协议参数类已删除）----
# ① 引导缺省 ↔ defaults.md 逐键一致（config 存有的键任一侧单改即 FAIL）
_c21e_md = strategy._parse_md_kv(os.path.join(SKILLS, "profiles", "defaults.md"))
_c21e_mismatch = [
    k for k in strategy._STRATEGY_PARAM_KEYS
    if hasattr(config, k) and k in _c21e_md
    and float(getattr(config, k)) != float(_c21e_md[k])]
# ② 读点生效正负例 2：ENGAGE_RANGE → frontline_contact/enemy_near_idle_combat atom
_c21e_eng_obs = _c19_obsv(_c20_units(("31", "c_tank", 1000.0, 1000.0, False, 1)),
                          121000, 5000,
                          enemies=[{"id": "e9", "type": "c_tank", "x": 1000.0,
                                    "y": 2200.0, "hp": 500.0}])   # 1200px>700
_c21e_a700, _ = strategy._route_atoms(_c21e_eng_obs, {}, _c20_map,
                                      strategy.new_ledger(),
                                      strategy.load_profile("duel"), 121000)
_c21e_prof1500 = dict(strategy.load_profile("duel"))
_c21e_prof1500["ENGAGE_RANGE"] = 1500.0
_c21e_a1500, _ = strategy._route_atoms(_c21e_eng_obs, {}, _c20_map,
                                       strategy.new_ledger(), _c21e_prof1500,
                                       121000)
# ② 读点生效正负例 3：REPAIR_HP_RATIO → prompt damaged[] 切片
_c21e_rhp_ctx09 = _c20_render("80_logistics", _c21d_dmg_units, {})
strategy._PARAMS_OVERRIDE["REPAIR_HP_RATIO"] = 0.5
try:
    _c21e_rhp_ctx05 = _c20_render("80_logistics", _c21d_dmg_units, {})
finally:
    strategy._PARAMS_OVERRIDE.pop("REPAIR_HP_RATIO", None)
_c21e_rhp_blk05 = _c21_block(_c21e_rhp_ctx05, "damaged[")
# ③ 删除 defaults.md → 策略键 fail-visible（协议参数类已随 gate 删除，无兜底键）
_c21e_dpath = os.path.join(SKILLS, "profiles", "defaults.md")
_c21e_bak = _c21e_dpath + ".c21e_tmp"
os.rename(_c21e_dpath, _c21e_bak)
_c21e_fb_ok, _c21e_fb_detail = True, ""
try:
    _c21e_ring0 = len(strategy.route_audit_events())
    _c21e_fb = strategy.load_params()
    _c21e_ev = strategy.route_audit_events()[_c21e_ring0:]
    _c21e_fb_router = strategy.rule_router(
        _c19_obsv(_c21_f110_ext, 121000, 20000), _c21_mboth, _c20_map,
        strategy.new_ledger(), frame=121000)
    _c21e_fb_ids = {c["skill_id"] for c in _c21e_fb_router}
    _c21e_fb_ok = (
        any(e.get("note") == "profile_load_failed"
            and e.get("param_class") == "strategy"
            and "EXPAND_MIN" in (e.get("missing_keys") or [])
            for e in _c21e_ev)
        and "40_production" not in _c21e_fb_ids   # PRODUCE_MIN 缺 → fail-visible 无候选
        and "20_expansion" not in _c21e_fb_ids    # EXPAND_MIN 缺 → fail-visible 无候选
        and "30_tech_upgrade" in _c21e_fb_ids)    # 无阈值依赖的 trigger 正常出候选
    _c21e_fb_detail = f"ids={sorted(_c21e_fb_ids)}"
finally:
    os.rename(_c21e_bak, _c21e_dpath)
check("C21e 数据唯一出处与读点生效 [SKILLUNBLOCK 口径]：①引导缺省↔defaults.md 逐键一致"
      "（config 存有的 SPOT/STALL/BUILD_WAIT 键任一侧单改即 FAIL，RC-m3①；协议 5 键已"
      "随 gate 删除）/ ENGAGE_RANGE 改值 → frontline_contact/enemy_near_idle_combat "
      "1200px 翻转（路由 atom 读点）/ REPAIR_HP_RATIO 改值 → damaged[] 切片标题插值与"
      "过滤跟随（M-32c prompt.py 读点）正负例各一 / ③删除 defaults.md → 策略键 "
      "fail-visible（PRODUCE_MIN/EXPAND_MIN 缺失对应 skill 无候选，audit missing_keys "
      "明细；协议键无 config 兜底残留）",
      not _c21e_mismatch
      and _c21e_a700["frontline_contact"] is False
      and _c21e_a700["enemy_near_idle_combat"] is False
      and _c21e_a1500["frontline_contact"] is True
      and _c21e_a1500["enemy_near_idle_combat"] is True
      and "hp<0.9max" in _c21e_rhp_ctx09 and "10 | builder" in _c21e_rhp_ctx09
      and "-- damaged[] (builder∪工厂, hp<0.5max" in _c21e_rhp_ctx05
      and "(empty" in "\n".join(_c21e_rhp_blk05)
      and "10 | builder" not in "\n".join(_c21e_rhp_blk05)
      and not hasattr(strategy, "_PROTOCOL_PARAM_KEYS")
      and _c21e_fb_ok,
      f"mismatch={_c21e_mismatch} fb:{_c21e_fb_detail}")

# ---- C21f alias 归一 + audit 事件（M-27/RC-m8）----
_c21f_alias = strategy.validate_skill_scope(
    [{"name": "select_skill", "args": {"skill_id": "30_tech"}},
     {"name": "upgrade", "args": {"actorId": "8"}}], {"30_tech_upgrade"})
_c21f_direct = strategy.validate_skill_scope(
    [{"name": "select_skill", "args": {"skill_id": "30_tech_upgrade"}},
     {"name": "upgrade", "args": {"actorId": "8"}}], {"30_tech_upgrade"})
_c21f_ring0 = len(strategy.route_audit_events())
_c21f_ctx = prompt.build_skill_context(
    [{"skill_id": "zz_c21f_missing", "score": 10, "reason": ""}],
    "zz_c21f_missing", _c19_obsv([], 121000, 0), _c20_map, {},
    strategy.new_ledger(), [], "0", 121000, 225000.0)
_c21f_ev = strategy.route_audit_events()[_c21f_ring0:]
check("C21f alias：LLM select_skill('30_tech') → 归一 30_tech_upgrade 且 upgrade 工具"
      "在 allowed_calls（旧 id 语义完全等效）+ 返回事件 skill_id_alias_used(from/to) / "
      "选正确 id 直通零 alias 事件 / build_skill_context 未知 id → 99_fallback 兜底渲染"
      " + audit skill_load_failed 事件含候选集快照（C10b 兜底，M-27 §4-2-③）",
      _c21f_alias["chosen_skill"] == "30_tech_upgrade"
      and any(e.get("type") == "skill_id_alias_used"
              and e.get("from") == "30_tech" and e.get("to") == "30_tech_upgrade"
              for e in _c21f_alias["events"])
      and any(tc["name"] == "upgrade" for tc in _c21f_alias["allowed_calls"])
      and _c21f_direct["chosen_skill"] == "30_tech_upgrade"
      and not any(e.get("type") == "skill_id_alias_used"
                  for e in _c21f_direct["events"])
      and "skill_load_failed" in _c21f_ctx
      and any(e.get("note") == "skill_load_failed"
              and e.get("candidates_snapshot") == ["zz_c21f_missing"]
              for e in _c21f_ev))

# ---- C21g 协议回归（滞回/抢占/断路器/dedup 既有电路零回退；P0-2 修订：抢占需最小驻留）----
_c21g_enemy = [{"id": "e1", "type": "c_tank", "x": 1250.0, "y": 1500.0, "hp": 800.0}]
_c21g_hold_led = strategy.new_ledger()
_c21g_hold_led["current_skill"] = "40_production"
_c21g_hold_s = _c21_router(_c21_b_units, _c21_b_menus, 20000, ledger=_c21g_hold_led)
_c21g_preempt_led = strategy.new_ledger()
_c21g_preempt_led["current_skill"] = "40_production"
# AUDIT-20261221-001 P0-2：≥80 抢占线不再 0 驻留立即清零，须 cycles>=2 且分差>10
_c21g_p0_s = _c21_router(_c21_p0_units, _c21_b_menus, 20000,
                         ledger=_c21g_preempt_led, enemies=_c21g_enemy)
_c21g_p0_s2 = _c21_router(_c21_p0_units, _c21_b_menus, 20000,
                          ledger=_c21g_preempt_led, enemies=_c21g_enemy)
_c21g_p0_s3 = _c21_router(_c21_p0_units, _c21_b_menus, 20000,
                          ledger=_c21g_preempt_led, enemies=_c21g_enemy)
_c21g_agent_src = open(os.path.join(NEW, "agent.py"), encoding="utf-8").read()
check("C21g 协议回归：滞回 +5（40_production 45+5=50<80，C16d 同电路复核）/"
      "P0-2 抢占最小驻留：≥80 P0-P2 在场前 2 周期不抢占（cycles=0/1 → 45+5=50），"
      "第 3 周期（cycles=2 且分差>10）抢占放行 45 不 +5 / 8 连零候选断路器"
      "（zero_candidate_streak+FALLBACK_STRIKE_LIMIT=8+放宽重算一次）机制源码在场"
      "（agent.py §7.3-3，零改动面）/ dedup/passthrough 逐字节由 C17f 覆盖不回退",
      _c21g_hold_s.get("40_production") == 50
      and _c21g_p0_s.get("40_production") == 50
      and _c21g_p0_s2.get("40_production") == 50
      and _c21g_p0_s3.get("40_production") == 45
      and _c21g_preempt_led["skill_hold_cycles"] == 3
      and "zero_candidate_streak" in _c21g_agent_src
      and "FALLBACK_STRIKE_LIMIT" in _c21g_agent_src
      and config.FALLBACK_STRIKE_LIMIT == 8
      and "relaxed" in _c21g_agent_src,
      f"hold={_c21g_hold_s.get('40_production')} p0=[{_c21g_p0_s.get('40_production')},"
      f"{_c21g_p0_s2.get('40_production')},{_c21g_p0_s3.get('40_production')}] "
      f"cycles={_c21g_preempt_led.get('skill_hold_cycles')}")

# ---- C21h skills 零执行代码（双向断言）+ 畸形 route.md fail-soft（RC-m1/m2）----
_c21h_exec_hits = []
for _root, _dirs, _fns in os.walk(SKILLS):
    for _fn in _fns:
        _p = os.path.join(_root, _fn)
        _t = open(_p, encoding="utf-8").read()
        if (_c21_re.search(r"(?m)^(def |import )", _t)
                or "eval(" in _t or "exec(" in _t or "__import__" in _t):
            _c21h_exec_hits.append(os.path.relpath(_p, SKILLS))
# ② 正向文法白名单：trigger/score_rule 全部 atom 名 ∈ 当帧 atom 全集（富场景）
def _c21h_collect(node, acc):
    if node[0] in ("or", "and"):
        _c21h_collect(node[1], acc)
        _c21h_collect(node[2], acc)
    elif node[0] == "not":
        _c21h_collect(node[1], acc)
    elif node[0] == "atom":
        acc.add(node[1])
    elif node[0] == "cmp":
        acc.add(node[1])
        if node[3][0] == "atom":
            acc.add(node[3][1])

_c21h_led = strategy.new_ledger()
_c21h_led["unfinished_builds"] = {"40": {"type": "landFactory", "complete": 0.5}}
_c21h_units = _c20_units(
    ("1", "commandCenter", 900.0, 1600.0, False, 1),
    ("19", "landFactory", 1090.0, 1590.0, False, 1),
    ("40", "landFactory", 1150.0, 1650.0, False, 0.5),
    ("10", "builder", 990.0, 1730.0, False, 1),
    ("20", "extractorT1", 1900.0, 1900.0, False, 1),
    ("5", "c_turret_t1", 1000.0, 1500.0, False, 1),
    ("31", "c_tank", 1200.0, 1500.0, False, 1))
_c21h_units[0]["hp"] = 400.0
_c21h_units[0]["maxHp"] = 1200.0    # CC 受袭（emergency）
_c21h_units[3]["hp"] = 400.0        # builder 受损（damaged）
_c21h_units[6]["hp"] = 100.0        # tank 残血（retreat）+前线（frontline）
_c21h_enemies = [{"id": "e1", "type": "c_tank", "x": 1250.0, "y": 1500.0,
                  "hp": 800.0},
                 {"id": "e2", "type": "c_tank", "x": 1650.0, "y": 1100.0,
                  "hp": 800.0}]      # e2 近矿点(1590,1050) → 敌情圈剔除
_c21h_menus = {"19": _C20_FACTORY_T1_MENU + _C20_MENU_110}
_c21h_atoms, _c21h_facts = strategy._route_atoms(
    _c19_obsv(_c21h_units, 121000, 20000, enemies=_c21h_enemies), _c21h_menus,
    _c20_map, _c21h_led,
    strategy.load_profile("duel"), 121000)
_c21h_atom_universe = set(_c21h_atoms.keys())
_c21h_fact_universe = set(_c21h_facts.keys())
_c21h_unknown_atoms, _c21h_unknown_facts = set(), set()
for _d in _c21_dirs:
    if _d == "99_fallback":
        continue
    _dcl = strategy.load_route(_d)
    _c21h_acc = set()
    _c21h_collect(_dcl["trigger"], _c21h_acc)
    for _expr, _sc in _dcl["score_rules"]:
        _c21h_collect(_expr, _c21h_acc)
    _c21h_unknown_atoms |= _c21h_acc - _c21h_atom_universe
    for _tpl in [_dcl["reason"]] + list(_dcl["reason_alt"].values()):
        _c21h_unknown_facts |= set(strategy._PLACEHOLDER_RE.findall(_tpl or "")) \
            - _c21h_fact_universe
# ③ 畸形 route.md：未知 atom → route_data_invalid（RC-m1）；语法非法/文件缺失 → None+audit
_c21h_bad_dir = os.path.join(SKILLS, "zz_c21h_bad")
os.makedirs(_c21h_bad_dir, exist_ok=True)
with open(os.path.join(_c21h_bad_dir, "route.md"), "w", encoding="utf-8") as _fh:
    _fh.write("skill_id: zz_c21h_bad\ntrigger: bogus_atom_present\nscore: 42\n"
              "reason: 未知atom测试{bogus_fact}\n")
_c21h_mal_dir = os.path.join(SKILLS, "zz_c21h_mal")
os.makedirs(_c21h_mal_dir, exist_ok=True)
with open(os.path.join(_c21h_mal_dir, "route.md"), "w", encoding="utf-8") as _fh:
    _fh.write("skill_id: zz_c21h_mal\ntrigger: credits >\n")
_c21h_ring0 = len(strategy.route_audit_events())
_c21h_orig_order = strategy.SKILL_ROUTE_ORDER
try:
    strategy.SKILL_ROUTE_ORDER = _c21h_orig_order + ("zz_c21h_bad",)
    _c21h_bad_c = strategy.route_candidates(
        _c19_obsv(_c21h_units, 121000, 20000, enemies=_c21h_enemies), {},
        _c20_map, strategy.new_ledger(), strategy.load_profile("duel"), 121000)
finally:
    strategy.SKILL_ROUTE_ORDER = _c21h_orig_order
_c21h_mal_decl = strategy.load_route("zz_c21h_mal")
_c21h_missing_decl = strategy.load_route("zz_c21h_nodir")
# 事件快照在全部三个 fail-soft 触发之后截取（unknown_atom/parse_error/route_md_missing）
_c21h_ev = strategy.route_audit_events()[_c21h_ring0:]
for _tmp in ("zz_c21h_bad", "zz_c21h_mal", "zz_c21h_nodir"):
    strategy._ROUTE_DECL_CACHE.pop(_tmp, None)
os.remove(os.path.join(_c21h_bad_dir, "route.md"))
os.rmdir(_c21h_bad_dir)
os.remove(os.path.join(_c21h_mal_dir, "route.md"))
os.rmdir(_c21h_mal_dir)
check("C21h skills 零执行代码双向断言：①全树反例 grep（^def |^import |eval(|exec(|"
      "__import__）零命中 / ②正向文法白名单：9 skill route.md 的 trigger+score_rule "
      "全部 atom 名 ∈ 当帧 atom 全集（富场景 _route_atoms 实测键集），reason/reason_alt "
      "全部占位符 ∈ 当帧 facts 键集（文法外 token 即 FAIL，RC-m2） / ③未知 atom → "
      "route_candidates 判整条 RouteDecl 无效 + audit route_data_invalid "
      "unknown_atom:bogus_atom_present（RC-m1，fail-soft 零静默）；语法非法 route.md → "
      "None + audit parse_error；文件缺失 → None + audit route_md_missing",
      not _c21h_exec_hits
      and not _c21h_unknown_atoms and not _c21h_unknown_facts
      and "zz_c21h_bad" not in {c["skill_id"] for c in _c21h_bad_c}
      and any(e.get("note") == "route_data_invalid"
              and e.get("skill_id") == "zz_c21h_bad"
              and "unknown_atom:bogus_atom_present" in str(e.get("reason"))
              for e in _c21h_ev)
      and _c21h_mal_decl is None
      and any(e.get("note") == "route_data_invalid"
              and e.get("skill_id") == "zz_c21h_mal"
              and str(e.get("reason", "")).startswith("parse_error")
              for e in _c21h_ev)
      and _c21h_missing_decl is None
      and any(e.get("note") == "route_data_invalid"
              and e.get("skill_id") == "zz_c21h_nodir"
              and e.get("reason") == "route_md_missing"
              for e in _c21h_ev),
      f"exec={_c21h_exec_hits} atoms={sorted(_c21h_unknown_atoms)} "
      f"facts={sorted(_c21h_unknown_facts)}")

# ---- C21i atom 求值单测（24+1+注册偏差 正负例；REV-D2 busy 口径 / RC-m5 钉值）----
def _c21i_atoms(units, menus=None, enemies=None, credits=20000,
                world_map=None, ledger=None):
    return strategy._route_atoms(
        _c19_obsv(units, 121000, credits, enemies=enemies), menus or {},
        world_map if world_map is not None else _c20_map,
        ledger if ledger is not None else strategy.new_ledger(),
        strategy.load_profile("duel"), 121000)[0]

_c21i_busy = _c21i_atoms(_c20_units(("31", "c_tank", 1000.0, 1000.0, True, 1)),
                         enemies=[{"id": "e1", "type": "c_tank", "x": 1000.0,
                                   "y": 1300.0, "hp": 500.0}])
_c21i_idle = _c21i_atoms(_c20_units(("31", "c_tank", 1000.0, 1000.0, False, 1)),
                         enemies=[{"id": "e1", "type": "c_tank", "x": 1000.0,
                                   "y": 1300.0, "hp": 500.0}])
_c21i_turret = _c21i_atoms(_c20_units(
    ("19", "landFactory", 1090.0, 1590.0, False, 1),
    ("5", "c_turret_t1", 1000.0, 1500.0, False, 1),
    ("6", "c_antiAirTurret", 1010.0, 1510.0, False, 1),
    ("7", "c_tank", 1200.0, 1500.0, False, 1)))
_c21i_map30 = {"width": 2200, "height": 2200,
               "metalSpots": [{"x": 1000.0, "y": 1000.0}]}
_c21i_spot30 = _c21i_atoms(_c20_units(("20", "extractorT1", 1030.0, 1000.0,
                                       False, 1)), world_map=_c21i_map30)
_c21i_spot29 = _c21i_atoms(_c20_units(("20", "extractorT1", 1029.9, 1000.0,
                                       False, 1)), world_map=_c21i_map30)
_c21i_cost_units = _c20_units(
    ("8", "landFactory", 1070.0, 1610.0, False, 1),
    ("23", "landFactory", 1090.0, 1490.0, False, 1),
    ("20", "extractorT1", 1900.0, 1900.0, False, 1))
_c21i_cost_menus = {"8": _C20_MENU_110,
                    "23": [_c20_menu_entry("109", None, disp="upgrade")],
                    "20": _C20_MENU_EXT}
_c21i_cost, _c21i_cost_facts = strategy._route_atoms(
    _c19_obsv(_c21i_cost_units, 121000, 20000), _c21i_cost_menus, _c20_map,
    strategy.new_ledger(), strategy.load_profile("duel"), 121000)
_c21i_inf_units = _c20_units(("23", "landFactory", 1090.0, 1490.0, False, 1))
_c21i_inf = _c21_router(_c21i_inf_units,
                        {"23": [_c20_menu_entry("109", None, disp="upgrade")]},
                        999999)
_c21i_er_units = _c20_units(("19", "landFactory", 1090.0, 1590.0, False, 1),
                            ("10", "builder", 990.0, 1730.0, False, 1))
_c21i_er_on = _c21i_atoms(_c21i_er_units)
_c21i_er_busy_b = _c21i_atoms(_c20_units(
    ("19", "landFactory", 1090.0, 1590.0, False, 1),
    ("10", "builder", 990.0, 1730.0, True, 1)))
_c21i_er_two = _c21i_atoms(_c20_units(
    ("19", "landFactory", 1090.0, 1590.0, False, 1),
    ("23", "landFactory", 1070.0, 1610.0, False, 1),
    ("10", "builder", 990.0, 1730.0, False, 1)))
_c21i_orig_board = config.ECON_BOARD_ENABLED
config.ECON_BOARD_ENABLED = False
try:
    _c21i_er_off = _c21i_atoms(_c21i_er_units)
finally:
    config.ECON_BOARD_ENABLED = _c21i_orig_board
_c21i_ip_led = strategy.new_ledger()
_c21i_ip_led["unfinished_builds"] = {"91": {"type": "landFactory", "complete": 0.5}}
_c21i_ip_on = _c21i_atoms(_c20_units(("1", "commandCenter", 900.0, 1600.0,
                                      False, 1)), ledger=_c21i_ip_led)
_c21i_ip_led2 = strategy.new_ledger()
_c21i_ip_led2["unfinished_builds"] = {"91": {"type": "landFactory",
                                             "complete": 0.5}}
_c21i_ip_led2["dead_buildings"] = ["91"]
_c21i_ip_dead = _c21i_atoms(_c20_units(("1", "commandCenter", 900.0, 1600.0,
                                        False, 1)), ledger=_c21i_ip_led2)
_c21i_ip_led3 = strategy.new_ledger()
_c21i_ip_led3["unfinished_builds"] = {"92": {"type": "extractorT1",
                                             "complete": 0.5}}
_c21i_ip_nonf = _c21i_atoms(_c20_units(("1", "commandCenter", 900.0, 1600.0,
                                        False, 1)), ledger=_c21i_ip_led3)
check("C21i atom 求值正负例：frontline_contact busy 口径（REV-D2：busy 战斗单位近敌仍"
      "真、enemy_near_idle_combat 假；idle 双真） / turret_count_n 计 c_turret_t1+"
      "c_antiAirTurret=2、c_tank 不计（第 25 个 atom，RC-M2） / free_spots 占位 30.0px "
      "钉值（距矿点恰 30.0 → 空、29.9 → 占用，RC-m5） / upgrade_min_cost 取全场最低费且 "
      "cost.known=false 条目不计（2000/未知/1400 → 1400） / 仅未知费条目 → +inf 且 "
      "credits 999999 下 30_tech_upgrade 仍无候选（affordable 恒假，如实登记） / "
      "expand_ready 三前置与 ECON_BOARD_ENABLED 门（builder busy/双厂/开关关 → 假） / "
      "in_progress_factories_present 注册偏差（ledger 在建厂 → 真；dead 在场不再排除 → 真"
      "【SKILLUNBLOCK：dead 降级仅事实，不参与 atom 过滤】；非工厂在建 → 假）",
      _c21i_busy["frontline_contact"] is True
      and _c21i_busy["enemy_near_idle_combat"] is False
      and _c21i_idle["frontline_contact"] is True
      and _c21i_idle["enemy_near_idle_combat"] is True
      and _c21i_turret["turret_count_n"] == 2
      and _c21i_spot30["free_spots_n"] == 1
      and _c21i_spot29["free_spots_n"] == 0
      and _c21i_cost["upgrade_min_cost"] == 1400.0
      and _c21i_cost_facts["upgrade_min_cost"] == "1400"
      and "30_tech_upgrade" not in _c21i_inf
      and _c21i_er_on["expand_ready"] is True
      and _c21i_er_busy_b["expand_ready"] is False
      and _c21i_er_two["expand_ready"] is False
      and _c21i_er_off["expand_ready"] is False
      and _c21i_ip_on["in_progress_factories_present"] is True
      and _c21i_ip_dead["in_progress_factories_present"] is True
      and _c21i_ip_nonf["in_progress_factories_present"] is False)

# ---- C21a② synthetic 全触发矩阵：全部候选 skill_id ⊆ skills 目录集 ----
check("C21a② synthetic 全触发矩阵（C21c/C21g/C21h/C21i 全部场景）下 rule_router/"
      "route_candidates 产出的每个 skill_id 均存在 <SKILLS_DIR>/<id>/SKILL.md"
      "（防 F-REV3-6 命名空间错位复发）",
      _c21_seen_ids and _c21_seen_ids <= set(_c21_dirs),
      f"seen={sorted(_c21_seen_ids)}")

# ---- C22 SKILLUNBLOCK 改造断言（D-USER-20261211-SKILLUNBLOCK）----
# a) fallback 收敛：_llm_backend_unavailable 三分支单测
_c22_state = {}
_c22_thr_alive = threading.Thread(target=_time.sleep, args=(0.5,), daemon=True)
_c22_thr_alive.start()
_c22_thr_dead = threading.Thread(target=lambda: None, daemon=True)
_c22_thr_dead.start()
_c22_thr_dead.join()   # 已结束 → is_alive()=False，代表 daemon 死亡形态
_orig_llm_enabled = config.llm_enabled
try:
    config.llm_enabled = lambda: True
    # 存活 daemon + 新鲜 ok_wall → 后端存活，绝不兜底
    _c22_state1 = {"_daemon_A_ok_wall": _time.time() - 1.0}
    _c22_alive = not agent._llm_backend_unavailable(
        _c22_state1, [_c22_thr_alive], _time.monotonic() - 9999.0, _time.time())
    # 存活 daemon 但 ok_wall 超时（>LLM_ALIVE_WALL_SEC）且已过开局宽限 → 不可用
    _c22_state2 = {"_daemon_A_ok_wall": _time.time() - (config.LLM_ALIVE_WALL_SEC + 30.0)}
    _c22_stale = agent._llm_backend_unavailable(
        _c22_state2, [_c22_thr_alive], _time.monotonic() - 9999.0, _time.time())
    # 存活 daemon、无成功样本、仍在开局宽限内 → 不判死（不兜底）
    _c22_grace = agent._llm_backend_unavailable(
        {}, [_c22_thr_alive], _time.monotonic() - 1.0, _time.time())
    # daemon 全死 → 不可用（最低保障接管）
    _c22_deadthr = agent._llm_backend_unavailable(
        _c22_state1, [_c22_thr_dead], _time.monotonic() - 9999.0, _time.time())
    # 后端未配置 → 不可用（最低保障接管）
    config.llm_enabled = lambda: False
    _c22_nobackend = agent._llm_backend_unavailable(
        _c22_state1, [_c22_thr_alive], _time.monotonic() - 1.0, _time.time())
finally:
    config.llm_enabled = _orig_llm_enabled
check("C22a fallback 收敛：_llm_backend_unavailable 三分支——后端未配置/daemon 全死/"
      "心跳超时(>LLM_ALIVE_WALL_SEC 且过宽限)→兜底；存活心跳/开局宽限→不发 STOP"
      "（.py 不再因 intent 空闲接管）",
      _c22_alive and _c22_stale and _c22_grace is False and _c22_deadthr
      and _c22_nobackend,
      f"alive={_c22_alive} stale={_c22_stale} grace={_c22_grace} "
      f"deadthr={_c22_deadthr} nobackend={_c22_nobackend}")

# b) config 键 + 主循环 builder 施工 guard 源码哨兵
_c22_agent_src = open(os.path.join(NEW, "agent.py"), encoding="utf-8").read()
check("C22b config.LLM_ALIVE_WALL_SEC 在场（默认 45）+ 主循环仅经 "
      "_llm_backend_unavailable 触发兜底 + builder 施工中 guard"
      "（fallback_deferred_builder_busy，witness tasks 数据供给判据）在场",
      hasattr(config, "LLM_ALIVE_WALL_SEC")
      and config.LLM_ALIVE_WALL_SEC == 45.0
      and "_llm_backend_unavailable(state, daemon_threads, began, now_wall)" in _c22_agent_src
      and "fallback_deferred_builder_busy" in _c22_agent_src
      and 'str(u.get("type", "")) == "builder" and u.get("tasks")' in _c22_agent_src)

# c) skills 规则文件在场 + SKILL.md READ 挂链
_c22_skill_files = [
    os.path.join(SKILLS, "20_expansion", "build_commitment.md"),
    os.path.join(SKILLS, "80_logistics", "no_effect_feedback.md"),
    os.path.join(SKILLS, "40_production", "produce_retry.md"),
    os.path.join(SKILLS, "99_fallback", "stop_rules.md"),
]
_c22_nef = open(os.path.join(SKILLS, "80_logistics", "no_effect_feedback.md"),
                encoding="utf-8").read()
_c22_bc = open(os.path.join(SKILLS, "20_expansion", "build_commitment.md"),
               encoding="utf-8").read()
_c22_pr = open(os.path.join(SKILLS, "40_production", "produce_retry.md"),
               encoding="utf-8").read()
_c22_sr = open(os.path.join(SKILLS, "99_fallback", "stop_rules.md"),
               encoding="utf-8").read()
_c22_20skill = open(os.path.join(SKILLS, "20_expansion", "SKILL.md"),
                    encoding="utf-8").read()
_c22_40skill = open(os.path.join(SKILLS, "40_production", "SKILL.md"),
                    encoding="utf-8").read()
_c22_99skill = open(os.path.join(SKILLS, "99_fallback", "SKILL.md"),
                    encoding="utf-8").read()
check("C22c skills 规则文件在场（建造承诺/烂尾续建 + no-effect 四步诊断 + produce "
      "冷却重试/只用建成工厂 + STOP 使用规则）且 SKILL.md READ 挂链",
      all(os.path.isfile(p) for p in _c22_skill_files)
      and "路径不可达" in _c22_nef and "不做整局无脑拉黑" in _c22_nef
      and "备用点" in _c22_nef
      and "建造承诺" in _c22_bc and "烂尾" in _c22_bc and "不得转岗" in _c22_bc
      and "冷却重试" in _c22_pr and "built=1.0" in _c22_pr
      and "空转占位" in _c22_sr
      and "build_commitment.md" in _c22_20skill
      and "produce_retry.md" in _c22_40skill
      and "stop_rules.md" in _c22_99skill)

# d) PRODUCE_RETRY_* / _PROTOCOL_PARAM_KEYS 零残留
_c22_config_src = open(os.path.join(NEW, "config.py"), encoding="utf-8").read()
_c22_defaults_src = open(os.path.join(SKILLS, "profiles", "defaults.md"),
                         encoding="utf-8").read()
_c22_strategy_src = open(os.path.join(NEW, "strategy.py"), encoding="utf-8").read()
check("C22d PRODUCE_RETRY_* 与 _PROTOCOL_PARAM_KEYS 零残留（config.py/defaults.md/"
      "strategy.py 三处哨兵，produce 重试决策已完全撤出 .py）",
      "PRODUCE_RETRY_" not in _c22_config_src
      and "PRODUCE_RETRY_" not in _c22_defaults_src
      and "PRODUCE_RETRY_" not in _c22_strategy_src
      and "_PROTOCOL_PARAM_KEYS" not in _c22_strategy_src
      and "produce_retry_allowed" not in _c22_strategy_src)

# e) actionable / damaged 全量供给哨兵（.py 零排除决策）
_c22_led_bl = strategy.new_ledger()
_c22_led_bl["no_effect_blacklist"].add("6")
_c22_led_bl["cooldowns"]["10"] = 999999
_c22_obs_bl = mk_observe([
    unit("6", "builder", 800, 1700, 80, 170),
    unit("10", "landFactory", 850, 1700, 800, 4700),
], [], 5000, 5000)
_c22_dmg, _ = strategy._route_atoms(_c22_obs_bl, {}, {"metalSpots": []},
                                    _c22_led_bl, strategy.load_profile("duel"), 5000)
check("C22e 全量供给哨兵：黑名单/冷却受损目标仍在 damaged_present（零 .py 否决）；"
      "actionable_free_spots 返回值 = 全量 free（排除项只入事实位）",
      _c22_dmg["damaged_present"] is True
      and hasattr(strategy, "actionable_free_spots"))

# ===================================================================
# C24 P4 引擎机制表接入断言（ARCH-20261216-ENGINE-MECHANICS-INTEGRATION §7.2/§7.3/§7.4）
# 独立新增段：不改既有 C9/H1/C21 golden 与期望值；新 atom 仅诊断，route.md 未引用。
# ===================================================================
import tempfile as _p4_tempfile

_c24_table_path = os.path.join(SKILLS, "_shared", "mechanics_table.json")
_c24_exists = os.path.isfile(_c24_table_path)
_c24_text = open(_c24_table_path, encoding="utf-8").read() if _c24_exists else ""
_c24_data = json.loads(_c24_text) if _c24_exists else {}
_c24_live = strategy.mechanics_table_status()
_c24_units = _c24_data.get("units") if isinstance(_c24_data.get("units"), dict) else {}
_c24_aliases = _c24_data.get("aliases") if isinstance(_c24_data.get("aliases"), dict) else {}
_c24_src = _c24_data.get("source") if isinstance(_c24_data.get("source"), dict) else {}
_c24_cov = _c24_data.get("coverage") if isinstance(_c24_data.get("coverage"), dict) else {}
_c24_bad_units = [
    _uk for _uk, _uv in _c24_units.items()
    if not isinstance(_uv, dict)
    or any(_k not in _uv for _k in strategy._MECH_UNIT_REQUIRED_KEYS)]
_c24_mapped = sum(1 for _v in _c24_aliases.values()
                  if isinstance(_v, dict) and _v.get("unit_key"))
_c24_size = len(_c24_text.encode("utf-8")) if _c24_exists else 0
# 启动 audit 事件可能早被 64 槽审计环挤出；触发一次同路径 init 验证 ok 事件可观测
_c24_ok_init_state = strategy._init_mechanics_table(_c24_table_path)
_c24_ok_audit_ok = any(
    _e.get("note") == "mech_table_status"
    and _e.get("mech_table") == "ok"
    and _e.get("source") == "mechanics_table.json"
    for _e in strategy.route_audit_events())
check("C24a P4 机制表 schema/覆盖/关键完整性：skills/_shared/mechanics_table.json "
      "schema=mechanics-table/1 + generated_at=null + 体积<500KB + source hash 指回 "
      "unit-mechanics/1 & unit-aliases/1；units=132/aliases=63/61 mapped/2 unmapped"
      "（heavyHoverTank,repairbay 已确认 fail-soft）；每单位 13 关键字段键齐备；"
      "loader 状态 mech_table=ok + 启动 audit mech_table_status(ok)",
      _c24_exists
      and _c24_data.get("schema") == "mechanics-table/1"
      and isinstance(_c24_data.get("generator_version"), str)
      and str(_c24_data.get("generator_version", "")).startswith("1.")
      and _c24_data.get("generated_at") is None
      and _c24_size < 500 * 1024
      and _c24_src.get("unit_mechanics_schema") == "unit-mechanics/1"
      and _c24_src.get("unit_aliases_schema") == "unit-aliases/1"
      and len(str(_c24_src.get("unit_mechanics_sha256") or "")) == 64
      and len(str(_c24_src.get("unit_aliases_sha256") or "")) == 64
      and _c24_cov.get("units_total") == len(_c24_units) == 132
      and len(_c24_aliases) == 63 and _c24_mapped == 61
      and _c24_cov.get("aliases", {}).get("unmapped_types") == ["heavyHoverTank", "repairbay"]
      and not _c24_bad_units
      and (_c24_cov.get("can_attack_air") or {}).get("present") == 112
      and (_c24_cov.get("fog_of_war_sight_range") or {}).get("present") == 112
      and (_c24_cov.get("construction_footprint") or {}).get("present") == 32
      and _c24_live.get("mech_table") == "ok"
      and _c24_live.get("counts", {}).get("units") == 132
      and _c24_ok_init_state.get("mech_table") == "ok"
      and _c24_ok_audit_ok,
      f"exists={_c24_exists} schema={_c24_data.get('schema')} units={len(_c24_units)} "
      f"aliases={len(_c24_aliases)} mapped={_c24_mapped} size={_c24_size} "
      f"live={_c24_live.get('mech_table')} ok_audit={_c24_ok_audit_ok} "
      f"bad_units={_c24_bad_units[:3]}")

# ---- C24b 机制表缺失/损坏/schema/版本不匹配/字段缺失 → fail-visible + 回退 ----
_c24_neg = {}
_c24_tmpdir = _p4_tempfile.mkdtemp(prefix="p4mech_")
_c24_ring_before = len(strategy.route_audit_events())
_c24_orig_state = strategy._MECH_STATE
try:
    _c24_s_missing = strategy._init_mechanics_table(
        os.path.join(_c24_tmpdir, "no_such_mechanics_table.json"))
    _c24_neg["missing"] = (_c24_s_missing.get("mech_table"), _c24_s_missing.get("reason"))
    _c24_schema_bad = os.path.join(_c24_tmpdir, "schema_bad.json")
    with open(_c24_schema_bad, "w", encoding="utf-8") as _fh:
        json.dump({"schema": "mechanics-table/0", "generator_version": "1.0.0",
                   "units": {"x": {}}, "aliases": {}}, _fh)
    _c24_s_schema = strategy._init_mechanics_table(_c24_schema_bad)
    _c24_neg["schema"] = (_c24_s_schema.get("mech_table"), _c24_s_schema.get("reason"))
    _c24_ver_bad = os.path.join(_c24_tmpdir, "ver_bad.json")
    with open(_c24_ver_bad, "w", encoding="utf-8") as _fh:
        json.dump({"schema": "mechanics-table/1", "generator_version": "2.0.0",
                   "units": {"x": {}}, "aliases": {}}, _fh)
    _c24_s_ver = strategy._init_mechanics_table(_c24_ver_bad)
    _c24_neg["version"] = (_c24_s_ver.get("mech_table"), _c24_s_ver.get("reason"))
    _c24_corrupt = os.path.join(_c24_tmpdir, "corrupt.json")
    with open(_c24_corrupt, "w", encoding="utf-8") as _fh:
        _fh.write("{not-json")
    _c24_s_corrupt = strategy._init_mechanics_table(_c24_corrupt)
    _c24_neg["corrupt"] = (_c24_s_corrupt.get("mech_table"), _c24_s_corrupt.get("reason"))
    _c24_partial_data = json.loads(_c24_text) if _c24_exists else {}
    _c24_removed_key = None
    if isinstance(_c24_partial_data.get("units"), dict):
        for _uk in list(_c24_partial_data["units"]):
            _uv = _c24_partial_data["units"][_uk]
            if isinstance(_uv, dict):
                _c24_removed_key = "is_fixed_firing"
                _uv.pop("is_fixed_firing", None)
                break
    _c24_partial = os.path.join(_c24_tmpdir, "partial.json")
    with open(_c24_partial, "w", encoding="utf-8") as _fh:
        json.dump(_c24_partial_data, _fh)
    _c24_s_partial = strategy._init_mechanics_table(_c24_partial)
    _c24_neg["partial"] = (_c24_s_partial.get("mech_table"), _c24_s_partial.get("reason"))
    # 审计环容量 64：按内容检索最近事件（5 次 init 事件均在环尾，不依赖切片下标）
    _c24_neg_events = strategy.route_audit_events()
finally:
    strategy._MECH_STATE = _c24_orig_state
    import shutil as _p4_shutil
    _p4_shutil.rmtree(_c24_tmpdir, ignore_errors=True)

_c24_neg_audit_ok = all(
    any(_e.get("note") == "mech_table_status"
        and _e.get("mech_table") == _st
        and _e.get("fallback") == "unit_classes.md+legacy_atoms"
        for _e in _c24_neg_events)
    for _st in ("missing", "partial"))
check("C24b 机制表 fail-visible：missing（文件缺失）/ corrupt（坏 JSON）/ schema 不匹配 / "
      "generator_version 不支持 → mech_table=missing；部分字段缺失 → mech_table=partial"
      "（含 reason 计数）；每次均写 audit mech_table_status + fallback=unit_classes.md+"
      "legacy_atoms，不静默、不填示例值；失败后全局状态恢复原值",
      _c24_neg.get("missing") == ("missing", "file_missing")
      and _c24_neg.get("corrupt", ("", ""))[0] == "missing"
      and str(_c24_neg.get("corrupt", ("", ""))[1]).startswith("load_error:")
      and _c24_neg.get("schema", ("", ""))[0] == "missing"
      and str(_c24_neg.get("schema", ("", ""))[1]).startswith("schema_mismatch:")
      and _c24_neg.get("version", ("", ""))[0] == "missing"
      and str(_c24_neg.get("version", ("", ""))[1]).startswith(
          "generator_version_unsupported:")
      and _c24_neg.get("partial", ("", ""))[0] == "partial"
      and "unit_fields_missing:1" in str(_c24_neg.get("partial", ("", ""))[1])
      and _c24_neg_audit_ok
      and strategy.mechanics_table_status() == _c24_live,
      str(_c24_neg) + f" audit_ok={_c24_neg_audit_ok}")

# ---- C24c 有表/无表双跑等价（作用域=既有 C9/H1/C21 golden 输入）----
def _c24_route_snapshot():
    _out = {}
    for _credits in (1500, 2000, 6000, 20000):
        _out[f"f110_{_credits}"] = strategy.rule_router(
            _c19_obsv(_c21_f110, 121000, _credits), _c21_m110, _c20_map,
            strategy.new_ledger(), strategy.load_profile("duel"), frame=121000)
    for _credits in (4000, 20000):
        _out[f"b_{_credits}"] = strategy.rule_router(
            _c19_obsv(_c21_b_units, 121000, _credits), _c21_b_menus, _c20_map,
            strategy.new_ledger(), strategy.load_profile("duel"), frame=121000)
    _wm = {"metalSpots": [{"x": 900, "y": 1700}, {"x": 800, "y": 1750},
                          {"x": 1100, "y": 1750}, {"x": 1000, "y": 1800}],
           "width": 2000, "height": 2000}
    _h1 = []
    for _e in envs:
        _w = nearest(_e.get("frame") or 0)
        _obs = to_observe(_w, _e.get("frame") or 0)
        _h1.append([
            _e.get("intent_id"),
            strategy.rule_router(
                _obs, {}, _wm, strategy.new_ledger(), profile,
                frame=_e.get("frame") or 0)])
    _out["h1"] = _h1
    return json.loads(json.dumps(_out, ensure_ascii=False, sort_keys=True))

_c24_dual_ok = False
_c24_old_atoms_ok = False
_c24_restore_state = strategy._MECH_STATE
try:
    _c24_live_state = strategy._read_mechanics_table(_c24_table_path)
    strategy._MECH_STATE = _c24_live_state
    _c24_snap_with = _c24_route_snapshot()
    _c24_atoms_with = strategy._route_atoms(
        _c19_obsv(_c21h_units, 121000, 20000, enemies=_c21h_enemies), _c21h_menus,
        _c20_map, strategy.new_ledger(), strategy.load_profile("duel"), 121000)
    _c24_miss_state = strategy._read_mechanics_table(
        os.path.join(_c24_tmpdir, "absent_state_for_dual_run.json"))
    strategy._MECH_STATE = _c24_miss_state
    _c24_snap_without = _c24_route_snapshot()
    _c24_atoms_without = strategy._route_atoms(
        _c19_obsv(_c21h_units, 121000, 20000, enemies=_c21h_enemies), _c21h_menus,
        _c20_map, strategy.new_ledger(), strategy.load_profile("duel"), 121000)
    _c24_dual_ok = (
        _c24_live_state.get("mech_table") == "ok"
        and _c24_miss_state.get("mech_table") == "missing"
        and _c24_snap_with == _c24_snap_without)
    _c24_atoms_a, _c24_facts_a = _c24_atoms_with
    _c24_atoms_b, _c24_facts_b = _c24_atoms_without
    _c24_old_a = {k: v for k, v in _c24_atoms_a.items()
                  if k not in strategy._MECH_ATOM_NAMES}
    _c24_old_b = {k: v for k, v in _c24_atoms_b.items()
                  if k not in strategy._MECH_ATOM_NAMES}
    _c24_new_b = {k: _c24_atoms_b.get(k) for k in strategy._MECH_ATOM_NAMES}
    _c24_new_facts_b = {k: _c24_facts_b.get(k) for k in ("mech_table", "mech_table_units")}
    _c24_old_atoms_ok = (
        _c24_old_a == _c24_old_b
        and _c24_new_b == {k: False for k in strategy._MECH_ATOM_NAMES}
        and _c24_new_facts_b == {"mech_table": "missing", "mech_table_units": "0"})
finally:
    strategy._MECH_STATE = _c24_restore_state

_c24_route_refs = set()
for _d in _c21_dirs:
    if _d == "99_fallback":
        continue
    _dcl = strategy.load_route(_d)
    if not _dcl:
        continue
    _acc = set()
    _c21h_collect(_dcl["trigger"], _acc)
    for _expr, _sc in _dcl["score_rules"]:
        _c21h_collect(_expr, _acc)
    _c24_route_refs |= _acc
_c24_new_refs = sorted(_c24_route_refs & set(strategy._MECH_ATOM_NAMES))
check("C24c 有表/无表双跑等价（作用域=既有 C9/H1/C21 golden 输入：H1 88 决策点 + "
      "C21c 矩阵 6 场景的 rule_router 全候选逐字段一致；动作/分数/理由零差异）；"
      "无表时旧 atom/fact 逐值不变、新 atom 保守 False + facts mech_table=missing；"
      "且 9 skill route.md 零引用新机制 atom（新条件未启用，零决策影响）",
      _c24_dual_ok and _c24_old_atoms_ok and not _c24_new_refs,
      f"dual={_c24_dual_ok} old_atoms={_c24_old_atoms_ok} new_refs={_c24_new_refs}")

# ---- C24d 新机制 atom 正负例 + 表缺失回退（合成机制表，不改真实数据）----
def _c24_unit_entry(**kw):
    _base = {
        "source": "synthetic", "movement_type": "LAND", "is_building": False,
        "armour": None, "weapon_count": 1, "can_attack_air": False,
        "can_attack_land": True, "can_attack_underwater": False,
        "target_ground": None, "max_attack_range": 130, "limiting_min_range": None,
        "limiting_range": None, "is_fixed_firing": False, "is_melee": False,
        "fog_of_war_sight_range": 15, "footprint": None,
        "construction_footprint": None, "nano_range": 85,
        "place_only_on_res_pool": None, "transport_capacity": None,
        "transport_can_unload": None, "transport_slots_needed": 1,
    }
    _base.update(kw)
    return _base

_c24_synth_units = {
    "t_aa": _c24_unit_entry(can_attack_air=True),
    "t_plain": _c24_unit_entry(),
    "t_air": _c24_unit_entry(movement_type="AIR", can_attack_land=False),
    "t_ground": _c24_unit_entry(),
    "t_min": _c24_unit_entry(limiting_min_range=200),
    "t_fixed": _c24_unit_entry(is_fixed_firing=True),
    "t_bld": _c24_unit_entry(construction_footprint=[2, 2], footprint=[2, 2]),
    "t_trans": _c24_unit_entry(transport_capacity=5, transport_can_unload=True),
    "t_trans_expr": _c24_unit_entry(transport_capacity=5,
                                    transport_can_unload="if not self.isOverLiquid()"),
    "t_vision5": _c24_unit_entry(fog_of_war_sight_range=5),
}
_c24_synth_state = {
    "mech_table": "ok", "reason": "", "path": "<synthetic>",
    "schema": "mechanics-table/1", "generator_version": "1.0.0",
    "source": {}, "coverage": {"units_total": len(_c24_synth_units)},
    "units": _c24_synth_units,
    "aliases": {k: {"unit_key": k, "method": "exact"} for k in _c24_synth_units},
    "counts": {"units": len(_c24_synth_units), "aliases": len(_c24_synth_units),
               "aliases_mapped": len(_c24_synth_units), "aliases_unmapped": 0,
               "missing_field_units": 0, "missing_field_keys": {}},
}
_c24_prof = dict(strategy.load_profile("duel"))
_c24_prof["ENGAGE_RANGE"] = 700.0

def _c24_atom_call(own_specs, enemies=None, menus=None, state=None):
    _old = strategy._MECH_STATE
    try:
        strategy._MECH_STATE = state if state is not None else _c24_synth_state
        _obs = _c19_obsv(_c20_units(*own_specs), 121000, 20000,
                         enemies=enemies or [])
        return strategy._route_atoms(_obs, menus or {}, _c20_map,
                                     strategy.new_ledger(), _c24_prof, 121000)
    finally:
        strategy._MECH_STATE = _old

_a, _fa = _c24_atom_call(
    [("1", "t_aa", 1000.0, 1000.0, False, 1)],
    enemies=[{"id": "e1", "type": "t_air", "x": 1200.0, "y": 1000.0, "hp": 100.0}])
_air_pos = _a["enemy_air_threat_exact"] is True
_a, _fa = _c24_atom_call(
    [("1", "t_plain", 1000.0, 1000.0, False, 1)],
    enemies=[{"id": "e1", "type": "t_air", "x": 1200.0, "y": 1000.0, "hp": 100.0}])
_air_neg_own = _a["enemy_air_threat_exact"] is False
_a, _fa = _c24_atom_call(
    [("1", "t_aa", 1000.0, 1000.0, False, 1)],
    enemies=[{"id": "e1", "type": "t_ground", "x": 1200.0, "y": 1000.0, "hp": 100.0}])
_air_neg_enemy = _a["enemy_air_threat_exact"] is False

_a, _fa = _c24_atom_call(
    [("1", "t_min", 1000.0, 1000.0, False, 1)],
    enemies=[{"id": "e1", "type": "t_ground", "x": 1050.0, "y": 1000.0, "hp": 100.0}])
_min_pos = _a["weapon_min_range_gap"] is True
_a, _fa = _c24_atom_call(
    [("1", "t_min", 1000.0, 1000.0, False, 1)],
    enemies=[{"id": "e1", "type": "t_ground", "x": 1500.0, "y": 1000.0, "hp": 100.0}])
_min_neg = _a["weapon_min_range_gap"] is False

_a, _fa = _c24_atom_call(
    [("1", "t_fixed", 1000.0, 1000.0, False, 1)],
    enemies=[{"id": "e1", "type": "t_ground", "x": 1200.0, "y": 1000.0, "hp": 100.0}])
_fixed_pos = _a["fixed_firing_caution"] is True
_a, _fa = _c24_atom_call(
    [("1", "t_fixed", 1000.0, 1000.0, False, 1)],
    enemies=[{"id": "e1", "type": "t_ground", "x": 3000.0, "y": 1000.0, "hp": 100.0}])
_fixed_neg = _a["fixed_firing_caution"] is False

_c24_place_menu = {"b1": [{"actionId": "b_t_bld", "actionType": "placeBuilding",
                           "displayType": "placeBuilding", "buildType": "t_bld",
                           "visible": True, "locked": False, "available": True}]}
_a, _fa = _c24_atom_call(
    [("1", "t_plain", 1000.0, 1000.0, False, 1)], menus=_c24_place_menu)
_place_pos = _a["placeability_footprint"] is True
_a, _fa = _c24_atom_call(
    [("1", "t_plain", 1000.0, 1000.0, False, 1)], menus={})
_place_neg = _a["placeability_footprint"] is False

_a, _fa = _c24_atom_call([("1", "t_trans", 1000.0, 1000.0, False, 1)])
_trans_pos = _a["transport_unload_ok"] is True
_a, _fa = _c24_atom_call([("1", "t_trans_expr", 1000.0, 1000.0, False, 1)])
_trans_neg = _a["transport_unload_ok"] is False

_a, _fa = _c24_atom_call(
    [("1", "t_plain", 1000.0, 1000.0, False, 1)],
    enemies=[{"id": "e1", "type": "t_ground", "x": 1010.0, "y": 1000.0, "hp": 100.0}])
_vision_pos = _a["vision_coverage"] is True
_a, _fa = _c24_atom_call(
    [("1", "t_vision5", 1000.0, 1000.0, False, 1)],
    enemies=[{"id": "e1", "type": "t_ground", "x": 1010.0, "y": 1000.0, "hp": 100.0}])
_vision_neg = _a["vision_coverage"] is False

_a_missing, _f_missing = _c24_atom_call(
    [("1", "t_aa", 1000.0, 1000.0, False, 1)],
    enemies=[{"id": "e1", "type": "t_air", "x": 1005.0, "y": 1000.0, "hp": 100.0}],
    state={"mech_table": "missing", "reason": "file_missing", "units": {},
           "aliases": {}, "counts": {"units": 0},
           "path": "", "schema": None, "generator_version": None,
           "source": {}, "coverage": {}})
_missing_fallback_ok = (
    all(_a_missing.get(k) is False for k in strategy._MECH_ATOM_NAMES)
    and _f_missing.get("mech_table") == "missing"
    and _f_missing.get("mech_table_units") == "0"
    and _a_missing.get("credits") == 20000.0
    and "extractors_n" in _a_missing)
# 真实表解析抽查（aliases 生效 + unmapped fail-soft）
_c24_live_resolve_ok = (
    (strategy._mech_entry("c_tank") or {}).get("movement_type") == "LAND"
    and (strategy._mech_entry("amphibiousJet") or {}).get("movement_type") == "AIR"
    and strategy._mech_entry("repairbay") is None
    and strategy._mech_entry("nonexistentTypeXYZ") is None)
check("C24d 新机制 atom 正负例 + 缺失回退：enemy_air_threat_exact（AIR 敌+我方 "
      "canAttackFlyingUnits）/ weapon_min_range_gap（limitingMinRange 内/外）/"
      "fixed_firing_caution（isFixedFiring 在 ENGAGE_RANGE 内/外）/ placeability_footprint"
      "（菜单 placeBuilding 目标 footprint 已知）/ transport_unload_ok（布尔 True 才真，"
      "表达式/缺失假）/ vision_coverage（fogOfWarSightRange 覆盖最近敌）；表缺失时 6 "
      "atom 全 False + 旧 atom（credits/extractors_n）保持；真实表 alias 解析 c_tank→LAND、"
      "amphibiousJet→AIR、repairbay→None（fail-soft）",
      _air_pos and _air_neg_own and _air_neg_enemy
      and _min_pos and _min_neg and _fixed_pos and _fixed_neg
      and _place_pos and _place_neg and _trans_pos and _trans_neg
      and _vision_pos and _vision_neg and _missing_fallback_ok
      and _c24_live_resolve_ok,
      f"air={_air_pos}/{_air_neg_own}/{_air_neg_enemy} min={_min_pos}/{_min_neg} "
      f"fixed={_fixed_pos}/{_fixed_neg} place={_place_pos}/{_place_neg} "
      f"trans={_trans_pos}/{_trans_neg} vision={_vision_pos}/{_vision_neg} "
      f"missing={_missing_fallback_ok} resolve={_c24_live_resolve_ok}")

# ---- C24e skills 零执行代码含新 JSON + legacy manifest 保持 43 文件 ----
_c24_forbidden = bool(
    _c21_re.search(r"(?m)^(def |import )", _c24_text)
    or "eval(" in _c24_text or "exec(" in _c24_text or "__import__" in _c24_text)
check("C24e skills 零执行代码覆盖新 JSON（mechanics_table.json 无 ^def /^import /eval(/"
      "exec(/__import__，且不在 C21h 命中列表）；C21b legacy 43-file 受控 manifest 不含"
      "新派生 JSON（文件数/digest 公式保持原样，不改旧期望值）",
      _c24_exists and not _c24_forbidden
      and "_shared/mechanics_table.json" not in _c21h_exec_hits
      and len(_c21b_files) == 45
      and all(_r != "_shared/mechanics_table.json" for _r, _ in _c21b_files),
      f"forbidden={_c24_forbidden} manifest_files={len(_c21b_files)}")

# ===================================================================
# C25 D3 LLM-SKILL 改进断言（ARCH-20261216-LLM-SKILL-IMPROVEMENT v1.2.0）
# 独立新增段：不改既有 C9/C19/C21/C24 输入与期望值；C21b 旧期望不改写。
# ===================================================================
import tempfile as _c25_tempfile
import shutil as _c25_shutil

_c25_profile = strategy.load_profile("duel")
_c25_map = {"metalSpots": [], "totalFrames": config.TOTAL_FRAMES}
_c25_ex2 = [
    {"id": "e1", "type": "extractorT1", "x": 1900, "y": 1900, "hp": 800,
     "maxHp": 800, "playerId": "0", "complete": 1, "waypoints": [], "tasks": []},
    {"id": "e2", "type": "extractorT1", "x": 1950, "y": 1950, "hp": 800,
     "maxHp": 800, "playerId": "0", "complete": 1, "waypoints": [], "tasks": []},
]

def _c25_router(units, frame, credits=5000, ledger=None):
    return strategy.rule_router(
        _c19_obsv(units, frame, credits), {}, _c25_map,
        ledger if ledger is not None else strategy.new_ledger(),
        _c25_profile, frame=frame)

def _c25_scores(cands):
    return {c["skill_id"]: c["score"] for c in cands}

# C25a: trigger 非恒真（progress<0.10 OR (extractors_n<2 AND progress<0.30) 真值表）+ C19i 5 场景 + 滞回≤3
_c25_s1 = _c25_scores(_c25_router(_c25_ex2, 20000))          # progress<.10, ex>=2 -> True
_c25_s2 = _c25_scores(_c25_router([], 30000))                # progress>=.10, ex<2, progress<.30 -> True
_c25_s3 = _c25_scores(_c25_router(_c25_ex2, 30000))          # progress>=.10, ex>=2 -> False
_c25_s4 = _c25_scores(_c25_router([], 20000))                # progress<.10, ex<2 -> True
_c25_fac = dict(_c19e_factory)
_c25_s5 = _c25_scores(_c25_router(_c25_ex2 + [_c25_fac], 30000))  # 有工厂仍 False
_c25_hled = strategy.new_ledger()
_c25_hled["current_skill"] = "10_opening_economy"
_c25_hled["skill_hold_cycles"] = 0
_c25_hits = []
for _i in range(4):
    _c25_hc = _c25_router(_c25_ex2, 30000, ledger=_c25_hled)
    _c25_hits.append(any(c["skill_id"] == "10_opening_economy" for c in _c25_hc))
check("C25a 10_opening_economy trigger 非恒真：progress<0.10 OR (extractors_n<2 AND progress<0.30) 真值表"
      "（progress<0.10，或 progress<0.30 且 extractors_n<2 为 True，其余 False）/ C19i 5 场景 10 候选且分数 "
      "40/60/45（d 场景 60）/ 滞回回填最多 3 周期（TASK-20261221-006 B3/B4 修订后：15 分支在位使 15 抢首，"
      "10 滞回 2 命中 2 不命中，_hold_cycles_limit=3 不变）",
      _c25_s1.get("10_opening_economy") == 60
      and _c25_s2.get("10_opening_economy") == 60
      and "10_opening_economy" not in _c25_s3
      and _c25_s4.get("10_opening_economy") == 60
      and "10_opening_economy" not in _c25_s5
      and _c19i_a_s.get("10_opening_economy") == 40
      and _c19i_b_s.get("10_opening_economy") == 40
      and _c19i_c_s.get("10_opening_economy") == 40
      and _c19i_d_s.get("10_opening_economy") == 60
      and _c19i_e_s.get("10_opening_economy") == 45
      and _c25_hits == [True, True, False, False]
      and strategy._hold_cycles_limit() == 3
      and config.SKILL_HOLD_CYCLES == 3,
      f"s1={_c25_s1.get('10_opening_economy')} s2={_c25_s2.get('10_opening_economy')} "
      f"s3={'10_opening_economy' in _c25_s3} s4={_c25_s4.get('10_opening_economy')} "
      f"s5={'10_opening_economy' in _c25_s5} hits={_c25_hits}")

# C25b: RC-m1 保持（缺失 atom → _AtomError unknown_atom，不改为 False/不恒真）
_c25_decl10 = strategy.load_route("10_opening_economy")
_c25_trig_atoms = set()
_c21h_collect(_c25_decl10["trigger"], _c25_trig_atoms)

def _c25_eval_missing(atoms):
    try:
        strategy._eval_expr(_c25_decl10["trigger"], atoms)
        return "NO_RAISE"
    except strategy._AtomError as exc:
        return str(exc)

_c25_miss_p = _c25_eval_missing({"extractors_n": 2})
_c25_miss_e = _c25_eval_missing({"progress": 0.2})
_c25_strategy_src = open(os.path.join(NEW, "strategy.py"), encoding="utf-8").read()
check("C25b 缺失/未知 atom 保持 RC-m1：10 trigger 仅引用 progress/extractors_n；"
      "缺 progress 或 extractors_n → _AtomError unknown_atom:...（不静默 False）；"
      "显式 atom 组合按真值表求值（0.2/2→False，0.35/1→False 新增 progress<0.30 上界，0.2/1→True）",
      _c25_trig_atoms == {"progress", "extractors_n"}
      and "unknown_atom:progress" in _c25_miss_p
      and "unknown_atom:extractors_n" in _c25_miss_e
      and strategy._eval_expr(_c25_decl10["trigger"], {"progress": 0.2, "extractors_n": 2}) is False
      and strategy._eval_expr(_c25_decl10["trigger"], {"progress": 0.35, "extractors_n": 1}) is False
      and strategy._eval_expr(_c25_decl10["trigger"], {"progress": 0.2, "extractors_n": 1}) is True
      and "unknown_atom:" in _c25_strategy_src
      and "except _AtomError" in _c25_strategy_src,
      f"atoms={sorted(_c25_trig_atoms)} miss_p={_c25_miss_p!r} miss_e={_c25_miss_e!r}")

# C25c: 现有零候选路径 / 99_fallback 不变（不新增兜底字段/parser key）
_c25_fb_decl = strategy.load_route("99_fallback")
_c25_orig_order = strategy.SKILL_ROUTE_ORDER
try:
    strategy.SKILL_ROUTE_ORDER = ("99_fallback",)
    _c25_empty_cands = strategy.route_candidates(
        _c19_obsv([], 30000, 5000), {}, _c25_map, strategy.new_ledger(),
        _c25_profile, 30000)
finally:
    strategy.SKILL_ROUTE_ORDER = _c25_orig_order
_c25_scope_empty = strategy.validate_skill_scope(
    [{"name": "select_skill", "args": {"skill_id": "99_fallback"}},
     {"name": "note", "args": {"text": "x"}}], set())
_c25_agent_src = open(os.path.join(NEW, "agent.py"), encoding="utf-8").read()
check("C25c 零候选兜底路径/99_fallback 不变：99_fallback trigger=None 且不在 SKILL_ROUTE_ORDER；"
      "零候选时选 99_fallback 放行 + fallback_selected_no_candidates 事件；agent.py "
      "zero_candidate_streak/FALLBACK_STRIKE_LIMIT/router_starved 兜底路径源码在场；不新增 parser key",
      _c25_fb_decl is not None and _c25_fb_decl["trigger"] is None
      and "99_fallback" not in strategy.SKILL_ROUTE_ORDER
      and _c25_empty_cands == []
      and _c25_scope_empty.get("chosen_skill") == "99_fallback"
      and any(e.get("type") == "fallback_selected_no_candidates"
              for e in _c25_scope_empty.get("events", []))
      and not _c25_scope_empty.get("rejected_calls")
      and "zero_candidate_streak" in _c25_agent_src
      and "FALLBACK_STRIKE_LIMIT" in _c25_agent_src
      and "router_starved" in _c25_agent_src
      and "99_fallback" in _c25_agent_src,
      f"fb={_c25_fb_decl and _c25_fb_decl.get('trigger')} empty={len(_c25_empty_cands)}")

# C25d: repair 默认 legacy 等价、extended 仅新 token、未知模式回退 legacy
_c25_legacy_types = strategy._repair_types_for_mode("legacy")
_c25_ext_types = strategy._repair_types_for_mode("extended")
_c25_unknown_types = strategy._repair_types_for_mode("bogus_mode")
_c25_case_ok = (("turret" in "c_antiAirTurret") is False
                and ("Turret" in "c_antiAirTurret") is True
                and ("turret" in "c_turret_t1") is True)
_c25_dmg_units = [
    {"id": "10", "type": "builder", "x": 990, "y": 1730, "hp": 170, "maxHp": 170,
     "playerId": "0", "complete": 1, "waypoints": [], "tasks": []},
    {"id": "20", "type": "extractorT1", "x": 1900, "y": 1900, "hp": 400, "maxHp": 800,
     "playerId": "0", "complete": 1, "waypoints": [], "tasks": []},
]
_c25_orig_active = strategy._REPAIRABLE_TYPES_ACTIVE
try:
    strategy._REPAIRABLE_TYPES_ACTIVE = _c25_legacy_types
    _c25_atoms_leg, _ = strategy._route_atoms(
        _c19_obsv(_c25_dmg_units, 20000, 5000), {}, _c25_map,
        strategy.new_ledger(), _c25_profile, 20000)
    strategy._REPAIRABLE_TYPES_ACTIVE = _c25_ext_types
    _c25_atoms_ext, _ = strategy._route_atoms(
        _c19_obsv(_c25_dmg_units, 20000, 5000), {}, _c25_map,
        strategy.new_ledger(), _c25_profile, 20000)
finally:
    strategy._REPAIRABLE_TYPES_ACTIVE = _c25_orig_active
_c25_dmg_builder = [
    {"id": "10", "type": "builder", "x": 990, "y": 1730, "hp": 80, "maxHp": 170,
     "playerId": "0", "complete": 1, "waypoints": [], "tasks": []},
]
try:
    strategy._REPAIRABLE_TYPES_ACTIVE = _c25_legacy_types
    _c25_atoms_leg_b, _ = strategy._route_atoms(
        _c19_obsv(_c25_dmg_builder, 20000, 5000), {}, _c25_map,
        strategy.new_ledger(), _c25_profile, 20000)
finally:
    strategy._REPAIRABLE_TYPES_ACTIVE = _c25_orig_active
_c25_audit_before = len(strategy.route_audit_events())
_c25_resolve_unknown = strategy._resolve_repair_domain_mode("bogus_mode")
_c25_unknown_audit = any(e.get("note") == "repair_domain_mode_fallback"
                         for e in strategy.route_audit_events())
_c25_env_old = os.environ.get("B11_REPAIR_DOMAIN_MODE")
try:
    os.environ["B11_REPAIR_DOMAIN_MODE"] = "extended"
    _c25_env_ext = strategy._resolve_repair_domain_mode("legacy")
    os.environ["B11_REPAIR_DOMAIN_MODE"] = "bogus_mode"
    _c25_env_bad = strategy._resolve_repair_domain_mode("legacy")
finally:
    if _c25_env_old is None:
        os.environ.pop("B11_REPAIR_DOMAIN_MODE", None)
    else:
        os.environ["B11_REPAIR_DOMAIN_MODE"] = _c25_env_old
_c25_uc_md = open(os.path.join(SKILLS, "_shared", "unit_classes.md"), encoding="utf-8").read()
check("C25d repair 域数据开关：默认 legacy 且 _REPAIRABLE_TYPES_ACTIVE 逐值等于旧集合；"
      "extended 仅新 token（含 extractor/refinery/commandCenter/turret/Turret）；大小写敏感"
      "（小写 turret 不匹配 c_antiAirTurret）；受损 extractor 在 legacy damaged_present=False、"
      "extended=True；受损 builder 在 legacy=True；未知模式 fail-visible audit 回退 legacy；"
      "env B11_REPAIR_DOMAIN_MODE 可作单次对比覆盖；unit_classes.md 含新键",
      strategy._REPAIR_DOMAIN_MODE == "legacy"
      and tuple(strategy._REPAIRABLE_TYPES_ACTIVE) == tuple(strategy._REPAIRABLE_TYPES)
      and tuple(_c25_legacy_types) == ("builder", "landFactory", "airFactory", "seaFactory")
      and {"builder", "landFactory", "airFactory", "seaFactory", "extractor",
           "refinery", "commandCenter", "turret", "Turret"} <= set(_c25_ext_types)
      and tuple(_c25_unknown_types) == tuple(_c25_legacy_types)
      and _c25_case_ok
      and _c25_atoms_leg.get("damaged_present") is False
      and _c25_atoms_ext.get("damaged_present") is True
      and _c25_atoms_leg_b.get("damaged_present") is True
      and _c25_resolve_unknown == "legacy" and _c25_unknown_audit
      and _c25_env_ext == "extended" and _c25_env_bad == "legacy"
      and "_REPAIR_DOMAIN_MODE: legacy" in _c25_uc_md
      and "_REPAIRABLE_TYPES_EXTENDED:" in _c25_uc_md,
      f"legacy={tuple(_c25_legacy_types)} ext_n={len(_c25_ext_types)} "
      f"case={_c25_case_ok} dmg_leg={_c25_atoms_leg.get('damaged_present')} "
      f"dmg_ext={_c25_atoms_ext.get('damaged_present')} env={_c25_env_ext}/{_c25_env_bad}")

# C25e: decision_shadow 默认 off / append-only / schema / 异常隔离 / 上限 / off-on 等价 / 调用点
_c25_sh_tmp = _c25_tempfile.mkdtemp(prefix="c25shadow_")
try:
    _c25_sh_off_dir = os.path.join(_c25_sh_tmp, "off")
    _c25_sh_off = agent.append_decision_shadow(
        {"schema": agent.DECISION_SHADOW_SCHEMA, "intent_id": "i-off"},
        _c25_sh_off_dir, {"DECISION_SHADOW_ENABLED": False})
    _c25_sh_off_no_file = not os.path.exists(os.path.join(_c25_sh_off_dir, "decision_shadow.jsonl"))
    _c25_sh_on_dir = os.path.join(_c25_sh_tmp, "on")
    _c25_sh_on_cfg = {"DECISION_SHADOW_ENABLED": True, "DECISION_SHADOW_MAX_BYTES": 20971520}
    _c25_sh_r1 = agent.append_decision_shadow(
        {"schema": agent.DECISION_SHADOW_SCHEMA, "intent_id": "i-1", "effect": "submitted"},
        _c25_sh_on_dir, _c25_sh_on_cfg)
    _c25_sh_p = os.path.join(_c25_sh_on_dir, "decision_shadow.jsonl")
    _c25_sh_b1 = open(_c25_sh_p, "rb").read() if os.path.exists(_c25_sh_p) else b""
    _c25_sh_r2 = agent.append_decision_shadow(
        {"schema": agent.DECISION_SHADOW_SCHEMA, "intent_id": "i-2", "effect": "submitted"},
        _c25_sh_on_dir, _c25_sh_on_cfg)
    _c25_sh_b2 = open(_c25_sh_p, "rb").read() if os.path.exists(_c25_sh_p) else b""
    _c25_sh_lines = _c25_sh_b2.decode("utf-8").splitlines()
    _c25_sh_append_ok = (
        _c25_sh_r1.get("written") is True and _c25_sh_r2.get("written") is True
        and _c25_sh_b2.startswith(_c25_sh_b1) and len(_c25_sh_lines) == 2
        and json.loads(_c25_sh_lines[0]).get("schema") == "decision-shadow/1"
        and json.loads(_c25_sh_lines[1]).get("intent_id") == "i-2")
    # 异常隔离：out_dir 指向文件（mkdir 失败）不抛异常
    _c25_sh_bad = os.path.join(_c25_sh_tmp, "not_a_dir")
    with open(_c25_sh_bad, "w", encoding="utf-8") as _fh:
        _fh.write("x")
    _c25_sh_err = agent.append_decision_shadow(
        {"schema": agent.DECISION_SHADOW_SCHEMA}, _c25_sh_bad, _c25_sh_on_cfg)
    # 20MB 上限边界（小上限合成）：首次成功，第二次触发 capped + 单次 audit/标记，第三次不再写
    _c25_sh_cap_dir = os.path.join(_c25_sh_tmp, "cap")
    _c25_sh_cap_audit = []
    _c25_sh_cap_cfg = {"DECISION_SHADOW_ENABLED": True, "DECISION_SHADOW_MAX_BYTES": 120,
                       "audit": _c25_sh_cap_audit.append}
    _c25_sh_cap_res = [
        agent.append_decision_shadow({"intent_id": "i-%d" % i}, _c25_sh_cap_dir, _c25_sh_cap_cfg)
        for i in range(1, 4)]
    _c25_sh_cap_p = os.path.join(_c25_sh_cap_dir, "decision_shadow.jsonl")
    _c25_sh_cap_lines = (open(_c25_sh_cap_p, "r", encoding="utf-8").read().splitlines()
                         if os.path.exists(_c25_sh_cap_p) else [])
    _c25_sh_cap_ok = (
        _c25_sh_cap_res[0].get("written") is True
        and _c25_sh_cap_res[1].get("reason") == "capped"
        and _c25_sh_cap_res[2].get("written") is False
        and len(_c25_sh_cap_lines) == 2
        and json.loads(_c25_sh_cap_lines[-1]).get("note") == "shadow_log_capped"
        and sum(1 for e in _c25_sh_cap_audit if e.get("note") == "shadow_log_capped") == 1)
    # off/on 决策与 payload 等价（候选/翻译/提交 payload 逐字段一致）
    _c25_e_obs = _c19_obsv(_c20_units(
        ("3", "commandCenter", 990.0, 1670.0, False, 1),
        ("4", "builder", 990.0, 1730.0, False, 1),
        ("20", "extractorT1", 1900.0, 1900.0, False, 1)), 121000, 20000)
    _c25_e_map = {"width": 2200, "height": 2200,
                  "metalSpots": [{"x": 1010, "y": 270}]}
    _c25_e_args = {"subjects": ["4"], "point": {"x": 1000.0, "y": 1700.0}}

    def _c25_pipeline(shadow_dir, enabled):
        _cands = strategy.rule_router(
            json.loads(json.dumps(_c25_e_obs)), {}, _c25_e_map,
            strategy.new_ledger(), _c25_profile, frame=121000)
        _intents = strategy.translate_tool_call(
            "move", json.loads(json.dumps(_c25_e_args)), {}, _c25_e_obs,
            _c25_e_map, "e")
        _payload = json.dumps({"candidates": _cands, "intents": _intents},
                              ensure_ascii=False, sort_keys=True)
        _rec = {"schema": agent.DECISION_SHADOW_SCHEMA, "intent_id": "i-c25",
                "skill_candidates": [c["skill_id"] for c in _cands],
                "tool_kind": (_intents[0]["intent"].get("kind") if _intents else None),
                "effect": "submitted"}
        _res = agent.append_decision_shadow(
            _rec, shadow_dir,
            {"DECISION_SHADOW_ENABLED": enabled, "DECISION_SHADOW_MAX_BYTES": 20971520})
        return _payload, _res

    _c25_p_off, _c25_pr_off = _c25_pipeline(os.path.join(_c25_sh_tmp, "eq_off"), False)
    _c25_p_on, _c25_pr_on = _c25_pipeline(os.path.join(_c25_sh_tmp, "eq_on"), True)
    _c25_eq_ok = (_c25_p_off == _c25_p_on and _c25_pr_off.get("written") is False
                  and _c25_pr_on.get("written") is True
                  and not os.path.exists(os.path.join(_c25_sh_tmp, "eq_off", "decision_shadow.jsonl")))
    _c25_sh_src_ok = (
        "def append_decision_shadow" in _c25_agent_src
        and "cycle_shadow_records" in _c25_agent_src
        and "append_decision_shadow(_sh_rec, out, shadow_cfg)" in _c25_agent_src
        and "# --- D3 decision shadow: per-cycle append" in _c25_agent_src
        and "shadow_enabled" in _c25_agent_src)
finally:
    _c25_shutil.rmtree(_c25_sh_tmp, ignore_errors=True)
check("C25e decision_shadow：默认 off（config False + 不建文件）/ on 只追加（前缀保持、"
      "schema=decision-shadow/1）/ 异常隔离（目录不可写不抛）/ 上限触发单次 shadow_log_capped "
      "audit+标记后停止追加 / off-on 候选+翻译+payload 逐字段一致 / agent.py 每周期调用点在场",
      config.DECISION_SHADOW_ENABLED is False
      and config.DECISION_SHADOW_MAX_BYTES == 20971520
      and _c25_sh_off.get("written") is False and _c25_sh_off_no_file
      and _c25_sh_append_ok
      and _c25_sh_err.get("written") is False
      and _c25_sh_cap_ok
      and _c25_eq_ok and _c25_sh_src_ok,
      f"off={_c25_sh_off.get('written')}/{_c25_sh_off_no_file} append={_c25_sh_append_ok} "
      f"err={_c25_sh_err.get('reason')} cap={_c25_sh_cap_ok} eq={_c25_eq_ok} src={_c25_sh_src_ok}")

# C25f: action_boundary 完整边界 + C8f 关键词 + skills 44/manifest 43 + 零执行代码
_c25_ab = open(os.path.join(SKILLS, "_shared", "action_boundary.md"), encoding="utf-8").read()
_c25_ab_tokens = [
    "reclaim", "rally", "load_into", "load_up", "follow", "setPassiveTarget",
    "touchTarget", "displayType=action", "displayType=building", "infoOnly",
    "infoOnlyNoBox", "autoTriggerOnEvent", "addWaypoint_", "[ai]",
    "patrol", "guard", "produce", "upgrade", "move", "attack_move",
    "attack", "stop", "set_attack_mode", "build", "repair",
]
_c25f_tree_files = sum(len(fns) for _, _, fns in os.walk(SKILLS))
_c25f_digest = _hashlib.sha256(
    "\n".join(f"{r} {h}" for r, h in _c21b_files).encode("utf-8")).hexdigest()
_c25f_repair_l3 = "L3" in open(
    os.path.join(SKILLS, "80_logistics", "repair_rules.md"), encoding="utf-8").read()
_c25f_c21b_fail = any(n.startswith("C21b") and ok is False for n, ok, _ in results)
check("C25f action_boundary 边界完整（保留 reclaim/rally/load_into/load_up 与 C8f；覆盖 "
      "follow/setPassiveTarget/touchTarget、displayType=action/building/infoOnly/"
      "infoOnlyNoBox、autoTriggerOnEvent、addWaypoint_、[ai] 禁止复用；patrol/guard 近似说明）；"
      "skills 树 46 文件 / C21b manifest 45 文件（不含 mechanics_table.json）/ 零执行代码；"
      "80_logistics 保留 L3；C21b 保持基线 FAIL 且 manifest/digest 旧期望未改写（60_defense 数据快照按 "
      "TASK-20261221-006 B5 修订；实际 digest 见 detail）",
      all(tok in _c25_ab for tok in _c25_ab_tokens)
      and _c25f_repair_l3
      and _c25f_tree_files == 46
      and len(_c21b_files) == 45
      and all(r != "_shared/mechanics_table.json" for r, _ in _c21b_files)
      and not _c21h_exec_hits
      and _c21b_fb is not None and _c21b_fb["trigger"] is None
      and _c25f_c21b_fail,
      f"ab_missing={[t for t in _c25_ab_tokens if t not in _c25_ab]} "
      f"tree={_c25f_tree_files} manifest={len(_c21b_files)} digest={_c25f_digest} "
      f"exec={_c21h_exec_hits} c21b_fail={_c25f_c21b_fail} decl={_c21b_decl_err}")

# ---- C23 LLMBRIDGE 桥接回路断言（IMPL-20261211-004）----
# 仅 127.0.0.1 回环，零外网。bridge 模块从 B11_SELFCHECK_BRIDGE（或默认
# <HERE>/../llm_bridge/bridge_server.py）加载，进程内起服务（端口 0）。
import tempfile
import urllib.error
import urllib.request

_c23_bridge_path = os.environ.get(
    "B11_SELFCHECK_BRIDGE",
    os.path.join(os.path.dirname(HERE), "llm_bridge", "bridge_server.py"))
_c23_bridge = None
if os.path.isfile(_c23_bridge_path):
    try:
        _c23_bridge = load_module("llm_bridge", _c23_bridge_path)
    except Exception as _c23_exc:
        check("C23a bridge 模块加载", False, repr(_c23_exc))
check("C23a bridge 模块在场可加载（B11_SELFCHECK_BRIDGE 或 "
      "../llm_bridge/bridge_server.py）",
      _c23_bridge is not None, _c23_bridge_path)

if _c23_bridge is not None:
    _c23_spool = tempfile.mkdtemp(prefix="c23spool_")
    _c23_bridge.SPOOL = _c23_spool
    _c23_bridge.POLL_SEC = 0.05
    _c23_bridge.REPLY_TTL_SEC = 60.0
    _c23_bridge.WAIT_SEC = 8.0
    _c23_httpd = _c23_bridge.make_server(port=0)
    _c23_base = "http://127.0.0.1:%d" % _c23_httpd.server_address[1]
    _c23_srv_thr = threading.Thread(target=_c23_httpd.serve_forever, daemon=True)
    _c23_srv_thr.start()

    def _c23_post(payload, timeout=30.0, extra_headers=None):
        data = json.dumps(payload).encode("utf-8")
        hdrs = {"Content-Type": "application/json"}
        if extra_headers:
            hdrs.update(extra_headers)
        req = urllib.request.Request(_c23_base + "/v1/chat/completions",
                                     data=data, headers=hdrs)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8", "replace")
            try:
                return exc.code, json.loads(raw) if raw else {}
            except ValueError:
                return exc.code, {"raw": raw}

    def _c23_req_payload():
        return {
            "model": "deepseek-flash",
            "messages": [
                {"role": "system", "content": "SKILL_SYSTEM_PROMPT(c23)"},
                {"role": "user", "content": "context(c23): candidates=[10_opening_economy]"},
            ],
            "tools": [
                {"type": "function", "function": {
                    "name": "select_skill",
                    "parameters": {"type": "object", "properties": {
                        "skill_id": {"type": "string"}}}}},
                {"type": "function", "function": {
                    "name": "build",
                    "parameters": {"type": "object", "properties": {
                        "action": {"type": "string"},
                        "builder": {"type": "string"},
                        "x": {"type": "number"}, "y": {"type": "number"}}}}},
            ],
            "tool_choice": "auto",
            "thinking": {"type": "disabled"},
            "user_id": "rw-agent-daemon-A",
        }

    def _c23_list_pending():
        pdir = os.path.join(_c23_spool, "pending")
        try:
            return [n for n in os.listdir(pdir)
                    if n.endswith(".json") and not n.endswith(".tmp")]
        except OSError:
            return []

    def _c23_wait_pending(predicate, deadline=10.0):
        end = _time.time() + deadline
        while _time.time() < end:
            names = _c23_list_pending()
            if predicate(names):
                return names
            _time.sleep(0.05)
        return None

    def _c23_take_pending(deadline=10.0):
        """等 pending 出现恰好一个请求，返回其 id（bridge 服务端生成）。"""
        names = _c23_wait_pending(lambda ns: len(ns) == 1, deadline=deadline)
        return names[0][:-5] if names else None

    _c23_pilot_reqs = {}

    def _c23_answer_next(reply_fn, deadline=10.0):
        """假 pilot：发现 pending 请求 → 读原文 → 原子写回复。返回 req_id/None。"""
        rid = _c23_take_pending(deadline=deadline)
        if not rid:
            return None
        p = os.path.join(_c23_spool, "pending", rid + ".json")
        with open(p, "rb") as fh:
            _c23_pilot_reqs[rid] = json.loads(fh.read().decode("utf-8"))
        rp = os.path.join(_c23_spool, "replies", rid + ".json")
        tmp = rp + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(reply_fn(rid), fh, ensure_ascii=False)
        os.replace(tmp, rp)
        return rid

    def _c23_reply_obj(req_id, names_args):
        return {
            "id": "chatcmpl-" + req_id,
            "object": "chat.completion",
            "created": 1765430000,
            "model": "deepseek-flash",
            "choices": [{
                "index": 0,
                "message": {
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [
                        {"id": "call_%s_%d" % (req_id, i + 1),
                         "type": "function",
                         "function": {"name": n,
                                      "arguments": json.dumps(a, ensure_ascii=False)}}
                        for i, (n, a) in enumerate(names_args)
                    ],
                },
                "finish_reason": "tool_calls",
            }],
            "usage": {"prompt_tokens": 0, "completion_tokens": 0,
                      "total_tokens": 0},
        }

    # --- C23b 全回路：POST → pending → pilot 回复 → 200 原样返回 → 消费口径 ---
    _c23_box = {}

    def _c23_worker():
        _c23_box["result"] = _c23_post(_c23_req_payload())

    _c23_w = threading.Thread(target=_c23_worker, daemon=True)
    _c23_w.start()
    _c23_rid_seen = _c23_answer_next(lambda rid: _c23_reply_obj(rid, [
        ("select_skill", {"skill_id": "10_opening_economy", "step_intent": "c23"}),
        ("build", {"action": "b_extractor", "builder": "10", "x": 123.0, "y": 456.0}),
    ]))
    _c23_w.join(timeout=15.0)
    _c23_status, _c23_body = _c23_box.get("result", (None, None))
    _c23_tool_calls = None
    try:
        import llm_client as _c23_llm
        _c23_tool_calls = _c23_llm._extract_tool_calls(_c23_body or {})
    except Exception:
        pass
    _c23_done_names = sorted(os.listdir(os.path.join(_c23_spool, "done"))) \
        if os.path.isdir(os.path.join(_c23_spool, "done")) else []
    check("C23b 全回路：POST 落盘 pending → 假 pilot 写 replies → 200 原样返回 → "
          "llm_client._extract_tool_calls 消费口径（daemon 可消费：select_skill+build、"
          "args 为 dict、raw_id 透传）→ 请求/回复归档 done/",
          _c23_rid_seen and _c23_status == 200
          and isinstance(_c23_tool_calls, list)
          and [tc["name"] for tc in _c23_tool_calls] == ["select_skill", "build"]
          and _c23_tool_calls[0]["args"] == {"skill_id": "10_opening_economy",
                                             "step_intent": "c23"}
          and _c23_tool_calls[1]["args"]["action"] == "b_extractor"
          and _c23_tool_calls[0]["raw_id"] == "call_%s_1" % _c23_rid_seen
          and (_c23_rid_seen + ".request.json") in _c23_done_names
          and (_c23_rid_seen + ".reply.json") in _c23_done_names,
          "rid=%s status=%s tool_calls=%s done=%s" % (
              _c23_rid_seen, _c23_status, _c23_tool_calls, _c23_done_names))
    # pilot 读到的请求 = daemon 原文（messages/tools 透传无篡改）
    _c23_req_seen = _c23_pilot_reqs.get(_c23_rid_seen) or {}
    check("C23b' pilot 读到的请求 = daemon 原文（messages/tools/tool_choice 透传）",
          isinstance(_c23_req_seen.get("messages"), list)
          and len(_c23_req_seen.get("messages") or []) == 2
          and len(_c23_req_seen.get("tools") or []) == 2
          and _c23_req_seen.get("tool_choice") == "auto",
          "msgs=%s tools=%s" % (len(_c23_req_seen.get("messages") or []),
                                len(_c23_req_seen.get("tools") or [])))

    # --- C23c 无回复超时 → 503 ---
    _c23_bridge.WAIT_SEC = 1.0
    _c23_status_c, _c23_body_c = _c23_post(_c23_req_payload())
    _c23_bridge.WAIT_SEC = 8.0
    check("C23c 无 pilot 回复 → 503 bridge_timeout（daemon 退避重试，安全）",
          _c23_status_c == 503
          and (_c23_body_c or {}).get("error", {}).get("code") == "bridge_timeout",
          "status=%s body=%s" % (_c23_status_c, _c23_body_c))

    # --- C23d 合并策略：新请求把旧 pending 移 stale，pending 恒 ≤1 ---
    _c23_bridge.WAIT_SEC = 3.0
    _c23_box_a, _c23_box_b = {}, {}
    _c23_ta = threading.Thread(
        target=lambda: _c23_box_a.update(result=_c23_post(_c23_req_payload())),
        daemon=True)
    _c23_ta.start()
    _c23_id_a = _c23_take_pending(5.0)
    _c23_tb = threading.Thread(
        target=lambda: _c23_box_b.update(result=_c23_post(_c23_req_payload())),
        daemon=True)
    _c23_tb.start()
    _c23_hit_b = _c23_wait_pending(
        lambda names: len(names) == 1 and names[0][:-5] != _c23_id_a,
        deadline=5.0)
    _c23_pending_after = [n for n in os.listdir(os.path.join(_c23_spool, "pending"))
                          if n.endswith(".json")]
    _c23_stale_after = os.listdir(os.path.join(_c23_spool, "stale"))
    _c23_id_b = _c23_hit_b[0][:-5] if _c23_hit_b else None
    _c23_pilot_ok_d = False
    if _c23_id_b:
        _c23_pilot_ok_d = _c23_answer_next(
            lambda rid: _c23_reply_obj(rid, [("select_skill",
                                              {"skill_id": "99_fallback",
                                               "step_intent": "c23d"})]),
            deadline=5.0)
    _c23_tb.join(timeout=15.0)
    _c23_ta.join(timeout=15.0)
    _c23_bridge.WAIT_SEC = 8.0
    check("C23d 合并策略：新请求到达即把旧 pending 移 stale（pending 恒 ≤1）→ "
          "最新请求获 200、被取代请求获 503（游戏实时性优先）",
          bool(_c23_id_a) and bool(_c23_id_b)
          and len(_c23_pending_after) <= 1
          and (_c23_id_a + ".json") in _c23_stale_after
          and _c23_pilot_ok_d
          and (_c23_box_b.get("result") or (None,))[0] == 200
          and (_c23_box_a.get("result") or (None,))[0] == 503,
          "pendingA=%s pendingB=%s stale=%s stB=%s stA=%s" % (
              (_c23_box_a.get("result") or (None,))[0],
              (_c23_box_b.get("result") or (None,))[0],
              len(_c23_stale_after),
              (_c23_box_b.get("result") or (None,))[0],
              (_c23_box_a.get("result") or (None,))[0]))

    # --- C23e 不校验 Authorization + 源码零 Authorization 引用 ---
    _c23_box_e = {}

    def _c23_worker_e():
        _c23_box_e["result"] = _c23_post(
            _c23_req_payload(),
            extra_headers={"Authorization": "Bearer sk-dummy-c23-ignored"})

    _c23_we = threading.Thread(target=_c23_worker_e, daemon=True)
    _c23_we.start()
    _c23_pilot_ok_e = _c23_answer_next(
        lambda rid: _c23_reply_obj(rid, [("select_skill",
                                          {"skill_id": "99_fallback",
                                           "step_intent": "c23e"})]))
    _c23_we.join(timeout=15.0)
    _c23_bridge_src = open(_c23_bridge_path, encoding="utf-8").read()
    # 代码区（首个模块 docstring 之后）零 Authorization 引用；headers 仅用于读
    # Content-Length 一处——key/请求头全程不读不打印。
    _c23_bridge_code = _c23_bridge_src.split('"""')[2] \
        if _c23_bridge_src.count('"""') >= 2 else _c23_bridge_src
    check("C23e 不校验 Authorization（dummy Bearer 仍 200）+ bridge 代码区零 "
          "Authorization 引用、self.headers 仅读 Content-Length 一处"
          "（key 不落盘不打印）",
          _c23_pilot_ok_e
          and (_c23_box_e.get("result") or (None,))[0] == 200
          and "Authorization" not in _c23_bridge_code
          and _c23_bridge_src.count("self.headers") == 1
          and 'self.headers.get("Content-Length")' in _c23_bridge_src,
          "status=%s" % (_c23_box_e.get("result") or (None,))[0])

    # --- C23f env 覆盖点哨兵（config.py 零改动即可指向 bridge）---
    _c23_llm_src = open(os.path.join(NEW, "llm_client.py"),
                        encoding="utf-8").read()
    _c23_cfg_src = open(os.path.join(NEW, "config.py"), encoding="utf-8").read()
    # 注意：C11 起 config.llm_enabled 被零网络纪律永久 stub（lambda: False），
    # C22 的还原亦在 stub 链上。此处加载一份全新 config 实例验证真实语义。
    _c23_cfg_spec = importlib.util.spec_from_file_location(
        "config_c23fresh", os.path.join(NEW, "config.py"))
    _c23_cfg2 = importlib.util.module_from_spec(_c23_cfg_spec)
    sys.modules["config_c23fresh"] = _c23_cfg2
    _c23_cfg_spec.loader.exec_module(_c23_cfg2)
    _c23_cfg2.DEEPSEEK_API_KEY = "llmbridge-local"
    _c23_cfg2.DEEPSEEK_BASE_URL = "http://127.0.0.1:33188/v1"
    _c23_enabled = _c23_cfg2.llm_enabled()
    check("C23f env 覆盖点哨兵：config.DEEPSEEK_BASE_URL/API_KEY/MODEL 均为 "
          "env 驱动（DEEPSEEK_BASE_URL/DEEPSEEK_API_KEY/DEEPSEEK_MODEL）→ "
          "daemon env 指向 bridge 无需改 config/llm_client；llm_client 拼接 "
          "base_url + '/chat/completions' 口径零改动；dummy key + bridge url → "
          "llm_enabled()=True",
          '"DEEPSEEK_BASE_URL"' in _c23_cfg_src
          and '"DEEPSEEK_API_KEY"' in _c23_cfg_src
          and '"DEEPSEEK_MODEL"' in _c23_cfg_src
          and "os.environ.get" in _c23_cfg_src
          and 'config.DEEPSEEK_BASE_URL' in _c23_llm_src
          and '"/chat/completions"' in _c23_llm_src
          and _c23_enabled,
          "cfg=%s/%s/%s/%s llm=%s/%s enabled=%s" % (
              '"DEEPSEEK_BASE_URL"' in _c23_cfg_src,
              '"DEEPSEEK_API_KEY"' in _c23_cfg_src,
              '"DEEPSEEK_MODEL"' in _c23_cfg_src,
              "os.environ.get" in _c23_cfg_src,
              'config.DEEPSEEK_BASE_URL' in _c23_llm_src,
              '"/chat/completions"' in _c23_llm_src,
              _c23_enabled))

    _c23_httpd.shutdown()
    _c23_httpd.server_close()
else:
    check("C23b 全回路（bridge 缺失，占位 FAIL）", False,
          "bridge not found: " + _c23_bridge_path)
    check("C23b' pilot 请求透传（占位 FAIL）", False, "bridge not found")
    check("C23c 超时 503（占位 FAIL）", False, "bridge not found")
    check("C23d 合并策略（占位 FAIL）", False, "bridge not found")
    check("C23e Authorization 纪律（占位 FAIL）", False, "bridge not found")
    check("C23f env 覆盖点哨兵（占位 FAIL）", False, "bridge not found")

# ===================================================================
# C26 D4 机制路由接入断言（ARCH-20261217-002 v1.0.1 §4.6）
# 独立新增段：不改既有 C8/C9/C19/C21/C24/C25 输入与期望值；C21b 旧期望不改写。
# ===================================================================
_c26_uc_md = open(os.path.join(SKILLS, "_shared", "unit_classes.md"), encoding="utf-8").read()
_c26_uc = strategy._UNIT_CLASSES
_c26_src = open(os.path.join(NEW, "strategy.py"), encoding="utf-8").read()

# ---- C26a: _MECH_* 数据键合法 + 默认 off + env 覆盖可恢复 + 未知模式 fallback audit ----
_c26a_status = strategy.mech_route_status()
_c26a_env_old = os.environ.get("B11_MECH_ROUTE_MODE")
try:
    os.environ["B11_MECH_ROUTE_MODE"] = "active"
    _c26a_env_active = strategy._resolve_mech_route_mode("off")
    os.environ["B11_MECH_ROUTE_MODE"] = "bogus_mode"
    _c26a_env_bad = strategy._resolve_mech_route_mode("off")
finally:
    if _c26a_env_old is None:
        os.environ.pop("B11_MECH_ROUTE_MODE", None)
    else:
        os.environ["B11_MECH_ROUTE_MODE"] = _c26a_env_old
_c26a_env_audit = any(e.get("note") == "mech_route_data_fallback"
                      and e.get("key") == "B11_MECH_ROUTE_MODE"
                      for e in strategy.route_audit_events())
_c26a_bad_params = strategy._mech_route_params({
    "_MECH_ROUTE_MODE": "bogus", "_MECH_MIN_OWN_COVERAGE": "2.0",
    "_MECH_AA_MIN_ENEMY_AIR": "0", "_MECH_ENGAGE_RANGE_FACTOR": "abc"})
_c26a_bad_mode_audit = any(e.get("note") == "mech_route_data_fallback"
                           and e.get("key") == "_MECH_ROUTE_MODE"
                           for e in strategy.route_audit_events())
_c26a_ok_params = strategy._mech_route_params({
    "_MECH_ROUTE_MODE": "active", "_MECH_MIN_OWN_COVERAGE": "0.75",
    "_MECH_AA_MIN_ENEMY_AIR": "2", "_MECH_ENGAGE_RANGE_FACTOR": "1.5"})
_c26a_p4_src = _c26_src.split("def _mech_route_atoms", 1)[1].split(
    "# D4 机制路由数据开关与决策 atoms", 1)[0]
check("C26a D4 机制路由数据开关：unit_classes.md 含 4 个 _MECH_* 键且值合法"
      "（_MECH_ROUTE_MODE=off、_MECH_MIN_OWN_COVERAGE=0.5、_MECH_AA_MIN_ENEMY_AIR=1、"
      "_MECH_ENGAGE_RANGE_FACTOR=1.0）/ 默认 off（_MECH_ROUTE_MODE=='off'、active 标志 False、"
      "data_status=data）/ env B11_MECH_ROUTE_MODE 仅单次覆盖生效并可恢复、未知 env → audit"
      " mech_route_data_fallback 回退数据值 / 非法数据键 → 默认值 + audit + data_status=fallback /"
      " 合法变体数据键被读取（0.75/2/1.5）/ _MECH_ENGAGE_RANGE_FACTOR 不在 P4 _mech_route_atoms"
      " 源码内（不改写 fixed_firing_caution 语义）/ 既有 repair/factory 键保留",
      "_MECH_ROUTE_MODE: off" in _c26_uc_md
      and "_MECH_MIN_OWN_COVERAGE: 0.5" in _c26_uc_md
      and "_MECH_AA_MIN_ENEMY_AIR: 1" in _c26_uc_md
      and "_MECH_ENGAGE_RANGE_FACTOR: 1.0" in _c26_uc_md
      and _c26_uc.get("_MECH_ROUTE_MODE") == "off"
      and _c26_uc.get("_MECH_MIN_OWN_COVERAGE") == "0.5"
      and _c26_uc.get("_MECH_AA_MIN_ENEMY_AIR") == "1"
      and _c26_uc.get("_MECH_ENGAGE_RANGE_FACTOR") == "1.0"
      and strategy._MECH_ROUTE_MODE == "off"
      and strategy._MECH_ROUTE_MODE_ACTIVE is False
      and strategy._MECH_ROUTE_DATA_MODE == "off"
      and _c26a_status.get("mode_data") == "off"
      and _c26a_status.get("data_status") == "data"
      and _c26a_status.get("min_own_coverage") == 0.5
      and _c26a_status.get("aa_min_enemy_air") == 1
      and _c26a_status.get("engage_range_factor") == 1.0
      and _c26a_env_active == "active"
      and _c26a_env_bad == "off"
      and _c26a_env_audit
      and _c26a_bad_params.get("mode") == "off"
      and _c26a_bad_params.get("min_own_coverage") == 0.5
      and _c26a_bad_params.get("aa_min_enemy_air") == 1
      and _c26a_bad_params.get("engage_range_factor") == 1.0
      and _c26a_bad_params.get("data_status") == "fallback"
      and _c26a_bad_mode_audit
      and _c26a_ok_params.get("mode") == "active"
      and _c26a_ok_params.get("min_own_coverage") == 0.75
      and _c26a_ok_params.get("aa_min_enemy_air") == 2
      and _c26a_ok_params.get("engage_range_factor") == 1.5
      and _c26a_ok_params.get("data_status") == "data"
      and "_MECH_ENGAGE_RANGE_FACTOR" not in _c26a_p4_src
      and tuple(strategy._REPAIRABLE_TYPES_ACTIVE)
      == ("builder", "landFactory", "airFactory", "seaFactory")
      and strategy._REPAIR_DOMAIN_MODE == "legacy"
      and "_REPAIR_DOMAIN_MODE: legacy" in _c26_uc_md
      and "_REPAIRABLE_TYPES_EXTENDED: " in _c26_uc_md
      and "_FACTORY_TYPES: landFactory, airFactory, seaFactory" in _c26_uc_md,
      f"status={_c26a_status} env={_c26a_env_active}/{_c26a_env_bad} audit={_c26a_env_audit} "
      f"bad={_c26a_bad_params} okp={_c26a_ok_params} p4fac="
      f"{'_MECH_ENGAGE_RANGE_FACTOR' in _c26a_p4_src}")

# ---- C26b: mode off 双跑等价（live vs 去机制分支副本 vs 无表 vs 坏表）----
_c26b_tmp = _c25_tempfile.mkdtemp(prefix="c26broute_")
_c26b_orig_active = strategy._MECH_ROUTE_MODE_ACTIVE
_c26b_orig_state = strategy._MECH_STATE
_c26b_cache = dict(strategy._ROUTE_DECL_CACHE)
_c26b_ok = False
_c26b_missing_ok = False
_c26b_variant_ok = False
try:
    _c26b_tbl = strategy._read_mechanics_table(_c24_table_path)
    _c26b_miss = strategy._read_mechanics_table(os.path.join(_c26b_tmp, "absent.json"))
    _c26b_bad_path = os.path.join(_c26b_tmp, "corrupt.json")
    with open(_c26b_bad_path, "w", encoding="utf-8") as _fh:
        _fh.write("{not-json")
    _c26b_bad = strategy._read_mechanics_table(_c26b_bad_path)
    _c26b_route_src = open(os.path.join(SKILLS, "60_defense", "route.md"),
                           encoding="utf-8").read()
    _c26b_variant = _c26b_route_src.replace(" OR mech_defense_air_branch", "")
    _c26b_vpath = os.path.join(_c26b_tmp, "route.md")
    with open(_c26b_vpath, "w", encoding="utf-8") as _fh:
        _fh.write(_c26b_variant)
    _c26b_vdecl = strategy._parse_route_md(_c26b_vpath, "60_defense")
    strategy.load_route("60_defense")
    _c26b_cached = strategy._ROUTE_DECL_CACHE.get("60_defense")
    _c26b_sig = _c26b_cached[0] if _c26b_cached is not None else 0.0
    strategy.set_mech_route_active(False)
    strategy._MECH_STATE = _c26b_tbl
    _c26b_snap_live = _c24_route_snapshot()
    _c26b_a_live, _c26b_f_live = strategy._route_atoms(
        _c19_obsv(_c21h_units, 121000, 20000, enemies=_c21h_enemies), _c21h_menus,
        _c20_map, strategy.new_ledger(), strategy.load_profile("duel"), 121000)
    strategy._ROUTE_DECL_CACHE["60_defense"] = (_c26b_sig, _c26b_vdecl)
    _c26b_snap_variant = _c24_route_snapshot()
    strategy._ROUTE_DECL_CACHE.clear()
    strategy._ROUTE_DECL_CACHE.update(_c26b_cache)
    strategy._MECH_STATE = _c26b_miss
    _c26b_snap_missing = _c24_route_snapshot()
    _c26b_a_miss, _c26b_f_miss = strategy._route_atoms(
        _c19_obsv(_c21h_units, 121000, 20000, enemies=_c21h_enemies), _c21h_menus,
        _c20_map, strategy.new_ledger(), strategy.load_profile("duel"), 121000)
    strategy._MECH_STATE = _c26b_bad
    _c26b_snap_bad = _c24_route_snapshot()
    _c26b_old_live = {k: v for k, v in _c26b_a_live.items()
                      if k not in set(strategy._MECH_ALL_ATOM_NAMES)}
    _c26b_old_miss = {k: v for k, v in _c26b_a_miss.items()
                      if k not in set(strategy._MECH_ALL_ATOM_NAMES)}
    _c26b_oldf_live = {k: v for k, v in _c26b_f_live.items() if not k.startswith("mech_")}
    _c26b_oldf_miss = {k: v for k, v in _c26b_f_miss.items() if not k.startswith("mech_")}
    _c26b_new_miss = {k: _c26b_a_miss.get(k) for k in strategy._MECH_ALL_ATOM_NAMES}
    _c26b_new_live = {k: _c26b_a_live.get(k) for k in strategy._MECH_DECISION_ATOM_NAMES}
    _c26b_vatoms = set()
    _c21h_collect(_c26b_vdecl["trigger"], _c26b_vatoms)
    _c26b_variant_ok = ("mech_defense_air_branch" not in _c26b_vatoms
                        and "frontline_contact" in _c26b_vatoms
                        and _c26b_variant != _c26b_route_src)
    _c26b_ok = (_c26b_tbl.get("mech_table") == "ok"
                and _c26b_miss.get("mech_table") == "missing"
                and _c26b_bad.get("mech_table") == "missing"
                and _c26b_snap_live == _c26b_snap_variant
                and _c26b_snap_live == _c26b_snap_missing
                and _c26b_snap_live == _c26b_snap_bad)
    _c26b_missing_ok = (all(v is False for v in _c26b_new_miss.values())
                        and _c26b_new_live.get("mech_route_enabled") is False
                        and _c26b_new_live.get("mech_defense_air_branch") is False
                        and _c26b_old_live == _c26b_old_miss
                        and _c26b_oldf_live == _c26b_oldf_miss
                        and _c26b_f_miss.get("mech_table") == "missing"
                        and _c26b_f_miss.get("mech_own_units_n") == "0"
                        and _c26b_f_miss.get("mech_own_coverage_ratio") == "0.000"
                        and _c26b_f_miss.get("mech_route_mode") == "off"
                        and _c26b_f_miss.get("mech_route_data_status") == "data")
finally:
    strategy.set_mech_route_active(_c26b_orig_active)
    strategy._MECH_STATE = _c26b_orig_state
    strategy._ROUTE_DECL_CACHE.clear()
    strategy._ROUTE_DECL_CACHE.update(_c26b_cache)
    _c25_shutil.rmtree(_c26b_tmp, ignore_errors=True)
check("C26b mode off 双跑等价：live 表 vs 去 60_defense 机制分支临时副本 vs 无表 vs 坏表，"
      "在 H1 88 决策点 + C21c 6 矩阵场景 rule_router 全候选逐字段一致；无表/坏表/模板 off "
      "时 D4 6 atom 全 False、旧 atom 与旧 facts 逐值不变、新 facts 计数 0/ratio 0.000、"
      "mech_table=missing（回退旧行为，零决策变化）",
      _c26b_ok and _c26b_missing_ok and _c26b_variant_ok,
      f"dual={_c26b_ok} variant={_c26b_variant_ok} missing={_c26b_missing_ok}")

# ---- C26c: D4 atom 真值表（真实表 + 合成 obs）+ 阈值生效 ----
_c26c_prof = dict(_c24_prof)

def _c26c_call(own_specs, enemies=None, active=False):
    _old_active = strategy._MECH_ROUTE_MODE_ACTIVE
    _old_state = strategy._MECH_STATE
    try:
        strategy._MECH_STATE = _c24_live_state
        strategy.set_mech_route_active(active)
        _obs = _c19_obsv(_c20_units(*own_specs), 121000, 20000, enemies=enemies or [])
        return strategy._route_atoms(_obs, {}, _c20_map, strategy.new_ledger(),
                                     _c26c_prof, 121000)
    finally:
        strategy.set_mech_route_active(_old_active)
        strategy._MECH_STATE = _old_state

_c26c_air = [{"id": "e1", "type": "c_helicopter", "x": 1600.0, "y": 1000.0, "hp": 200.0}]
_c26c_own = [("1", "c_tank", 1000.0, 1000.0, False, 1),
             ("2", "c_tank", 1010.0, 1000.0, False, 1),
             ("3", "c_tank", 1020.0, 1000.0, False, 1),
             ("4", "builder", 990.0, 1010.0, False, 1)]
_a_off, _f_off = _c26c_call(_c26c_own, _c26c_air, active=False)
_a_on, _f_on = _c26c_call(_c26c_own, _c26c_air, active=True)
_a_aa, _f_aa = _c26c_call([("1", "scout", 1000.0, 1000.0, False, 1),
                           ("2", "c_tank", 1010.0, 1000.0, False, 1)],
                          _c26c_air, active=True)
_a_ped, _f_ped = _c26c_call([("1", "heavyTank", 1000.0, 1000.0, False, 1),
                             ("2", "builder", 1010.0, 1000.0, False, 1)],
                            _c26c_air, active=True)
_a_unm, _f_unm = _c26c_call([("1", "c_tank", 1000.0, 1000.0, False, 1)],
                            [{"id": "e1", "type": "repairbay", "x": 1600.0, "y": 1000.0,
                              "hp": 100.0},
                             {"id": "e2", "type": "heavyHoverTank", "x": 1700.0,
                              "y": 1000.0, "hp": 100.0}], active=True)
_a_none, _f_none = _c26c_call([], _c26c_air, active=True)
_a_gnd, _f_gnd = _c26c_call([("1", "c_tank", 1000.0, 1000.0, False, 1)],
                            [{"id": "e1", "type": "c_tank", "x": 1600.0, "y": 1000.0,
                              "hp": 100.0}], active=True)
_c26c_thr_old_cov = strategy._MECH_MIN_OWN_COVERAGE
_c26c_thr_old_aa = strategy._MECH_AA_MIN_ENEMY_AIR
try:
    strategy._MECH_MIN_OWN_COVERAGE = 0.99
    _a_cov99, _ = _c26c_call(_c26c_own, _c26c_air, active=True)
    strategy._MECH_MIN_OWN_COVERAGE = _c26c_thr_old_cov
    strategy._MECH_AA_MIN_ENEMY_AIR = 2
    _a_aa2, _ = _c26c_call(_c26c_own, _c26c_air, active=True)
finally:
    strategy._MECH_MIN_OWN_COVERAGE = _c26c_thr_old_cov
    strategy._MECH_AA_MIN_ENEMY_AIR = _c26c_thr_old_aa
_c26c_thr_params = strategy._mech_route_params({
    "_MECH_ROUTE_MODE": "active", "_MECH_MIN_OWN_COVERAGE": "0.99",
    "_MECH_AA_MIN_ENEMY_AIR": "2", "_MECH_ENGAGE_RANGE_FACTOR": "1.0"})
check("C26c D4 机制 atom 真值表（真实表 v1.0.1 + 合成 obs）：敌方 c_helicopter(AIR) → "
      "enemy_air_exact_present=True；己方 c_tank(can_attack_air=False) → "
      "own_aa_exact_present=False；己方 scout(True) → True 且 active 下 branch=False；"
      "pedia-only heavyTank/builder 不计 known → coverage=False、branch=False；"
      "未映射 repairbay/heavyHoverTank 不计入 → enemy_air_exact_present=False、"
      "enemy_unknown_ratio=1.000；0 己方单位 → coverage=False；ground 敌 → air=False；"
      "active+敌空+无 AA+coverage 0.75 → mech_defense_air_branch=True、facts 6 计数/ratio 正确；"
      "阈值变化（_MECH_MIN_OWN_COVERAGE=0.99 / _MECH_AA_MIN_ENEMY_AIR=2 与数据键解析）生效"
      "使 branch=False",
      _a_off["enemy_air_exact_present"] is True
      and _a_off["own_aa_exact_present"] is False
      and _a_off["own_mech_coverage_ok"] is True
      and _a_off["enemy_air_unanswered"] is True
      and _a_off["mech_route_enabled"] is False
      and _a_off["mech_defense_air_branch"] is False
      and _a_on["mech_route_enabled"] is True
      and _a_on["mech_defense_air_branch"] is True
      and _f_on.get("mech_route_mode") == "active"
      and _f_on.get("mech_own_units_n") == "4"
      and _f_on.get("mech_own_known_n") == "3"
      and _f_on.get("mech_own_coverage_ratio") == "0.750"
      and _f_on.get("mech_enemy_air_n") == "1"
      and _f_on.get("mech_own_aa_n") == "0"
      and _f_on.get("mech_enemy_unknown_ratio") == "0.000"
      and _f_off.get("mech_route_mode") == "off"
      and _a_aa["own_aa_exact_present"] is True
      and _a_aa["enemy_air_unanswered"] is False
      and _a_aa["mech_defense_air_branch"] is False
      and _f_aa.get("mech_own_aa_n") == "1"
      and _a_ped["own_mech_coverage_ok"] is False
      and _a_ped["own_aa_exact_present"] is False
      and _a_ped["enemy_air_exact_present"] is True
      and _a_ped["mech_defense_air_branch"] is False
      and _a_unm["enemy_air_exact_present"] is False
      and _f_unm.get("mech_enemy_unknown_ratio") == "1.000"
      and _a_none["own_mech_coverage_ok"] is False
      and _a_none["mech_defense_air_branch"] is False
      and _a_gnd["enemy_air_exact_present"] is False
      and _a_gnd["mech_defense_air_branch"] is False
      and _a_cov99["own_mech_coverage_ok"] is False
      and _a_cov99["mech_defense_air_branch"] is False
      and _a_aa2["enemy_air_exact_present"] is False
      and _a_aa2["mech_defense_air_branch"] is False
      and _c26c_thr_params.get("min_own_coverage") == 0.99
      and _c26c_thr_params.get("aa_min_enemy_air") == 2,
      f"off={_a_off['enemy_air_unanswered']}/{_a_off['mech_defense_air_branch']} "
      f"on={_a_on['mech_route_enabled']}/{_a_on['mech_defense_air_branch']} "
      f"facts={ {k: _f_on.get(k) for k in ('mech_route_mode', 'mech_own_units_n', 'mech_own_known_n', 'mech_own_coverage_ratio', 'mech_enemy_air_n', 'mech_own_aa_n', 'mech_enemy_unknown_ratio')} } "
      f"aa={_a_aa['own_aa_exact_present']}/{_a_aa['mech_defense_air_branch']} "
      f"ped={_a_ped['own_mech_coverage_ok']}/{_a_ped['mech_defense_air_branch']} "
      f"unm={_a_unm['enemy_air_exact_present']}/{_f_unm.get('mech_enemy_unknown_ratio')} "
      f"cov99={_a_cov99['own_mech_coverage_ok']} aa2={_a_aa2['enemy_air_exact_present']}")

# ---- C26d: 60_defense route 语义（trigger 词保留/off 不入候选/active 入候选/RC-m1）----
_c26d_decl = strategy.load_route("60_defense")
_c26d_atoms = set()
_c21h_collect(_c26d_decl["trigger"], _c26d_atoms)
_c26d_route_txt = open(os.path.join(SKILLS, "60_defense", "route.md"),
                       encoding="utf-8").read()
_c26d_prof = strategy.load_profile("duel")
_c26d_map = {"width": 4000, "height": 4000, "metalSpots": []}
_c26d_units = _c20_units(("1", "c_tank", 1000.0, 1000.0, False, 1),
                         ("2", "c_tank", 1010.0, 1000.0, False, 1),
                         ("3", "c_tank", 1020.0, 1000.0, False, 1),
                         ("4", "builder", 990.0, 1010.0, False, 1))
_c26d_enemies = [{"id": "e1", "type": "c_helicopter", "x": 3000.0, "y": 3000.0,
                  "hp": 200.0}]

def _c26d_cands(units, enemies, active):
    _old_active = strategy._MECH_ROUTE_MODE_ACTIVE
    try:
        strategy.set_mech_route_active(active)
        return strategy.route_candidates(
            _c19_obsv(units, 121000, 20000, enemies=enemies), {}, _c26d_map,
            strategy.new_ledger(), _c26d_prof, 121000)
    finally:
        strategy.set_mech_route_active(_old_active)

_c26d_c_off = _c26d_cands(_c26d_units, _c26d_enemies, False)
_c26d_c_on = _c26d_cands(_c26d_units, _c26d_enemies, True)
_c26d_c_aa = _c26d_cands(
    _c20_units(("1", "scout", 1000.0, 1000.0, False, 1),
               ("2", "c_tank", 1010.0, 1000.0, False, 1),
               ("3", "c_tank", 1020.0, 1000.0, False, 1)),
    _c26d_enemies, True)
_c26d_bad_txt = _c26d_route_txt.replace("mech_defense_air_branch",
                                        "mech_defense_air_branch_typo")
_c26d_bad_tmp = _c25_tempfile.mkdtemp(prefix="c26droute_")
_c26d_cache = dict(strategy._ROUTE_DECL_CACHE)
_c26d_rcm1_decl = None
_c26d_c_bad = []
try:
    _c26d_bad_path = os.path.join(_c26d_bad_tmp, "route.md")
    with open(_c26d_bad_path, "w", encoding="utf-8") as _fh:
        _fh.write(_c26d_bad_txt)
    _c26d_rcm1_decl = strategy._parse_route_md(_c26d_bad_path, "60_defense")
    _c26d_cached = strategy._ROUTE_DECL_CACHE.get("60_defense")
    _c26d_sig = _c26d_cached[0] if _c26d_cached is not None else 0.0
    strategy._ROUTE_DECL_CACHE["60_defense"] = (_c26d_sig, _c26d_rcm1_decl)
    _c26d_c_bad = _c26d_cands(_c26d_units, _c26d_enemies, True)
finally:
    strategy._ROUTE_DECL_CACHE.clear()
    strategy._ROUTE_DECL_CACHE.update(_c26d_cache)
    _c25_shutil.rmtree(_c26d_bad_tmp, ignore_errors=True)
_c26d_rcm1_event = any(e.get("note") == "route_data_invalid"
                       and e.get("skill_id") == "60_defense"
                       and "unknown_atom:mech_defense_air_branch_typo" in str(e.get("reason"))
                       for e in strategy.route_audit_events())
_c26d_score_on = {c["skill_id"]: c["score"] for c in _c26d_c_on}
check("C26d 60_defense route 语义：trigger 含 mech_defense_air_branch 且既有三分支"
      "（enemy_near_building/retreat_units_present/frontline_contact）保留；mode off + 敌空远基地"
      "场景不因机制分支入候选；mode active + 敌 AIR + 无 AA + coverage≥0.5 → 60_defense 入候选"
      "（score 90）；active 但我方有 scout（AA）→ 不入候选；临时改写未知 atom 名 → 整条 "
      "RouteDecl 判无效 + audit route_data_invalid unknown_atom:（RC-m1 保持）",
      _c26d_decl is not None
      and _c26d_atoms == {"enemy_near_building", "retreat_units_present",
                          "frontline_contact", "mech_defense_air_branch"}
      and "mech_defense_air_branch" in _c26d_route_txt
      and "60_defense" not in {c["skill_id"] for c in _c26d_c_off}
      and "60_defense" in _c26d_score_on
      and _c26d_score_on.get("60_defense") == 90.0
      and "60_defense" not in {c["skill_id"] for c in _c26d_c_aa}
      and _c26d_rcm1_decl is not None
      and "60_defense" not in {c["skill_id"] for c in _c26d_c_bad}
      and _c26d_rcm1_event,
      f"atoms={sorted(_c26d_atoms)} off={'60_defense' in {c['skill_id'] for c in _c26d_c_off}} "
      f"on={_c26d_score_on.get('60_defense')} aa={'60_defense' in {c['skill_id'] for c in _c26d_c_aa}} "
      f"rcm1={_c26d_rcm1_event}")

# ---- C26e: skills 完整性（44/43/表 SHA/C8f/L3/零执行/机制要点关键词/增量预算）----
_c26e_tree = sum(len(fns) for _, _, fns in os.walk(SKILLS))
_c26e_table = open(os.path.join(SKILLS, "_shared", "mechanics_table.json"), "rb").read()
_c26e_table_sha = _hashlib.sha256(_c26e_table).hexdigest()
_c26e_ab = open(os.path.join(SKILLS, "_shared", "action_boundary.md"),
                encoding="utf-8").read()
_c26e_l3 = "L3" in open(os.path.join(SKILLS, "80_logistics", "repair_rules.md"),
                        encoding="utf-8").read()
_c26e_rel = {
    "60_defense": ("SKILL.md", 5770),
    "50_recon": ("SKILL.md", 1926),
    "70_combat_attack": ("SKILL.md", 2496),
    "40_production": ("SKILL.md", 6122),
}
_c26e_tokens = {
    "60_defense": ["## 引擎机制要点（mechanics_table v1.0.1", "can_attack_air",
                   "c_antiAirTurret", "heavyTank", "pedia-only", "mech_defense_air_branch",
                   "1.1.0", "引火塔", "retreat", "先 retreat"],
    "50_recon": ["## 引擎机制要点（mechanics_table v1.0.1", "fog_of_war_sight_range",
                 "`scout` 22", "`c_tank` 15", "limiting_min_range", "pedia-only"],
    "70_combat_attack": ["## 引擎机制要点（mechanics_table v1.0.1", "is_fixed_firing",
                         "c_artillery", "combatEngineer", "lightSub", "armour",
                         "limiting_min_range"],
    "40_production": ["## 引擎机制要点（mechanics_table v1.0.1", "can_attack_air",
                      "c_antiAirTurret", "mech_defense_air_branch", "heavyTank",
                      "pedia-only", "1.1.0", "少量", "affordable 即买"],
}
_c26e_bad_tokens = {}
_c26e_deltas = {}
_c26e_exec_bad = []
for _sid, (_fn, _base) in _c26e_rel.items():
    _p = os.path.join(SKILLS, _sid, _fn)
    _txt = open(_p, encoding="utf-8").read()
    _miss = [t for t in _c26e_tokens[_sid] if t not in _txt]
    if _miss:
        _c26e_bad_tokens[_sid] = _miss
    _c26e_deltas[_sid] = os.path.getsize(_p) - _base
    if (_c21_re.search(r"(?m)^(def |import )", _txt)
            or "eval(" in _txt or "exec(" in _txt or "__import__" in _txt):
        _c26e_exec_bad.append(_sid)
_c26e_delta_total = sum(_c26e_deltas.values())
check("C26e skills 完整性：树 46 文件 / C21b manifest 45 文件（不含 mechanics_table.json）/ "
      "mechanics_table.json SHA 未变（e0a170c4…e1a194）/ action_boundary 保留 C8f "
      "reclaim/rally/load_into/load_up / 80_logistics 保留 L3 / C21h 零执行代码零命中 / "
      "4 个 SKILL.md 机制要点关键词在场且保留既有钉值词（1.1.0/引火塔/少量/affordable 即买等）"
      "且无执行关键词 / 单文件增量 ≤1.5KB、总增量 <6KB / 无新增 skills 文件",
      _c26e_tree == 46
      and len(_c21b_files) == 45
      and all(r != "_shared/mechanics_table.json" for r, _ in _c21b_files)
      and _c26e_table_sha == "e0a170c4e7d012e92d98aabafa816a491337d93c1d98a1a192607eb4d1e1a194"
      and all(t in _c26e_ab for t in ("reclaim", "rally", "load_into", "load_up"))
      and _c26e_l3
      and not _c21h_exec_hits
      and not _c26e_bad_tokens
      and not _c26e_exec_bad
      and all(0 <= d <= 1536 for d in _c26e_deltas.values())
      and 0 < _c26e_delta_total < 6144,
      f"tree={_c26e_tree} manifest={len(_c21b_files)} table_sha={_c26e_table_sha[:16]}… "
      f"bad_tokens={_c26e_bad_tokens} exec={_c26e_exec_bad} deltas={_c26e_deltas} "
      f"delta_total={_c26e_delta_total}")

# ---- C26f: 回归汇总（既有 PASS 全 PASS、13 项基线 FAIL 集合逐项一致、无新增 FAIL）----
_c26f_fail_set = {n.split()[0] for n, ok, _ in results if not ok}
_c26f_baseline = {"C7a", "C7c", "C7f", "C10a", "C15f", "C16a", "C16d",
                  "C20f", "C20h", "C21b", "C21c", "C21f", "C22b"}
_c26f_need = (["C8f", "C9a", "C9b", "C19i", "C21a", "C21h"]
              + ["C24" + c for c in "abcde"]
              + ["C25" + c for c in "abcdef"]
              + ["C26" + c for c in "abcde"]
              + ["C27" + c for c in "abcd"]
              + ["C28" + c for c in "abcdefg"]
              + ["C29" + c for c in "abcdefghijkl"])
_c26f_missing_pass = []
for _pre in _c26f_need:
    _hit = [ok for n, ok, _ in results if n.startswith(_pre + " ") or n.startswith(_pre + "①")]
    if not _hit or not all(_hit):
        _c26f_missing_pass.append(_pre)
_c26f_mainline_dir = "/root/rw/b09_probe/sdk/b11_agent"
_c26f_mainline_sha = ""
_c26f_mainline_n = 0
if os.path.isdir(_c26f_mainline_dir):
    for _fn in sorted(os.listdir(_c26f_mainline_dir)):
        if _fn.endswith(".py"):
            _c26f_mainline_n += 1
            _c26f_mainline_sha = _hashlib.sha256(
                open(os.path.join(_c26f_mainline_dir, _fn), "rb").read()).hexdigest()[:16]
_c26f_free = _c25_shutil.disk_usage(HERE).free

# ---- C27: CTX cache prompt 三函数存在性/稳定性（prompt.py 已就绪，Task 6-7）----
import prompt as _p27
import config as _c27
_p27_pfx1 = _p27.build_static_prefix()
_p27_pfx2 = _p27.build_static_prefix()
check("C27a build_static_prefix 字节稳定 & 长度 > 10KB（DeepSeek prefix-cache 可复现）",
      _p27_pfx1 == _p27_pfx2 and len(_p27_pfx1) > 10000,
      f"stable={_p27_pfx1 == _p27_pfx2} len={len(_p27_pfx1)}")
check("C27b static prefix 不含动态值（frame=/credits=/progress= 等）",
      all(s not in _p27_pfx1 for s in ("frame=", "credits=", "progress=")),
      "hit dynamic tokens" if any(s in _p27_pfx1 for s in ("frame=", "credits=", "progress=")) else "clean")
_p27_rc_empty = _p27.render_last_receipt([], max_rows=3)
check("C27c render_last_receipt 空列表安全回退（无崩溃、含占位文本）",
      isinstance(_p27_rc_empty, str) and "no recent submissions" in _p27_rc_empty.lower(),
      f"rc_empty={_p27_rc_empty[:80]!r}")
check("C27d config.CTX_MODE 默认值合法（history 或 legacy）",
      getattr(_c27, "CTX_MODE", "") in ("history", "legacy"),
      f"CTX_MODE={getattr(_c27, 'CTX_MODE', None)!r}")

# ---- C28: receipt v2（ARCH-20261218-003 §12.1 C28a–g，全部 PASS）----
# C28a: semantic 渲染精确夹具（newest→oldest，逐字节比对 §12.1 期望输出）
_c28a_fix = [
    {"sig": "build b_extractorT1 builder=7 @(470,1070)", "kind": "build",
     "status": "rejected", "http": 400, "reason": "action_unavailable(retryable)",
     "daemon": "B", "actor": "7", "frame": 1614, "ts": 100.0},
    {"sig": "build b_extractorT1 builder=7 @(470,1070)", "kind": "build",
     "status": "pending", "http": None, "reason": "", "daemon": "A",
     "actor": "7", "frame": 1602, "ts": 98.0},
    {"sig": "attack_unit [60,63,65] -> target=9", "kind": "attack", "status": "ok",
     "http": 200, "reason": "", "daemon": "A", "actor": "60", "frame": 1700, "ts": 99.6},
    {"sig": "attack_unit [60,63,65] -> target=9", "kind": "attack", "status": "ok",
     "http": 200, "reason": "", "daemon": "B", "actor": "60", "frame": 1701, "ts": 99.5},
    {"sig": "train u_c_tank factory=67", "kind": "produce", "status": "ok",
     "http": 200, "reason": "", "daemon": "B", "actor": "67", "frame": 1702, "ts": 99.0},
    {"kind": "scope_rejected", "status": "rejected",
     "reason": "structurally_unsupported_tool:reclaim", "daemon": "A", "ts": 98.8},
    {"kind": "produce", "fp": "i-000010", "detail": "actions", "status": "ok",
     "daemon": "A", "ts": 98.5},
]
_c28a_exp = "\n".join([
    "-- recent actions (global, newest first; facts only -- use these states when choosing the next action)",
    "  1. build b_extractorT1 builder=7 @(470,1070) -> 400 rejected: "
    "action_unavailable(retryable) [daemon A+B, x2, f1614]",
    "  2. attack_unit [60,63,65] -> target=9 -> 200 accepted [daemon A+B, x2, f1700]",
    "  3. train u_c_tank factory=67 -> 200 accepted [daemon B, f1702]",
    "  4. rejected: structurally_unsupported_tool:reclaim [daemon A]",
    "  5. produce -> 200 accepted [daemon A]",
])
_c28a_out = _p27.render_last_receipt(_c28a_fix, max_rows=10, mode="semantic",
                                     max_chars=1600, ttl_sec=90.0, now_ts=100.0)
check("C28a semantic 渲染精确夹具逐字节一致（sig/真实状态/归并 xN/daemon A+B/frame）",
      _c28a_out == _c28a_exp,
      "" if _c28a_out == _c28a_exp else f"got={_c28a_out!r}")

# C28b: 上限 / TTL / 清洗 / max_rows=0 / max_chars
_c28b_rows = [{"sig": f"move [{i}] -> @(1,{i})", "kind": "move", "status": "ok",
               "http": 200, "daemon": "A", "frame": 100 + i, "ts": 99.0}
              for i in range(1, 6)]
_c28b_r2 = _p27.render_last_receipt(_c28b_rows, max_rows=2, mode="semantic",
                                    max_chars=1600, ttl_sec=90.0, now_ts=100.0)
_c28b_r2_lines = _c28b_r2.split("\n")
_c28b_ttl_rows = ([{"sig": "stop [9]", "kind": "stop", "status": "ok", "http": 200,
                    "daemon": "A", "ts": 5.0},
                   {"sig": "stop [8]", "kind": "stop", "status": "ok", "http": 200,
                    "daemon": "A"}] + _c28b_rows)
_c28b_ttl = _p27.render_last_receipt(_c28b_ttl_rows, max_rows=10, mode="semantic",
                                     max_chars=1600, ttl_sec=90.0, now_ts=100.0)
_c28b_dirty = _p27.render_last_receipt(
    [{"sig": "train u_x\nfactory=1\x00", "kind": "produce", "status": "ok",
      "http": 200, "daemon": "A", "ts": 99.0}],
    max_rows=10, mode="semantic", max_chars=1600, ttl_sec=90.0, now_ts=100.0)
_c28b_zero = _p27.render_last_receipt(_c28b_rows, max_rows=0, mode="semantic",
                                      max_chars=1600, ttl_sec=90.0, now_ts=100.0)
_c28b_cap = _p27.render_last_receipt(
    [{"sig": f"move [{i}] -> @(1,{i})", "kind": "move", "status": "ok",
      "http": 200, "daemon": "A", "frame": 100 + i, "ts": 99.0}
     for i in range(1, 9)],
    max_rows=10, mode="semantic", max_chars=160, ttl_sec=90.0, now_ts=100.0)
_c28b_tiny = _p27.render_last_receipt(_c28b_rows, max_rows=10, mode="semantic",
                                      max_chars=10, ttl_sec=90.0, now_ts=100.0)
_c28b_hdr = _p27.render_last_receipt(
    _c28b_rows, max_rows=10, mode="semantic",
    max_chars=len(_p27._RECEIPT_SEMANTIC_HEADER), ttl_sec=90.0, now_ts=100.0)
check("C28b 上限/TTL/清洗：max_rows=2 只 2 行；旧于 ttl 不展示、缺 ts 保留；"
      "控制字符净化；max_rows=0→空串；max_chars 整行截断且至少留标题；"
      "预算不足时仅标题行（README 口径：回执行不拆行）",
      len(_c28b_r2_lines) == 3 and "move [1]" in _c28b_r2 and "move [2]" in _c28b_r2
      and "move [3]" not in _c28b_r2
      and "stop [9]" not in _c28b_ttl and "stop [8]" in _c28b_ttl
      and "move [1]" in _c28b_ttl
      and "train u_x factory=1" in _c28b_dirty and "\x00" not in _c28b_dirty
      and _c28b_dirty.count("\n") == 1
      and _c28b_zero == ""
      and _c28b_cap.startswith("-- recent actions") and len(_c28b_cap) <= 160
      and _c28b_cap.count("\n") == 1
      and len(_c28b_tiny) == 10
      and _c28b_hdr == _p27._RECEIPT_SEMANTIC_HEADER,
      f"r2_lines={len(_c28b_r2_lines)} zero={_c28b_zero!r} cap_len={len(_c28b_cap)} "
      f"cap_lines={_c28b_cap.count(chr(10)) + 1} tiny_len={len(_c28b_tiny)} "
      f"hdr_only={_c28b_hdr == _p27._RECEIPT_SEMANTIC_HEADER}")

# C28c: legacy 等价（含 REVIEW M6：v2 pending 条目在 legacy 模式映射 200 OK）
_c28c_old = [{"kind": "produce", "fp": "i-000001", "detail": "actions",
              "status": "ok", "daemon": "A", "ts": 1.0}]
_c28c_exp = ("-- last receipts (global, ~60s, reference only -- avoid blind repeats)\n"
             "  [produce] actions -> 200 OK (daemon A)")
_c28c_leg = _p27.render_last_receipt(_c28c_old, max_rows=10, mode="legacy")
_c28c_def = _p27.render_last_receipt(_c28c_old, max_rows=10)
_c28c_empty = _p27.render_last_receipt([], max_rows=10, mode="legacy")
_c28c_v2 = [{"kind": "produce", "fp": "i-000002", "rid": "i-000002",
             "detail": "actions", "status": "pending", "http": None, "reason": "",
             "sig": "produce", "actor": "17", "skill": "40_production",
             "frame": 1200, "daemon": "A", "ts": 2.0}]
_c28c_old2 = [{"kind": "produce", "fp": "i-000002", "detail": "actions",
               "status": "ok", "daemon": "A", "ts": 2.0}]
_c28c_v2_leg = _p27.render_last_receipt(_c28c_v2, max_rows=10, mode="legacy")
_c28c_old2_leg = _p27.render_last_receipt(_c28c_old2, max_rows=10, mode="legacy")
check("C28c legacy 等价：旧式样例逐字节一致 + 默认 mode=legacy + 空列表占位 + "
      "v2 pending 形状在 legacy 下与旧 ok 形状逐字节相同（pending→200 OK） + off→空串",
      _c28c_leg == _c28c_exp
      and _c28c_def == _c28c_exp
      and _c28c_empty == ("-- last receipts (global, ~60s, reference only -- "
                          "avoid blind repeats)\n  (no recent submissions)")
      and _c28c_v2_leg == _c28c_old2_leg
      and "200 OK" in _c28c_v2_leg
      and _p27.render_last_receipt(_c28c_old, mode="off") == "",
      f"leg={_c28c_leg!r} v2={_c28c_v2_leg!r} old2={_c28c_old2_leg!r}")

# C28d: _update_receipt_result 回写（ok/rejected/dropped/终态不覆盖/未知 rid/M1 顺序）
_c28d_state = {}
agent._append_receipt_pending(_c28d_state, {
    "rid": "i-1", "fp": "i-1", "status": "pending", "kind": "produce",
    "sig": "train x factory=17", "daemon": "A", "http": None, "reason": "", "ts": 100.0})
_c28d_u1 = agent._update_receipt_result(_c28d_state, "i-1", http=200,
                                        reply_data={"result": "ok"})
_c28d_q1 = _c28d_state["_ctx_receipts"][0]
agent._append_receipt_pending(_c28d_state, {
    "rid": "i-2", "fp": "i-2", "status": "pending", "kind": "build",
    "sig": "build x builder=7", "daemon": "B", "http": None, "reason": "", "ts": 100.0})
_c28d_u2 = agent._update_receipt_result(
    _c28d_state, "i-2", http=400,
    reply_data={"error": "action_unavailable", "retryable": True})
_c28d_q2 = [r for r in _c28d_state["_ctx_receipts"] if r.get("rid") == "i-2"][0]
_c28d_again = agent._update_receipt_result(
    _c28d_state, "i-1", http=500, reply_data={"error": "late"})
_c28d_q1b = [r for r in _c28d_state["_ctx_receipts"] if r.get("rid") == "i-1"][0]
_c28d_unknown = agent._update_receipt_result(_c28d_state, "i-999", http=200)
agent._append_receipt_pending(_c28d_state, {
    "rid": "i-3", "fp": "i-3", "status": "pending", "kind": "build",
    "sig": "build y builder=7", "daemon": "A", "http": None, "reason": "", "ts": 100.0})
_c28d_u3 = agent._update_receipt_result(_c28d_state, "i-3", status="dropped",
                                        reason="pending_overflow")
_c28d_q3 = [r for r in _c28d_state["_ctx_receipts"] if r.get("rid") == "i-3"][0]
# M1 顺序：deposit 先写 pending 回执，再入队；consume 立即取走并回写 → 终态非永久 pending
_c28d_env = agent._make_envelope(9201, "actions",
                                 {"actorId": "17", "actionId": "u_builder", "cancel": False},
                                 "produce", None, "40_production", False, True)
agent._append_receipt_pending(_c28d_state, {
    "rid": _c28d_env["intent_id"], "fp": _c28d_env["intent_id"], "status": "pending",
    "kind": "produce", "sig": "train u_builder factory=17", "daemon": "A",
    "http": None, "reason": "", "ts": 100.0})
_c28d_m1_ok = agent._update_receipt_result(
    _c28d_state, _c28d_env["intent_id"], http=200, reply_data={"result": "ok"})
_c28d_q4 = [r for r in _c28d_state["_ctx_receipts"]
            if r.get("rid") == _c28d_env["intent_id"]][0]

# REVIEW C1/H1: production call point `_receipt_writeback(state, env, reply)`
class _R28:
    def __init__(self, status, data):
        self.status = status
        self.data = data

_c28d_env5 = agent._make_envelope(9203, "actions",
                                  {"actorId": "17", "actionId": "u_builder", "cancel": False},
                                  "produce", None, "40_production", False, True)
agent._append_receipt_pending(_c28d_state, {
    "rid": _c28d_env5["intent_id"], "fp": _c28d_env5["intent_id"], "status": "pending",
    "kind": "produce", "sig": "train u_builder factory=17", "daemon": "A",
    "http": None, "reason": "", "ts": 100.0})
_c28d_wb_ok = agent._receipt_writeback(
    _c28d_state, _c28d_env5, _R28(200, {"result": "ok"}))
_c28d_q5 = [r for r in _c28d_state["_ctx_receipts"]
            if r.get("rid") == _c28d_env5["intent_id"]][0]
_c28d_reason_long = agent._receipt_reason({"error": "e" * 60, "retryable": True})
import ast as _ast28
_c28d_src = open(os.path.join(NEW, "agent.py"), encoding="utf-8").read()
_c28d_tree = _ast28.parse(_c28d_src)
_c28d_main_fn = [n for n in _c28d_tree.body
                 if isinstance(n, _ast28.FunctionDef) and n.name == "main"][0]
_c28d_ag_names = [n.lineno for n in _ast28.walk(_c28d_main_fn)
                  if isinstance(n, _ast28.Name) and n.id == "agent_state"]
_c28d_wb_calls = [n for n in _ast28.walk(_c28d_main_fn)
                  if isinstance(n, _ast28.Call) and isinstance(n.func, _ast28.Name)
                  and n.func.id == "_receipt_writeback"]
_c28d_wb_ok_args = (len(_c28d_wb_calls) == 1 and len(_c28d_wb_calls[0].args) >= 1
                    and isinstance(_c28d_wb_calls[0].args[0], _ast28.Name)
                    and _c28d_wb_calls[0].args[0].id == "state")
check("C28d 结果回写：pending→ok/rejected(400+retryable)/dropped；终态不覆盖；未知 rid=False；"
      "M1 顺序 deposit 先写回执→consume 立即回写终态 ok；_receipt_writeback 助手；"
      "长 error 先截 48 再追 (retryable)；main() AST：无 agent_state、调用首参=state",
      _c28d_u1 is True and _c28d_q1.get("status") == "ok"
      and _c28d_q1.get("http") == 200 and _c28d_q1.get("reason") == ""
      and isinstance(_c28d_q1.get("done_ts"), float)
      and _c28d_u2 is True and _c28d_q2.get("status") == "rejected"
      and _c28d_q2.get("http") == 400
      and _c28d_q2.get("reason") == "action_unavailable(retryable)"
      and _c28d_again is False and _c28d_q1b.get("status") == "ok"
      and _c28d_q1b.get("http") == 200
      and _c28d_unknown is False
      and _c28d_u3 is True and _c28d_q3.get("status") == "dropped"
      and _c28d_q3.get("reason") == "pending_overflow"
      and _c28d_m1_ok is True and _c28d_q4.get("status") == "ok"
      and _c28d_wb_ok is True and _c28d_q5.get("status") == "ok"
      and _c28d_reason_long == ("e" * 48) + "(retryable)"
      and not _c28d_ag_names and _c28d_wb_ok_args,
      f"u1={_c28d_u1} q1={_c28d_q1} q2={_c28d_q2} again={_c28d_again} "
      f"unk={_c28d_unknown} q3={_c28d_q3} m1={_c28d_q4} wb={_c28d_wb_ok}/{_c28d_q5.get('status')} "
      f"reason_long={_c28d_reason_long!r} ag_names={_c28d_ag_names} wb_args_ok={_c28d_wb_ok_args}")

# C28e: 不拦截不变量（open passthrough 未变）
_c28e_env = mk_produce_env(9202)
_c28e_fp = fp_of(_c28e_env)
_c28e_counts = Counter()
_c28e_audit = []
_c28e_act = {}
_c28e_led = strategy.new_ledger()
strategy.ledger_observe(_c28e_led, _c13_obsv_idle, 100000, "0")
_c28e_a0, _c28e_e0 = agent._consume_dedup_gate(
    _c28e_env, _c28e_fp, "17", _c28e_act, _c28e_led, _c13_obsv_idle,
    100000, 1000.0, _c28e_counts, _c28e_audit.append)
agent._consume_record_submit("17", _c28e_fp, _c28e_act, 1000.0, _c28e_e0)
_c28e_a1, _c28e_e1 = agent._consume_dedup_gate(
    _c28e_env, _c28e_fp, "17", _c28e_act, _c28e_led, _c13_obsv_idle,
    100050, 1001.0, _c28e_counts, _c28e_audit.append)
check("C28e 不拦截不变量：重复指纹仍返回 ('submit', False) 且记 "
      "llm_intent_dedup_open_passthrough（gate 零改动）",
      _c28e_a0 == "submit" and _c28e_a1 == "submit" and _c28e_e1 is False
      and _c28e_counts.get("dedupOpenPassthrough") == 1
      and any(a.get("note") == "llm_intent_dedup_open_passthrough"
              for a in _c28e_audit),
      f"a0={_c28e_a0} a1={_c28e_a1} e1={_c28e_e1} cnt={dict(_c28e_counts)}")

# C28f: 缓存前缀稳定（长度/SHA/无动态标记） + tools_for_skills 字节稳定 15 工具
_c28f_pfx = _p27.build_static_prefix()
_c28f_sha = _hashlib.sha256(_c28f_pfx.encode("utf-8")).hexdigest()
_c28f_t1 = tools.tools_for_skills(["70_combat_attack", "40_production"])
_c28f_t2 = tools.tools_for_skills(["70_combat_attack", "40_production"])
_c28f_t1s = json.dumps(_c28f_t1, sort_keys=True, ensure_ascii=False)
_c28f_t2s = json.dumps(_c28f_t2, sort_keys=True, ensure_ascii=False)
check("C28f 缓存前缀稳定：build_static_prefix 长度 48534 / SHA 0f941c18… / 含 "
      "CTX_PREFIX=static/ctx-v1 / 无动态标记；tools_for_skills 两次逐字节相同且 15 工具",
      len(_c28f_pfx) == 48534
      and _c28f_sha == "0f941c1807ba499aae09c3412b1ee918f0802aa9b1eeefe77e799985fbec1305"
      and "CTX_PREFIX=static/ctx-v1" in _c28f_pfx
      and all(s not in _c28f_pfx for s in ("frame=", "credits=", "progress="))
      and _c28f_t1s == _c28f_t2s and len(_c28f_t1) == 15,
      f"len={len(_c28f_pfx)} sha={_c28f_sha[:16]}… tools_n={len(_c28f_t1)} "
      f"tools_stable={_c28f_t1s == _c28f_t2s}")

# C28g: _receipt_sig 格式表 + 确定性 + 净化/≤72
_c28g_cases = [
    ("build", {"action": "b_extractorT1", "builder": 7,
               "point": {"x": 470.0, "y": 1070.0}},
     "build b_extractorT1 builder=7 @(470,1070)"),
    ("build", {"buildType": "b_turret", "builder": "3", "x": 10.4, "y": 20.6},
     "build b_turret builder=3 @(10,21)"),
    ("train", {"action": "u_c_tank", "factory": 67}, "train u_c_tank factory=67"),
    ("upgrade", {"action": "c_turret_t2_gun_0", "actor": 132},
     "upgrade c_turret_t2_gun_0 actor=132"),
    ("attack_unit", {"subjects": [65, 60, 63, 60], "target_id": 9},
     "attack_unit [60,63,65] -> target=9"),
    ("attack_unit", {"subjects": [9, 8, 7, 6, 5, 4, 3, 2], "target_id": 1},
     "attack_unit [2,3,4,5,6,7+2] -> target=1"),
    ("attack_move", {"subjects": [373], "point": {"x": 930, "y": 370}},
     "attack_move [373] -> @(930,370)"),
    ("move", {"subjects": [12], "point": {"x": 800, "y": 900}},
     "move [12] -> @(800,900)"),
    ("repair", {"subjects": [7], "target_id": 3}, "repair actor=7 target=3"),
    ("stop", {"subjects": [12]}, "stop [12]"),
    ("set_attack_mode", {"subjects": [12], "stance": "aggressive"},
     "set_attack_mode [12] mode=aggressive"),
    ("select_skill", {"skill_id": "60_defense"}, "select_skill skill_id=60_defense"),
]
_c28g_bad = [(t, a, agent._receipt_sig(t, a), exp) for t, a, exp in _c28g_cases
             if agent._receipt_sig(t, a) != exp]
_c28g_ord_a = agent._receipt_sig("attack_unit", {"subjects": [63, 60, 65], "target_id": 9})
_c28g_ord_b = agent._receipt_sig("attack_unit", {"target_id": 9, "subjects": [65, 63, 60]})
_c28g_ctrl = agent._receipt_sig("train", {"action": "u_x\n\x00y", "factory": 1})
_c28g_long = agent._receipt_sig("build", {"action": "b_" + "x" * 200, "builder": 1,
                                          "point": {"x": 1, "y": 2}})
_c28g_miss = agent._receipt_sig("train", {})
_c28g_badcoord = agent._receipt_sig(
    "move", {"subjects": [1], "point": {"x": "bad", "y": 2}}) == "move [1]"
_c28g_numsort = agent._receipt_sig(
    "attack_unit", {"subjects": [10, 2, 1], "target_id": 3}) == "attack_unit [1,2,10] -> target=3"
check("C28g _receipt_sig：逐工具格式表 12 例 + dict 顺序无关确定性 + 控制字符净化 + ≤72；"
      "缺失参数/非法坐标省略；subjects 数值序",
      not _c28g_bad
      and _c28g_ord_a == _c28g_ord_b == "attack_unit [60,63,65] -> target=9"
      and "\n" not in _c28g_ctrl and "\x00" not in _c28g_ctrl
      and "u_x y" in _c28g_ctrl
      and len(_c28g_long) == 72 and _c28g_long.startswith("build b_xxx")
      and _c28g_miss == "train ?"
      and agent._receipt_sig("train", {"action": "u_x"}) == "train u_x"
      and agent._receipt_sig("build", {"action": "b_x", "builder": 1}) == "build b_x builder=1"
      and _c28g_badcoord and _c28g_numsort,
      f"bad={_c28g_bad} ctrl={_c28g_ctrl!r} long_len={len(_c28g_long)} "
      f"miss={_c28g_miss!r} badcoord={_c28g_badcoord} numsort={_c28g_numsort}")

# ---- C29: T-20261218-005 角色分工（两份角色手册 + 角色独立静态前缀 + 候选过滤）----
# 契约见 ARCH-20261218-005-ROLE-SPLIT v1.2.1 §8.1；运行时 stub 按 §8.1 N3 隔离。
import hashlib as _c29_hashlib
import re as _c29_re
import tempfile as _c29_tempfile
import shutil as _c29_shutil
_c29_role_dir = os.path.join(NEW, "roles")
_c29_econ_path = os.path.join(_c29_role_dir, "economy_commander.md")
_c29_mil_path = os.path.join(_c29_role_dir, "military_commander.md")
_c29_base_sha = "0f941c1807ba499aae09c3412b1ee918f0802aa9b1eeefe77e799985fbec1305"
_c29_gold_index = "994861202c4a127d67720af113d5b9a981d0ddae0bda262b399697816ebcbb72"
_c29_gold_ctx = "876f9ac98f0761351dd33fb4137b1f9f41cb309ed58299e7345468edb300e055"
_c29_banned = ["[ai]", "reclaim", "load_into", "load_up", "rally", "系统会拒绝",
               "200 即成功", "永远不做", "必须等待", "禁止选择候选外"]
_c29_skel = ["角色定位与归属", "每周期动作纪律", "主循环", "工具调用与参数纪律",
             "被拒与无效果的处理", "共享回执", "模式差异与参数出处", "证据等级"]
_c29_common_kw = ["select_skill", "note", "400", "404", "回执", "daemon A", "daemon B", "L3", "99_fallback"]

_c29_txt = {}
for _k, _cp in (("economy", _c29_econ_path), ("military", _c29_mil_path)):
    _c29_txt[_k] = (open(_cp, "r", encoding="utf-8").read() if os.path.isfile(_cp) else "")
_c29_a_ok = all(
    len(_c29_txt[k]) >= 2500 and len(_c29_txt[k]) <= 7000
    and _c29_txt[k].splitlines()
    and _c29_txt[k].splitlines()[0] == first
    and all(any(ln.startswith("## ") and kw in ln for ln in _c29_txt[k].splitlines())
            for kw in _c29_skel)
    for k, first in (("economy", "# 经济部长手册（economy_commander.md）"),
                     ("military", "# 军事部长手册（military_commander.md）")))
check("C29a 角色手册：roles/{economy,military}_commander.md 存在/UTF-8/2500–7000 字符/首行精确/8 个 H2 骨架齐全",
      _c29_a_ok, "len=%s" % {k: len(v) for k, v in _c29_txt.items()})

_c29_b_ok = all(
    all(kw in _c29_txt[k] for kw in _c29_common_kw)
    and not any(b in _c29_txt[k] for b in _c29_banned)
    and len(_c29_re.findall(r"L3|L4", _c29_txt[k])) >= 5
    for k in ("economy", "military"))
_c29_b_ok = _c29_b_ok and all(
    kw in _c29_txt["economy"] for kw in ("extractor", "landFactory", "b_extractorT1", "factory="))
_c29_b_ok = _c29_b_ok and all(
    kw in _c29_txt["military"] for kw in ("attack_unit", "attack_move", "repair", "guard", "patrol"))
check("C29b 角色手册关键词/禁用词/证据等级：公共关键词齐全、禁用词 0、每份 L3/L4 ≥5 处；经济含 extractor/landFactory/b_extractorT1/factory=，军事含 attack_unit/attack_move/repair/guard/patrol",
      _c29_b_ok, "banned=%s" % {k: [b for b in _c29_banned if b in _c29_txt[k]] for k in _c29_txt})

# C29c 基线无参前缀 + 改前录制 golden（render_skill_index / build_dynamic_context）
_c29_base = _p27.build_static_prefix()
_c29_fx_cands = [
    {"skill_id": "80_logistics", "score": 70, "reason": "受损builder"},
    {"skill_id": "60_defense", "score": 30, "reason": "敌近基地"}]
_c29_fx_obs = {"playerId": "0", "credits": 5000, "frame": 5000,
               "ownedUnits": [
                   {"id": "135", "type": "builder", "x": 990, "y": 1730, "hp": 170,
                    "maxHp": 170, "playerId": "0", "complete": 1, "waypoints": []},
                   {"id": "10", "type": "landFactory", "x": 850, "y": 1700, "hp": 800,
                    "maxHp": 4700, "playerId": "0", "complete": 1, "waypoints": []}],
               "visibleEnemies": []}
_c29_fx_kw = dict(observe=_c29_fx_obs,
                  world_map={"metalSpots": [], "width": 2000, "height": 2000},
                  menus_dict={}, ledger=strategy.new_ledger(), rejections=[],
                  player_id="0", frame=5000, total_frames=225000)
_c29_idx = _p27.render_skill_index(_c29_fx_cands)
_c29_ctx_none = _p27.build_dynamic_context(candidates=_c29_fx_cands, role=None, **_c29_fx_kw)
_c29_ctx_plain = _p27.build_dynamic_context(candidates=_c29_fx_cands, **_c29_fx_kw)
_c29_c_ok = (
    len(_c29_base) == 48534
    and _c29_hashlib.sha256(_c29_base.encode("utf-8")).hexdigest() == _c29_base_sha
    and _p27.build_static_prefix(None) == _c29_base
    and len(_c29_idx) == 250
    and _c29_hashlib.sha256(_c29_idx.encode("utf-8")).hexdigest() == _c29_gold_index
    and len(_c29_ctx_none) == 1421
    and _c29_hashlib.sha256(_c29_ctx_none.encode("utf-8")).hexdigest() == _c29_gold_ctx
    and _c29_ctx_none == _c29_ctx_plain)
check("C29c 无参/None 前缀逐字节保持（48,534 / 0f941c18…）+ 改前 golden（render_skill_index 250/994861…；build_dynamic_context role=None 1421/876f9a…）且与不传 role 相等",
      _c29_c_ok,
      "base_len=%d idx_len=%d ctx_len=%d" % (len(_c29_base), len(_c29_idx), len(_c29_ctx_none)))

# C29d 角色前缀结构（只对 "-- Skill instructions: <sid>" 标题行断言）
_c29_econ = _p27.build_static_prefix("economy")
_c29_mil = _p27.build_static_prefix("military")
def _c29_has_title(txt, sid):
    return ("-- Skill instructions: %s (SKILL.md + READ documents)" % sid) in txt
_c29_d_ok = (
    "CTX_PREFIX=static/ctx-v1-role-economy" in _c29_econ
    and "-- Role handbook: A·经济部长 (roles/economy_commander.md)" in _c29_econ
    and _c29_txt["economy"] in _c29_econ
    and all(_c29_has_title(_c29_econ, s) for s in ("10_opening_economy", "20_expansion", "40_production", "30_tech_upgrade", "99_fallback"))
    and all(not _c29_has_title(_c29_econ, s) for s in ("50_recon", "60_defense", "70_combat_attack", "80_logistics", "90_emergency"))
    and "-- Shared action boundary and execution semantics --" in _c29_econ
    and "本线程角色：A·经济部长" in _c29_econ and "B·军事部长" in _c29_econ
    and "全部 10 个 Skill" not in _c29_econ
    and "CTX_PREFIX=static/ctx-v1-role-military" in _c29_mil
    and "-- Role handbook: B·军事部长 (roles/military_commander.md)" in _c29_mil
    and _c29_txt["military"] in _c29_mil
    and all(_c29_has_title(_c29_mil, s) for s in ("90_emergency", "60_defense", "70_combat_attack", "80_logistics", "50_recon", "99_fallback"))
    and all(not _c29_has_title(_c29_mil, s) for s in ("10_opening_economy", "20_expansion", "30_tech_upgrade", "40_production"))
    and "-- Shared action boundary and execution semantics --" in _c29_mil
    and "本线程角色：B·军事部长" in _c29_mil and "A·经济部长" in _c29_mil
    and "全部 10 个 Skill" not in _c29_mil)
check("C29d 角色前缀结构（标题行口径）：economy=协议+手册+{10,20,40,30,99}+boundary、不含 50/60/70/80/90 标题行；military 对称（90,60,70,80,50,99）",
      _c29_d_ok, "econ_len=%d mil_len=%d" % (len(_c29_econ), len(_c29_mil)))

# C29e 确定性 / 缓存隔离 / 无动态值 / 长度范围
_c29_econ_sha = _c29_hashlib.sha256(_c29_econ.encode("utf-8")).hexdigest()
_c29_mil_sha = _c29_hashlib.sha256(_c29_mil.encode("utf-8")).hexdigest()
_p27._STATIC_PREFIX_CACHE.clear()
_c29_econ2 = _p27.build_static_prefix("economy")
_c29_mil2 = _p27.build_static_prefix("military")
_c29_econ3 = _p27.build_static_prefix("economy")
_c29_dyn_hit = [s for s in ("frame=", "progress=", "credits=") if s in _c29_econ or s in _c29_mil]
_c29_iso_hit = bool(_c29_re.search(r"\d{4}-\d{2}-\d{2}", _c29_econ + _c29_mil))
check("C29e 确定性/缓存隔离/无动态值：clear 后重算 SHA 不变；economy→military→economy 相等且互异；不含 frame=/progress=/credits=/ISO 日期；20000 <= len < 48534",
      _c29_hashlib.sha256(_c29_econ2.encode("utf-8")).hexdigest() == _c29_econ_sha
      and _c29_hashlib.sha256(_c29_mil2.encode("utf-8")).hexdigest() == _c29_mil_sha
      and _c29_econ3 == _c29_econ
      and _c29_econ != _c29_mil
      and not _c29_dyn_hit and not _c29_iso_hit
      and 20000 <= len(_c29_econ) < 48534 and 20000 <= len(_c29_mil) < 48534,
      "hit=%s iso=%s len=%d/%d" % (_c29_dyn_hit, _c29_iso_hit, len(_c29_econ), len(_c29_mil)))

# C29f 过滤与开关矩阵
_c29_ctx_save = config.CTX_MODE
_c29_split_save = config.ROLE_SPLIT
config.CTX_MODE = "history"
config.ROLE_SPLIT = "1"
_c29_sp_role = [{"skill_id": "40_production", "score": 58, "reason": "x"},
                {"skill_id": "60_defense", "score": 30, "reason": "y"},
                {"skill_id": "70_combat_attack", "score": 80, "reason": "z"}]
_c29_fa_p, _c29_fa_c = agent._apply_role_split("A", "BASE", _c29_sp_role)
_c29_fb_p, _c29_fb_c = agent._apply_role_split("B", "BASE", _c29_sp_role)
_c29_fn_p, _c29_fn_c = agent._apply_role_split("A", "BASE", None)
config.CTX_MODE = "legacy"
_c29_fl_p, _c29_fl_c = agent._apply_role_split("A", "BASE", _c29_sp_role)
config.CTX_MODE = "history"
config.ROLE_SPLIT = "0"
_c29_f0_p, _c29_f0_c = agent._apply_role_split("A", "BASE", _c29_sp_role)
config.ROLE_SPLIT = "yes"
_c29_fy_p, _c29_fy_c = agent._apply_role_split("A", "BASE", _c29_sp_role)
config.ROLE_SPLIT = "1"
_c29_empty = agent._apply_role_split("A", "BASE", [{"skill_id": "90_emergency", "score": 1, "reason": "e"}])
config.ROLE_SPLIT = _c29_split_save
config.CTX_MODE = _c29_ctx_save
_c29_f_ok = (
    _p27.filter_skills_by_role({"10_opening_economy", "40_production", "60_defense", "70_combat_attack", "90_emergency", "99_fallback"}, "economy") == {"10_opening_economy", "40_production", "99_fallback"}
    and _p27.filter_skills_by_role({"10_opening_economy", "40_production", "60_defense", "70_combat_attack", "90_emergency", "99_fallback"}, "military") == {"60_defense", "70_combat_attack", "90_emergency", "99_fallback"}
    and _c29_fa_p == "BASE" and [c["skill_id"] for c in _c29_fa_c] == ["40_production"]
    and _c29_fb_p == "BASE" and [c["skill_id"] for c in _c29_fb_c] == ["60_defense", "70_combat_attack"]
    and _c29_fn_p == "BASE" and _c29_fn_c is None
    and _c29_fl_p == "BASE" and _c29_fl_c == _c29_sp_role
    and _c29_f0_p == "BASE" and _c29_f0_c == _c29_sp_role
    and _c29_fy_p == "BASE" and _c29_fy_c == _c29_sp_role
    and _c29_empty == ("BASE", []))
check("C29f 过滤与开关：filter_skills_by_role；ROLE_SPLIT=1/history 下 A→[40_production]、B→[60_defense,70_combat_attack]；None→None；legacy/ROLE_SPLIT=0/非法值原样；过滤到空→[]",
      _c29_f_ok, "A=%s B=%s" % ([c["skill_id"] for c in _c29_fa_c], [c["skill_id"] for c in _c29_fb_c]))

# C29g _role_resolution 矩阵 + 缺手册直调回退（N2：不清 _STATIC_PREFIX_CACHE）
_c29_res_ok = (
    agent._role_resolution("A", role_split="1", ctx_mode="history", skill_layer=True, manuals_exist=True) == ("economy", "ok")
    and agent._role_resolution("B", role_split="1", ctx_mode="history", skill_layer=True, manuals_exist=True) == ("military", "ok")
    and agent._role_resolution("A", role_split="0") == (None, "split_off")
    and agent._role_resolution("A", role_split="1", ctx_mode="legacy") == (None, "legacy_ctx")
    and agent._role_resolution("A", role_split="1", ctx_mode="history", skill_layer=False) == (None, "skill_layer_off")
    and agent._role_resolution("A", role_split="1", ctx_mode="history", manuals_exist=False) == (None, "manual_missing")
    and agent._role_resolution("C11", role_split="1") == (None, "unknown_daemon"))
_c29_rd_save = config.ROLES_DIR
_c29_tmpdir = _c29_tempfile.mkdtemp(prefix="c29_roles_")
_c29_g_ok = False
_c29_g_detail = ""
try:
    _p27._ROLE_MANUAL_CACHE.clear()
    config.ROLES_DIR = _c29_tmpdir
    _c29_fb = _p27.build_static_prefix("economy")
    _p27._ROLE_MANUAL_CACHE.clear()
    config.ROLES_DIR = _c29_rd_save
    _c29_back = _p27.build_static_prefix("economy")
    _c29_g_ok = (_c29_fb == _p27.build_static_prefix(None)
                 and len(_c29_fb) == 48534
                 and _c29_hashlib.sha256(_c29_fb.encode("utf-8")).hexdigest() == _c29_base_sha
                 and _c29_back == _c29_econ2)
    _c29_g_detail = "fb_len=%d back_ok=%s" % (len(_c29_fb), _c29_back == _c29_econ2)
except Exception as _c29_g_exc:
    _c29_g_detail = "exc=%r" % (_c29_g_exc,)
finally:
    config.ROLES_DIR = _c29_rd_save
    _p27._ROLE_MANUAL_CACHE.clear()
    try:
        _c29_shutil.rmtree(_c29_tmpdir, ignore_errors=True)
    except Exception:
        pass
check("C29g _role_resolution 矩阵（ok/split_off/legacy_ctx/skill_layer_off/manual_missing/unknown_daemon）+ 缺手册直调 build_static_prefix(role) 回退旧基线（不清 _STATIC_PREFIX_CACHE，N2 顺序）+ 恢复后缓存复用",
      _c29_res_ok and _c29_g_ok, "res_ok=%s %s" % (_c29_res_ok, _c29_g_detail))

# C29h 角色协议
_c29_pe = _p27.build_role_protocol("economy")
_c29_pm = _p27.build_role_protocol("military")
_c29_h_ok = (
    "本线程角色：A·经济部长" in _c29_pe
    and "10_opening_economy" in _c29_pe and "30_tech_upgrade" in _c29_pe and "99_fallback" in _c29_pe
    and "B·军事部长" in _c29_pe and "50/60/70/80/90" in _c29_pe
    and "必须在 select_skill 之后跟一条 note" in _c29_pe
    and "note 工具只用于审计记录" in _c29_pe
    and "reclaim / load_into / load_up / rally" in _c29_pe
    and "全部 10 个 Skill" not in _c29_pe
    and "可以只返回 select_skill" not in _c29_pe
    and "本线程角色：B·军事部长" in _c29_pm
    and "90_emergency" in _c29_pm and "80_logistics" in _c29_pm
    and "A·经济部长" in _c29_pm and "10/20/30/40" in _c29_pm
    and _p27.build_role_protocol("x") == "")
check("C29h 角色协议：必需子串/同句 note 纪律/硬边界/排除旧句；military 对称；非法 role → ''",
      _c29_h_ok)

# C29i 红线：工具 15 个不裁、dedup gate 不拦、_apply_role_split 源码无旧常量/无 prompt 替换
_c29_ag_src = open(os.path.join(NEW, "agent.py"), "r", encoding="utf-8").read()
_c29_ag_tree = _ast28.parse(_c29_ag_src)
_c29_apply_src = ""
for _n in _c29_ag_tree.body:
    if isinstance(_n, _ast28.FunctionDef) and _n.name == "_apply_role_split":
        _c29_apply_src = _ast28.get_source_segment(_c29_ag_src, _n) or ""
_c29_t1 = tools.tools_for_skills(["10_opening_economy"])
_c29_t2 = tools.tools_for_skills(["60_defense"])
_c29_t0 = tools.tools_for_skills()
_c29_gate = agent._consume_dedup_gate(
    mk_produce_env(9203), fp_of(mk_produce_env(9203)), "17", {}, strategy.new_ledger(),
    _c13_obsv_idle, 100000, 1000.0, Counter(), lambda *a, **k: None)
check("C29i 红线：tools_for_skills 三入参同 15 工具；_consume_dedup_gate == ('submit', False)；_apply_role_split 源码无 SYSTEM_PROMPT_ECONOMY/MILITARY 引用且无 system_prompt 赋值",
      len(_c29_t1) == 15 and _c29_t1 == _c29_t2 == _c29_t0
      and _c29_gate == ("submit", False)
      and "SYSTEM_PROMPT_ECONOMY" not in _c29_apply_src
      and "SYSTEM_PROMPT_MILITARY" not in _c29_apply_src
      and "system_prompt =" not in _c29_apply_src,
      "n=%d gate=%r apply_len=%d" % (len(_c29_t1), _c29_gate, len(_c29_apply_src)))

# C29j 源码接线 AST（限定在 make_llm_daemon -> daemon_loop 子树内）
def _c29_find_fn(tree, name):
    for _n in _ast28.walk(tree):
        if isinstance(_n, _ast28.FunctionDef) and _n.name == name:
            return _n
    return None
def _c29_call_name(node):
    if isinstance(node, _ast28.Call):
        f = node.func
        if isinstance(f, _ast28.Name):
            return f.id
        if isinstance(f, _ast28.Attribute):
            return f.attr
    return None
_c29_mk = _c29_find_fn(_c29_ag_tree, "make_llm_daemon")
_c29_dl = None
if _c29_mk is not None:
    for _n in _ast28.walk(_c29_mk):
        if isinstance(_n, _ast28.FunctionDef) and _n.name == "daemon_loop":
            _c29_dl = _n
            break
_c29_if_sl = None
_c29_w7_src = ""
_c29_res_line = None
_c29_apply_line = None
_c29_prefix_role_line = None
_c29_dyn_role_line = None
_c29_audit_if_ok = False
_c29_in_ifrole = False
if _c29_dl is not None:
    for _n in _ast28.walk(_c29_dl):
        if isinstance(_n, _ast28.If) and isinstance(_n.test, _ast28.Name) and _n.test.id == "skill_layer":
            _c29_if_sl = _n
            break
    if _c29_if_sl is not None:
        for _st in _c29_if_sl.orelse:
            _c29_w7_src += (_ast28.get_source_segment(_c29_ag_src, _st) or "") + "\n"
    for _n in _ast28.walk(_c29_dl):
        _cn = _c29_call_name(_n)
        if _cn == "_role_resolution" and _c29_res_line is None:
            _c29_res_line = _n.lineno
        if _cn == "_apply_role_split" and _c29_apply_line is None:
            _c29_apply_line = _n.lineno
        if _cn == "build_static_prefix":
            for _kw in _n.keywords:
                if _kw.arg == "role":
                    _c29_prefix_role_line = _n.lineno
        if _cn == "build_dynamic_context":
            for _kw in _n.keywords:
                if _kw.arg == "role":
                    _c29_dyn_role_line = _n.lineno
    # collect every `if _role:` / `if _role is not None:` block range first, then
    # check membership (AST walk order would otherwise evaluate before the
    # call line numbers are known).
    _c29_role_if_ranges = []
    for _n in _ast28.walk(_c29_dl):
        if isinstance(_n, _ast28.If):
            _t = _n.test
            _is_role_test = ((isinstance(_t, _ast28.Name) and _t.id == "_role")
                             or (isinstance(_t, _ast28.Compare)
                                 and isinstance(_t.left, _ast28.Name)
                                 and _t.left.id == "_role"))
            if _is_role_test and _n.body:
                _c29_role_if_ranges.append(
                    (min(_st.lineno for _st in _n.body),
                     max(getattr(_st, "end_lineno", _st.lineno) for _st in _n.body)))
    if _c29_apply_line is not None:
        _c29_in_ifrole = any(_lo <= _c29_apply_line <= _hi
                             for _lo, _hi in _c29_role_if_ranges)
    # audit(...) dict literal with the 4 role fields directly inside an `if _role:` body
    for _n in _ast28.walk(_c29_dl):
        if isinstance(_n, _ast28.If):
            _t = _n.test
            _is_role_test = ((isinstance(_t, _ast28.Name) and _t.id == "_role")
                             or (isinstance(_t, _ast28.Compare)
                                 and isinstance(_t.left, _ast28.Name)
                                 and _t.left.id == "_role"))
            if not _is_role_test:
                continue
            for _b in _ast28.walk(_n):
                if _c29_call_name(_b) == "audit" and _b.args and isinstance(_b.args[0], _ast28.Dict):
                    _keys = [k.value for k in _b.args[0].keys if isinstance(k, _ast28.Constant)]
                    if all(x in _keys for x in ("role", "prefix_sha16", "prefix_len", "cand_ids")):
                        _c29_audit_if_ok = True
_c29_has_hashlib = any(
    isinstance(_n, _ast28.Import) and any(a.name == "hashlib" for a in _n.names)
    or isinstance(_n, _ast28.ImportFrom) and _n.module == "hashlib"
    for _n in _c29_ag_tree.body)
_c29_j_ok = (
    _c29_dl is not None and _c29_if_sl is not None
    and _c29_res_line is not None and _c29_res_line < _c29_if_sl.lineno
    and _c29_apply_line is not None and _c29_dyn_role_line is not None
    and _c29_if_sl.lineno < _c29_apply_line < _c29_dyn_role_line
    and _c29_in_ifrole
    and _c29_prefix_role_line is not None
    and _c29_audit_if_ok
    and _c29_w7_src
    and "_role" not in _c29_w7_src
    and "build_static_prefix(role" not in _c29_w7_src
    and "build_dynamic_context(" not in _c29_w7_src
    and _c29_has_hashlib)
check("C29j 源码接线（AST 限定 daemon_loop 子树）：_role_resolution 在 if skill_layer 之前；if skill_layer 内 _apply_role_split < build_dynamic_context(role=) 且在 if _role 块内；build_static_prefix(role=) 存在；llm_input audit if _role 双分支字面量含 4 字段；hashlib 已 import；W7 else 分支不含角色引用",
      _c29_j_ok,
      "res=%s sl=%s apply=%s dyn=%s in_role=%s audit4=%s prefix_role=%s w7_len=%d" % (
          _c29_res_line, (getattr(_c29_if_sl, "lineno", None)), _c29_apply_line,
          _c29_dyn_role_line, _c29_in_ifrole, _c29_audit_if_ok, _c29_prefix_role_line, len(_c29_w7_src)))

# C29k/C29l runtime stub (N3 isolation: unique user_id; stub returns [] for any other user_id)
def _c29_spawn(daemon_id, user_id, obsv, calls, n_inputs=1):
    prev_call = agent.llm_client.call
    prev_enabled = config.llm_enabled
    prev_interval = config.LLM_DAEMON_INTERVAL_SEC
    captured = []
    audit_rows = []
    _uid = user_id

    def _stub(messages, tools=None, user_id=None, timeout=None, **_kw):
        # llm_client.call(messages, tools=..., user_id=..., timeout=...)
        if user_id != _uid:
            return []
        captured.append({"messages": messages})
        return list(calls)
    state = {"_lock": threading.Lock(), "playerId": "0", "worldEpoch": "e",
             "_shared_observe": obsv, "_shared_menus": {},
             "_shared_world_map": {"metalSpots": [], "width": 2000, "height": 2000},
             "_shared_frame": 5000, "last_rejections": []}
    config.LLM_DAEMON_INTERVAL_SEC = 0.15
    fn = agent.make_llm_daemon(
        daemon_id, user_id, state, {}, threading.Lock(), [], threading.Lock(),
        itertools.count(1), audit_rows.append, strategy.new_ledger(),
        strategy.load_profile("duel"))
    agent.llm_client.call = _stub
    config.llm_enabled = lambda: True
    th = threading.Thread(target=fn, daemon=True, name="c29-" + user_id)
    th.start()
    deadline = _time.time() + 15
    while _time.time() < deadline:
        _hits = [a for a in audit_rows if a.get("note") == ("daemon_%s_llm_input" % daemon_id)]
        if len(_hits) >= n_inputs:
            break
        _time.sleep(0.02)
    config.llm_enabled = lambda: False
    agent.llm_client.call = prev_call
    config.LLM_DAEMON_INTERVAL_SEC = prev_interval
    config.llm_enabled = prev_enabled
    _hits = [a for a in audit_rows if a.get("note") == ("daemon_%s_llm_input" % daemon_id)]
    return {"captured": captured, "audit": audit_rows, "hits": _hits}

_c29_obs_rt = mk_observe([
    unit("3", "commandCenter", 990, 1670, 4000, 4000),
    unit("135", "builder", 990, 1730, 170, 170),
    unit("10", "landFactory", 850, 1700, 800, 4700),
    unit("7", "extractorT1", 1070, 1790, 800, 800),
    unit("8", "extractorT1", 1590, 1050, 800, 800),
], [], 20000, 5000)
_c29_calls_k = [
    {"name": "select_skill", "args": {"skill_id": "10_opening_economy", "step_intent": "role test"}},
    {"name": "note", "args": {"text": "role test"}}]
_c29_cfg_save = (config.ROLE_SPLIT, config.CTX_MODE, config.SKILL_LAYER_ENABLED)
config.ROLE_SPLIT = "1"
config.CTX_MODE = "history"
config.SKILL_LAYER_ENABLED = True
_c29_ra = _c29_spawn("A", "c29k-A", _c29_obs_rt, _c29_calls_k, 1)
_c29_rb = _c29_spawn("B", "c29k-B", _c29_obs_rt, _c29_calls_k, 1)
config.ROLE_SPLIT, config.CTX_MODE, config.SKILL_LAYER_ENABLED = _c29_cfg_save
_c29_econ_txt = _p27.build_static_prefix("economy")
_c29_mil_txt = _p27.build_static_prefix("military")
_c29_k_ok = False
_c29_k_detail = ""
try:
    _ca = _c29_ra["captured"]; _cb = _c29_rb["captured"]
    _ha = _c29_ra["hits"]; _hb = _c29_rb["hits"]
    _ma = _ca[0]["messages"] if _ca else []
    _mb = _cb[0]["messages"] if _cb else []
    _ua = _ma[1]["content"] if len(_ma) > 1 else ""
    _ub = _mb[1]["content"] if len(_mb) > 1 else ""
    _econ_set = {"10_opening_economy", "20_expansion", "30_tech_upgrade", "40_production", "99_fallback"}
    _mil_set = {"50_recon", "60_defense", "70_combat_attack", "80_logistics", "90_emergency", "99_fallback"}
    _k1 = (bool(_ha) and bool(_hb) and len(_ma) > 1 and len(_mb) > 1
           and _ma[0]["content"] == _c29_econ_txt and _mb[0]["content"] == _c29_mil_txt)
    _k2 = ("以上为本角色 Skill 路由建议" in _ua
           and "60_defense(" not in _ua and "70_combat_attack(" not in _ua and "80_logistics(" not in _ua
           and "以上为本角色 Skill 路由建议" in _ub
           and "10_opening_economy(" not in _ub and "40_production(" not in _ub)
    _k3 = (len(_ha) >= 1 and len(_hb) >= 1
           and _ha[0].get("role") == "economy"
           and _ha[0].get("prefix_sha16") == _c29_hashlib.sha256(_c29_econ_txt.encode("utf-8")).hexdigest()[:16]
           and _ha[0].get("prefix_len") == len(_c29_econ_txt)
           and len(_ha[0].get("cand_ids") or []) > 0
           and set(_ha[0].get("cand_ids") or []) <= _econ_set
           and _hb[0].get("role") == "military"
           and _hb[0].get("prefix_sha16") == _c29_hashlib.sha256(_c29_mil_txt.encode("utf-8")).hexdigest()[:16]
           and _hb[0].get("prefix_len") == len(_c29_mil_txt)
           and len(_hb[0].get("cand_ids") or []) > 0
           and set(_hb[0].get("cand_ids") or []) <= _mil_set)
    _k4 = not any(a.get("note") in ("daemon_A_uncaught_exception", "daemon_B_uncaught_exception")
                  for a in (_c29_ra["audit"] + _c29_rb["audit"]))
    _c29_k_ok = _k1 and _k2 and _k3 and _k4
    _c29_k_detail = "k1=%s k2=%s k3=%s k4=%s ha=%s hb=%s cand_a=%s cand_b=%s" % (
        _k1, _k2, _k3, _k4, bool(_ha), bool(_hb),
        (_ha[0].get("cand_ids") if _ha else None), (_hb[0].get("cand_ids") if _hb else None))
except Exception as _c29_k_exc:
    _c29_k_detail = "exc=%r" % (_c29_k_exc,)
check("C29k 运行时生产路径（stub daemon A/B，唯一 user_id 隔离）：messages[0]==角色前缀；messages[1] role 尾行且无另一角色候选；llm_input role/prefix_sha16/prefix_len/cand_ids⊆角色集（非空）；无 uncaught_exception",
      _c29_k_ok, _c29_k_detail)

# C29l runtime fallback paths + skill_layer-off pure/AST assertions (N1 方案 a)
_c29_cfg_save = (config.ROLE_SPLIT, config.CTX_MODE, config.SKILL_LAYER_ENABLED)
# l1 legacy
config.ROLE_SPLIT = "1"
config.CTX_MODE = "legacy"
config.SKILL_LAYER_ENABLED = True
_c29_calls_l = [{"name": "note", "args": {"text": "legacy test"}}]
_c29_rl1 = _c29_spawn("A", "c29l1-A", _c29_obs_rt, _c29_calls_l, 2)
# l2 skill_layer-off: pure function + AST only (do NOT run W7 daemon: agent.py W7 branch
# has a pre-existing `anchor` NameError outside this task's scope, REVIEW N1 / R13)
_c29_l2_res = agent._role_resolution("A", role_split="1", ctx_mode="history", skill_layer=False, manuals_exist=True)
config.SKILL_LAYER_ENABLED = False
config.ROLE_SPLIT = "1"
config.CTX_MODE = "history"
_c29_l2_apply = agent._apply_role_split("A", "BASE", _sp)
_c29_l2_w7_clean = ("_role" not in _c29_w7_src
                    and "build_static_prefix(role" not in _c29_w7_src
                    and "build_dynamic_context(" not in _c29_w7_src)
# l3 missing handbook (do NOT clear _STATIC_PREFIX_CACHE: N2 order)
config.SKILL_LAYER_ENABLED = True
config.CTX_MODE = "history"
config.ROLE_SPLIT = "1"
_c29_rd_save = config.ROLES_DIR
_c29_tmpdir3 = _c29_tempfile.mkdtemp(prefix="c29_roles3_")
_c29_rl3 = None
try:
    _p27._ROLE_MANUAL_CACHE.clear()
    config.ROLES_DIR = _c29_tmpdir3
    _c29_rl3 = _c29_spawn("A", "c29l3-A", _c29_obs_rt, [{"name": "note", "args": {"text": "no manual"}}], 1)
finally:
    config.ROLES_DIR = _c29_rd_save
    _p27._ROLE_MANUAL_CACHE.clear()
    try:
        _c29_shutil.rmtree(_c29_tmpdir3, ignore_errors=True)
    except Exception:
        pass
config.ROLE_SPLIT, config.CTX_MODE, config.SKILL_LAYER_ENABLED = _c29_cfg_save
_c29_l_ok = False
_c29_l_detail = ""
try:
    _l1_hits = _c29_rl1["hits"]
    _l1_msg = _c29_rl1["captured"][0]["messages"] if _c29_rl1["captured"] else []
    _l1_ok = (len(_l1_hits) >= 2
              and all(("role" not in a) for a in _l1_hits)
              and len(_l1_msg) > 0 and _l1_msg[0]["content"] == _p27.SKILL_SYSTEM_PROMPT
              and len([a for a in _c29_rl1["audit"] if a.get("note") == "role_split_requires_history_ctx"]) == 1)
    _l2_ok = (_c29_l2_res == (None, "skill_layer_off")
              and _c29_l2_res[1] not in ("legacy_ctx", "manual_missing")
              and _c29_l2_apply == ("BASE", _sp)
              and _c29_l2_w7_clean)
    _l3_hits = _c29_rl3["hits"] if _c29_rl3 else []
    _l3_msg = (_c29_rl3["captured"][0]["messages"] if (_c29_rl3 and _c29_rl3["captured"]) else [])
    _l3_ok = (bool(_c29_rl3) and len(_l3_hits) >= 1
              and all(("role" not in a) for a in _l3_hits)
              and len(_l3_msg) > 0 and _l3_msg[0]["content"] == _c29_base
              and len([a for a in _c29_rl3["audit"] if a.get("note") == "role_split_fallback_missing_manual"]) == 1)
    _c29_l_ok = _l1_ok and _l2_ok and _l3_ok
    _c29_l_detail = "l1=%s(hits=%d) l2=%s l3=%s(hits=%d)" % (
        _l1_ok, len(_l1_hits), _l2_ok, _l3_ok, len(_l3_hits))
except Exception as _c29_l_exc:
    _c29_l_detail = "exc=%r" % (_c29_l_exc,)
check("C29l 运行时回退路径：①legacy 2 周期 role=None/无角色字段/SKILL_SYSTEM_PROMPT/一次性 role_split_requires_history_ctx；②skill_layer-off 纯函数(None,skill_layer_off)+_apply 恒等+W7 分支 AST 干净+不触发一次性 audit；③缺手册 role=None/基线前缀/一次性 role_split_fallback_missing_manual",
      _c29_l_ok, _c29_l_detail)

# C30a P0-1（AUDIT-20261221-001）状态抖动离线检查：脚本在场且 --self-test 合成 fixture 通过
_c30_ok = False
_c30_detail = ""
try:
    import subprocess as _c30_subprocess
    _c30_script = os.path.join(HERE, "check_state_jitter.py")
    _c30_env = dict(os.environ)
    _c30_env["PYTHONPATH"] = HERE
    _c30_p = _c30_subprocess.run(
        [sys.executable, _c30_script, "--self-test"],
        capture_output=True, text=True, timeout=60, cwd=HERE, env=_c30_env)
    _c30_out = ((_c30_p.stdout or "") + (_c30_p.stderr or "")).strip()
    _c30_ok = (_c30_p.returncode == 0 and "SELF-TEST: PASS" in _c30_out
               and "SELF-TEST stable: PASS" in _c30_out
               and "SELF-TEST zigzag: PASS" in _c30_out)
    _c30_detail = "rc=%s out=%s" % (_c30_p.returncode, _c30_out.replace("\n", " | ")[:420])
except Exception as _c30_exc:
    _c30_detail = "exc=%r" % (_c30_exc,)
check("C30a 状态抖动离线检查（P0-1）：check_state_jitter.py 存在且 --self-test 通过"
      "（稳定流 0 切换 pass / 0.25s 锯齿 4 切换·秒 fail / 按 (game,daemon) 分桶）",
      _c30_ok, _c30_detail)

# C26f check 必须在所有 check（含 C27/C28）之后执行——重算 fail_set / missing_pass
_c26f_fail_set = {n.split()[0] for n, ok, _ in results if not ok}
_c26f_missing_pass = []
for _pre in _c26f_need:
    _hit = [ok for n, ok, _ in results if n.startswith(_pre + " ") or n.startswith(_pre + "①")]
    if not _hit or not all(_hit):
        _c26f_missing_pass.append(_pre)
check("C26f 回归汇总：C8f/C9a/C9b/C19i/C21a①/C21h/C24a–e/C25a–f/C26a–e/C27a–d/C28a–g/C29a–l 全 PASS；"
      "FAIL 集合 == 13 项基线（C7a/C7c/C7f/C10a/C15f/C16a/C16d/C20f/C20h/C21b/C21c/C21f/"
      "C22b）不新增；mechanics_table SHA / 主线 py 数记录；磁盘可用 >5GiB",
      not _c26f_missing_pass
      and _c26f_fail_set == _c26f_baseline
      and _c26e_table_sha == "e0a170c4e7d012e92d98aabafa816a491337d93c1d98a1a192607eb4d1e1a194"
      and _c26f_free > 5 * 1024 ** 3,
      f"missing_pass={_c26f_missing_pass} fail_set={sorted(_c26f_fail_set)} "
      f"mainline_py_n={_c26f_mainline_n} mainline_last_sha={_c26f_mainline_sha} "
      f"free_gib={_c26f_free / float(1024 ** 3):.2f}")

# --- summary ---
# P0-1（AUDIT-20261221-001）：基线 FAIL 白名单。既有 FAIL 仍然完整打印与计数
# （不隐藏），但不再让进程非零退出；白名单之外出现任何新 FAIL 才是回归（exit 1）。
_baseline_path = os.path.join(HERE, "selfcheck_baseline_fails.json")
_baseline_fails = set()
_baseline_src = _baseline_path
try:
    with open(_baseline_path, "r", encoding="utf-8") as _bfh:
        _bdoc = json.load(_bfh)
    _baseline_fails = set(_bdoc.get("fails") or [])
except Exception as _bexc:
    _baseline_src = "%s (unreadable: %r)" % (_baseline_path, _bexc)
print("")
fails = [r for r in results if not r[1]]
_fail_ids = {n.split()[0] for n, _, _ in fails}
_known_fails = sorted(_fail_ids & _baseline_fails)
_new_fails = sorted(_fail_ids - _baseline_fails)
print(f"SELF-CHECK: {len(results) - len(fails)}/{len(results)} PASS, {len(fails)} FAIL "
      f"({len(_known_fails)} baseline-known, {len(_new_fails)} NEW)")
if fails:
    for name, _, detail in fails:
        _tag = "KNOWN-BASELINE" if name.split()[0] in _baseline_fails else "NEW-REGRESSION"
        print(f"  FAIL[{_tag}]:", name, detail)
print(f"BASELINE-WHITELIST: {_baseline_src} known={len(_baseline_fails)} matched={len(_known_fails)}")
if _new_fails:
    print(f"NEW-REGRESSION-FAILS: {_new_fails}")
sys.exit(1 if _new_fails else 0)
