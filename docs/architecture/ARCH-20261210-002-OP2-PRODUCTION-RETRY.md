# ARCH-20261210-002 架构设计：OP2 生产重试修复（esports skill 规则并入 strategy 层）

```yaml
doc_id: ARCH-20261210-002-OP2-PRODUCTION-RETRY
task_id: T-20261210-002-OP2-PRODUCTION-RETRY
author: architect-b11-op2
revised_by: architect-b11-op2-r2; engineer-b11-op2（落实 REV-20261210-002-ARCH-01 F-REV-1~6 + 一局实证返工）
version: v1.2.2
date: 2026-12-10
status: approved（v1.2.2：审查 PASS + F-REV 全部落定 + 一局实证 tasks 缺失语义修正；人类已批准方案方向）
revision_note: v1.2.0 落实人类裁决——否决 v1.0.0 的"步骤 0 复位到 W8'' .w8pfix 基线"，
  改为漂移态备份取证（.preop2fix）后直接在漂移版上改造；四项漂移（快通道1/V5/V4/V7）
  由"全部回退"改为"① 替换为带门控豁免、②③ 配置化双档、④ 保留+截断"。
  v1.2.1 落实审查修订：F-REV-1 K 计数基准落定为帧基准；F-REV-2 补 submit 后入桶规则；
  F-REV-3 漂移表补第 5 项+V7 行号更正；F-REV-4 idle 三查；F-REV-5 enrich 调用点门控；
  F-REV-6 telemetry 措辞更正。
  v1.2.2 一局实证返工：真实引擎 observe schema 无 tasks 字段（5546/5546 样本），
  gate 对 tasks 缺失按"空"处理（esports 口径"空 tasks=[] 才 idle"的真实 schema 等价形态），
  仅 tasks 非空才拦截；productionQueue/waypoints 缺失仍 fail-closed。
supersedes: 无（新文档；继承 ARCH-20261209-003 v1.0.1 的 Skill 层架构语义）
baseline_diagnosis:
  - DIAG-ROUTER-STARVATION-20261209（W8'' 诊断书，credits 嵌套键 + dedup 计数）
  - W8Q-SKILL-COVERAGE-REPORT-20261209 §6-OP2 / §10-遗留 1（三局演进 100%→98%→100%，279→268→11 dedup 现场）
  - rusted-warfare-esports SKILL.md 仲裁规则 4 / P1 / 执行协议第 5 步（解法蓝本）
h1_probe:
  method: 只读 SSH 拉取线上 /root/rw/b09_probe/sdk/b11_agent/{agent,strategy,prompt,tools,config}.py 至本地
    D:\rwrts_recovery\work_op2_probe\（tools=11ba3064…/config=982faa04… 与 W8'' 终态一致，证明为线上真实代码）
  status: verified（dedup key/位置/豁免现状全部找到，见 §3）
red_line: 探针全程只读（SFTP get + listdir + sha256sum），零服务器写入、零密码打印/落盘、零游戏运行
```

---

## 1. 需求摘要

**objective（照任务卡，未改）**：让 LLM 的生产意图在"工厂空闲/无进展"时能真正进入执行队列并落地，消除"囤 credits + 工厂空转 10 万帧"，使 OP2 硬门可通过；同时不破坏 dedup 原本防重复建造/请求风暴的职责。跑一局（duel，6.25 节流）验证。

**问题现场（W8''）**：279 条 intent deposit（build 7 + produce 272）→ 268 条被 dedup 防抖吞掉 → 仅 11 条唯一 envelope 提交（build 5 + produce 6）。工厂 #17 产物间隔 14331→15311→120900→147300→200100 帧，空闲段最长 20 万帧（>8 分钟游戏时间），终局 credits 227,872，>25% 窗口囤钱占比 100% >> 15%。

**解法方向（人类裁决 (a)）**：并入 rusted-warfare-esports skill 三条规则——仲裁规则 4（连续 3 步无进展→让位重算，不同参数重试）、P1（credits>5000 duel 强制消费）、回执核验（EFFECT_WINDOW 3000 帧无状态变化→no_effect→换备选）。

---

## 2. 基线诊断

### 2.1 dedup 机制精读（H1 探针结论，基于 W8'' 验证基线 + 线上 diff）

W8'' 验证局四角闭合的 agent.py SHA = dba5ec9e804a…（本地快照 `verification\w8q-skill-20261209\_server_code\`），这是最后一个被验收过的代码状态。dedup 链路如下：

**dedup key 构成**（agent.py W8'':1008-1014，线上漂移版 :1031-1038）：

```python
fp = hashlib.sha256(json.dumps(
    {"route": env["route"], "intent": env["intent"]},
    sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()
```

- **key = route + intent 体全量的参数哈希**。对 produce intent（`_translate_train` 产出 `{actorId, actionId, cancel:false}`，strategy.py:370-381）而言，同一工厂 + 同一 actionId + cancel=False → 每周期 fp 完全相同。fp 不含时间、不含队列状态、不含目标工厂状态。
- **去重桶按 actor_key 分桶**（`active_intents: dict[actor_key, dict[fp, last_submit_wall_ts]]`，agent.py:688-690）。produce 走 `route="actions"`，actor_key = `intent.actorId` = 工厂 id（agent.py:551-552）。**即 dedup 是"每工厂 + 全参数"粒度**——工厂 idle 时同参数 produce 同样被吞（H1 判定成立）。
- **TTL 永不过期问题（饥饿锁，本次诊断新发现）**：dedup-skip 分支在跳过时**刷新时间戳**（`active_intents[actor][fp] = now_wall`，W8'':1016）：LLM 持续重发同一 produce → fp 时间戳每周期刷新 → `INTENT_TTL_WALL_SEC=30s` 的过期判定（agent.py:1086-1099）**永不触发**。W8'' 的 "TTL expired 10" 全部是 LLM 停止请求后才过期的 fp。这就是 268 条被吞而没有任何一条因 TTL 过期放行的机制解释。
- **W8'' 版豁免现状：零豁免**。dedup 判定对所有 kind 一视同仁，无任何按 kind / 按目标状态 / 按无进展的分支。W8'' 现场 268 条 skip 全部命中此路径。
- **produce 的 kind 标记已存在**：`_translate_train` 返回信封级 `kind="produce"`（strategy.py:375），`_make_envelope` 落到 envelope["kind"]（agent.py:543-569）。**豁免所需的语义标记无需新增，直接可用**。

**consume/回执链路**：batch 按 seq 排序逐条 `submit()` → `_record_evidence`（evidence.jsonl）→ `ledger_note_receipt`（strategy.py:982-998，写 `last_receipts`（cap 3）与 `actor_last_intent[actor]={kind,frame,effect}`，effect 仅 pending/rejected 两态，submit 时点）→ repair 另走 `ledger_track_effect`（produce 无效果追踪——见 §4.4 设计决策）。telemetry 为 15s 节流落 `pendingIntentsDepth`（agent.py:1138-1153，F-REV-6 更正：非每 tick）。

### 2.2 服务器代码漂移警报（探针附带发现，升级裁决项）

线上三文件已偏离 W8'' 验证基线（diff 全文见 `work_op2_probe\diff_w8q_vs_live.py` 输出）：

| 漂移点 | 位置 | 内容 | 与治理/验收的关系 | v1.2.0 处置 |
|---|---|---|---|---|
| 快通道1：produce 无条件免 dedup | agent.py:1040-1059（有 `agent.py.bak_dedup_skip` 备份） | `is_produce = env.get("kind")=="produce"`，produce 跳过 dedup、提交后也**不入 active_intents** | **无边界豁免**：无 idle 前置、无 K 周期门控、无限频、无审计事件区分——与本任务 H2 要求的"带硬边界的豁免"相悖，且未经任何验证局 | ① **整体删除，替换为 §4.2 的带门控豁免**（idle 双查 + K=3 + 双闸限频 + 120 上限 + 独立 audit/计数）。被门控拦截的 produce 回归正常 dedup + active_intents 语义。"工厂连续生产"由豁免达成，但比原快通道更安全 |
| V5 FULL BYPASS | strategy.py:1283-1285 | `validate_skill_scope` 首两行直接返回放行（`return {"chosen_skill": 首候选, "allowed_calls": 全部工具}`），其后原实现（:1286 起）成为不可达死代码 | **摧毁 ARCH-20261209-003 §5/§7.2/§7.3**：越界判定、C3 全部断言、OP-A3 的"H2 fallback ≤5% / 无越界"口径在该状态下不可测（outOfScope 恒 0 是 vacuous） | ② **配置化双档** `B11_SCOPE_BYPASS`（config.py 新常量，默认 `"0"`）：=0 恢复原 validate_skill_scope 语义（删除 :1286 起死代码或显式标注不可达）；=1 保留旁路但打 audit 事件 `scope_bypass_active`。验收局一律用默认 0 |
| V4 角色分裂 | agent.py:280-299 + prompt.py:611-666 | daemon A=后勤/economy、B=军事/military，按 daemon 过滤 Skill 候选集 + 换角色 system prompt | 改变 Skill 集合与路由结构（任务卡 scope_out 明令不动）；`SKILLS_ECONOMY`/`filter_skills_by_role`/`get_system_prompt_for_role` 在 prompt.py **重复定义两处**（:614-630 与 :653-666）；`strategy.enrich_owned_units` 被 agent.py:948 调用但 strategy.py **无定义**；agent.py:291 用 `except NameError` 兜未定义变量 | ③ **配置化双档** `B11_ROLE_SPLIT`（默认 `"0"`）：=0 与 W8'' 语义一致（角色档全部不生效）；=1 启用角色档，但必须先清三个 defect（重复定义删成一份 / enrich_owned_units 实现或删调用二选一 / NameError 改显式判空），详见 §4.6 |
| V7 全量审计 | agent.py:299-306, :350（F-REV-3 行号更正，原引 287-297 偏差 ~12 行；287-292 实为 V4 过滤代码） | 每周期把完整 system_prompt + context 前 3000 字符落 audit（:350 tool_calls 全量属实） | 日志体积放大（32MiB public.jsonl 上限本局已触及），且审计未走审批 | ④ **保留审计但截断**：`context_preview` 截 1500 字符（config 常量 `B11_AUDIT_CONTEXT_PREVIEW_CHARS`，默认 `"1500"`）；`system_prompt` 字段不再全文落 audit（只落长度），日志压力收敛 |
| 第 5 处漂移：build_context anchor 注入 | agent.py:267-270（F-REV-3 补列） | W7 回退路径 build_context 的 world_data 注入 `anchor_x/anchor_y` 键；grep 证实 prompt.py build_context 不消费该键 | **当前 inert（无行为影响）**：=0 档与 W8'' 非逐字节的唯一差异点；若未来 build_context 开始读取会静默改变 context | **保留**（随 .preop2fix 全文件备份覆盖，不做定点删除——删除会对 W7 回退路径造成一次未经验证的写回；键当前 inert，处置写明留痕） |

**基线处置（v1.2.0，人类裁决，替代 v1.0.0 的"步骤 0 复位到 .w8pfix"）**：**不恢复 .w8pfix/W8'' SHA 基线**。实施步骤 0 改为：把线上漂移态三文件（agent.py/strategy.py/prompt.py）备份为 `.preop2fix` 后缀并 SHA 取证 → **直接在漂移版上改造**。理由（人类裁决）：① 漂移即线上现实，复位=一次未经验证的大规模回写，引入与线上行为无关的回归面；② 漂移中的"快通道1"方向与 H2 一致，其合理意图由本设计的带门控豁免吸收；③ V4/V5 两项未经审查的语义改动以配置开关双档化隔离——默认档（两开关=0）恢复 W8'' 语义，使 OP-A2/A3/A4 的验收口径仍建立在 W8'' 对齐语义上；④ 漂移态备份可原样恢复，处置可逆。W8'' 验证基线 SHA（agent=dba5ec9e… / strategy=a98e2923… / prompt=beed6693…）**降级为语义对齐参照**（验收判定 outOfScope/H2 语义是否与之一致），不再是部署目标。

### 2.3 根因链（W8'' 现场逐帧解释）

```text
LLM 在 40_production 作用域每周期发 train(factory#17, action)（272 次 tool call）
   │  fp = sha256(route+{actorId,actionId,cancel:false}) → 周期性恒同
   ├─→ dedup 判定（W8'' agent.py:1015）：fp ∈ active_intents[actor] 恒真（skip 时刷新时间戳，TTL 永不到期）
   │      └─ 268 条 skip，工厂拿不到重复入队指令 → productionQueue 清空后无人补产
   │             └─ 产物间隔 14331→15311→120900→147300→200100 帧，工厂长期 idle
   ├─→ LLM 视图（prompt.py:496-497 切片）只见 idle_factories=[id]，无 queue/回执字段
   │      └─ LLM 不知道"上次 produce 是否落地"，只能同参数重试（被吞）→ 决策退化
   └─→ credits 收入 ≈1.04/帧 ≫ 生产投放 → 终局 227,872，OP2 FAIL
```

三条线的修复分别对应 H1（dedup 豁免）、H2（豁免边界）、H3（切片可见性）。

---

## 3. 架构总览

最小改动三件套，全部落在 agent.py / strategy.py / prompt.py / config.py（config 仅加常量）。**v1.2.0 起实施基线为线上漂移版（.preop2fix 备份后直接改造）**，另加两个双档配置开关隔离漂移语义（默认档 =0 与 W8'' 语义对齐）：

```text
┌─ 配置开关（config.py，env overridable，验收局钉 0）────────┐
│ B11_SCOPE_BYPASS  = "0"  → validate_skill_scope 正常裁决    │
│ B11_ROLE_SPLIT    = "0"  → 角色档不生效（W8'' 语义）         │
└─────────────────────────────────────────────────────────────┘

┌─ 决策周期（daemon, 1.25s wall）────────────────────────────┐
│ LLM tool call: train(factory, action)                      │
│   ↓ translate（不变）→ envelope kind="produce"（不变）      │
│   ↓ deposit（不变，PENDING_QUEUE_MAX_PER_ACTOR=8 兜底）     │
└──────────────┬─────────────────────────────────────────────┘
               ↓ consume 循环（唯一语义变更点 ①）
   dedup 判定 + 有边界 produce 豁免 gate：
     kind=="produce" 且 目标工厂 idle（productionQueue/waypoints/tasks 三查全空）
     且 frame − last_progress_frame ≥ 1400（帧基准连续无进展）
     且 距上次豁免 ≥ 双闸限频（5s wall + 1500 帧）且 局内未超 120 次
       → 豁免一次（audit: llm_intent_dedup_exempt_produce）
     其余一切（build/upgrade/move/…，produce 队列非空时）dedup 原语义不变
               ↓ submit（不变）
   回执 → ledger_note_receipt（不变）
┌─ observe fold（每 0.1s tick，新增点 ②，帧基准 F-REV-1）──────┐
│ ledger["produce_watch"]：工厂三查任一非空 → last_progress_frame │
│ 刷新为当前帧（生产有进展，豁免资格复位）；三查全空 → 保持原值   │
│ （连续空闲帧数持续增长）——produce 的"回执核验"                │
└─────────────────────────────────────────────────────────────┘
┌─ 切片渲染（新增点 ③）──────────────────────────────────────┐
│ 40_production 切片：每工厂 queue/最近回执字段（prompt.py）   │
└─────────────────────────────────────────────────────────────┘
```

**强制消费规则落点（任务卡设计要求 4）**：rule_router 现有实现已覆盖 esports P1——strategy.py:1198-1210 在 P5/P6 对 `credits > FORCE_SPEND_LIMIT(=5000, duel)` 加权（20_expansion 50→59、40_production 45→58，"囤钱解药"注释即为此设计），config.py:121 阈值与 esports skill P1 的 duel 5000 完全一致。**本设计不再新增 credits 触发档**，理由：
1. W8'' 现场 P5/P6 全程命中（credits 19 万 ≫ 5000），路由器从未饿死——瓶颈不在路由层；
2. 40_production 触发条件（`idle_factories and credits > PRODUCE_MIN(300)`）是生产的前置事实约束：无 idle 工厂时无法 produce，加 credits 档只会改变 Skill 优先级而不改变可执行性；
3. melee 档（esports：>3500）由 profiles/melee.md 的 FORCE_SPEND_LIMIT 覆盖项承载（架构阈值已有该机制），实现时核对 profiles 数值即可，不改代码。

---

## 4. 模块职责与语义变更明细

### 4.1 config.py（新增 7 常量，零语义）

```python
# ── 漂移双档开关（v1.2.0，默认档 = W8'' 语义，验收局钉 "0"）──
SCOPE_BYPASS              = os.environ.get("B11_SCOPE_BYPASS", "0")   # "1" = validate_skill_scope 旁路（打 audit scope_bypass_active）
ROLE_SPLIT                = os.environ.get("B11_ROLE_SPLIT", "0")     # "1" = daemon A/B 角色档（启用前须清 §4.6 三 defect）
# ── produce 豁免硬边界（v1.2.1 帧基准，F-REV-1 落定）──
PRODUCE_RETRY_IDLE_FRAMES      = float(os.environ.get("B11_PRODUCE_RETRY_IDLE_FRAMES", "1400"))
PRODUCE_RETRY_MIN_GAP_WALL_SEC = float(os.environ.get("B11_PRODUCE_RETRY_MIN_GAP_WALL_SEC", "5.0"))
PRODUCE_RETRY_MIN_GAP_FRAMES   = float(os.environ.get("B11_PRODUCE_RETRY_MIN_GAP_FRAMES", "1500"))
PRODUCE_RETRY_MAX_PER_GAME     = int(os.environ.get("B11_PRODUCE_RETRY_MAX_PER_GAME", "120"))
# ── V7 审计截断（v1.2.0）──
AUDIT_CONTEXT_PREVIEW_CHARS    = int(os.environ.get("B11_AUDIT_CONTEXT_PREVIEW_CHARS", "1500"))
```

（v1.2.1 注：v1.2.0 的 `PRODUCE_RETRY_IDLE_CYCLES=3` 因 K 计数基准矛盾（F-REV-1）废止，
更名 `PRODUCE_RETRY_IDLE_FRAMES=1400`，语义 = 帧基准连续无进展阈值。）

### 4.2 agent.py（唯一语义变更点：consume 循环 dedup 判定，漂移版 :1040-1059 一带）

**前（线上漂移版"快通道1"，本次改造起点）**：
```python
is_produce = env.get("kind") == "produce"
if (not is_produce) and fp in active_intents.get(actor, {}):
    active_intents[actor][fp] = now_wall        # 非 produce：skip 刷新（漂移版与 W8'' 一致）
    counts["dedupSkipped"] += 1
    audit({"note": "llm_intent_dedup_skip", ...})
    continue
# 快通道1：produce 无条件放行（无 idle 前置/无门控/无限频/无独立审计）
# 且提交后不入 active_intents（漂移版 :1057-1059）
```

**后（删除快通道1 整体，替换为带门控豁免）**：
```python
is_produce = env.get("kind") == "produce"
if fp in active_intents.get(actor, {}):
    if (is_produce
            and strategy_mod.produce_retry_allowed(
                    ledger, env, observation, frame, now_wall)):
        # 豁免路径：不刷新 active_intents 时间戳，直接放行一次
        counts["dedupExemptProduce"] = counts.get("dedupExemptProduce", 0) + 1
        audit({"note": "llm_intent_dedup_exempt_produce",
               "intent_id": env["intent_id"], "actor": actor,
               "idle_cycles": ..., "frame": frame})
        # 不入 active_intents（豁免提交与常规提交同权，见下）
    else:
        active_intents[actor][fp] = now_wall    # 原语义：skip 刷新（含 produce 被 gate 拦截时）
        counts["dedupSkipped"] += 1
        audit({"note": "llm_intent_dedup_skip", ...})
        continue
```

**关键语义（对漂移版的修正）**：被 gate 拦截的 produce（未 idle / 帧基准不足 / 限频中 / 超上限）**回归正常 dedup 语义**——进 skip 分支、入 active_intents、受 TTL 约束。漂移版"produce 永不 dedup、永不入桶"的无边界行为不复存在。豁免放行后与常规提交同权（入 evidence/ledger receipts）。

**submit 后入桶规则（v1.2.1 F-REV-2 必改，衔接细节）**：漂移版 submit 后的 `if not is_produce:` 入桶语句（:1057-1059，快通道1 的另一半）**整体删除**，替换为按"本次提交是否为豁免"分流：

- **常规提交（含 produce 首提、build/upgrade/move 一切 kind）恢复 W8'' 无条件入桶**：`active_intents.setdefault(actor, {})[fp] = now_wall`。这是豁免机制能被咨询的前提——若常规 produce 永不入桶，fp 恒不在桶内，dedup 判定恒不命中，gate 永远不被咨询，produce 退化为无限免费提交（快通道1 变相回归）。
- **仅豁免提交跳过入桶/刷新**：豁免路径经显式 flag（`_exempt`）跳过入桶语句，不重置 fp 时间戳——豁免后的同 fp 请求完全交给 gate 的限频双闸与 fold 进展复位管理（理由见 §4.3"不入 active_intents 的理由"）。

**显式自检断言（F-REV-2）**：豁免后下一条同参数常规提交（限频窗口内）仍被 dedup skip，且其入桶动作把该 fp 的桶时间戳刷新为新提交时刻（C13c，§11）。

**实施注**：本判定与入桶规则在 agent.py 中抽为模块级纯函数 `_consume_dedup_gate` / `_consume_record_submit`（§9 模块级纯函数先例，`_make_envelope` 同款），main() consume 循环调用之——语义与本节逐条一致，且使 C13 组可对真实代码路径离线断言（C11 stub 全链路框架只覆盖 deposit 段，不覆盖 consume 段）。

非 produce（尤其 build）的 dedup 语义**逐字节不变**：防重复建造、skip 刷新 TTL、30s 过期、expired 审计全部保持（任务卡 scope_in 底线）。

### 4.3 strategy.py（新增 1 个 gate 函数 + 1 处 ledger fold，不改路由梯）

**`produce_retry_allowed(ledger, env, observation, frame, now_wall) -> bool`**（新增，约 +60 行）：

职责：produce 豁免的唯一判定入口，持有全部硬边界。判定顺序（短路式）：

1. **工厂状态核验（idle 三查，v1.2.1 F-REV-4；v1.2.2 tasks 缺失语义修正）**：`observation["ownedUnits"]` 中找 `id == env.intent.actorId`。`productionQueue`、`waypoints`：真实引擎 schema 必有（5546 observe 样本实证）→ **缺失/类型异常/非空一律 False（fail-closed）**。`tasks`：真实引擎 observe schema **不存在该字段**（op2r 局 commandCenter 5546/5546 样本缺 tasks）→ **缺失按"空"处理**（esports SKILL.md :57 口径"空 tasks=[] 才 idle"在真实 schema 下的等价形态），仅 tasks 非空（若未来引擎补字段）→ False。取舍依据：tasks 判空（F-REV-4 选项一）若对缺失也 fail-closed，则 gate 在真实 schema 下恒拒绝（op2r 一局实证：185 次 CC idle train 全部被吞、0 豁免——正是修复目标场景），故按 F-REV-4 选项二落地：写明 omit（缺失）依据，仅拦非空。规避 `waypoints=[] && productionQueue=[] && tasks 非空` 的残余误判窗口仍然成立（非空即拦）。
2. **帧基准连续无进展（v1.2.1 F-REV-1 落定，唯一口径）**：gate 只读 `ledger["produce_watch"][actor]["last_progress_frame"]`，条件 **`frame − last_progress_frame >= PRODUCE_RETRY_IDLE_FRAMES(=1400)`**。计数由 ledger fold（下述）维护：fold 在三查任一非空时把 last_progress_frame 刷新为当前帧（= 有进展、豁免资格复位），三查全空时保持原值（连续空闲帧数持续增长）。1400 帧 = esports 仲裁规则 4 的 3 决策周期（dual-mode 1.25s/周期 ≈ 3.75s wall ≈ 1400 game 帧 @374.9fps）。首见工厂时 fold 以当帧初始化 last_progress_frame（从首次观察起算满 1400 帧才可能豁免，防冷启动误放）。**不存在"0.1s tick 累加 streak"口径（v1.2.0 §4.3 该表述废止）**——若按 0.1s tick 累加而 K=3，0.3s idle 即豁免，比设计意图早一个数量级（审查 F-REV-1 实锤）。
3. **限频双闸**：`now_wall - last_exempt_wall_ts >= 5.0s` **且** `frame - last_exempt_frame >= 1500`（墙钟 + 游戏帧双闸，防时钟解耦回潮）。
4. **局级上限**：`ledger["produce_watch"][actor]["exempt_count"] < 120`（防极端局风暴；120 = 225000 帧 / 最短产物间隔 14331 帧 ≈ 15 次真实生产需求的 8 倍裕度）。
5. 全过 → 更新 `last_exempt_wall_ts/last_exempt_frame/exempt_count(+1)`，返回 True。

**ledger fold 扩展**（`ledger_observe` 尾部追加约 12 行，帧基准）：每 0.1s tick 对每个 owned 工厂（landFactory/airFactory/seaFactory/commandCenter——与 `_translate_train` 允许的 actor 域一致）：三查任一非空 → `last_progress_frame = frame`（队列推进 = 生产有进展，豁免资格复位——这就是 produce 版"回执核验"：esports 执行协议第 5 步的 EFFECT_WINDOW 无状态变化→no_effect→换备选，在 produce 场景等价于"队列持续空 = 无效果"）；三查全空 → **不写**（连续空闲帧数自然增长）；productionQueue 字段缺失/类型异常 → 按"有进展"处理（保守，宁可少豁免）。

**不入 active_intents 的理由**：豁免提交若入桶，fp 时间戳重置，30s 内 LLM 的合法连续追加（工厂 idle→豁免→下一周期 LLM 可能换 actionId，fp 本就不同；同 fp 请求则被门控限频拦住）不受影响；不入桶则豁免后的同 fp 请求完全交给 gate 的限频/K 计数决定，去重职责单一化（dedup 管非 produce，gate 管 produce），避免两套时间戳互相打架。

**rule_router / 滞回 / 熔断：零改动**（§3 强制消费论证）。**validate_skill_scope：仅漂移开关化（§4.6-②），默认档恢复其 ARCH-20261209-003 §7.3 原语义，不算路由梯改动**。

### 4.4 prompt.py（40_production 切片补充，H3 落点）

现 :496-497 仅一行 `idle_factories=[...]`。扩为（约 +12 行）：

```text
-- factories (生产视图)  id | type | queue | wp | tasks | 状态 | last_train
  #17 | landFactory | queue=0 | wp=0 | tasks=0 | IDLE 21000 帧 | last_train=produce/pending@14331
  #20 | landFactory | queue=2(u_builder,u_c_tank) | wp=0 | tasks=0 | PRODUCING | last_train=-
```

字段来源：`ownedUnits[].productionQueue/waypoints/tasks`（真实 schema 已有）、`ledger["actor_last_intent"][factory_id]`（4.1 已有结构）、`ledger["produce_watch"][id]["last_progress_frame"]`（4.3 新增，IDLE 后帧数 = frame − last_progress_frame）。LLM 由此看到：上次 train 是否入队（queue>0 = 已落地）、工厂空闲了多久（帧基准）、最近回执 effect。**prompt.py 除工厂视图外仅一处改动**：角色函数重复定义删成一份（§4.6-③(a)，=0 档零行为变化）；build_context/W7 回退路径 C7 字节等价保持；render_slices 其余切片不动。注意 W8'' 遗留 3 的教训：不渲染"失败回执"假象，effect 字段只有 submit 时点的 pending/rejected，如实标注。

**实施约束**：切片行数上限 +8 行/工厂、最多 6 工厂，防止 context 膨胀（W8'' public.jsonl 已触 32MiB 上限；V7 漂移的审计按 §4.6-④ 截断后日志压力不再放大）。

### 4.5 明确不改清单（任务卡设计要求 6）

- **dedup 对 build 类指令的原有语义**（agent.py skip/刷新/TTL/expired 全链）——防重复建造是 W8'' 2 条 duplicate_build_target 客户端拦截之外的第二道防线；
- **llm_client.py / client.py / agent-sdk / game-lib.jar / BO6**（scope_out）；
- **ARCH-20261209-003 的 Skill 集合与路由结构**：10 Skill 分类学、路由梯 P0-P9、阈值表（1500/300/2000/5000）、滞回、熔断、99_fallback 直通放行语义——零改动；
- **tools.py**（train 工具 schema、SKILL_TOOL_SCOPES）零改动；
- **server skills/ 目录**（只读资源）零改动。

### 4.6 四项漂移处置明细（v1.2.0 新增，人类裁决逐条落实）

**① 快通道1 → 带门控豁免（§4.2，默认即生效，无开关）**：漂移版 agent.py:1040-1059 整体删除，替换为 produce_retry_allowed 门控豁免。"工厂连续生产"的合理意图由豁免达成（idle 工厂同参数 produce 在 K=3 周期后周期性放行），但比原快通道安全：有 idle 前置、有决策周期门控、有 5s wall + 1500 帧双闸限频、有 120 次/工厂/局上限、有独立 audit 事件 `llm_intent_dedup_exempt_produce` 与计数器 `counts["dedupExemptProduce"]`、有 produce_watch fold 回执核验。**被门控拦截的 produce 回归正常 dedup + active_intents 语义**（漂移版"produce 永不 dedup/不入桶"取消）。

**② V5 FULL BYPASS → `B11_SCOPE_BYPASS` 双档（默认 "0"）**：
- =0（默认，验收局钉值）：恢复 `validate_skill_scope` 的 ARCH-20261209-003 §7.3 原语义。实施时**删除漂移版 :1286 起的不可达死代码**（bypass return 之后的原实现整体），从备份 `.preop2fix/strategy.py` 取原函数体回填——或保留原实现但在 bypass return 处显式标注"仅 B11_SCOPE_BYPASS=1 时可达"；两法由工程师按 diff 干净程度二选一，取证记录进 W8R 证据。
- =1：保留旁路行为，但每次裁决在 events 中打 record 并落 audit 事件 **`scope_bypass_active`**（字段 frame/chosen_skill/allowed_calls_count），使旁路档可从 telemetry 对账、不可静默。
- 约束：`B11_SCOPE_BYPASS=1` 与验收局互斥——任何 OP-A 判定局 spec 钉 `B11_SCOPE_BYPASS=0`；=1 仅作为漂移行为的功能保留档存在。

**③ V4 角色分裂 → `B11_ROLE_SPLIT` 双档（默认 "0"）**：
- =0（默认）：角色档全部不生效——`system_prompt` 恒为 `SYSTEM_PROMPT`，候选集不过滤，与 W8'' 语义一致。漂移代码保留在文件中但被开关短路。
- =1：启用 daemon A=economy / B=military 角色档，但**启用前必须清三个 defect**：
  - (a) prompt.py 中 `SKILLS_ECONOMY` / `filter_skills_by_role` / `get_system_prompt_for_role` 的重复定义（漂移版 :614-630 与 :653-666 两处）**删成一份**（建议保留 :653-666 一份：其 `get_system_prompt_for_role` 直接引用模块级常量，无 dir() 兜底技巧）；
  - (b) `strategy.enrich_owned_units` 被 agent.py:948 调用但 strategy.py **无定义**（现被 `except Exception: pass` 吞掉，purpose 注入从未生效）。二选一并写明取舍理由：**本设计选"补实现"**——在 strategy.py 增加 `enrich_owned_units(ledger, units)`（约 +15 行：按 ledger 中 unit 最近意图/角色给 ownedUnits 注入 `purpose` 字段，军事 daemon 的 SYSTEM_PROMPT_MILITARY :647 明确依赖该字段；agent.py:948 调用点与军事 prompt 引用都保留，改动面最小且=1 档功能完整）。理由：删调用 + 删军事 prompt 的 purpose 引用会改变 =1 档的 prompt 语义，属于对漂移功能的二次裁剪，不如补齐一个纯函数；**且调用点圈进 `B11_ROLE_SPLIT=1` 门控（v1.2.1 F-REV-5）：=0 档不执行该函数**，使"补实现"的执行路径与角色档同进退，=0 档行为与 W8'' 完全一致。原调用点的 `except Exception: pass` 同时删除（函数为 fail-closed 纯内存契约，永不抛异常，静默兜底与 read_credits 纪律冲突）；
  - (c) agent.py:291 的 `except NameError: pass`（兜"candidates 未定义"）改为**显式判空**（`if candidates:` 包裹过滤逻辑，删除异常兜底）——异常兜底掩盖真实代码路径缺陷，与 read_credits"绝不静默吞异常"纪律冲突。
- (a)(c) 两个 defect 在 =0 档下也建议顺手清除（纯清理、零行为变化）；(b) 仅在 =1 前置强制。

**④ V7 全量审计 → 保留 + 截断**：审计能力保留（LLM 输入留痕对事后归因有价值），但 `context_preview` 从 3000 截为 **1500 字符**（config 常量 `B11_AUDIT_CONTEXT_PREVIEW_CHARS`，默认 "1500"），且 `system_prompt` 字段不再全文落 audit（只落 `system_prompt_len`）。日志体积回到 W8'' 量级（32MiB public.jsonl 上限不再被审计放大）。

---

## 5. 核心假设与最小验证（门禁 B 状态更新）

| 假设 | 状态 | 本设计给出的最小验证 |
|---|---|---|
| H1 dedup 按意图参数去重，工厂 idle 时同参数 produce 也被吞 | **verified**（探针） | dedup key=route+intent 参数哈希（agent.py W8'':1008-1015）、按 actor_key 分桶、skip 刷新时间戳致 TTL 永不到期、W8'' 版零豁免、produce kind 标记现成。268 吞判定位：`fp in active_intents[actor]` 且 fp 恒同 |
| H2 idle 时 no-progress 重试（同参数重新入队，限频）可提升落地率且不引发风暴 | unverified（设计已完成） | 先过自检 C13 组（复现 268 现场→豁免→三重负例，§11）+ C14 开关矩阵（§11），再一局验证：produce 落地数显著上升 + pendingIntentsDepth=0 + 无 404 风暴 |
| H3 切片补充 queue/回执后 LLM 不再连续 3× u_builder | unverified | 一局验证：40_production 周期内 LLM 生产行为多样化（对照 W8'' 272 次意图 6 落地的退化节奏） |

**K 与限频参数依据（任务卡设计要求 2）**：

| 参数 | 值 | 依据 |
|---|---|---|
| K（连续无进展阈值，**帧基准**，v1.2.1 F-REV-1 落定） | **1400 game 帧**（gate 条件 `frame − last_progress_frame >= 1400`） | esports 仲裁规则 4 原文"连续 3 步无进展→让位重算"= 3 个 LLM 决策周期（dual-mode 1.25s/周期 ≈ 3.75s wall ≈ 1400 帧 @374.9fps）；对照 W8'' 现场最短空闲段 2.6 万帧（≈69s game）——1400 帧阈值在任何观测过的空闲段上都会触发，且足以过滤 LLM 单次抖动；与 §13 SKILL_HOLD_CYCLES=3 数值对齐（同一"3"的架构直觉，便于记忆）。计数由 fold 维护 last_progress_frame、gate 只读，**不存在 0.1s tick 累加口径** |
| 限频（墙钟） | **5.0s / 豁免一次 / 工厂** | ≥4 个决策周期；W8'' 最短产物间隔 14331 帧（≈38s game）——5s wall 上限 0.2 次/秒/工厂，比真实生产节奏慢一个数量级，引擎与 LLM API 均无压力 |
| 限频（游戏帧） | **1500 帧**（≈4s game @374.9fps） | 墙钟/游戏时钟解耦兜底（节流跑局墙钟≠游戏钟）；esports P0 no_effect 窗口 3000 帧的一半，保证一个 EFFECT_WINDOW 内至多豁免一次 |
| 局级上限 | **120 次/工厂/局** | 极端局兜底（风暴保险丝），8 倍于理论生产需求 |
| 结构性兜底（已有，不新增代码） | PENDING_QUEUE_MAX_PER_ACTOR=8 + FIFO 全局排空（每 tick） | 即使 gate 全部误放行，队列深度封顶 8/工厂，pendingIntentsDepth 结构性无法破百 |

---

## 6. 接口与数据契约

**新增 ledger 键**（strategy.new_ledger +1 键；ARCH-20261209-003 §8.1 实现增补条款，同 `skill_hold_cycles` 先例）：

```python
"produce_watch": {},   # factory_id -> {last_progress_frame:int,        # fold 维护：最近一次三查非空的帧（首见=当帧）
                       #                last_exempt_wall_ts:float|None,
                       #                last_exempt_frame:int|None, exempt_count:int}
```

**新增 audit/telemetry 事件**：`llm_intent_dedup_exempt_produce`（豁免放行，字段 intent_id/actor/exempt_count/frame）；`scope_bypass_active`（仅 B11_SCOPE_BYPASS=1 时由 validate_skill_scope 经 verdict events 由 agent.py 落，字段 skill_id/allowed_calls_count）；计数器 `counts["dedupExemptProduce"]` 并入 telemetry consume 行（与 consumedThisTick/pendingIntentsDepth 同行）。**W8'' 对账口径保持**：deposited − dedupSkipped − dedupExemptProduce = submitted。

**新增切片行契约**（prompt.render_slices 40_production 分支）：`-- factories (生产视图)` 头 + 每工厂一行（id|type|queue|waypoints|状态|last_train），queue 元素取 productionQueue 中的 actionId 串。

**produce_retry_allowed 契约**：输入 (ledger, env, observation, frame, now_wall)；输出 bool；**绝不抛异常**（任何字段缺失/类型异常 → False 保守不豁免，同 read_credits 纪律）；幂等副作用仅限放行时的 watch 状态更新。

---

## 7. 技术选型

- 豁免判定放 **agent.py consume 点 + strategy.py gate 函数**（状态在 ledger），而非 daemon deposit 点：deposit 点（agent.py:450-492）在 daemon 线程、拿不到主循环最新 observation 的同一快照（有锁但跨线程读 observe 有竞态），且 deposit 无法感知"已被吞几次"；consume 点单线程持有全部上下文，是最小且无竞态的位置。
- 不选"改 TTL/取消 skip 刷新"作为主修复：TTL 全局缩短会破坏非 produce 的防重复建造窗口（30s 是 W7 以来验证过的语义）；skip 刷新对非 produce 语义无害，不动。
- 不选"produce 一律免 dedup"（线上漂移版形态）：无边界豁免是请求风暴的回潮路径，且违反任务卡"防风暴回潮"的验收红线（OP-A3）。
- 配置全部走环境变量 overridable（config.py 既有纪律），跑局 spec 可钉值。

---

## 8. 影响文件范围

| 文件 | 改动 | 规模 |
|---|---|---|
| strategy.py | +produce_retry_allowed、new_ledger +produce_watch、ledger_observe 尾部 fold、validate_skill_scope 开关化（删死代码回填原实现）、+enrich_owned_units | 约 +95 行 |
| agent.py | consume 循环 dedup 判定分支（§4.2，替换快通道1）、角色档开关短路、NameError→显式判空、V7 截断 | 约 +25 行改写 |
| prompt.py | render_slices 40_production 分支工厂视图、角色函数重复定义删成一份 | 约 +12 行 / -18 行 |
| config.py | 2 开关 + 4 豁免常量 + 1 截断常量 | +7 行 |
| work_skill_impl/run_selfcheck.py | C13 组断言（§11）+ C14 开关矩阵组（§11） | 约 +160 行 |
| 三文件漂移态备份（实现步骤 0） | agent/strategy/prompt 备份为 `.preop2fix` 后缀，SHA 取证 | 0 净改动（取证后） |

tools.py / llm_client.py / client.py / skills/ 树 / profiles 数值：零改动。

## 9. 实施步骤（工程师视角，审查+人类批准后执行）

1. **漂移态取证备份（v1.2.0，替代原"基线复位"）**：线上三文件（agent/strategy/prompt）备份为 `.preop2fix` 后缀，sha256sum 取证（漂移态可原样恢复，满足 R1 可逆性）；**不恢复 .w8pfix/W8'' SHA**，后续改造直接在漂移版上进行 → 清 `__pycache__` → py_compile。
2. config.py +7 常量（2 开关 + 4 豁免 + 1 截断）；strategy.py gate/fold/开关化/enrich_owned_units；agent.py 豁免分支替换快通道1 + 角色开关短路 + 显式判空 + V7 截断；prompt.py 工厂视图 + 重复定义清理（顺序无依赖，可一并提交）。
3. 本地跑 run_selfcheck.py（C1-C12 全量回归 + C13 新增 + C14 开关矩阵，0 网络）→ 服务器全量自检 56+13+5 断言。
4. 一局验证（duel，6.25 节流，spec 复制改 runId/SHA（新 SHA = 改造后漂移版的 SHA），spec 钉 `B11_SCOPE_BYPASS=0`、`B11_ROLE_SPLIT=0` 默认档；一次只跑一局）：OP-A1~A5 判定（A2/A3/A4 在默认档口径，语义与 W8'' 对齐）+ H2/H3 判定 + F-REV-3 SSE p90。
5. 归档（W8R 证据 + 报告 + .preop2fix 备份清单；web 实况页 /battle?token=bw2026live 全程可看）。

---

## 10. 风险与回滚

| # | 风险 | 缓解 | 回滚 |
|---|---|---|---|
| R1 | **在漂移版上改造引入隐性耦合**（漂移代码未经审查，快通道1/角色档/旁路残留路径可能与新改动交互） | 步骤 0 全量 SHA 取证备份（.preop2fix）；C14 开关矩阵自检覆盖两开关 0/1 组合；默认档断言 = W8'' 语义（C14a）；py_compile + C1-C12 全量回归兜底 | 单文件回退：从 `.preop2fix` 恢复该文件（回到线上漂移态）；整体回退：三文件全部从备份恢复 |
| R2 | 豁免边界失效 → produce 重试风暴 | 三重防线：idle 三查（productionQueue+waypoints+tasks，v1.2.1 F-REV-4）+ 帧基准 1400 帧无进展阈值 + 5s/1500 帧双闸限频 + 局级 120 上限 + 队列深 8 结构封顶；audit 独立事件使风暴可从 telemetry 秒级定位 | 单开关回退：B11_PRODUCE_RETRY_IDLE_FRAMES 设大（如 10^9）即等效关闭豁免，恢复 dedup 原语义；或整体回滚三文件到 `.preop2fix` 备份 |
| R3 | 真实引擎 productionQueue 语义与假设不符（如生产中该字段仍空） | gate 对字段缺失保守不豁免（fail-closed）；自检 C13d 负例 + 跑局中 pendingIntentsDepth/404 监控；W8Q 观察末行 schema 已证实字段存在且 idle 时为空 | 同 R2 单开关 |
| R4 | **开关误配**（验收局 spec 漏钉 B11_SCOPE_BYPASS=1 → outOfScope/H2 口径 vacuous，验收失真） | spec 模板默认写入 `B11_SCOPE_BYPASS=0, B11_ROLE_SPLIT=0`；验收判定前置门新增一条：summary 的 env 摘要必须含两开关=0，否则局无效；C14a 使 =0 语义可在自检中先行验证 | 重新钉值跑局（spec 层修正，零代码回滚） |
| R5 | **漂移行为保留档（=1）被误当已验证功能使用** | 文档与 audit 双重标注：`scope_bypass_active` 事件使旁路档不可静默；报告明确 =1 档"仅功能保留、未经任何验证局" | 关闭开关即回默认档 |

次要风险：切片膨胀（行数上限已限）；豁免与滞回/熔断交互（豁免在 consume 层、不触路由层，无交互面）；K=3 误伤 LLM 合法连续追加（工厂 idle 时追加恰是本设计目的，非误伤）；validate_skill_scope 死代码回填与漂移版其余部分不一致（从 `.preop2fix` 取原函数体 + C3/C14a 断言验证）。

## 11. 测试策略与验收标准

**自检扩展（run_selfcheck.py 新增 C13 组，复用 C11 stub 全链路框架）**：

| 断言 | 内容 | 类型 |
|---|---|---|
| C13a | 复现 W8'' 268 被吞现场（**帧基准复算，v1.2.1**）：真实 schema observe（idle factory 三查全空 + credits 高），常规首提后同参数 produce 连续 N 次在 `frame − last_progress_frame < 1400` 期间全部 dedup skip（audit 全为 llm_intent_dedup_skip，零豁免事件） | 复现 |
| C13b | frame 前进至 `frame − last_progress_frame ≥ 1400`（fold 保持 last_progress_frame 不变）后同参数 produce → 豁免放行一次（audit 出 llm_intent_dedup_exempt_produce，counts["dedupExemptProduce"]==1，且 active_intents 时间戳不被刷新——豁免不入桶） | 修复生效 |
| C13c | 限频负例（含 F-REV-2 显式断言）：豁免后 5s wall 且 1500 帧内注入同参数再次 → gate 拦截仍 dedup skip，**且该 skip 的入桶动作把 fp 桶时间戳刷新为新提交时刻** | 限频+入桶规则 |
| C13d | 队列非空负例（双形态）：productionQueue=[u_builder] 工厂同参数 produce 永不豁免；productionQueue=[] 但 tasks 非空的工厂同样永不豁免（F-REV-4 三查） | 防风暴 |
| C13i | 真实 schema 形态（v1.2.2）：无 tasks 字段 + productionQueue/waypoints 空 → 帧基准满足后豁免放行（tasks 缺失=空；回归哨兵：op2r 局 0 豁免根因） | 真实 schema |
| C13e | 非 produce 负例：同参数 build 第 2 次 → 仍 skip（防重复建造语义回归哨兵，帧基准满足也不豁免） | 原语义保持 |
| C13f | produce_watch fold（帧基准复算）：三查任一非空 → last_progress_frame 刷新为当帧；三查全空 → last_progress_frame 保持原值；productionQueue 字段缺失 → 保守按有进展处理 | fold |
| C13g | 40_production 切片渲染 queue/last_train 字段（idle 与 PRODUCING 两形态） | H3 |
| C13h | 局级上限：经 gate 真实累加 exempt_count 至 120 后不再豁免 | 保险丝 |

**自检扩展二（v1.2.0 新增 C14 组：开关矩阵测试）**：

| 断言 | 内容 | 类型 |
|---|---|---|
| C14a | 默认档（BYPASS=0, SPLIT=0）：validate_skill_scope 正常裁决（越界调用产生 skill_out_of_scope/tool_out_of_scope 事件，outOfScope 可测）；system_prompt 恒为 SYSTEM_PROMPT、候选集不过滤（与 W8'' 语义一致）；角色相关漂移路径不生效 | 默认档语义回归哨兵 |
| C14b | BYPASS=1（SPLIT=0）：旁路放行（chosen_skill=首候选、allowed_calls=全部）且 audit events 含 `scope_bypass_active`；旁路不可静默 | 漂移保留档 |
| C14c | SPLIT=1（BYPASS=0，三 defect 清理后）：daemon A 取 economy prompt + 候选集过滤到经济技能；daemon B 取 military prompt；enrich_owned_units 为 ownedUnits 注入 purpose 字段（=1 门控下执行，F-REV-5）；无 NameError 异常兜底路径（candidates=None 回退路径显式判空不抛） | 角色档 defect 清理验证 |
| C14d | 四组合正交性：BYPASS × SPLIT ∈ {0,1}² 全矩阵下，C13 组核心断言（豁免放行/限频负例/非 produce 负例/fold）全部不变（豁免机制与两开关正交） | 正交性 |
| C14e | V7 截断：stub 驱动真实 daemon_loop，audit 事件 `daemon_*_llm_input` 的 `context_preview` 长度 ≤ B11_AUDIT_CONTEXT_PREVIEW_CHARS 且不含全文 `system_prompt` 键（只落 `system_prompt_len`） | 日志收敛 |

**验收（照任务卡 OP-A1~A5，判定口径 analysis/w7_operation_logic.py + op_recheck_w7.py；v1.2.0 起 OP-A2/A3/A4 在默认档（`B11_SCOPE_BYPASS=0`、`B11_ROLE_SPLIT=0`）判定，语义与 W8'' 对齐）**：

- **OP-A1**：工厂 idle 最长段显著缩短（对照 W8'' 120900/200100 帧，目标 <2 万帧量级）；produce 落地数 ≥10（对照 W8'' 6）。
- **OP-A2**：OP2 储蓄窗口占比 ≤15% PASS，或显著改善（<98% 且终局 credits 显著低于 227,872）由审查判定。
- **OP-A3**：无重复建造（duplicate_build_target ≤ W8'' 基线 2 条）、pendingIntentsDepth 全程 0、无 404 风暴、H2 fallback ≤5%、outOfScope 可测（默认档下 validate_skill_scope 原语义生效，C3/C12d/C14a 断言在线成立）。
- **OP-A4**：AC3/AC5/AC7/AC9 保持 PASS（SHA 四角闭合按**改造后新 SHA**：spec 钉入漂移态改造版 SHA，四角=spec/磁盘/summary.sourceSHA256/manifest）。
- **OP-A5**：battlefield SSE wall 间隔 p90 ≤2s（同一局实测，F-REV-3 收口）。
- 有效局前置门照 W8'' 口径（uncaught=0、envelope>0、闭环对账含 dedupExemptProduce 新键）**+ v1.2.0 新增**：spec/summary 环境摘要必须含 `B11_SCOPE_BYPASS=0`、`B11_ROLE_SPLIT=0`（R4 缓解），缺任一判局无效。

## 12. 变更日志

| 版本 | 日期 | 变更 | 作者 |
|---|---|---|---|
| v1.0.0 | 2026-12-10 | 初稿：H1 探针 verified + 服务器漂移发现 + 有边界豁免设计 | architect-b11-op2 |
| v1.2.0 | 2026-12-10 | 人类裁决落实：① 否决"步骤 0 复位到 .w8pfix/W8'' SHA 基线"，改为漂移态 `.preop2fix` 备份取证后直接在漂移版上改造（§2.2/§9）；② 快通道1 整体替换为带门控豁免，被拦截 produce 回归正常 dedup（§4.2/§4.6-①）；③ V5/V4 配置化双档 `B11_SCOPE_BYPASS`/`B11_ROLE_SPLIT`（默认 "0" = W8'' 语义），V4=1 前置三 defect 清理（重复定义删一份 / enrich_owned_units 补实现 / NameError 改显式判空）（§4.1/§4.6-②③）；④ V7 审计保留，context_preview 截 1500 字符常量（§4.6-④）；⑤ 自检新增 C14 开关矩阵组（C14a-e），OP-A2/A3/A4 改默认档判定，OP-A4 四角闭合按改造后新 SHA，有效局前置门加两开关=0（§11）；⑥ 风险表 R1 改写 + 新增 R4 开关误配 / R5 保留档误用（§10）。注：变更日志经核查无 v1.1.0 残留条目，版本号直接 v1.0.0 → v1.2.0 | architect-b11-op2-r2 |
| v1.2.1 | 2026-12-10 | 审查修订落实（REV-20261210-002-ARCH-01 §4，status → approved）：**F-REV-1（必改）** K 计数基准落定帧基准——gate 条件 `frame − last_progress_frame >= 1400`，fold 只维护 last_progress_frame，废止 0.1s tick 累加口径，config 常量更名 `PRODUCE_RETRY_IDLE_FRAMES=1400`，C13a/b/c/f 断言帧基准复算（§4.1/§4.3/§5/§11）；**F-REV-2（必改）** §4.2 补 submit 后入桶规则（常规提交无条件入桶 / 仅豁免提交跳过）+ C13c 显式断言（豁免后同参数提交仍 skip 且桶时间戳刷新）；**F-REV-3** 漂移表补第 5 处（agent.py:267-270 anchor_x/anchor_y，inert，保留）+ V7 行号更正 :299-306；**F-REV-4** idle 双查扩三查（productionQueue+waypoints+tasks，写明保守取舍）+ C13d 补 tasks 非空形态；**F-REV-5** enrich_owned_units 调用点圈进 B11_ROLE_SPLIT=1 门控（=0 不执行）；**F-REV-6** telemetry 15s 节流措辞更正（§2.1）。实施注：§4.2 判定抽为模块级纯函数 _consume_dedup_gate/_consume_record_submit（语义逐条一致，供 C13 离线断言真实路径） | engineer-b11-op2 |
| v1.2.2 | 2026-12-10 | 一局实证返工（op2r-skill-20261210 局后取证）：真实引擎 observe schema **无 tasks 字段**（commandCenter 5546/5546 样本缺 tasks）——v1.2.1 的"任一字段缺失→False"使 gate 在真实 schema 下恒拒绝（本局 185 次 CC idle 同参数 train 全部 dedup skip、dedupExemptProduce=0，恰为修复目标场景）。§4.3 步骤 1 修正：tasks 缺失按"空"处理（esports"空 tasks=[] 才 idle"的真实 schema 等价形态），仅 tasks 非空→False；productionQueue/waypoints 缺失仍 fail-closed。§11 新增 C13i 断言（真实 schema 形态豁免放行，0 豁免根因回归哨兵）。F-REV-4 两个落地选项中的"写明 omit 依据"路线正式采纳 | engineer-b11-op2 |
