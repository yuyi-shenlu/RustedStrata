# 架构设计：Dify Workflow 承载 B11 决策层（编排基线 v1.0）

## 元信息

- **doc_id**: `ARCH-20261214-001-DIFY-B11-ORCHESTRATION`
- **version**: `v1.0`（待审批草案）
- **status**: `PENDING_APPROVAL`
- **task_id**: `T-20261214-001`
- **owner**: architect
- **reviewers**: execution_reviewer, human
- **created_at**: 2026-12-14T09:45:00+08:00
- **approved_at**: —
- **关系**：本档是**集成架构**，不推翻也未冻结 `ARCH-20261208-002 v1.0.2` / `ARCH-20261211-001 v1.1.0`；两者仍为 WAITING_APPROVAL。本档批准后仅授权 §9 Phase 0/1，Phase 2/3 及任何服务器 `.py` 改动需再次确认。

---

## 1. 需求摘要

目标是把已经跑通的 Dify Workflow / MCP 从「仅替换 LLM 后端」升级为可演进的 B11 决策编排层，同时不破坏 B11 既有契约：LLM 管决策，框架管落地，验收看游戏内状态变化。

成功形态：Dify 暴露一个可审计的决策接口，接收 Python 侧注入的局面事实、候选 Skill、已加载的 SKILL 文本、工具 schema、回执摘要；输出结构化的 `tool_calls`、所选 Skill、校验事件与追踪字段。Python 侧继续负责 observe/menus 读取、profile 选择、SKILL 文件读取、协议转换、Envelope 队列、dedup/TTL/evidence/回执闭环。

---

## 2. 基线诊断依据（门禁 A — 强制章节）

### 诊断来源列表

| 编号 | 来源 | 类型 | 关键发现 |
|------|------|------|---------|
| 1 | `knowledge/requirements_design/research-report-T-20261214-001.md` §9 | 门禁 C 调研报告 | Dify Code 节点只能做无状态 JSON 转换；完整 B11 决策链不能整体搬入（F3/F7/F27/F31，I1）。 |
| 2 | 同上 §3 F38、§4 I2 | 实测事实 | 当前 MCP 入参 `system_prompt`/`battlefield_context`/`tools_json` 证明 Python 已做完路由与 SKILL 披露，Dify 三节点只做 LLM 调用。 |
| 3 | 同上 §3 F37、§4 I5 | 实测事实 | 换 key 后旧 Redis 凭据缓存仍导致 402；配置生效必须含逐 key 清缓存与只读核对。 |
| 4 | 同上 §6 C1/C2/C3/C4 | 冲突登记 | 文档版本新于 1.21；Code 依赖白名单、输出深度、MCP tool result 映射存在版本冲突，需探针消歧。 |
| 5 | `rebuild/ARCH-20261208-002-PLAYER-INTENT-LAYER-v1.0.2.md` §3/§4/§12 | 本地诊断（未批准） | 当前 `agent.py` 行号与 envelope/队列/AC6 判据；LLM 决策层与框架落地层必须分离。 |
| 6 | `rebuild/ARCH-20261211-001-DECISION-MIGRATION.md` §2/§6、REV-20261210-005-IMPL-01 | 本地诊断（未批准） | op2r5 局内 FAIL：30_tech 命名空间错位、upgrade 指令从未注入、60/70 零候选；分数梯冻结在 `.py` 是结构性问题。 |
| 7 | `rebuild/ARCH-20261209-003-SKILL-DECISION-LAYER.md` | 本地设计 | SKILL 渐进披露、loader 兜底、scope 校验链是既有决策数据面；不得用向量近似检索替代。 |
| 8 | `.workbuddy/memory/2026-12-14.md` | 实测记录 | Dify 登录/CSRF/edition/Redis/402/插件安装与端到端 MCP 调用均已实测闭环。 |

### 核心结论

基线暴露的核心矛盾是：**Dify 当前接管的只是 LLM 节点，不是决策编排**。如果直接把 rule_router / SKILL 加载 / 回执状态塞进 Dify，会撞上 Code 沙箱禁文件 IO、禁网络、无跨周期状态三条硬边界（调研报告 §3 F3/F7、§9）。因此本架构不追求“把 B11 全部搬进 Dify”，而是建立一个**明确分界的编排层**：Dify 只承载无状态决策与校验，Python 继续承载数据供给与协议状态。

第二个矛盾是**版本/映射不确定性**：Dify 1.21 与当前官方文档存在版本差，MCP 异常映射还会出现 `{}` + `isError=false` 的伪成功（调研报告 §6 C1-C4）。因此架构必须保留探针与降级路径，不能把“配置改了”当成“生效了”。

---

## 3. 架构总览

一句话定位：**Python 负责事实与状态，Dify 负责无状态决策与校验，MCP 负责把决策回传给 Python**。

```text
[Python b11_agent]
  observe/menus/world_map/frame/rejections/profile/SKILL文本/工具schema
        │  DecisionRequest（归一化 JSON）
        ▼
[Dify Workflow]
  Start → Code:normalize_request → Condition:decision_path
        → LLM:b11_decision → Code:validate_scope → End
        │  DecisionResponse（tool_calls + chosen_skill + events + trace）
        ▼
[Python b11_agent]
  translate_tool_call → IntentEnvelope → pending/deferred → submit → evidence → 回执
```

关键原则：

1. Dify workflow 每次 run 是**无状态**的；所有跨周期状态由 Python 注入/回写。
2. duel/melee 的阈值与 Skill 数据以**数据**进入 workflow，不写死成 Dify 分支策略。
3. 判据仍是游戏内状态变化；`submitted` 只作为协议层证据，不作为“学会”的证明。

---

## 4. 模块职责

| 模块 | 职责 | 输入 | 输出 | 状态 |
|------|------|------|------|------|
| `DecisionRequestBuilder`（Python，内嵌 `llm_client.py`） | 把现有 daemon 上下文归一化为 Dify 入参；包含 mode、profile、candidates、skill_bundle、tool_specs、rejections_summary | daemon 共享状态 + `rule_router` 结果 + SKILL 文本 | `DecisionRequest` JSON | 新增（在允许修改的六文件内） |
| Dify `Start` | 接收 `DecisionRequest` | JSON object | workflow variables | 复用 |
| Dify Code `normalize_request` | 校验 schema、裁剪超长字段、拆出 LLM prompt 与 scope 表 | `DecisionRequest` | `{system_prompt, battlefield_context, tools_json, scope_json, trace}` | 新增（探针后） |
| Dify Condition `decision_path` | 仅按 `request.status` / `mode` 做流程分档，不做战术决策 | normalized request | 分支标签 | 可选新增 |
| Dify LLM `b11_decision` | 生成结构化 `tool_calls`（当前已实测） | system prompt + context + tools | `tool_calls` JSON | 复用/加强约束 |
| Dify Code `validate_scope` | 纯函数移植 `validate_skill_scope`：选 Skill、裁剪越界动作、产出事件 | `tool_calls` + candidates + scope | `{chosen_skill, allowed_calls, rejected_calls, events}` | 新增（探针后） |
| Dify `End` | 组装 `DecisionResponse` | 上述输出 | JSON object | 复用 |
| `DecisionResponseAdapter`（Python，内嵌 `llm_client.py`） | 将 Dify/MCP 返回映射为 `llm_client.call()` 既有形态；识别空 `{}`、无效 JSON、上游错误；失败时交回 Python fallback | MCP tool result 或 Workflow API 返回 | `[{name,args,raw_id}]` 或抛 `LLMError` 子类 | 新增（在允许修改的六文件内） |
| Python 协议层 | translate / envelope / dedup / TTL / evidence / 回执 / submit | allowed_calls | SDK 请求与证据 | 保持不动 |

---

## 5. 接口与数据契约

### 5.1 `DecisionRequest`（Python → Dify）

```json
{
  "schema_version": "1.0",
  "request_id": "b11-<epoch>-<frame>-<seq>",
  "mode": "duel | melee",
  "state_version": "<profile/skills/scope 内容哈希>",
  "frame": 12345,
  "game_time_ms": 67890,
  "player_id": "p1",
  "world_epoch": "w-1",
  "profile": {"ENGAGE_RANGE": 700, "EXPAND_MIN": 1500},
  "candidates": [{"skill_id": "20_expansion", "score": 50, "reason": "..."}],
  "current_skill": "20_expansion",
  "skill_bundle": {"index": "...", "primary": "...", "reads": ["..."]},
  "battlefield_facts": "...(现有 battlefield_context 内容)",
  "tool_specs": [{"name": "select_skill", "parameters": {...}}],
  "scope_table": {"20_expansion": ["build", "note"]},
  "rejections_summary": [{"tool": "build", "action_id": "b1", "reason": "..."}]
}
```

约束：对象嵌套 ≤3 层（调研报告 §6 C2 保守档）；数组 ≤500 项、字符串 ≤400,000 字符（F5）；content hash 用于检测 profile/skills 变更但**不把状态塞进 Dify**。

### 5.2 `DecisionResponse`（Dify → Python）

```json
{
  "schema_version": "1.0",
  "request_id": "b11-<epoch>-<frame>-<seq>",
  "status": "ok | empty_decision | invalid_output | upstream_error",
  "tool_calls": [{"name": "select_skill", "args": {"skill_id": "20_expansion"}}],
  "chosen_skill": "20_expansion",
  "validation_events": [],
  "trace": {"workflow_run_id": "...", "elapsed_time": 4.4, "model": "deepseek-chat"}
}
```

错误语义：
- `ok`：至少一条 `tool_calls` 且通过 scope 校验；
- `empty_decision`：LLM 未产出动作 → Python 走 fallback，不伪造决策；
- `invalid_output`：JSON 解析/schema 校验失败 → Python 记 rejection；
- `upstream_error`：Dify/上游 LLM 错误 → Python 走既有 timeout/http/transport 分类。

**禁止**把 `{}` + `isError=false` 当作成功（调研报告 §6 C4 / F37）。

### 5.3 与现有 MCP 入参的兼容

为避免一次性切换，保留现有三入参工具 `B11 Rusted Warfare Decision` 作为 Legacy 通道；新增 `DecisionRequest` 工具需重新发布并单独测试。Workflow-as-Tool 运行的是**保存时版本**，改版后必须重新保存工具（调研报告 §8）。

---

## 6. 技术选型与理由

| 选型 | 理由 |
|------|------|
| Dify Workflow + Code 节点做无状态校验 | Code 节点支持 `main()` 返回 dict 且输出变量声明，调研报告 F7 已证实；不做文件 IO 与跨周期状态 |
| MCP 作为主通道，Workflow API 作为备通道 | MCP 已在 WorkBuddy 会话内实测可调用；Workflow API 契约明确（POST /v1/workflows/run，blocking）可做超时/错误对照 |
| Python 保留 profile/SKILL 文件读取 | 知识库按 id 精确取文档能力未证实（F18/I3/U5），文件读取是当前可审计事实源 |
| `llm_client.py` 内做后端适配 | 项目规则只允许改服务器六文件；不新增服务器 `.py` |
| 决策数据仍以 skills/ 为唯一权威 | 与既有 SKILL-ONLY 设计意图一致（F35，未批准档仅作方向，不越权实施） |
| DSL 治理工具链复用 | GitHub/Skill 市场已有 DSL 校验、草稿测试、人工发布门禁（F23/F24/F26），与“不自行 publish”规则对齐 |

---

## 7. 核心假设与最小验证（门禁 B — 强制章节）

| # | 假设 | 验证状态 | 探针/证据 | 风险 |
|---|------|---------|----------|------|
| 1 | Dify LLM 节点 blocking 可输出结构化 `tool_calls` | `verified` | 2026-12-14 draft/run 与 MCP tools/call 实测，0 异常 | 低 |
| 2 | 上游 SSE-only 不影响 blocking workflow | `verified` | 同上；Dify 插件内部消费 SSE | 低 |
| 3 | Code 节点可承载 `validate_skill_scope` 纯函数 | `unverified_minimal_probe` | 最小 workflow 输入 10 组样本，输出与 Python 函数逐字段比对 | 中 |
| 4 | Code 节点可承载完整 `rule_router` 无状态部分 | `unverified_minimal_probe` | 3 组局面探针；若与 Python 候选集不一致则不迁移 | 高 |
| 5 | 1.21 Code 沙箱支持所需 stdlib / 输出深度 ≤3 | `unverified_minimal_probe` | `json/re` import 与 3 层对象输出探针；依赖白名单按 C1 消歧 | 中 |
| 6 | MCP tool result 能区分空决策/上游错误 | `unverified_minimal_probe` | 3 种局面：正常、空 tool_calls、人为上游错误；核对 `isError`/outputs | 高 |
| 7 | duel/melee 可纯数据承载，不在 Dify 写策略分支 | `unverified_high_risk` | 本架构先保留 Python profile 选择；若未来要迁 Dify 需单独探针+审批 | 高 |
| 8 | 知识库按 id 精确取 SKILL.md 可审计 | `unverified_high_risk` | 本架构**不使用**该路径；保留 Python 文件读取 | 高 |
| 9 | Dify 决策延迟不劣于现有 ~1.25s 节拍 | `unverified_minimal_probe` | 连续 20 次 MCP tools/call 计时，p95 ≤ 2.5s（考虑网络抖动） | 中 |

### 最小探针计划（实施前、获批后执行，预计 15 分钟）

- **P1（假设 3/5）**：在 Dify 上建临时 workflow：Start(JSON) → Code(`validate_skill_scope` 移植) → End(JSON)。用本地 10 组样本对照 Python 输出；成功=逐字段一致；失败=scope 校验留 Python。
- **P2（假设 4）**：Code 节点输入 3 组局面/profiles/candidates 上下文，输出候选集；与 Python `rule_router` 比对；成功=候选 id/score/reason 形态一致；失败=路由留 Python。
- **P3（假设 6）**：对 MCP 工具分别调用正常/空输出/人为错误 3 种情形，记录 `isError`、`outputs`、`tool_calls`；成功=Python 可三态区分；失败=加入 Workflow API 备通道并强制 schema 校验。
- **P4（假设 9）**：20 次连续调用计时；成功=p95 ≤2.5s；失败=保留同步 LLM 后端或降低调用频率。

---

## 8. 影响文件范围

**修改（获批后）**：
- Dify Workflow App `7c9afff1-...`：节点图、变量、发布版本；先导出 DSL 备份再改。
- `server:/root/rw/b09_probe/sdk/b11_agent/llm_client.py`：新增 `DifyBackend` 适配器 + 失败分类；保留原直连后端作为回滚。
- `server:/root/rw/b09_probe/sdk/b11_agent/config.py`：仅新增后端选择/超时/降级开关，不改阈值与策略值。

**新增**：
- 本地 `knowledge/execution_records/IMP-20261214-001.md`（实施报告，获批实施后写）。
- 本地 `analysis/` 只读探针脚本（不写服务器，除必要的临时 workflow DSL 导出）。

**不修改**：
- `agent.py` / `prompt.py` / `strategy.py` / `tools.py`（Phase 0/1）、`client.py` / `agent-sdk/` / `game-lib.jar` / 宿主 Java / BO6 基线。
- `skills/**` 数据（另有 T-20261209-003 审批链路）。
- G: 盘。

---

## 9. 实施步骤（获批后执行）

1. [ ] **Phase 0 — 基线冻结与备份**：导出现有 workflow DSL；备份 `llm_client.py` / `config.py`；记录 SHA；确认 MCP 当前工具仍旧可用。
2. [ ] **Phase 1 — 最小探针**：执行 P1/P3/P4；把结果写入实施报告；只有假设 3/5/6/9 通过才进入 Phase 2 对应节点。
3. [ ] **Phase 2 — Dify workflow 编排**：新增 `normalize_request`、`validate_scope`、`DecisionResponse` 三节点；保留 LLM 节点；保存草稿、跑 5 组对照样例、再发布；重新保存 Workflow-as-Tool（F15）。
4. [ ] **Phase 3 — 影子对照**：Python 侧新增 `DecisionRequestBuilder`，用历史局面切片（待用户确认来源）同时走原 LLM 与 Dify，比对 `tool_calls` 与 scope 事件；不提交游戏指令。
5. [ ] **Phase 4 — 单局切换验证**：仅在用户明确确认后，把 `llm_client.call()` 后端切到 Dify，跑**一局**；验收用游戏内状态变化 + evidence + telemetry，不只 `submitted`。
6. [ ] **Phase 5 — 归档**：实施报告、审查报告、workflow DSL 版本与 SHA、回滚记录。

> 本架构文档只授权到 Phase 0/1 的准备动作；Phase 2-5 必须在探针结果与人工确认后另行放行。

---

## 10. 风险与回滚方案

| 风险 | 概率 | 影响 | 缓解/回滚 |
|------|------|------|----------|
| Dify 版本差异导致 Code 能力不符 | 中 | 中 | 先跑 P1/P2；失败则 scope/route 全留 Python，Dify 仅做 LLM |
| MCP `{}`/`isError=false` 伪成功 | 中 | 高 | ResponseAdapter 强制 schema 校验；空 tool_calls→fallback；保留 Workflow API 备通道 |
| 缓存导致“改了不生效” | 高 | 高 | 配置变更 SOP：逐 key 清 Redis `provider*` 缓存 + 只读核对 api_key 前缀；回滚同样执行（调研报告 §4 I5） |
| Workflow-as-Tool 版本未更新 | 中 | 中 | 每次 publish 后重新保存工具；记录 workflow_id 与工具版本 |
| Dify 延迟影响 1.25s 节拍 | 中 | 中 | P4 计时；p95 超标则保持原直连后端或加异步缓存 |
| 知识库近似检索污染 SKILL 文本 | 低（本架构不用） | 高 | 明确禁止用 KR 取 SKILL.md；必须走 Python 文件读取 |
| 越权改动未批准文件 | 低 | 高 | 文件范围白名单；执行审查逐文件核对 SHA |

---

## 11. 测试策略

- **探针测试**：P1/P2/P3/P4 全部有输入输出记录与判定。
- **契约测试**：`DecisionRequest` / `DecisionResponse` schema 校验；嵌套 ≤3、数组 ≤500、字符串 ≤400k。
- **影子对照**：同一批局面切片下，Dify 与原 LLM 的 `tool_calls`、scope 事件逐条对比；差异需分类为可解释（模型随机性）或不可接受（契约破坏）。
- **集成测试**：MCP tools/call 与 Workflow API blocking 双通道各跑一遍。
- **游戏内验收**：单局；按 ARCH-20261208-002 §12.2 逐动作取证；不可达动作标注 unavailable，不伪造证据。
- **安全测试**：日志/报告 grep 密钥前缀结果为空；API Key 不进 stdout/stderr；URL token 按凭据处理。

---

## 12. 验收标准

- [ ] 架构覆盖任务卡全部范围，并逐条引用调研报告章节（门禁 A）。
- [ ] 所有核心假设有验证状态与探针计划（门禁 B）。
- [ ] 节点图、每节点输入/输出 JSON schema、错误与回执语义明确。
- [ ] 明确区分“可进 Dify 的无状态决策/校验”与“必须留 Python 的协议状态”。
- [ ] 影子对照与单局切换分阶段，未获批前零实施。
- [ ] 风险、回滚、测试策略可操作，含 Redis 缓存失效 SOP。
- [ ] 文档状态为 PENDING_APPROVAL，工程师不得据此直接改代码。

## 变更日志

| 时间 | 版本 | 修改者 | 变更摘要 |
|------|------|--------|---------|
| 2026-12-14 09:45 | v1.0 | architect | 初版；门禁 A/B/C 闭合；定义 DecisionRequest/Response 与分阶段实施边界 |
