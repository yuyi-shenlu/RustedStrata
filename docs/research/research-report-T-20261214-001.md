# 调研报告 RESEARCH-20261214-001（门禁 C）

## 元信息

- **report_id**: `RESEARCH-20261214-001`
- **task_id**: `T-20261214-001`
- **researcher_agent**: `researcher`（独立调研子代理）
- **dispatched_by**: `architect`
- **researched_at**: `2026-12-14T01:30:40Z`（本地 2026-12-14 09:30 +08:00）
- **status**: `COMPLETED`（含未核实项与版本冲突，见 §5/§6；不影响门禁 C 交付）
- **objective**（原文摘录架构师派单调研目标）：
  1. Dify 1.21.0 Workflow 的节点类型与能力边界（Start/End/LLM/Code/Template/Knowledge Retrieval/Answer/HTTP Request/Condition/Iteration/Loop/Variable Aggregator/工具节点）；特别回答 Code 节点语言/依赖/沙箱/超时/输出 schema、是否支持无状态路由校验并把 JSON 传给下一节点、知识库是否确定可审计并承载 SKILL.md 按 id 精确取文档、错误节点/失败分支/回执语义。
  2. Dify Workflow API 与 MCP：`/v1/workflows/run` 动词/鉴权/blocking-streaming/返回/错误码；1.21 内置 MCP Server 端点格式/工具映射/输出是否即 tool result；已知限制（超时/并发/变量大小/文件二进制/session 状态）。
  3. 可复用实现（编码类任务强制）：GitHub 上 Dify Workflow Agent 编排 / Dify MCP Server / Code 节点模式的开源项目与官方示例；Skill 市场是否有现成 B11/RTS/Dify 编排能力。
  4. B11 侧契约盘点（只读）：六个 `.py` 与四份架构/评审文档；逐阶段列输入/输出/是否纯决策/是否必须留 Python 协议层/最小可替换边界；区分"决策数据"与"通用引擎/协议转换"。
  5. 已知陷阱核对：Code 节点是否 should stay thin；SSE-only/非流式 400 对 blocking 的影响；Redis 旧 key 缓存导致换 key 仍 402 对配置生效/回滚的约束。
- **纪律声明**：本报告不输出任何 API key / 密码 / token 明文。分析脚本（S26）中"存在密钥字段"，仅记录其存在性与行为影响。架构基线 `ARCH-20261208-002 v1.0.2` 与 `ARCH-20261211-001 v1.1.0` 均为 **WAITING_APPROVAL/draft**，本报告仅将其作为"待批准设计意图"引用，不作为已批准事实。

---

## 1. 调研范围与方法

**信息源类型**：① Dify 官方文档站（docs.dify.ai / enterprise-docs.dify.ai）；② Dify 官方 GitHub 与社区开源实现（含 Issue 语境）；③ WorkBuddy Skill/插件市场检索；④ 本地 B11 六文件 Python 源码与架构/评审文档（事实源）；⑤ 本地当日排障记忆与只读分析脚本。

**检索词**：`Dify Code node sandbox language output limits`、`Dify workflow run API blocking streaming Authorization`、`Dify publish as MCP server endpoint tool`、`Dify workflow as tool knowledge retrieval metadata filter`、`Dify if-else fail branch variable aggregator`、`dify workflow MCP server agent orchestration code node`、`Dify workflow DSL validate import`、`B11 Dify RTS agent orchestration`（Skill 市场）。

**可复用实现检查结论**：已检查（见 S10–S14）。GitHub 有**成熟的工作流编排/DSL 治理类**可复用项（dify-mcp-server、dify-workflow-mcp、localSummer/jerryokk 的 dify-workflow-mcp），本地已安装 `dify-dsl` Skill；但**无**将 Dify 用作 RTS/B11 决策后端（含 dedup/TTL/回执/协议转换）的现成实现。结论：**复用治理工具链（DSL 校验/导入/草稿测试/人工发布门禁）+ 自研决策节点语义**，理由见 §3 F23–F26 与 §9。

**版本锚点警告**：docs.dify.ai 当前页面（访问日 2026-12-14）Last-modified 多为 2026-10～12（S1=2026-12-07、S4=2026-10-28、S6=2026-11-20），可能**新于**自部署 1.21.0；enterprise 文档为 3.14.x/3.0.x 企业版。因此本文所有 Dify 能力事实标注来源但**不声称已对 1.21.0 逐项实测**，版本对齐列为 §5 开放问题。

---

## 2. 来源清单（sources）

| 索引 | 来源 URL / 文档名 | 来源类型 | 访问日期 | 可信度 |
|------|------------------|---------|---------|--------|
| S1 | `https://docs.dify.ai/en/cloud/use-dify/nodes/code`（Code） | 官方文档 | 2026-12-14 | 高（版本可能新于 1.21） |
| S2 | `https://docs.dify.ai/en/cloud/use-dify/nodes/start`（Start Node） | 官方文档 | 2026-12-14 | 高 |
| S3 | `https://docs.dify.ai/zh/api-reference/workflow-runs/run-workflow`（执行工作流） | 官方文档 | 2026-12-14 | 高 |
| S4 | `https://docs.dify.ai/zh/cloud/use-dify/publish/publish-mcp`（MCP 服务器） | 官方文档 | 2026-12-14 | 高 |
| S5 | `https://docs.dify.ai/en/cloud/use-dify/workspace/tools`（Dify 工具 / Workflow as Tool / MCP 客户端） | 官方文档 | 2026-12-14 | 高 |
| S6 | `https://docs.dify.ai/en/cloud/use-dify/nodes/knowledge-retrieval`（Classic Knowledge Retrieval） | 官方文档 | 2026-12-14 | 高 |
| S7 | `https://docs.dify.ai/en/cloud/use-dify/nodes/variable-aggregator` | 官方文档 | 2026-12-14 | 高 |
| S8 | `https://enterprise-docs.dify.ai/en/3.14.x/use/build/predefined-error-handling-logic` | 官方文档（企业版） | 2026-12-14 | 中（版本差异） |
| S9 | `https://enterprise-docs.dify.ai/en/3.14.x/use/nodes/ifelse` | 官方文档（企业版） | 2026-12-14 | 中 |
| S10 | `https://github.com/Chen-Dong-Ai/dify-mcp-server` | GitHub 开源实现 | 2026-12-14 | 中 |
| S11 | `https://github.com/MQM233/dify-workflow-mcp` | GitHub 开源实现 | 2026-12-14 | 中 |
| S12 | `https://github.com/localSummer/dify-workflow-mcp`（及派生 `github.com/jerryokk/dify-workflow-mcp`） | GitHub 开源实现 | 2026-12-14 | 中（经镜像页检索） |
| S13 | WorkBuddy Skill 市场检索（`search_and_install_skills`，关键词见 §1） | Skill 市场能力 | 2026-12-14 | 中 |
| S14 | 本地 `C:/Users/admin/.workbuddy/skills/dify-dsl/SKILL.md` 与 `references/code-node.md` | Skill 市场能力（已安装） | 2026-12-14 | 中（社区非官方） |
| S15 | `D:/rwrts_recovery/work_skill_impl/b11_agent/agent.py` | 本地事实源 | 2026-12-14 | 高（本地代码） |
| S16 | `D:/rwrts_recovery/work_skill_impl/b11_agent/prompt.py` | 本地事实源 | 2026-12-14 | 高 |
| S17 | `D:/rwrts_recovery/work_skill_impl/b11_agent/strategy.py` | 本地事实源 | 2026-12-14 | 高 |
| S18 | `D:/rwrts_recovery/work_skill_impl/b11_agent/config.py` | 本地事实源 | 2026-12-14 | 高 |
| S19 | `D:/rwrts_recovery/work_skill_impl/b11_agent/llm_client.py` | 本地事实源 | 2026-12-14 | 高 |
| S20 | `D:/rwrts_recovery/work_skill_impl/b11_agent/tools.py` | 本地事实源 | 2026-12-14 | 高 |
| S21 | `D:/rwrts_recovery/rebuild/ARCH-20261208-002-PLAYER-INTENT-LAYER-v1.0.2.md`（status: draft，待审批） | 本地设计文档 | 2026-12-14 | 中（未批准） |
| S22 | `D:/rwrts_recovery/rebuild/ARCH-20261211-001-DECISION-MIGRATION.md` v1.1.0（未批准） | 本地设计文档 | 2026-12-14 | 中（未批准） |
| S23 | `D:/rwrts_recovery/rebuild/ARCH-20261209-003-SKILL-DECISION-LAYER.md` | 本地设计文档 | 2026-12-14 | 中 |
| S24 | `D:/rwrts_recovery/rebuild/REV-20261210-005-IMPL-01.md` | 本地评审文档 | 2026-12-14 | 中 |
| S25 | `D:/rwrts_recovery/.workbuddy/memory/2026-12-14.md`（当日排障记忆） | 本地记录 | 2026-12-14 | 中（实测记录） |
| S26 | `D:/rwrts_recovery/analysis/_dify_redis_cache_20261214.py`、`_dify_workflow_run_20261214.py`（只读脚本） | 本地事实源 | 2026-12-14 | 高 |
| S27 | `D:/rwrts_recovery/knowledge/requirements_design/task-card-T-20261214-001.md` | 本地任务卡 | 2026-12-14 | 高 |

---

## 3. 可核验事实（facts）

| 编号 | 事实陈述 | 来源 | 备注 |
|------|---------|------|------|
| F1 | Code 节点支持 Python 与 JavaScript 两种语言，均在安全沙箱中运行，用于数据转换/计算/逻辑。 | S1 | — |
| F2 | Python 侧文档明示可用标准库 `json`、`math`、`datetime`、`re`。 | S1 | — |
| F3 | Code 沙箱**阻止文件系统访问与系统命令**；要求基于输入变量与可用库重构逻辑。 | S1 | 关键：不能读本地 `skills/` 目录 |
| F4 | Code 节点"支持外部依赖"：有一组预装包（文档示例含 `numpy`/`pandas`/`requests`），**集外 import 在执行时失败**。 | S1 | 具体白名单未列出，见 U1 |
| F5 | Code 输出硬限制：字符串 400,000 字符；数字 ±9,223,372,036,854,775,807；小数 20 位；`object` 内嵌套 3 层；`array[string/object/number]` 500 项，超限节点失败。 | S1 | — |
| F6 | Code 节点失败可配置自动重试（最多 10 次，间隔≤5000ms）与错误处理（fallback 路径）使流程继续。 | S1 | 等效于失败分支能力 |
| F7 | Code 节点契约：定义 Input Variables → 顶层 `main(...)` 返回 dict → 返回键必须在 Output Variables 声明；因此**可做无状态路由/校验并把 JSON 传给下游节点**。 | S1、S14 | 无状态成立；跨周期状态见 I1 |
| F8 | Start 节点分 User Input 与 Trigger 两类；仅 User Input 工作流可发布为 Web App / MCP Server / 后端服务 API / 其他应用中的工具；Chatflow 恒为 User Input；仅 Workflow 可用 Trigger。 | S2 | 本项目是 User Input 工作流，满足发布条件 |
| F9 | `POST /v1/workflows/run`（基址 `https://api.dify.ai/v1`）；鉴权 `Authorization: Bearer {API_KEY}` + `Content-Type: application/json`；body 必填 `inputs`(object)、`user`(string)，可选 `files`(object[]\|null)、`response_mode`(enum `streaming`/`blocking`，省略默认 blocking)。 | S3 | 未编造字段，逐字取自文档 |
| F10 | blocking 返回 `application/json`：`{data:{id,workflow_id,status,outputs,error,elapsed_time,total_tokens,total_steps,created_at,finished_at[,paused_nodes,reasons]}, task_id, workflow_run_id}`；streaming 返回 `text/event-stream` 的 `ChunkWorkflowEvent` 流。文档明示 blocking 在长运行/边缘代理超时下有中断风险。 | S3 | — |
| F11 | 缺失或无效密钥返回 HTTP `401 unauthorized`；`user` 需应用内唯一并用于限定运行/文件可见范围。 | S3 | 其他错误码文档未列，见 U4 |
| F12 | 运行暂停（人工介入节点或 Agent 等待外部 Agent）时立即返回 `status=paused`、`outputs={}` 并附 `paused_nodes`/`reasons`，之后用流式事件跟进。 | S3 | — |
| F13 | 发布为 MCP Server：应用"访问入口"页 MCP 服务卡默认禁用；开启后生成唯一 URL；**URL 内含鉴权凭据，按 API key 对待**；"重新生成"使旧 URL 立即失效。 | S4 | 任务背景中的 `https://chaowei.shenlu.help:8081/mcp/server/<token>/mcp` 与此一致（端点格式见 U2） |
| F14 | MCP 官方注意事项：应用本身性能仍决定性（示例：30s 处理会在客户端被感知）；建议拆分复杂工作流为更小更快的操作。 | S4 | 对 1.25s 节拍有直接约束 |
| F15 | Workflow-as-Tool：以 User Input 起始的 Workflow 可转工具，Chatflow 不可；先发布再"发布>工作流作为工具"；工具持续运行**保存时版本**，工作流改版后需重新保存工具；含人工介入节点的工具使用范围受限。 | S5 | 版本钉死语义对回滚设计重要 |
| F16 | Dify 作为 MCP **客户端**仅支持 HTTP transport；服务器按 identifier 引用，换 id 会使应用工具失效；自定义 Header 支持静态 token 或 `{{request.headers.X-...}}` 透传；可配请求超时与 SSE 读超时。 | S5 | — |
| F17 | Classic Knowledge Retrieval 节点：Query 文本/图片、多选知识库、Top K、Score Threshold、≥2 库时 Rerank（Weighted Score/Rerank Model）、**元数据过滤（手工/自动）以限定到特定文档**；输出变量 `result`=命中块数组（content/metadata/title 等）。 | S6 | — |
| F18 | 上述检索基于语义相似度/关键词打分与阈值筛选，官方文档**未给出"按 document id 主键精确取单篇"**的原生能力；`result` 是块数组而非确定性单文档。 | S6 | 这是"渐进披露按 id 精确取"的核心风险，见 I3/U5 |
| F19 | 知识检索操作受按订阅档位的**每分钟速率限制**约束。 | S6 | 高频决策节拍需评估 |
| F20 | Variable Aggregator 收敛**互斥分支**（If/Else、Question Classifier）为单一输出，各分支变量须同类型；**不合并并行分支输出**（并行合并需用 Code/Template 节点）。 | S7 | — |
| F21 | If/Else 节点支持 IF/ELIF/ELSE 多分支、文本/数值/日期比较、AND/OR 组合，变量来自任意前序节点。 | S9 | 可表达路由分档分支 |
| F22 | 错误处理：LLM/HTTP/Code/Tool 节点支持 `None`(整流停)/`Default Value`(同类型兜底续跑)/`Fail Branch`(橙色失败分支：通知/换路/记录/备用服务)；Loop 子节点失败即停；Iteration 支持 `terminated`/`continue-on-error`/`remove-abnormal-output` 三模式。 | S8 | 失败分支可承载回执语义 |
| F23 | GitHub `Chen-Dong-Ai/dify-mcp-server`：6 个 MCP 工具（list_apps/export_dsl/import_dsl/update_workflow/publish_app/run_test）；DSL 可 Git 版本化/diff；强制"人确认后才 publish"；明确走 Console API（非公开 API，路径随版本变动）。Stars/最近更新/许可证未能从页面稳定提取，记为未核实。 | S10 | 复用价值：DSL 治理 + HITL 发布门禁 |
| F24 | GitHub `MQM233/dify-workflow-mcp`：16 个 MCP 工具，IR→严格 DSL→本地校验→导入→草稿回读→正常/边界用例测试→按真实错误修复；**Apache-2.0**；CI 覆盖 Win/mac/Ubuntu + Node 18/22；Beta 提示 Console 接口非稳定公开接口，需固定版本验证；路线图含"选择节点前自动检测 Dify 版本能力"。Stars/最近更新未稳定提取。 | S11 | 复用价值：校验器/草稿测试/版本探测 |
| F25 | GitHub `localSummer/dify-workflow-mcp`（及派生 `jerryokk/dify-workflow-mcp`）：TypeScript 将 Dify 工作流暴露为 MCP 工具，配置 base-url+api-keys，流式响应标注"待实现"。 | S12 | 反向形态：工作流→工具，与本项目现状同类 |
| F26 | Skill 市场检索命中 4 个 Dify 通用能力：`dify-workflow-consult`（咨询设计）、`dify-si-dsl`（DSL 生成）、`dify-si-basics`（基础/插件手册）、`dify-si-validator`（DSL 校验/审查/迁移）；本地已装 `dify-dsl` v0.3.0（社区非官方），其 Code 节点守则：stdlib only（除非确认沙箱包可用）、禁 file IO/网络/env/shell、输出浅层化、结构化校验字段优先。**未命中任何 B11/RTS 专用 Skill。** | S13、S14 | 编码类强制检索已完成 |
| F27 | B11 daemon 每周期链：`rule_router`→零候选断路器→`tools_for_skills`→`build_skill_context`→`llm_client.call`→`validate_skill_scope`→`translate_tool_call`→封装 IntentEnvelope 入队→主循环 dedup/提交/evidence/回执。共享状态含 observe/menus/world_map/frame/rejections/playerId/worldEpoch。 | S15:202-216,223-264,304-311,351-411,417-496 | — |
| F28 | `rule_router(observe, menus, world_map, ledger, profile, frame)` 输出候选 `[{skill_id,score,reason}]`，P0-P8 优先梯 + 滞回 + 断路器；依赖 `ledger`（有副作用）、读 `config`；非纯函数但主体为无状态决策。 | S17:1212-1394 | — |
| F29 | `validate_skill_scope(tool_calls, candidate_ids, scopes)` 是**纯函数**，返回 `{chosen_skill, allowed_calls, rejected_calls, events}`，事件含 missing_select_skill / skill_out_of_scope / tool_out_of_scope / fallback_selected_no_candidates / scope_bypass_active。 | S17:1412-1495 | 可整体搬入 Code 节点（受 I1 约束） |
| F30 | `translate_tool_call(name,args,menus,observation,world_map,world_epoch)` 把高层 tool_call 转为 SDK 意图（菜单匹配/actionId 校验/坐标 clamp/stance 映射），失败抛 `ToolValidationError`/`TranslationError` 并转 rejection 反馈。 | S17:83-143、S15:417-452 | 强协议耦合 |
| F31 | SKILL.md 渐进披露：`load_index`/`load_skill_md`/`resolve_reads`/`load_skill_bundle` 从 `config.SKILLS_DIR` **读本地文件**，解析 `READ:` 标记，缺失落 `99_fallback`；`build_skill_context` 拼索引+当前 skill 已读部分+子文档+动态切片+ledger。 | S16:293-361,607-645 | 文件系统依赖与 F3 冲突 |
| F32 | 配置键：`SKILL_LAYER_ENABLED`、`SKILLS_DIR`、`GAME_MODE`(duel/melee)、`SKILL_ROUTE_DEFAULTS` 阈值、`INTENT_TTL_WALL_SEC=30`、`PENDING_QUEUE_MAX_PER_ACTOR=8`、`DEFERRED_QUEUE_MAX=64`、`SCOPE_BYPASS=0`、`ROLE_SPLIT=0`；`describe()` 只输出布尔标志不输出密钥。 | S18:100-164,202-232 | 密钥字段存在但不打印 |
| F33 | `llm_client.call()` OpenAI 兼容 function calling，返回 `[{name,args,raw_id}]`；异常分层 LLMTimeout/LLMHTTPError/LLMTransportError/LLMError；payload 带 `thinking:{"type":"disabled"}` 与 `user_id`。 | S19:59-116,232-270 | 可被 Dify MCP 决策后端替代的接口位 |
| F34 | `tools.py`：`SKILL_IDS`、`select_skill`、`_load_tool_scopes()` 从 `skills/_shared/tool_scopes.md` 解析 `SKILL_TOOL_SCOPES`、`FORBIDDEN_TOOLS`、`tools_for_skills()`；tool scope 已是"数据驱动"先例。 | S20:414-513 | 支撑"决策数据外置"可行性 |
| F35 | ARCH v1.1.0 §1.2 定义终态 .py 职责三栏：数据供给 / 通用引擎（route.md 解析、atom 求值、排序、滞回、断路器、loader 兜底、alias 映射）/ 协议转换（translate、dedup gate、envelope/evidence/telemetry、回执）；决策数值与条件组合的唯一权威=skills/ 数据；T1/T2/T3 为判收断言。**状态未批准。** | S22:41-44,60-76 | 仅作设计意图引用 |
| F36 | REV-20261210-005-IMPL-01：op2r5 局内 30_tech 命名空间错位、upgrade 指令从未注入、60/70 零候选；"分数 40 冻结在 .py"被判为批准设计的结构性现实化，出路=任务 #55 把分数梯迁出 .py；#55 未完成。 | S24:16-19,62,138,142 | — |
| F37 | 2026-12-14 实测排障记录：DeepSeek key 余额不足 → workflow 报 `402 Insufficient Balance`，MCP tools/call 因上游节点失败返回 `{}`（`isError=false`）；个人 Copilot 端点**仅 SSE 流式**，非流式返回 `400 code 11101`；换 key 后旧 DeepSeek 凭据残留 Redis key `provider_model_credentials:v2:tenant_id:...:id:<旧id>`，未清缓存仍 402，逐 key `redis-cli DEL` 后才加载新凭据；随后 workflow draft/run **blocking 成功**（elapsed 4.4s，0 402），输出 `{"tool_calls":[{"name":"note","args":{"message":"ok"}}]}`，MCP tools/call 返回真实决策 JSON（`isError=false`）。 | S25:35,41-44；S26 | 密钥明文未记录 |
| F38 | 任务背景给出的 MCP 端点形如 `https://<host>:8081/mcp/server/<token>/mcp`，工具名 `B11 Rusted Warfare Decision`，入参 `system_prompt`/`battlefield_context`/`tools_json`；draft/run blocking 已输出结构化 `{"tool_calls":[...]}`。当前 Dify workflow 仅"输入→LLM→输出"三节点。 | S27（任务卡 background/约束）、S25:44 | — |

- **事实条数：38**

---

## 4. 推断（inferences）

| 编号 | 推断 | 依据事实 | 置信度 |
|------|------|---------|--------|
| I1 | Dify Code 节点可承载**无状态**的路由候选计算与 scope 校验（把局面 JSON→候选 JSON→校验 JSON 串起来），但**不应**承载 B11 的跨周期状态（ledger 滞回/断路器/dedup/TTL/回执队列）：这些既违反"无状态"也与沙箱禁文件 IO/网络冲突，应留在 Python 或由外部输入注入。 | F1,F3,F7,F26,F28,F29,F31 | 高 |
| I2 | 现有 MCP 入参是 `system_prompt`/`battlefield_context`/`tools_json`，说明**当前 Python 已做完步骤 2-4（路由/工具裁剪/SKILL.md 披露），Dify 只做 LLM 调用**；若要把"决策"真正迁进 Dify，必须改变入参契约或接受 Python 仍持决策权。这是本次架构最关键的隐性边界。 | F38,F27,F31 | 高 |
| I3 | 知识库（Classic KR）**不能天然提供 SKILL.md 的"按 id 精确取单篇"**：它是语义/关键词+阈值的块检索。若要用知识库承载渐进披露，需靠元数据过滤/单文档单库/确定性命名；否则应继续由 Python 文件读取并把文本作为 `system_prompt` 传入。 | F17,F18,F31 | 中-高 |
| I4 | 上游 SSE-only / 非流式 400 对 **workflow blocking 模式无直接负面影响**：2026-12-14 实测 blocking draft/run 成功且 0 402，说明 Dify 的模型提供方插件在内部消费 SSE；但文档明示 blocking 有边缘代理超时风险，长流程仍需 streaming 兜底。 | F10,F14,F37 | 中-高 |
| I5 | "配置生效/回滚"设计必须把 **Redis 缓存失效**作为一等步骤：仅改 DB/凭据不足以生效，回滚也必须清缓存并用只读脚本核对缓存内 api_key 前缀；否则出现"换 key 仍 402"。 | F37,S26 | 高 |
| I6 | 决策数据外置到知识库/数据文件是可行的（tool_scopes 已有数据驱动先例），但**确定性**要求：每 skill 单文档 + 元数据 id 精确过滤 + 版本号；模糊向量检索会引入不可审计的漂移。 | F17,F18,F34,F35 | 中 |
| I7 | docs.dify.ai 当前文档版本可能新于 1.21.0；Code 节点依赖白名单、输出深度限制、MCP 端点格式等需在目标实例上以 15 分钟探针复核，不能直接当 1.21.0 事实。 | S1,S4,S6 Last-modified；任务背景 | 高 |
| I8 | Dify 侧可用 If/Else + Fail Branch + Variable Aggregator + Code 节点，表达"模式分档→决策→校验→错误/回执"的节点图；但回执的**状态性**（跨周期 rejections、no_effect 黑名单、cooldown）无法由单次 workflow run 表达，必须留在 Python 侧并在入参/出参中往返。 | F20,F21,F22,F27,F32 | 中-高 |

---

## 5. 未核实 / 开放问题（unverified）

1. **U1** Dify 1.21.0 Code 节点沙箱：具体预装包白名单、超时上限、能否 `import requests`、单节点执行超时——公开文档只说"预装一组包"，未列清单（F4）。
2. **U2** Dify 1.21.0 内置 MCP Server 的**官方端点路径格式**：官方页只说"生成唯一 URL"，未在文档中给出 `/mcp/server/<token>/mcp` 这一路径模板；现端点来自任务背景与实测（F13/F38）。
3. **U3** workflow 的 `outputs` 是否**逐字**成为 MCP `tools/call` 的 tool result content（文本 vs `structuredContent`）、错误如何映射为 `isError`——实测 `{}`/`isError=false` 现象（F37）提示映射需探针确认。
4. **U4** `/v1/workflows/run` 除 401 外的错误码（400/404/429/500）、变量大小上限、并发/限流、文件与二进制约束、session/conversation 状态语义——公开 API 参考未列全。
5. **U5** 知识库元数据过滤在 1.21.0 能否实现"按文档 id 确定性精确取单篇"及延迟，需探针。
6. **U6** 完整 `rule_router`（约 180 行 + config/ledger 副作用）能否原样搬入 Code 节点；若否，最小可替换边界在哪（仅 scope 校验 vs 全路由）。
7. **U7** 影子对照的"同一批局面"来源：历史 replay 切片 vs 在线 observe 镜像（任务卡 open_questions #3）——调研无法定夺，需架构师/人类决策。
8. **U8** MCP 调用失败语义如何映射回 b11_agent 的 fallback / rejection 反馈环（含 `isError=false` 但空 `{}` 的"伪成功"）（任务卡 #4、F37）。
9. **U9** duel/melee 模式分档能否纯数据承载而不新增硬编码分支（任务卡核心假设，标注 `unverified_high_risk`；F32 显示当前是 `GAME_MODE` 配置 + profile 文件）。
10. **U10** GitHub 两个关键仓库（S10/S11）的 stars / 最近更新精确数值未能稳定提取；其"Console API 非公开"声明对 1.21.0 的具体路径兼容性未核实。
11. **U11** `ARCH-20261209-003-SKILL-DECISION-LAYER.md`（S23）本报告仅作存在性引用，未逐条抽取其阶段契约；如需逐阶段引用应由架构师结合 F27-F35 再读。

- **未核实条数：11**

---

## 6. 冲突信息（conflicts）

| 编号 | 议题 | 说法 A（来源） | 说法 B（来源） | 建议消歧方式 |
|------|------|--------------|--------------|-------------|
| C1 | Code 节点依赖策略 | 官方文档："支持外部依赖"，示例可 `import numpy/pandas/requests`（S1） | 本地 dify-dsl 守则："Keep Python code standard-library only unless Dify sandbox package availability is confirmed"（S14） | 以**目标实例探针**为准：最小 workflow `import requests` 运行，成功即 A，失败即 B |
| C2 | Code 输出对象深度阈值 | 官方文档：`object` 内嵌套 **3 层**（S1） | dify-dsl：曾见 `Depth limit 5 reached, object too deep`（S14） | 版本差异（1.21 vs 当前云）；以 1.21.0 探针验证，架构按**≤3 层**保守设计 |
| C3 | 文档版本锚点 | docs.dify.ai 当前页（Last-modified 2026-10～12，S1/S4/S6） | 自部署为 **Dify 1.21.0 COMMUNITY**（任务卡 S27） | 不把当前文档当 1.21.0 事实；关键字段走最小探针（门禁 B） |
| C4 | MCP tool result 映射 | 任务背景：workflow 输出即结构化 `tool_calls`，MCP tools/call 可返回真实决策 JSON（F38/S25） | 实测异常：上游 402 时 tools/call 返回 `{}` 且 `isError=false`（F37）；官方文档未描述映射细节（S4） | 用 3 个局面探针核对 isError/空 tool_calls/上游错误的区分（任务卡假设 H3） |

- **冲突条数：4**

---

## 7. 接口契约（endpoint_contract）

| 端点 | HTTP 动词 | 用途 | 鉴权 | 关键参数 | 返回要点 | 来源 |
|------|----------|------|------|---------|---------|------|
| `/v1/workflows/run` | **POST** | 运行已发布工作流并返回输出 | Header `Authorization: Bearer {API_KEY}` + `Content-Type: application/json` | body: `inputs`(object,必填)、`user`(string,必填)、`response_mode`(`streaming`\|`blocking`,省略默认 blocking)、`files`(object[]\|null,可选) | blocking→`application/json` `{data:{id,workflow_id,status,outputs,error,elapsed_time,total_tokens,total_steps,created_at,finished_at[,paused_nodes,reasons]},task_id,workflow_run_id}`；streaming→`text/event-stream` 的 `ChunkWorkflowEvent`；401=unauthorized | S3 |
| `/v1/workflows/{workflow_id}/run` | **POST** | 按 ID 运行指定已发布版本（路径含 workflow_id） | 同上 | body 同上 | 同 `/run`（仅执行版本不同） | S3（关联 API 参考页，检索命中） |
| `https://<host>:8081/mcp/server/<token>/mcp` | **POST**（MCP Streamable HTTP，具体动词由 MCP 客户端封装） | 作为 MCP Server 暴露 Dify 应用（工具名 `B11 Rusted Warfare Decision`） | **URL 路径内嵌凭据**（按 API key 对待；regenerate 即旧 URL 失效） | `tools/list` → 工具定义；`tools/call` 入参 `system_prompt` / `battlefield_context` / `tools_json` | `tools/call` 返回 tool result；实测 blocking 输出 `{"tool_calls":[...]}`（映射细节见 U3/C4） | S4、F13、F38、S25 |
| Workflow 草稿运行（Console）`.../console/api/apps/{app}/workflows/draft/run` | **POST** | 调试未发布草稿（本项目实测用） | Console 登录 Cookie + `X-CSRF-Token`（存在密钥字段，不打印） | body 同 `/run`：`inputs{system_prompt,battlefield_context,tools_json}` + `response_mode=blocking` + `user` | 与 blocking 同构；2026-12-14 实测成功输出 `tool_calls` | S26 |

> 动词均已明确（POST）；未使用"大致 GET/POST"表述。MCP 传输层协议动词（initialize/tools/list/tools/call 的 JSON-RPC method）与 HTTP 动词的对应由 MCP SDK 决定，公开文档未逐项列出，记为 U3。

---

## 8. 生命周期与版本（lifecycle）

| 事项 | 时间 / 状态 | 来源 |
|------|------------|------|
| Dify Code 文档最近修改 | 2026-12-07（页面 Last-modified，可能新于 1.21.0） | S1 |
| MCP 服务器文档最近修改 | 2026-10-28 | S4 |
| 知识检索文档最近修改 | 2026-11-20 | S6 |
| Dify 工具/MCP 客户端文档最近修改 | 2026-12-07 | S5 |
| `ARCH-20261208-002 v1.0.2` | 2026-12-09，status `draft / WAITING_APPROVAL`，当前 agent.py SHA `a07fc50...`（810 行） | S21:1-27 |
| `ARCH-20261209-003` Skill 决策层 | 2026-12-09（批准链路 T-20261209-003，skills/ 只改 .md） | S23、S22:12 |
| `REV-20261210-005-IMPL-01` 评审 | 2026-12-11；#55（分数梯迁出 .py）登记为 pending | S24:16,142 |
| `ARCH-20261211-001 v1.1.0` | 2026-12-11，**未批准**（D-USER-20261210-SKILL-ONLY v2 终态） | S22:1-12 |
| 2026-12-14 端到端排障 | 402 → Copilot SSE-only key → Redis 旧 key 残留 → 清缓存 → blocking draft/run 成功（0 402）→ MCP tools/call 真实决策 | S25,S26 |
| MCP URL 重新生成 | 旧 URL 立即失效（配置生效/回滚语义） | S4 |
| Workflow-as-Tool 版本 | 运行保存时版本；工作流改版后需重新保存工具 | S5 |

---

## 9. 对架构的直接影响（implications_for_architecture）

**被证实/被推翻的假设**：① "Dify Code 节点可做无状态路由/校验并传 JSON"被证实（F7），但"能承载完整 B11 决策链"被推翻——跨周期状态、文件读取、网络/TTL/dedup 均越界（F3/F27/F31，I1）。② "workflow blocking 可输出结构化 tool_calls"已被实测证实（F38/F37），上游 SSE-only 不构成直接阻碍（I4）。③ "知识库可确定性地按 id 精确取 SKILL.md"**未被证实**且官方能力描述偏向语义检索（F18/I3），duel/melee 纯知识库分档应视为高风险假设。

**必须抽象/可替换的组件**：架构师应把 b11_agent 的 `llm_client.call()`（F33）视为**唯一 LLM 后端替换点**，并明确当前 MCP 入参契约（F38）已把路由/SKILL 披露留在 Python；若要把决策迁入 Dify，必须新增一层"决策输入归一化 + 状态往返"适配层：Python 侧注入 observe 事实/候选/SKILL 文本，Dify 侧只做"LLM 决策 + scope 校验 + tool_calls 规范化"，再由 Python 侧做 translate/envelope/dedup/TTL/evidence/回执（I1/I2/I8）。回执状态（rejections/no_effect/cooldown）绝不入 Dify 无状态 workflow。决策数据沿 ARCH v1.1.0 的"skills/ 为唯一权威"意图（F35，未批准）外置，但**不要**直接依赖未批准基线作为已批准事实。

**必须升级人类决策或最小探针验证的事项**：① 用最小 workflow 探针确认 1.21.0 Code 节点依赖白名单/输出深度与 MCP tool result 映射（C1/C2/C4、U1/U3）；② 影子对照局面来源与 MCP 失败→fallback 映射属人类决策（U7/U8）；③ 配置生效/回滚方案必须包含 Redis 缓存失效与只读核对步骤，否则"换 key 仍 402"会重演（I5/F37）；④ 复用治理工具链（S10/S11/S14 的 DSL 校验、草稿测试、人工发布门禁）应与项目"人批准后才实施"规则对齐，Agent 不得自行 publish（F23/F24）。

---

## 10. 返工 / 补充调研记录

| 日期 | 原因 | 补充的调研问题 | 结论变化 |
|------|------|--------------|---------|
| 2026-12-14 | 首轮 API/MCP 文档 URL 重定向到 plugin 页 | 改用 api-reference 与 zh/cloud 路径重取 S3/S4 | 获得 POST 契约与 URL 含凭据事实 |
| 2026-12-14 | 需要 B11 逐阶段事实而非仅架构文档 | 直接 grep+read 六文件（S15–S20）关键函数 | 得到 F27–F34，识别"入参契约"隐性边界（I2） |
| 2026-12-14 | 需解释"换 key 仍 402" | 读当日记忆与 Redis 只读脚本（S25/S26） | 新增 I5 配置生效约束与 U3/C4 |
| 2026-12-14 | GitHub stars/更新未能稳定提取 | 尝试 gh api（未认证，失败）→ WebFetch 仓库页 | 记录 F23/F24 功能事实，stars/日期留 U10 |

---

## 附：B11 决策链迁移边界表

> 阶段划分依据：F27（daemon 主线）+ F28–F34（各阶段函数）。"决策or协议"中"决策"=回答"该做什么"（应留 skills/ 数据或 Dify 知识库/LLM），"协议"=保证"已决定的事被执行且可回溯"（留 Python，或 Dify Code 节点仅做无状态转换）。"最小可替换边界"=可交给 Dify 而不破坏 B11 契约的最小粒度。所有架构基线引用均为未批准设计意图（F35/S21/S22）。

| 阶段 | 输入 | 输出 | 决策or协议 | 最小可替换边界 | 来源 |
|------|------|------|-----------|----------------|------|
| 0. 局面/菜单读入 | SDK observe/menus/world_map/frame/playerId/worldEpoch、rejections | 共享状态快照 | 协议（数据供给） | 可留在 Python；Dify 通过 `battlefield_context` 入参接收（当前契约已如此） | S15:202-216；F27,F38 |
| 1. 模式分档 profile 选择 | `GAME_MODE`、profiles/duel.md、melee.md、`SKILL_ROUTE_DEFAULTS` | 阈值 profile dict | **决策数据** | 以数据注入（入参/知识库元数据），不在 Dify 写硬编码分支；先保留 Python 侧 profile 选择（U9 高风险） | S18:108-130；F32；S22:74 |
| 2. 路由候选 `rule_router` | observe/menus/world_map/ledger/profile/frame | `[{skill_id,score,reason}]` | **决策**（含通用引擎：排序/滞回/断路器） | 纯候选计算可入 Dify Code 节点（无状态部分）；ledger 滞回/断路器留 Python 注入或从出参回写（I1/U6） | S17:1212-1394；F28 |
| 3. 工具集裁剪 `tools_for_skills` | 候选 skill_id + current_skill | `cycle_tools`（function-call specs） | 协议（数据驱动） | 可入 Dify Code 节点（读 `tools_json`+scope 数据）；SKILL_IDS/FORBIDDEN_TOOLS 为决策数据 | S20:414-513；F34 |
| 4. SKILL.md 渐进披露 | `SKILLS_DIR` 文件、`INDEX.md`、`<id>/SKILL.md`、`READ:` 子文档、动态切片、ledger | system_prompt + context 文本 | **决策数据 + 协议加载** | 保持 Python 文件读取并把文本塞入 `system_prompt`（当前 `F38` 契约）；知识库精确取不可靠（I3/U5），不建议直接迁 Dify KR | S16:293-361,607-645；F31,F18 |
| 5. LLM function calling | messages + cycle_tools | `tool_calls[{name,args,raw_id}]` | 决策（LLM 主体） | **已可替换**：Dify Workflow 的 LLM 节点经 MCP 暴露，替换 `llm_client.call()`（F33/F38） | S19:59-116；S15:304-311；F33,F38 |
| 6. Scope 校验 `validate_skill_scope` | tool_calls + candidate_ids + SKILL_TOOL_SCOPES | `{chosen_skill, allowed_calls, rejected_calls, events}` | **纯协议校验**（判定基于决策数据） | 最适合整体搬入 Dify Code 节点（纯函数 F29），输出 JSON 交下游；scope 表由数据注入 | S17:1412-1495；F29 |
| 7. 意图转换 `translate_tool_call` | tool_call + menus/observation/world_map/world_epoch | SDK 意图 `[{route,intent,kind,defer...}]` | 协议（强耦合 SDK） | **必须留 Python**（菜单/actionId/坐标 clamp/stance 映射，F30）；Dify 出 `tool_calls` 后由 Python 转换 | S17:83-143；S15:417-452；F30 |
| 8. Envelope 入队 + dedup/TTL/defer | SDK 意图、seq、actor_key、chosen_skill、router_no_match | pending/deferred 队列中的 IntentEnvelope | 协议（状态性） | **必须留 Python**：跨周期状态、队列上限、TTL 30s（F32）无法由单次 Dify run 表达（I1/I8） | S15:454-496,547-681；F27,F32 |
| 9. Evidence / 提交 / 回执闭环 | envelope、引擎回执(200/404/no_effect)、rejections | evidence 行、telemetry、下一轮 rejection 反馈 | 协议（状态性） | **必须留 Python**；Dify 只需通过出参/入参往返 rejection 摘要，不持有状态（I8） | S15:525-644；S17:958-1210；F27,F22 |

**分界线总结**：可交给 Dify = 阶段 5（已跑通）+ 可选的 2/3/6（无状态 Code 节点，需探针）；必须留 Python = 阶段 0/1/4/7/8/9（协议、状态、文件与 SDK 耦合）；应作为"决策数据"外置 = 阶段 1/2/3/4 的阈值、分数、route 条件、SKILL 文本、scope 表（F34/F35）。任何把"回执状态/TTL/dedup"塞进 Dify workflow 的设计都与 F3/F7 冲突，属高风险，需升级人类裁决。
