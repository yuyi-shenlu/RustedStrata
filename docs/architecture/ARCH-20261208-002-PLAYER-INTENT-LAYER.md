# 架构设计文档：玩家级决策层 + LLM 接管实操（T-20261208-002）

```yaml
document_id: ARCH-20261208-002-PLAYER-INTENT-LAYER
version: 1.0.1
status: draft (v1.0.1, 已按 REV-20261208-002-ARCH-01 返工)
task_id: T-20261208-002
owner: architect
updated_at: 2026-12-08
reviewed_against: REV-20261208-002-ARCH-01.md（verdict REJECT；retry_count 0 → 1，上限 2 轮）
rework_scope: 6 HIGH + 14 MEDIUM + 6 LOW + 6 INFO = 32 项，逐条落点见 §13.2；自检清单见 §14
architecture_baseline_version: ARCH-20261207-B11-LLM-AGENT-SKELETON（§4 冻结版，agent.py 810 行双 daemon function-calling 管线）
前置基线: T-20261208-001 §13 + A11–A15（SDK 0.2.0 动作可达性，已 COMPLETED）
改动范围: 仅服务器 /root/rw/b09_probe/sdk/b11_agent/ 下 6 个文件
```

---

## 1. 文档元信息

| 字段 | 值 |
|---|---|
| 文档 ID | `ARCH-20261208-002-PLAYER-INTENT-LAYER` |
| 版本 | **1.0.1**（第 1 轮返工，草案） |
| 状态 | `draft (v1.0.1, 已按 REV-20261208-002-ARCH-01 返工)`（待产品经理 + 人类审批后冻结为 `approved`，工程师才可执行） |
| 返工来源 | `REV-20261208-002-ARCH-01.md`（verdict **REJECT**，32 项发现：6 HIGH / 14 MEDIUM / 6 LOW / 6 INFO）。逐条回应见 §13.2；机械自检见 §14 |
| 任务 | `T-20261208-002`（当前状态 `ARCHITECTURE_DESIGN`，见任务卡 `T-20261208-002.md:7`） |
| 责任 Agent | architect（本文件） |
| 门禁 A | 已满足 —— §3 逐条落实 B1–B11 并附实读 `文件:行号`（v1.0.1 已按重建后的知识文档刷新行锚点，见 §3.1） |
| 门禁 B | 已满足 —— §8 逐条给出 H1–H8 验证状态 + 最小探针计划 + 判定标准 |
| 上游基线 | `ARCH-20261207-B11-LLM-AGENT-SKELETON.md`；`T-20261208-001.md` |
| 服务器 | `189.24.93.63`，唯一可改区 `/root/rw/b09_probe/sdk/b11_agent/`（6 文件） |
| 硬约束 | C1–C14（T-20261208-002 §5 + T-20261208-001 §5） |
| 只跑 1 局 | 是（项目硬规则，任务卡 §4） |
| **v1.0.1 三项关键修正** | ① **工具数 12 → 14**（`TOOLS` 实为 10，新增 4 个后 14，AC2 同步改判）；② **REV-H1 多意图坍缩**改为「每意图唯一 `intent_id` + 每 actor 有序队列 + FIFO 消费」（§4.8.4）；③ **证据契约按可观测性分型**（`set_attack_mode` = `engine_submitted_only` 显式豁免；`attack` 改为整局 HP 弱信号，禁请求级归因）（§6.4） |

**编号约定（v1.0.1 新增，避免与审查编号混淆）**：

| 前缀 | 含义 | 出处 |
|---|---|---|
| `REV-Hn` / `REV-Mn` / `REV-Ln` / `REV-In` | **独立审查报告**的发现编号 | `REV-20261208-002-ARCH-01.md` |
| `H1`–`H8`（本文 §8） | **本文自己的核心假设**编号 | 本文 §8 |
| `G1`–`G10` | 需求缺口 | 本文 §2.2 |
| `AC1`–`AC9` | 验收标准 | 本文 §12.2 |
| `C1`–`C14` | 硬约束 | 任务卡 §5 |
| `R1`–`R16` | 风险 | 本文 §11 |

> **注意**：审查项 `REV-H1`（多意图坍缩）与本文假设 `H1`（动作分布接近人类）**是两个不同编号**，不可混用。凡引用审查项一律写 `REV-Hn`。

**证据来源约定**：本文所有 `文件:行号` 均为本轮**实际读取**得到（服务器文件经 paramiko base64 只读抓取到本地 `_srv_cache2/` 后逐行读；原版 AI 逆向读本地 `decompiled/`；知识文档读 `g:\铁锈战争终极知识文档.md` §10）。凡本文写"实测"的数字，均来自本轮实际执行的只读扫描脚本输出。

---

## 2. 需求摘要

### 2.1 目标

让 B11 LLM Agent **以玩家层面的决策驱动一局真实对战**（任务卡 §1）：

1. 把玩家级玩法规则（开局脚本、经济纪律、建造优先级、兵种克制、战斗门槛）注入 LLM，使其动作序列在统计特征上接近人类对局（以 `move` 为主、attack 少、微操多）。
2. 建立 **玩家意图 → SDK 0.2.0 可达命令的降级层**：LLM 表达"巡逻/守卫"等玩家级意图，策略层降解为 SDK 能落地的近似命令；真正不可达的动作在 prompt 中显式声明为 `unavailable`，让 LLM 换战术而非反复试错。
3. **每个可达动作都拿到游戏内状态变化证据**（坐标变化 / 目标 HP 下降 / 建筑落地 / 生产队列推进 / 单位消失），而不是只看 `submitted` 计数。
4. 最终由 LLM 自主决策完成一局（非脚本直发），决策链留痕。

### 2.2 本架构要解决的具体缺口（已由本轮只读诊断确认）

| # | 缺口 | 证据 | 本架构对策 |
|---|---|---|---|
| G1 | prompt 只有 9 条 checklist，**没有任何玩家级规则**（无建造评分表、无兵种克制、无战斗门槛、无人类分布） | `prompt.py:42-51` | §4.4 静态规则段（§10 逐条可追溯） |
| G2 | prompt 声称可以用 `upgrade` / `repair` 工具，但 **tools.py 里根本没有这两个工具**，strategy dispatch 也没有 | `prompt.py:55-57,68-69` vs `tools.py:300-316` / `strategy.py:111-123` | §4.3 新增 `repair` / `upgrade` 工具 + translator |
| G3 | `rally` 死代码残留：`tools.rally_tool()` 存在但不在 `TOOLS`；`strategy.py` dispatch 仍有 `"rally"` 项 | `tools.py:205-218`、`tools.py:300-316`、`strategy.py:119` | §4.3 移除（**H7 判定**） |
| G4 | 结构性不可达的 `reclaim` / `load_into` / `load_up` **在 prompt 里完全没有出现**（只有 §10.10 文档里有），LLM 无从得知不可达 | `prompt.py` 全文无 `reclaim`/`load`；`prompt.py:66-67` 仅用自然语言说"不支持回收和运输" | §4.5 机器可读 `unavailable_player_intents` 段 |
| G5 | `TranslationError`（未知 tool 名）**不进拒绝闭环** → LLM 会无限重复无效工具名 | `agent.py:267-272`（只 audit，不 `_append_rejection`） | §4.7 修复：unknown_tool 也写 rejection |
| G6 | `expand` / `note` / `query` 是纯记录，**跨轮不落库** → LLM 的宏观意图每轮丢失 | `strategy.py:120-122`（返回 `[]`）、`agent.py:244-297`（无落库路径） | §4.6 计划/笔记落 `agent_state`，回灌进 digest |
| G7 | 原版 AI 的时间尺度（80s/250s/270–300s/17s）与 LLM 回合（1.25s）差 2 个数量级 | `a.java:979,1013,1026`、`i.java:1031-1040`、`g.java:486` | §4.4 静态块 **H 段**映射 + §4.8 冷却门 / 集结延后 |
| G8 | 无逐动作证据：现有只数 `submitted` / `fallbackSubmitted` | `agent.py:413,725`；`summary.json` 的 `counts` | §6 证据契约 + §8 H6 |
| G9 | `public.jsonl` 有 32MB 硬上限，**长局会截断决策链** | `agent.py:404-410` | §11 R1 + §6 证据双写 `evidence.jsonl` |
| **G10** | **多意图坍缩**：daemon 以 `actor_key` **覆盖写** `pending_intents[actor_key] = sdk_intent`，同一 `tool_call` 产出的多条意图（同 subject）**后者覆盖前者**；消费期指纹只哈希 `{route, intent}`，且 `active_intents[actor_key]` 每 actor 只存 1 条 → `patrol` 的 2 段只剩"回原位"、`guard` 的 2 包只剩 `set_attack_mode` | `agent.py:281-292`（`actor_key=subs[0]` → 覆盖写）、`:375`（`pending_intents: dict[str, dict]`）、`:639-642`（`dict(pending_intents)` + `clear()`）、`:646-651`（指纹仅 route+intent）、`:652-662`（`active_intents[actor_key]` 单值） | **§4.8.4 重设意图队列**：每意图唯一 `intent_id`（信封级，不进 `intent` 白名单）+ 每 actor `deque` 有序队列 + 全局 `seq` FIFO 消费 + 每 actor 多指纹 TTL 表；离线断言见 §4.8.4.3 |

### 2.3 范围外（明确不做）

不修改 SDK `client.py` / `capabilities-0.2.0.json` / `PROTOCOL.md` / 宿主 Java / `game-lib.jar`（`JAR_SHA=8a550a37…deec9` 保持不变）；不改 BO6 基线（`research/rounds/phase2-funcall/`、`configs/b11-bo6-llm.json`），**新开 attempt-dir（改完 6 文件之后再建，见 §10.2.1）**；不做 BC 训练或动作空间统一；不做多局批量；不实现回收/装卸的引擎级通路；不碰 cpuset 0-1，不 kill astrbot/codebuddy/Java；不改 `rounds_ai` 规则 AI 路线。

### 2.4 任务卡 §10 的四个开放问题 → 本架构的裁决位置

| 开放问题 | 裁决位置 | 结论摘要 |
|---|---|---|
| Q1 `rally` 移除还是改语义？ | §4.3.3 | **移除**（静默失败比报错更糟，见 §8 H7） |
| Q2 `patrol` 近似形态？ | §4.4 静态块 **I 段** + §4.8.4.3 + §6.3 | **单程往返**：attack_move 去点 + attack_move 回原位（append 队列；依赖 §4.8.4.2 的有序队列） |
| Q3 时间尺度怎么映射？ | §4.4 **H 段** + §4.8 | **把"周期重评"翻译为"条件触发 + 冷却门"**，而不是让 LLM 每轮重算 |
| Q4 静态 prompt 还是动态状态触发？ | §4.4 + §4.5 | **两者都要**：静态段放不可变规则，动态段放每轮变化的状态与触发器 |

---

## 3. 基线诊断依据（门禁 A，必填）

### 3.1 B1–B11 逐条落实

| # | 依据（任务卡 §6） | 关键内容 | 本轮实读核对 |
|---|---|---|---|
| **B1** | `g:\铁锈战争终极知识文档.md` §10.2 | 原版 AI 决策节拍 / 建造评分表 / 进攻节奏 / 兵种权重 / 资源纪律 | ✅ 读到 §10.2（该文件行 538–580）。**本轮发现：该文件在磁盘上已损坏（全 0xFF 字节、无换行）**，§10 内容从会话 transcript 完整恢复（`g:\rwrts\re_workspace\_knowledge_s10.md`，行 505–704 一比一）。恢复内容与本轮独立逆向复核**逐条吻合**（见 §3.2）。见 §11 R11。 |
| **B2** | 同上 §10.3–§10.6 | 开局脚本 / 经济规则 / 建造顺序 / 兵种克制 | ✅ 读到（行 582–628）。关键数值：extractor 700金/800HP/8金每周期、回本 87 周期；炮塔保护半径 300px；坦克 350/210HP/130射程/25伤；火炮 900/140HP/290射程；猛犸 3900/2600HP/190射程/130伤。 |
| **B3** | 同上 §10.7–§10.9 | 战斗规则 / 人类操作分布 / 新手错误清单 | ✅ 读到（行 630–661）。关键：HOPELESS_RATIO=0.6、集结 17s、扇形 160px/55°、集火最多 6 台。 |
| **B4** | 同上 §10.10 | 玩家意图 → SDK 可达命令降级映射表 | ✅ 读到（行 663–685）。注意 §10.10 表中 **patrol/guard 行标的是"近似"**，reclaim/load 标"不支持"——本文 §4.4 静态块 **I 段**严格沿用该口径。 |
| **B5** | T-20261208-001 §13 + A11–A15 | kind 硬白名单 / supported 白名单 / targetId 结构性不可达 / 原版 AI 不下达 patrol/guard/load_up | ✅ 本轮独立复核全部成立，并**新增**枚举级证据（见 §3.3）。 |
| **B6** | `decompiled/…/game/a/{a,i,g,n,d}.java` | 原版 AI 实现 | ✅ 逐行复读：`a.java`（主控/编组）、`i.java`（建造评分/爆兵/经济）、`g.java`（进攻组）、`n.java`（难度）、`d.java`（兵种权重）。 |
| **B7** | `decompiled/…/gameFramework/{e,f/g}.java` | waypoint 下发 + GUI 右键菜单入口 | ✅ `gameFramework/f/g.java` 内含 `new com.corrodinggames.rts.game.units.a.i()`（patrol 动作类）——这是 patrol 只在 GUI 层可达的直接证据。 |
| **B8** | 服务器 `sdk/data/abilities.csv` | 玩家 14 类命令语义与玩家可用性分级 | ✅ `AB-CMD-guard` 在第 18 行、`AB-CMD-guardAt` 第 19 行；`entryStatus=player_ui_and_packet`、证据等级 E1（静态枚举，非 SDK 可达性证明）。 |
| **B9** | `_server_HANDOFF_llm_agent_20261208.md:398-442,444-458` | SDK 操作手册、意图 TTL/超时/退避、请求风暴防护、1× 速度 | ✅ 读到（行 398–458）。1× 实测 0.92× 实时（wall 312.8s / game 287s），HTTP 31 req/s（行 454–458）——**这是 §6 证据采集"零新增 HTTP"设计的可行性依据**。 |
| **B10** | `RTSAI/knowledge/execution_records/tasks/T-20261202-004-diagnosis.md:11-15` | 门禁 A/B 历史踩坑：未验证假设 → LSTM 全 move 塌缩、macro-F1 0.087 | ✅ 引用采纳，教训直接转化为本文 §8 的"每条假设必须给探针 + 判定标准"，以及 §4.3 的"prompt 与 tools 必须自洽"硬要求（G2）。 |
| **B11** | `g:\RTSAI\AGENT_PROMPT.md:103-129` | 519 局动作分布与 param_mask | ✅ 读到（行 103–129）。**口径差异**：该处写"总 action 数 179,611"且"0 move (~70%)"；`_remote_HANDOFF.md:1010` 写"336,741 条"（move 254,725 = 75.6%）。两者是**不同 pipeline**（pairs_v2 obs 对齐子集 vs 全量动作抽取）。本文 §4.4-G 的基准一律用**全量 336,741** 口径并注明差异。 |

### 3.2 当前最佳基线指标（本轮只读实测）

| 指标 | 实测值 | 来源 |
|---|---|---|
| 现有 tool 数 | **10**（`move / attack_move / attack_unit / stop / set_attack_mode / build / train / expand / note / query`） | 服务器 `python3 -c "import tools; print(len(tools.TOOLS))"` → `TOOL_COUNT 10`；定义见 `tools.py:300-316`（`tools.py:297` 注释亦写 "exactly 10"） |
| **v1.0.1 目标 tool 数** | **14** = 现有 10 + 新增 `repair` / `upgrade` / `patrol` / `guard`（**不含 `rally`**） | 本文 §4.3.1；AC2 判据同步改为 14（`REV-H2`） |
| 任务卡所述"11 个 tool（含 rally）" | **不成立**（rally 已不在 `TOOLS`；`tools.py:205-218` 只是死函数） | 同上 + `tools.py:205-218` + `_server_HANDOFF_llm_agent_20261208.md:428`（"rally 必 400 → 从工具集移除（9 tools）"） |
| 原生命令 kind 白名单 | **7**：`move / stop / build / repair / set_attack_mode / attack / attack_move` | `NativeAgentProtocol.java:30` |
| 普通命令 body 字段白名单 | **10**：`requestId, worldEpoch, subjects, kind, queuePolicy, point, targetId, buildType, tech, stance`（**无 waypoints 数组**） | `NativeAgentProtocol.java:26`（`keys(in, …)` 恰好 10 个实参；**v1.0.1 更正**：v1.0.0 写 11，实为 10） |
| `actions` route body 字段白名单 | **7**：`requestId, worldEpoch, actorId, actionId, point, targetId, cancel` | `NativeAgentProtocol.java:21`（**v1.0.1 更正**：v1.0.0 写 8，实为 7） |
| `queuePolicy` 约束 | stop / set_attack_mode **仅 replace**；attack / attack_move 保留 replace+append；move/build/repair 支持 replace+append | `NativeAgentProtocol.java:30,35` + `capabilities-0.2.0.json:9-12,17-19,24-27,32-35,40-42,48-51,71-74` + `PROTOCOL.md:26` |
| `/v1/actions` 的 `supported` 白名单 | `{none, popupQueue, targetGround}` | `NativePlayerProjection.java:56` |
| `/v1/actions` 非空 targetId | **HTTP 400** `target_object_player_entry_unverified` | `NativeAgentProtocol.java:22` + `client.py:111-112` + `PROTOCOL.md:40` |
| 菜单 actionType 全库分布（26 个 `public.jsonl` 扫描） | `placeBuilding 13988 / popupQueue 5320 / setRally 1604 / reclaimTarget 1076` —— **只有 4 种** | 本轮扫描 `research/rounds/*/games/*/A01/native/*/public/public.jsonl` |
| 同上 supported 矩阵 | placeBuilding **false**/player_route_unverified 13988；popupQueue **true**/verified 5320；setRally **false**/player_route_unverified 1604；reclaimTarget **false**/player_route_unverified 1076 | 同上 |
| 菜单 displayType 分布 | building 13988 / queueUnit 4792 / upgrade **528** / rally 1604 / action 1076 | 同上 |
| upgrade 的 actionId | **只有 `'110'`**（popupQueue，supported=true，cost.credits=2000），全库 1975 次 | 同上 |
| queueUnit 的 actionId（实测样本） | `u_builder / u_scout / u_c_tank / u_hoverTank / u_c_artillery` | 同上 |
| 研究轮里真实提交过的 kind | `move` 1653 次（replace 1639 + 无 policy 14）、`build` 14 次 —— **attack / attack_move / repair / stop / set_attack_mode 从未被提交过** | 同上（扫 26 文件、1,667 次提交） |
| observe DTO 的 waypoints 实测 kind | `repair` 163（带 targetId）、`build` 38（带 point）、`move` 17（带 point） | 同上 |
| `productionQueue` 项字段 | `{actionId, count, progress}`（72 次实测，三字段齐全） | 同上 |
| `events.jsonl` 的 fact 枚举 | native_queue_mutation 258 / native_dispatch_entered 89 / native_packet_resolution_finished 89 / native_dispatch_returned 89 / adapter_request_received 86 / subject_resolved 86 / native_packet_created 86 / controller_enqueued 86 / native_assignment_attempt 86 / native_waypoint_validation_returned 86 / **waypoint_added 86** / **native_executor_entered 86** / task_removed 86 / **task_termination_assessed 86** / native_action_handler_entered 1 / **native_production_operation_returned 1** / native_action_handler_returned 1 / **native_product_returned 1** | `…/native/host/events.jsonl` |
| `state-samples.jsonl` 采样 | 每 **300 帧**一份；含 `witness.units[]{id,type,player,x,y,hp,built,dead,tasks}` 与 `witness.credits[]` | `…/native/host/state-samples.jsonl`（frame 0 / frame 300 两份实测） |
| 帧率 | frame 300 ↔ gameTimeMs 4800 → **16 ms/帧 ≈ 62.5 fps** | 同上（frame 0→0ms，frame 300→4800ms） |
| `public.jsonl` 硬上限 | 32 MiB；超限置 `state["logTruncated"]=True` 后**丢弃该行** | `agent.py:404-410` |
| 当前 `b11_agent` 6 文件 SHA256 | agent.py `a07fc50a…4e3`、config.py `609c4cdf…0e6`、llm_client.py **`e0ef9eeabda4374788d35882618fd637061995239dbb5c6c9f5ab26ec0049a49`**、prompt.py `ac9362a9…3bb`、strategy.py `de5c1afb…fec`、tools.py `56c1484f…2b9` | 服务器 `sha256sum`（**v1.0.1 更正**：`llm_client.py` 旧写 `e0ef9eef…9f5`，镜像实测 `e0ef9eea…9a49`，`REV-M3`） |
| **意图队列现状（REV-H1 根因）** | `pending_intents: dict[str, dict]`（**每 actor 仅 1 条**）；写入 `pending_intents[actor_key] = sdk_intent`（**覆盖写**）；`active_intents[actor_key]` 亦为单值 | `agent.py:375`、`:281-292`、`:652-662` |
| **SDK 证据能力边界（REV-H3/H4 依据）** | 无通用攻击/击杀完成评估器；`completionEvaluator=not_provided_for_damage_kill_or_general_military_completion`；`notClaimed` 含 "request-specific military damage/death completion"；unit 投影**无 stance 字段**；waypoints 无稳定 requestId | `agent-sdk/PROTOCOL.md:72`、`:80`；`capabilities-0.2.0.json:58`、`:81`、`:96`、`:98-104`；`NativePlayerProjection.java:23-34` |
| spec 内 benchmark-a SHA | `f871bee028bb650ff43b8e1f983b9035cddcd95f836ebf3cfb23b5b1af7f1ee1`（= **历史** agent.py，与当前磁盘 `a07fc50a…` 不一致） | `research/rounds/phase2-funcall/games/G01/A01-spec.json:57` |
| 服务器是否 git 仓库 | **否**（`fatal: not a git repository`） | 服务器 `git status` |
| LLM 决策节奏 | 双 daemon，interval 2.5s + stagger 1.25s → **有效 1.25s/决策**；超时 8s；意图 TTL 90s | `config.py:50,53,57,73,79` + `agent.py:144` |

### 3.3 核心贡献组件（哪些已有改动带来什么）

| 组件 | 带来什么 | 证据 |
|---|---|---|
| 双 daemon + stagger | 决策节奏从 2.5s → 1.25s | `config.py:53,57`；`agent.py:528-549` |
| `queuePolicy` 指纹去重 | 同一 actor 相同 payload 不重复提交 → 避免"同一 builder 每轮换坐标" | `agent.py:646-657` |
| builder 忙 / 重复目标拒绝 | 修掉"永远建不完" | `strategy.py:229-239`、`strategy.py:280-299`；`_server_HANDOFF…:414-416,426,432` |
| 菜单缓存 2s + pending 降 2Hz | 修掉"请求风暴假卡死"（曾 200+ req/s） | `agent.py:593-620`；`_server_HANDOFF…:431,454-458` |
| `actions=[…]` / `buildable=[…]` / `unavailable=[…]` 三分区 | 修掉"把 b_* 全列 unavailable" | `prompt.py:151-167`；`_server_HANDOFF…:427` |
| `set_attack_mode` 隐藏字段 `stance` | 打开姿态控制 | `strategy.py:373-411`；`_server_HANDOFF…:405,429` |
| `INTENT_TTL_WALL_SEC=90` | 容忍 2–3 次连续超时 | `config.py:79`；`_server_HANDOFF…:448` |
| **多意图有序队列（v1.0.1 新增设计）** | 同一 `tool_call` 产出的多条意图（`patrol` 2 段 / `guard` 2 包）**互不覆盖**、按投递顺序提交、每条有唯一 `intent_id` 可逐条对账 | 本文 §4.8.4（设计）；`agent.py:281-292`/`:375`/`:639-662`（现状缺陷） |

### 3.4 已知失败尝试与原因（本任务必须避免重犯）

| 失败 | 根因 | 证据 |
|---|---|---|
| build 路由错误 → 600s 0 建筑 | 走了 `placeBuilding` 菜单（supported=false）而非 `commands/build`+`buildType` | `_server_HANDOFF…:425` |
| builder 被反复重置 → 永远建不完 | 每轮换坐标 + `replace` 覆盖在途建造 | `_server_HANDOFF…:414,426`；`strategy.py:229-239` |
| 姿态下发到建筑被引擎拒 | 建筑无 stance | `strategy.py:388-402`；`_server_HANDOFF…:433` |
| idle AFK 锁步（166s 卡住） | 从不提交 → 引擎判定 `Sharing control due to afk` | `agent.py:684-701`；`_server_HANDOFF…:430` |
| 请求风暴假卡死 | 每 0.1s 拉全部单位菜单（N 单位 → 10N req/s） | `agent.py:610-620`；`_server_HANDOFF…:431` |
| rally 工具撞墙 | `c_1` → `unverified_player_packet_semantics:setRally` → 400 | `_server_HANDOFF…:428`；实测 setRally 1604 次全部 supported=false |
| **LSTM 全 move 塌缩（macro-F1 0.087）** | 未验证假设（"INPUT_DIM=34 足够"）→ 没做 10 分钟消融 | 任务卡 B10 |
| **`g:\铁锈战争终极知识文档.md` 本地文件损坏** | 磁盘内容全 0xFF、无换行（`len=52889`, LF=0, ffBytes=52889） | 本轮 `ReadAllBytes` 实测；已从 transcript 恢复 §10（行 505–704），并与逆向复核交叉验证 |

### 3.5 人类操作分布的**三套口径**（本文统一用第 1 套，其余在文中标注）

| 来源 | 总量 | move | attack | produce | build | attackMove | 其他 |
|---|---|---|---|---|---|---|---|
| **① 全量 519 局动作抽取**（本文基准）`_remote_HANDOFF.md:1010` | 336,741 | 254,725 (75.6%) | 26,201 (7.8%) | 25,595 (7.6%) | 10,098 (3.0%) | 5,407 (1.6%) | reclaim 2,965 / repair 2,733 / guard 2,623 / patrol 2,587 / upgrade 471 / loadInto 55 / loadUp 20 / unknown 2,645 |
| ② bc_m1 验证集 `_remote_HANDOFF.md:1454-1461` | 104,430 | 80,571 (75.9%) | 8,495 (8.0%) | 8,274 (7.8%) | 3,330 (3.1%) | — | repair 979 / reclaim 901 / patrol 722 / upgrade 158 |
| ③ 知识文档 §10.8 / 任务卡背景 | "179k 动作" | 75.9% | **7.7%** | 7.6% | 3.0% | **2.0%** | upgrade **0.2%** |

> **口径差异必须显式记录**：任务卡 §2 写的 "attack 7.7% / attack_move 2.0%" 来自 ③；在 ① 中 attack = 7.8%（吻合）、attackMove = **1.6%**（≠2.0%）；② 中无 attackMove 行；③ 的分母（"179k"）与 ① 的 336,741 不是同一 pipeline（`AGENT_PROMPT.md:105` 写"总 action 数 179,611"，与 `_remote_HANDOFF.md:1010` 的 336,741 冲突）。
> **裁决**：§4.4-G 注入 prompt 的基准数字取 **①（全量 336,741）**，并按 1 位小数取整；AC6 的判定同样用 ① 计算。②③ 仅作交叉参考，文档中显式标注来源。
>
> **v1.0.1 补记（REV-I2）**：口径 ① 的 13 个已列类别合计 **336,125** 条，而 `_remote_HANDOFF.md:1010` 给出的总量是 **336,741** 条 → **残差 616 条（0.18%）未归因到任一人类类别**。本文所有"人类基线"引用一律按"13 类合计 336,125 / 总量 336,741（残差 0.18% 未归因）"表述，AC6 计算时**分母用 336,741**（保守：残差计入分母），分子按 §12.3 的 13 类映射统计。

---

## 4. 架构总览

### 4.1 分层与数据流

```
                       ┌─────────────────────────────────────────────┐
   原版 AI 决策层       │ §10 玩家级知识（知识文档 §10）+ 逆向实证      │
   （可追溯来源）       │  建造评分表/开局脚本/兵种克制/战斗门槛/分布   │
                       └──────────────────┬──────────────────────────┘
                                          │ §4.4 静态规则段（写进 SYSTEM_PROMPT）
                                          ▼
┌──────────────┐   read-only    ┌───────────────────┐   tool_calls   ┌────────────────────┐
│ /v1/observe  │◀───────────────│  LLM daemon A/B   │──────────────▶│ strategy.py        │
│ /v1/map      │                │  (1.25s 有效节奏) │                │  translate_tool_call│
│ /v1/units/*  │                └───────────────────┘                │  ├ 校验层          │
│ /actions     │                          ▲                          │  ├ 降级层 (新)     │
└──────┬───────┘                          │                          │  └ 意图包(+延迟字段)│
       │                                   │                          └─────────┬──────────┘
       │                                   │  agent_state:                    │
       │                                   │  plan / notes / tactics /          │
       │                                   │  build_window / rejections          │
       │                                   │                                    ▼
       │                            ┌────────────────────┐        ┌──────────────────┐
       │                            │ prompt.py          │        │ agent.py 主循环   │
       └────────────────────────────│  build_context     │◀───────│  消费意图 → submit│
                                    │  + 动态摘要 (新)   │        │  延迟放行 / 证据    │
                                    └────────────────────┘        └────────┬─────────┘
                                                                          │ POST
                                                                          ▼
                                    ┌───────────────────────────────────────────────┐
                                    │ SDK 0.2.0（只读，不可改）                      │
                                    │  /v1/commands  7 kind 硬白名单                │
                                    │  /v1/actions   {none,popupQueue,targetGround} │
                                    └───────────────────────────────────────────────┘
                                                                          │ 引擎侧
                    ┌──────────────────────┬──────────────────────┬─────────┴────────┐
                    ▼                      ▼                      ▼                  ▼
              public.jsonl          evidence.jsonl (新)      events.jsonl      state-samples.jsonl
              (审计 + 决策链)        (逐动作证据链)          (引擎 fact)       (每 300 帧)
```

### 4.2 关键设计原则（5 条）

1. **LLM 决策，代码只做校验与降解**。任何"脚本直发"的自动行为都不进入本任务（AC4 要求 LLM 自主决策）。代码负责：① 拒绝非法意图并给**可学习**的原因；② 把玩家级意图降解为 SDK 可达命令；③ 给 LLM 更好的状态摘要。
2. **一次决策、一次证据**。每个**被提交**的意图都必须在 `evidence.jsonl` 里有一条配对的"前后状态差异"记录，并用 `intent_id` 与提交记录一一对账（C14：只读，不新增 HTTP）。**证据的可判定性按动作分型**（§6.4）：可观测动作给状态差异，不可观测动作给 `engine_submitted_only` 并**豁免** events/state-samples 佐证要求——不得伪造，也不得让验收不可判定。
3. **不可达就明说，不要静默**。`rally` 被移除的核心理由就是：静默返回 `[]`（`strategy.py:429-431`）会让 LLM 学不到任何东西，且因为"每轮必须至少一个动作工具"（`prompt.py:55-57`）而整轮被判为无动作 → fallback 接管。
4. **时间尺度不靠 LLM 记忆**。原版 AI 的 17s 集结 / 270s 建造重评由 `strategy.py` + `agent.py` 的状态字段实现，LLM 只负责"现在该做什么"，不负责"什么时候该做"。
5. **一条 tool_call 可以展开多条意图，但绝不互相覆盖**（v1.0.1 新增，对应 REV-H1）。意图投递是**每 actor 有序队列 + 全局 FIFO**，每条意图带唯一 `intent_id`（**信封级**字段，不进 `intent` 的协议白名单）。`patrol`/`guard` 的多段语义必须**全部落地、全部可取证**。

### 4.3 Tool Schema 增删改（含 rally 裁决）

#### 4.3.1 目标工具集（12 个，其中 9 个原生可达 + 2 个近似 + 1 个 meta 组）

| # | tool | 状态 | 落地路径 | 变更 |
|---|---|---|---|---|
| 1 | `move` | 原生 | `commands` kind=move | 保留（`tools.py:57-71`） |
| 2 | `attack_move` | 原生 | `commands` kind=attack_move | 保留（`tools.py:74-88`） |
| 3 | `attack_unit` | 原生 | `commands` kind=attack+targetId | 保留（`tools.py:91-108`） |
| 4 | `stop` | 原生 | `commands` kind=stop | 保留（`tools.py:111-124`） |
| 5 | `set_attack_mode` | 原生 | `commands` kind=set_attack_mode+stance | 保留（`tools.py:127-145`） |
| 6 | `build` | 原生 | `commands` kind=build+buildType+point | 保留（`tools.py:148-178`） |
| 7 | `train` | 原生 | `actions` actionId=u_* | 保留（`tools.py:181-202`） |
| 8 | **`repair`** | 原生 | `commands` kind=repair+targetId | **新增**（补 §10.4/§10.9-2 的"修残血 990"与 `PROTOCOL.md:26` 的 repair kind） |
| 9 | **`upgrade`** | 原生 | `actions` actionId=`110`（displayType=upgrade） | **新增**（补 §10.5 "T2 940"、§10.3 "T+240s T2 目标"） |
| 10 | **`patrol`** | **近似** | `commands` attack_move(append) ×2 | **新增**（玩家意图 → 近似） |
| 11 | **`guard`** | **近似** | `commands` attack_move + set_attack_mode(defensive) | **新增**（玩家意图 → 近似） |
| 12 | `expand` / `note` / `query` | meta | 不产生游戏指令 | 保留，但**描述修正 + 真正落库**（§4.6） |
| — | `rally` | **不可达** | — | **删除**（`tools.py:205-218` 函数 + `strategy.py:119` dispatch + `strategy.py:414-441` translator） |

#### 4.3.2 新增 tool schema JSON 片段

```json
{
  "type": "function",
  "function": {
    "name": "repair",
    "description": "Repair one of our own damaged units or buildings. Use the builder's id as subject and the damaged target's id as target_id. Only works on units you own.",
    "parameters": {
      "type": "object",
      "properties": {
        "subjects": {
          "type": "array",
          "items": {"type": "string"},
          "description": "Our builder unit ids that will do the repair (e.g. ['315'])."
        },
        "target_id": {
          "type": "string",
          "description": "Id of OUR damaged unit/building to repair (must appear in ownedUnits)."
        }
      },
      "required": ["subjects", "target_id"],
      "additionalProperties": false
    }
  }
}
```

```json
{
  "type": "function",
  "function": {
    "name": "upgrade",
    "description": "Upgrade a factory/extractor/turret to tier 2. The action id MUST be taken from the menu line of that building in the context (look for displayType=upgrade entries, e.g. '110' for landFactory). Do not invent action ids.",
    "parameters": {
      "type": "object",
      "properties": {
        "actor": {
          "type": "string",
          "description": "Id of OUR building to upgrade (e.g. '402')."
        },
        "action_id": {
          "type": "string",
          "description": "actionId from that building's menu where displayType=upgrade (e.g. '110')."
        }
      },
      "required": ["actor", "action_id"],
      "additionalProperties": false
    }
  }
}
```

```json
{
  "type": "function",
  "function": {
    "name": "patrol",
    "description": "APPROXIMATION of the original 'patrol' order: this SDK has no native patrol channel. The agent will issue attack_move to the given point and then back to the unit's current position (append queue). Call it again to keep patrolling. Do not expect the original patrol semantics (no waypoint loop, no idle-return).",
    "parameters": {
      "type": "object",
      "properties": {
        "subjects": {
          "type": "array",
          "items": {"type": "string"},
          "description": "Our unit ids to patrol."
        },
        "point": {
          "type": "object",
          "description": "World coordinates in pixels. Use integers or at most two decimal places.",
          "properties": {
            "x": {"type": "number", "description": "X coordinate"},
            "y": {"type": "number", "description": "Y coordinate"}
          },
          "required": ["x", "y"],
          "additionalProperties": false
        }
      },
      "required": ["subjects", "point"],
      "additionalProperties": false
    }
  }
}
```

```json
{
  "type": "function",
  "function": {
    "name": "guard",
    "description": "APPROXIMATION of the original 'guard' order: this SDK has no native guard channel. The agent will attack_move the units to the point and set their stance to defensive so they hold there. Do not expect the original guard semantics (no target-following, no auto-repair).",
    "parameters": {
      "type": "object",
      "properties": {
        "subjects": {
          "type": "array",
          "items": {"type": "string"},
          "description": "Our unit ids to guard."
        },
        "point": {
          "type": "object",
          "description": "World coordinates in pixels. Use integers or at most two decimal places.",
          "properties": {
            "x": {"type": "number", "description": "X coordinate"},
            "y": {"type": "number", "description": "Y coordinate"}
          },
          "required": ["x", "y"],
          "additionalProperties": false
        }
      },
      "required": ["subjects", "point"],
      "additionalProperties": false
    }
  }
}
```

**对 `attack_move` 增加的字段**（唯一一处"改"既有 schema）：

```json
{
  "type": "function",
  "function": {
    "name": "attack_move",
    "description": "Attack-move units to a target point. Optional staging_ms: when > 0 the order is held for that many game-milliseconds BEFORE it is submitted (use 17000 for a main-force push so the group stages first, mirroring the original AI's 17s staging).",
    "parameters": {
      "type": "object",
      "properties": {
        "subjects": {"type": "array", "items": {"type": "string"}},
        "point": {"type": "object", "properties": {"x": {"type": "number"}, "y": {"type": "number"}}, "required": ["x", "y"], "additionalProperties": false},
        "staging_ms": {"type": "integer", "minimum": 0, "maximum": 120000, "description": "Hold this order for N game-ms before submitting. 0 = submit immediately. 17000 = original-AI-style staging."}
      },
      "required": ["subjects", "point"],
      "additionalProperties": false
    }
  }
}
```

#### 4.3.3 `rally` 裁决：**移除**（H7 判定）

| 依据 | 证据 |
|---|---|
| ① setRally 在真实菜单里 **永远 supported=false** | 全库 1604 次 `setRally` 全部 `player_route_unverified`；`NativePlayerProjection.java:56` 白名单不含 setRally |
| ② 现有 `_translate_rally` 会**静默返回空列表** | `strategy.py:429-431`（找不到 supported 的 setRally → `return []`） |
| ③ 静默失败会让 LLM **学不到任何东西**，且因"每轮必须至少一个动作工具"（`prompt.py:55-57`）整轮被判为无动作 → fallback 接管 | `prompt.py:55-57` + `agent.py:664-682` |
| ④ 已有先例 | `_server_HANDOFF…:428`「rail 工具撞墙 → rally 必 400 → 从工具集移除（9 tools）」；当前 `tools.py:300-316` 的 `TOOLS` 已无 rally —— 只是**死代码未清** |
| ⑤ 玩家级替代语义存在且已在 §10.2 | 原版 AI 的"集结"是**编组行为**（`g.java:480-489` 集结 17s），不是"设置集结点"；用 `attack_move` + `staging_ms=17000` 表达更贴原版语义 |

**裁决动作**（3 处删除 + 1 处显式声明）：
1. 删 `tools.py:205-218` `rally_tool()` 函数；
2. 删 `tools.py:300-316` 之外无引用（`TOOLS` 本来就没有）；
3. 删 `strategy.py:119` dispatch 项 `"rally": _translate_rally,` 与 `strategy.py:414-441` `_translate_rally()`；
4. 在 prompt 静态段 §4.4 **I 段**（不可达与近似）的 `unavailable_player_intents` 中**显式列出** `setRally`，让 LLM 用"集结 + attack_move"替代。

**不改语义、不保留 tool**——保留一个必然 400 的 tool 只会污染 `rejections` 统计并误导 LLM。

### 4.4 Prompt 静态规则段（写进 `prompt.py:20-84` 的 `SYSTEM_PROMPT`）

> 约束：`prompt.py:1-9` 的注释说明 system prompt 目标 ~600 tokens、context ~1000 tokens。本段会显著变长，因此**必须**同时：① 把静态段与动态段分离（静态段常驻、动态段每帧压缩）；② 明确 token 预算（§4.5.3）。静态段目标 ≤ 1900 tokens，动态段 ≤ 1200 tokens，合计 ≤ 3100 tokens。

以下为**逐字可落地的中文 prompt 片段**（每条规则后括注可追溯来源，满足 AC1）：

```
## 玩家级玩法规则（每条都可追溯到知识文档 §10 或原版 AI 逆向实证；数值不得自行改动）

### A. 开局脚本（陆图 2p）
- T+0s 第一个 builder 立刻开矿（优先级 1000，全规则最高）；extractor 必须落在 metalSpots <30px 处
- T+20s+ 2 座矿后放行 landFactory；落点必须离其他建筑 >40px、离地图边界 >32px
- T+60s+ 首批兵：坦克/火炮/防空；火力门：机甲≥4 或 武直≥3 才可斩首
- T+240s T2 目标（机甲厂 T2 = 4000 credits）
- 海图禁止项：陆图开海厂 / 出 builderShip / 登陆 = 纯浪费
  [来源：§10.3]

### B. 经济纪律
- 有空闲 builder 且还有空矿 → 立刻开矿（优先级 1000）
- 新矿 700 换 +8/周期（87.5 成本/金）vs 矿 T2 1400 换 +4（350/金）→ 只在无空矿可开时才升级矿
- builder 数量峰值 2–6；<2 不许进攻，>6 浪费
- 资金留存 500–3000 健康；>5000 视为漏产，立即转化
- mines.total 是地图矿点总数（恒定），不能用它衡量经济，要看已占 extractor 数
  [来源：§10.4]

### C. 建造优先级链（数值越大越先）
开矿 1000 → 修残血 990 → 紧急防空 980 → 机甲撤退 970 → 护矿塔 960 → 机甲厂 950 →
T2 940 → 修复湾 930 → 保建造者 920 → 陆厂 910 → 空厂 900 → 海军 890 →
机枪机甲 880 → AA配额 870 → 坦克 860 → 空军 850 → 编队 750 → 进攻 700 →
空地协同 690 → 守家 670 → 侦察 500 → 防闲置 400
- 工厂占地约 2×2 tile（40px）；炮塔保护半径 300px，塔必须落在被保护目标 300px 内
- 防空塔压在敌机来路，不是基地中心
- 到达性第一：陆路不可达敌 → 不建陆厂、不升 T2、不建普通炮塔；防空塔只在看见敌机/敌 airFactory 后建
  [来源：§10.5]

### D. 原版 AI 建造评分（每轮取最高分；仅在 build_window=now 时按此排序）
landFactory 0.80（后续 0.46/(n3+n4×2)，n3<5）
通用工厂类：已建 0 → 0.98（资源<5000）/ 0.58；已建 1 → 0.55；已建 2 → 0.40；已建 ≥3 → 0.25/n4
airFactory 0.48（0.29/(n3+n4)）｜turret 0.47（0.35/n4 → 0.025/n4，n4<4）
antiAirTurret 0.42（0.30/n4，n4<4）｜seaFactory 0.30（0.10/(n3+n4×2)）
repairbay 0.020（n4=0）｜laserDefence 0.018（n4=0）
fabricator 0.11（资源>2000，0.07/(0.2·n3+n4)）
AntiNukeLauncher 0.06（资源>2200，0.05/(n3+n4×2)）
experimentalLandFactory 0.04（难度≥2 且资源>15000）
  [来源：§10.2 建造评分表；引擎实证 game/a/i.java:228-332]

### E. 兵种克制与性价比锚点
坦克 350/210HP/130射程/25伤｜火炮 900/140HP/290射程/1伤 splash（纸糊，必须躲在坦克后）
猛犸 3900/2600HP/190射程/130伤｜导弹坦克 2500金/340射程/80伤（抗重甲）
T1 炮塔 500｜防空塔 600｜战列舰 1500/射程240｜炮艇 300｜海厂 1500
scout 700金/350HP（永不参战）
- 火炮不与坦克同排（放坦克后 1 格）；防空不跟主力=白造；侦察优先级 500 低于进攻
  [来源：§10.6]

### F. 战斗门槛与撤退熔断
- 进攻门槛：己方战力 ≥ 敌估算 × assault_ratio，且 ≥4 机甲 或 ≥3 武直；不足只骚扰不开战
- 撤退熔断：战损比达 HOPELESS_RATIO=0.6 即召回；撤后必须脱离接触再回，禁止撤-回-挨打循环
- 展开：散布半径 <80px 且距敌 <400px → 扇形半径 160px、半角 55°
- 集火：优先 minigun(5)/mammoth(4)/artillery(3)/missileTank(3)，最多 6 台，距离 < 最大射程×1.5
- 侧翼：三线，左右各绕质心旋 35°
- 人类基线：拆分 62% / 增援 44% / 风筝 32% / 贴脸 25% / 集火 20%；p50 接敌距离 408px
- 防守：守家优先级 670，仅当 enemy_threatens_home 才回防，主力留前线
  [来源：§10.7]

### G. 人类真实操作分布（519 局 336,741 条实测）——这是你的行为基准
move 75.6% | attack 7.8% | produce 7.6% | build 3.0% | attackMove 1.6% |
reclaim 0.9% | repair 0.8% | guard 0.8% | patrol 0.8% | upgrade 0.1%
→ 真实对局是「移动 + 微操」为主，攻击指令很少（靠 attackMove + 自动索敌）。
  每轮应以 move / attack_move 为主，配少量 stop / set_attack_mode 微操；
  不要把"多下 attack"当美德。
  [来源：§10.8 + _remote_HANDOFF.md:1010 全量口径]

### H. 时间尺度（原版 AI 是节拍型，你的事件型回合等价换算）
- 原版：主决策 80s / 单位管理 250s / 基地心跳 25s / 建造重评 270–300s / 集结 17s
- 换算：你的每一轮 ≈ 原版的一次主决策；但建造类决策受 build_window 门控（不是每轮都能造）；
  集结由系统按 staging_ms 自动延后；微操每轮最多 1 个主体，避免刷屏。
  [来源：§10.2；引擎实证 game/a/a.java:979,1013,1026, i.java:1031-1040, g.java:486]

### I. 不可达与近似（必须知道，避免浪费回合）
- 不可达（无已验证玩家包路由，禁止尝试；本 SDK 也没有对应工具）：
  reclaim(回收) / load_into / load_up(装卸) / setRally(集结点) / cancel(取消生产)
- 近似（本 SDK 的降级实现，不是原版语义）：
  · patrol 近似 = attack_move 去目标点 + attack_move 回原位（追加队列）；要持续巡逻就周期性重发。
  · guard  近似 = attack_move 到点 + set_attack_mode(defensive) 保位。
- 绝不臆造 actionId：build 用该 builder 的 buildable=[...]；train / upgrade 用该单位的 actions=[...]。
  [来源：§10.10 降级映射表]
```

### 4.5 Prompt 动态摘要段（写进 `prompt.py:91-216` 的 `build_context`）

#### 4.5.1 新增字段（每帧计算，全部来自**已有的** observe/menus/agent_state，零新增 HTTP）

| 字段 | 计算方式 | 来源 |
|---|---|---|
| `phase` | `gameTimeMs` 分段：`opening`(0–60s) / `early`(60–180s) / `mid`(180–360s) / `late`(>360s) | `observe.gameTimeMs` |
| `build_window` | `now` 或 `locked(ms=N)`；由 `agent_state["_build_window_until_ms"]` 与当前 `gameTimeMs` 比较得出 | §4.8 冷却门 |
| `threat` | `none` / `low`（敌在 800px 内）/ `high`（敌在我方基地 500px 内）；`high` 时解除建造冷却 | `observe.visibleEnemies` + 我方 CC 坐标 |
| `base` | 我方 commandCenter 的 `(x,y)` | `observe.ownedUnits` |
| `econ` | `extractors=N factories=N builders_idle=N builders_busy=N credits=C` | `observe.ownedUnits` + `resources.credits` |
| `combat` | `units=N tanks=N enemy_near=N` | `observe.ownedUnits` / `visibleEnemies` |
| `plan` | `agent_state["_plan"]` 里的最新 `expand` 意图（一行摘要） | §4.6 |
| `notes` | `agent_state["_notes"]` 最近 3 条 `note` | §4.6 |
| `unavailable_player_intents` | 常量段（见下） | §4.4 静态块 **I 段** + §4.5.2 |

#### 4.5.2 `unavailable_player_intents`（机器可读、每帧常驻）

```
-- unavailable_player_intents（结构性不可达，禁止尝试；也没有对应工具）
reclaim: no_verified_player_route（菜单 c_2 supported=false / player_route_unverified）
load_into: no_verified_player_route（HTTP 层 targetId 直接 400）
load_up: no_verified_player_route（无菜单条目）
setRally: no_verified_player_route（菜单 c_1 supported=false / player_route_unverified）
cancel: no_verified_player_route（unsupported_player_route）
-- approximation（非原生语义，按此理解）
patrol ≈ attack_move 去点 + attack_move 回原位（追加队列），非原生巡逻
guard ≈ attack_move 到点 + set_attack_mode(defensive) 保位，非原生跟随守卫
```

#### 4.5.3 token 预算与裁剪顺序

| 优先级 | 内容 | 保留策略 |
|---|---|---|
| P0 | header（frame/time/credits/player/epoch） | 恒保留 |
| P0 | `unavailable_player_intents`（~120 tokens） | 恒保留 |
| P0 | 己方单位明细 | 恒保留（当前实现已逐单位输出） |
| P1 | 动态摘要 9 字段 | 恒保留 |
| P1 | 最近 5 条 rejections | 恒保留（`prompt.py:207-214` 已有） |
| P2 | 敌方明细 | 保留前 30（现状 `prompt.py:178`） |
| P2 | metalSpots | 保留前 20（现状 `prompt.py:203`） |
| P3 | `notes` | 最近 3 条 |
| P4 | `plan` | 1 行 |

超预算时按 P4→P3→P2 裁剪，**不允许裁剪 P0/P1**。

### 4.6 Meta 工具落库（修 G6）

| tool | 现状 | 目标 |
|---|---|---|
| `expand` | `strategy.py:120` → `lambda *a, **kw: []`，无落库 | agent.py 拦截 → 写 `agent_state["_plan"] = {target,count,priority,frame}` → 回灌 digest 的 `plan` 字段；描述改为"只登记扩张计划，不直接产生游戏指令；系统会在后续建造决策中参考它" |
| `note` | `strategy.py:121` → `[]` | agent.py 拦截 → 追加 `agent_state["_notes"]`（上限 20 条，digest 显示最近 3 条） |
| `query` | `strategy.py:122` → `[]` | agent.py 拦截 → 查 `agent_state["_knowledge"]`（由 prompt.py 预置的单位/建筑/价格表提供，见 §6.5），答案写入 `agent_state["_notes"]` |

> **为什么放在 agent.py 而不是 strategy.py**：`translate_tool_call` 是纯函数（`strategy.py:83-129`），没有可变状态的入口；`agent_state` 由 agent.py 独占（`agent.py:351-368`）。把 meta 分流放在 agent.py 的 daemon 循环里（`agent.py:244` 附近），可以让 strategy.py 保持纯函数、可单测。

### 4.7 失败降级闭环（修 G5）

```
LLM tool_call
   │
   ├─ meta 工具（expand/note/query）→ agent.py 落库 → 不产生意图（§4.6）
   │
   └─ 动作工具 → strategy.translate_tool_call()
          │
          ├─ ToolValidationError（参数/菜单/冷却门不满足）
          │     → agent.py:257-266 → _append_rejection(cap 5)
          │     → action_id 提取：v1.0.1 加"tool 维度"（见下方 §4.7.1）
          │     → prompt.py:207-214 → 下一轮 digest 的 recent_rejections
          │     → LLM 纠正
          │
          ├─ TranslationError（未知 tool 名 / 未注册动作）★ 现状缺口
          │     → 现状：agent.py:267-272 只 audit，LLM 收不到反馈 → 无限重试
          │     → 目标：同样走 _append_rejection(reason=f"unknown_tool:{name}")
          │       并在 prompt 静态段补一句"工具名必须来自工具列表"
          │
          └─ 产出意图包 {"intent_id","route","intent"(,"deferUntilGameMs")}
                 → agent.py:281-292 **入队**（每 actor deque，不覆盖；§4.8.4）
                 → 主循环 agent.py:636-670 消费（FIFO，全局 seq 序）
                      ├─ 指纹去重 agent.py:646-657（每 actor 多指纹表）
                      ├─ 若带 deferUntilGameMs 且未到期 → 进 _deferred 队列，本帧不提交
                      └─ submit() agent.py:412-432
                            ├─ HTTP 200/202 → pending，2Hz 查询 /v1/requests/{id}
                            │     （agent.py:593-608；证据来源见 §6.2）
                            └─ HTTP 400/401/403/404/409/422
                                  → agent.py:429-431 → _append_rejection
                                  → LLM 下一轮纠正
```

#### 4.7.1 `action_id` 提取：加 tool 维度（v1.0.1 新增，对应 REV-M9）

现状（`agent.py:263-265`）只取 `args.get("action") or args.get("actor") or args.get("builder")`：

| tool | 现状提取结果 | 问题 |
|---|---|---|
| `build` | `args["action"]`（OK） | — |
| `train` | `args["action"]`（OK） | — |
| `upgrade` | `args["actor"]`（OK，但 `actor` = 建筑 id，不是 actionId） | 语义错位 |
| `repair` | **`""`（空串）** | `repair` 用 `subjects` + `target_id`，两者都不是 `action`/`actor`/`builder` → H4 判据 (b)"同一 (tool, action_id) 出现 ≥2 次"退化为"同一 (tool, "") 出现 ≥2 次"，结构性失真 |
| `patrol` / `guard` | **`""`（空串）** | 用 `subjects` + `point` |
| `move` / `attack_move` / `stop` / `set_attack_mode` | **`""`（空串）** | 用 `subjects` |

**v1.0.1 提取规则（按 tool 分派，落到 `agent.py` 的一个纯函数）**：

```python
def _rejection_action_id(tool: str, args: dict) -> str:
    """Extract a stable action identifier for the rejection ring buffer.

    v1.0.1: adds the tool dimension — a missing action_id used to collapse
    repair/patrol/guard/move/... into the same empty-string bucket.
    """
    if tool == "repair":
        return str(args.get("target_id") or (args.get("subjects") or [""])[0])
    if tool in ("patrol", "guard", "move", "attack_move", "stop", "set_attack_mode"):
        subs = args.get("subjects") or []
        return str(subs[0]) if subs else ""
    if tool == "upgrade":
        return str(args.get("action_id") or args.get("actor") or "")
    return str(args.get("action") or args.get("actor") or args.get("builder") or "")
```

**H4 判据 (b) 随之改写**：重复签名 = `(tool, action_id)` 二元组在 5 条环形缓冲中出现 ≥2 次。改造后 `repair` 的签名是 `(repair, <target_id>)`、`patrol/guard` 是 `(patrol, <subject_id>)` —— 两条不同的 `repair` 请求修不同目标时**不再**被误判为"重复签名"。

**rejection reason 词表**（`strategy.py` 抛，agent.py 原样透传）。**v1.0.1 把行号逐条固化**（REV-L2），实施时按行号逐条核对：

| reason | 触发条件 | `strategy.py` 行号（raise 行 / reason 字符串行） | 状态 | prompt 中的纠正语（建议） |
|---|---|---|---|---|
| `missing_point` | 参数缺 point | `:139-140`（move） / `:273-274`（build） | 现存 | 现有 |
| `missing_subjects` | subjects 为空/非 list | `:146-147` | 现存 | 现有 |
| `missing_target_id` | `attack_unit` 缺 target_id | `:184-185` | 现存 | 现有 |
| `missing_action` | 缺 actionId | `:213-214`（build） / `:316-317`（train） | 现存 | 现有 |
| `missing_builder` | 缺 builder id | `:215-216` | 现存 | 现有 |
| `builder_not_in_owned` | builder 不在我方 ownedUnits | `:221-222` | 现存 | 现有 |
| `builder_busy` | builder waypoints>0（正在干活） | `:235-236` | 现存 | 现有 |
| `action_not_in_builder_menu` | actionId 不在 buildable | `:258-259` | 现存 | 现有 |
| `missing_build_type` | 菜单项无 buildType | `:265-266` | 现存 | 现有 |
| `duplicate_build_target` | 8px 内已有 builder 在建 | `:294-295` | 现存 | 现有 |
| `missing_factory` | 缺 factory id | `:318-319` | 现存 | 现有 |
| `factory_not_in_owned` | factory 不在我方 ownedUnits | `:329-330` | 现存 | 现有 |
| `action_not_supported` | 工厂菜单该项 supported=false | `:345-346` | 现存 | 现有 |
| `action_not_in_factory_queue` | 工厂菜单无该 queueUnit | `:358-359` | 现存 | 现有 |
| `invalid_stance` | stance ∉ {aggressive, defensive, hold} | `:382-383` | 现存 | 现有 |
| `no_combat_subject` | 全是建筑/builder（不能持 stance） | `:398-399` | 现存 | 现有 |
| `missing_actor` | **rally 专用**（`strategy.py:417-418`）—— **随 `_translate_rally` 一并删除，v1.0.1 起不再产生** | `:417-418`（待删） | **删除** | — |
| `unknown_tool` | 工具名不在 `TOOLS` | `strategy.py:127`（`raise TranslationError`） | **新增**（现状只 audit，见 §4.7） | "工具名必须来自工具列表" |
| **`build_reeval_cooldown`** | 冷却门未到（§4.8.2） | 新增 | **新增** | "现在不是建造重评窗口（还剩 N ms）；可以做移动/微操，或等待 build_window=now" |
| **`upgrade_not_in_menu`** | 该建筑菜单无 displayType=upgrade 条目 | 新增 | **新增** | "该建筑现在不能升级；菜单里没有 upgrade 项" |
| **`repair_target_not_owned`** | target_id 不在我方 ownedUnits | 新增 | **新增** | "repair 目标必须是我方单位 id" |
| **`patrol_leg_too_short`** | 巡逻点离单位 < `PATROL_LEG_RADIUS` | 新增 | **新增** | "巡逻点离单位太近（<120px），换一个人更远的目标点" |
| **`patrol_subject_not_owned`** | subjects 里的单位不归我方 | 新增 | **新增** | "subjects 里的单位必须在我方 ownedUnits 中" |
| **`target_not_visible`** | `attack_unit` 的 target_id 不在 visibleEnemies | 新增 | **新增** | "目标必须当前可见" |

### 4.8 时间尺度映射（Q3 核心）

#### 4.8.1 映射总表

> **v1.0.1 补注（REV-H6）**：本表"LLM 侧等价表达"列承诺写进 prompt 的 6 条规则，**在 v1.0.0 中 6/6 未落到 §4.4**。v1.0.1 已全部实写入 §4.4 静态块 F/C/E 段，并在 **§4.4.3** 建立"承诺 → 静态块落点"的一一索引（AC1 双向核对的一半）。

| 原版 AI 机制 | 引擎实证 | 原版周期 | LLM 侧等价表达 | 实现位置 |
|---|---|---|---|---|
| 主决策节拍 | `a.java:1013`（`this.aL > 80.0f` → `n(this.aM)`） | 80s（槽位递增 100+k×9 → `a.java:498`） | **每轮 = 一次主决策**；但一轮内限制"1 个宏观决策 + ≤3 个微操"，避免 1.25s 一次全量重算 | prompt §4.4 **H 段**（提示级）+ strategy 每轮 build/train 冷却门（强制级） |
| 单位管理节拍 | `a.java:1026`（`this.aN > 250.0f` → `m(this.aO)`） | 250s（202+k×19 → `a.java:499`） | **微操配额**：每轮最多 1 个主体做 stop/set_attack_mode 微调 | prompt §4.4 **H 段**（提示级） |
| 基地心跳 | `a.java:979`（`this.aP > 25.0f`） | 25s（50+k×2 → `a.java:500`） | **已有**：fallback 每 2s 对 CC 发 stop 保活 | `agent.py:703-714`（保留，不改） |
| 建造重评 | `i.java:1031`（`this.e = 270 + this.Q % 15`）；`i.java:1033`（高强度 190+Q%15）；`i.java:1035-1040`（<0.2 再 +180、<0.08 再 +180） | 270–300s（高强度 190–205s） | **翻译成冷却门**：建造类决策不是每轮都能做；`build_window=now` 才允许 build/train/upgrade | §4.8.2 强制 |
| 资源门槛 | `i.java:1045`（`this.R.a(1300.0)` 等 6 档）与 `i.java:1144`（`this.R.a(1300.0) && this.d >= 1.0f`） | 即时 | **翻译成 prompt 规则**："credits < 1300 且预算不足 → 推迟建造"（§10.2 资源纪律） | prompt §4.4-B |
| 建造评分表 | `i.java:228-332` | 每轮取最高分 | **翻译成静态排序表 + build_window 门**：LLM 在窗口内按 D 段排序挑一个 | prompt §4.4-D + §4.8.2 |
| 集结 17s | `g.java:486`（`this.u > 17000.0f` → `this.a("attacking target")`）；`g.java:480-484`（集结期受伤取消 `this.a("Not staging due to damage")`） | 17s | **翻译成延迟放行**：LLM 传 `staging_ms=17000` → 意图带 `deferUntilGameMs = now + 17000`，由 agent.py 到期提交 | §4.8.3 |
| 目标选择 80/20 | `g.java:517`（`f.a(0,100) < 80` 走位置，否则走单位） | 每次出击 | **翻译成 prompt 规则**："8 成用 attack_move 打位置，2 成用 attack 追具体目标" | prompt **§4.4 F 段**（v1.0.1 已实写，§4.4.3 第 1 行） |
| 兵源上限 12 基地 | `i.java:1098`（`for (int i2 = 0; i2 < 12; ++i2)`） | 并行推进 | prompt 规则："同时推进的基地不超过 12 个" | prompt **§4.4 C 段**（v1.0.1 已实写，§4.4.3 第 2 行） |
| 4 个一批造兵 | `i.java:1152-1168`（`this.a(arrayList, this.R.br, null, 4)`） | 每批 4 | prompt 规则："一次批量最多排 4 个同型单位" | prompt **§4.4 E 段**（v1.0.1 已实写，§4.4.3 第 3 行） |
| 兵种权重全 10 | `d.java:38-40`（`public float c(as) { return 10.0f; }`）+ `d.java:84-107`（按 minPrice 过滤后加权随机） | 每次选择 | prompt 规则："地面兵种等概率；只在你有把握对抗时才选高价兵种" | prompt **§4.4 E 段**（v1.0.1 已实写，§4.4.3 第 4 行） |
| 连通性换兵 | `i.java:1130-1142`（陆路 f3=0.4/f4=0.3/f5=0.2；!bh → 0.1/0.5/0.4；!bi → 0.2/0.1/0.7） | 每次选择 | prompt 规则："打不通的对手不要用陆兵硬啃" | prompt **§4.4 E 段**（v1.0.1 已实写，§4.4.3 第 5 行） |
| 回收 30% 不重选 | `i.java:832`（`f.c(0.0f,1.0f) > 0.3` → continue） | 每次 | **不可达** → 只保留 prompt 的"不要尝试回收" | prompt **§4.4 I 段** |
| 修理距离 <2 | `i.java:862`（`am2.e(y2) < 2`） | 每次 | prompt 规则："只派最近的 builder 去修" + `repair` 工具落地 | prompt **§4.4 C 段**（v1.0.1 已实写，§4.4.3 第 6 行）+ §4.3.2 |

#### 4.8.2 建造冷却门（`build_reeval`）——精确参数

```python
# strategy.py 新增常量（可被 config 覆盖）
BUILD_REEVAL_MIN_MS       = 20_000   # 两次建造类决策之间的最小间隔（游戏毫秒）
BUILD_REEVAL_MAX_MS       = 45_000   # 冷却上限；即使没建造也最多等这么久
BUILD_EMERGENCY_RADIUS    = 500      # 敌单位进入我方基地此半径 → 立即解除冷却
BUILD_FIRST_TARGET_FREE   = True     # 第一座 extractor / 第一座 landFactory 不受冷却限制
BUILD_WINDOW_CHECK_EVERY  = 1        # 每轮检查一次（1.25s 一次，足够）
```

**语义**：
- `agent_state["_build_window_until_ms"]`：上一次**建造类**动作（build / train / upgrade）被**提交成功**的时刻 + `BUILD_REEVAL_MIN_MS`。
- 若 `now_ms < _build_window_until_ms` 且**不处于紧急状态** → `build` / `train` / `upgrade` 一律抛 `ToolValidationError(tool, "build_reeval_cooldown", f"wait={until-now}ms")`。
- 紧急解除：任一 `visibleEnemies` 到我方任一建筑（CC/工厂/矿）距离 < `BUILD_EMERGENCY_RADIUS` → 立即允许。
- 窗口自动到期：`agent.py` 主循环每帧检查 `now_ms >= _build_window_until_ms` → digest 的 `build_window` 变成 `now`。
- **首次建造豁免**：`BUILD_FIRST_TARGET_FREE` = 我方还没有任何 metalExtractor 或 landFactory 时不拦（对应 §10.3 "第一个 builder 立刻开矿"）。

**为什么不是 270s**：原版 270–300s 是"重评**造什么**"的周期，不等于"270 秒不能造"。LLM 单局 600s 内只有 2–3 个原版周期，若照搬会导致整局只造 2 座建筑，无法通过 AC5（开局 extractor ≤30s + 工厂 ≤60s + 首批兵 ≤90s）。折中取 20s（≥ 8 场上限：一次建造本身就要 15–30s），并用 `build_window` 把"窗口"显式暴露给 LLM，使"不每轮都造"成为 LLM 可感知的约束而非盲猜。

#### 4.8.3 集结延迟放行（`staging_ms`）——精确参数

```python
# strategy.py / config.py
STAGING_DEFAULT_MS   = 17_000     # 原版 g.java:486 的 17000
STAGING_MAX_MS       = 120_000
STAGING_MIN_MS       = 0          # 0 = 立即提交（防御/骚扰用）
```

**实现**：
- LLM 调 `attack_move(subjects, point, staging_ms=17000)`。
- `strategy._translate_attack_move` 返回 **1 个意图包**（不是 2 个），延迟信息在**包顶层**：
  ```python
  {"intent_id": "<信封级唯一 id>",         # v1.0.1 新增，见 §4.8.4
   "route": "commands",
   "intent": {"subjects": [...], "kind": "attack_move",
              "queuePolicy": "replace", "point": {...}},
   "deferUntilGameMs": game_ms + staging_ms}
  ```
  其中 `game_ms` 取 `observation["gameTimeMs"]`。
  > **v1.0.1 文案更正（REV-L1）**：v1.0.0 写"返回 **2 个意图包**（不是 1 个）"，但其自身示例给的却是 **1 个 intent + 顶层 `deferUntilGameMs`**。**以示例为准**：延迟放行只产生 **1 条**意图；`patrol`/`guard` 这类"一条 tool_call → 多条意图"的场景**只发生在降级层**（§4.8.4），`staging_ms` 不参与。
- `agent.py` 主循环消费时：`now_ms < deferUntilGameMs` → 存入 `_deferred_intents`（key = `intent_id`），本帧不提交；每帧到期则提交并从队列移除。
- **指纹计算必须包含 `deferUntilGameMs`**（`agent.py:646-651` 当前只哈希 route+intent）→ 改为哈希 `{route, intent, deferUntilGameMs}`，否则同一 attack_move 在不同放行时刻会被误去重。
- `deferUntilGameMs` 只对 `commands` route 生效；`actions` route（train/upgrade）不延迟（生产队列本身就有排队语义）。

#### 4.8.4 降级层（patrol / guard）+ **意图队列重设计**（v1.0.1 核心，对应 REV-H1）

##### 4.8.4.1 问题：多意图坍缩（REV-H1）

现状代码路径（`_srv_cache2/b11_agent__agent.py`）：

```python
# :281-292  投递（★ 覆盖写）
for sdk_intent in intents:
    route = sdk_intent["route"]; intent_body = sdk_intent["intent"]
    if route == "actions":
        actor_key = intent_body.get("actorId", f"unknown-{uuid...}")
    else:
        subs = intent_body.get("subjects", [])
        actor_key = subs[0] if subs else f"unknown-{uuid...}"     # ← 同 subject = 同 key
    with pending_intents_lock:
        pending_intents[actor_key] = sdk_intent                    # ← ★ 覆盖：后者胜出

# :375  结构
pending_intents: dict[str, dict] = {}                             # ← 每 actor 只有 1 条

# :639-642  消费
to_consume = dict(pending_intents); pending_intents.clear()
```

**后果（可机械复现）**：
- `patrol` 的 2 条意图（去点 / 回原位）`subjects` **相同** → `actor_key` 相同 → **第 2 条覆盖第 1 条** → 只剩"回原位"。而"回原位"的目标点 = 单位当前坐标 → **零位移** → §6.4 第 10 行的"位置变化"证据**不可达**。
- `guard` 的 2 条意图（`attack_move` / `set_attack_mode`）`subjects` 相同 → 同样互相覆盖 → 只剩 `set_attack_mode` → **无位移** → §6.4 第 11 行不可达。
- 即使不覆盖，`:652-662` 的 `active_intents[actor_key]` 也只存 **1 个指纹** → 第 2 条意图的指纹永远对不上 → 被当成"重复"跳过。
- v1.0.0 §4.8.4 写的"两个意图包**顺序提交**（先 move 后 stance），主循环按 `pending_intents` 的插入顺序消费"**在现有实现下不成立**（dict 覆盖 + `clear()`）。

##### 4.8.4.2 v1.0.1 设计：每意图唯一 id + 每 actor 有序队列 + 全局 FIFO

**四个结构性改动**（全部落在 `agent.py`，不改 SDK / Java）：

| # | 改动 | 位置 | 说明 |
|---|---|---|---|
| Q1 | **信封级 `intent_id`** | `agent.py` 投递处 | 每条意图有**全局唯一** id（`<actor_key>#<seq:06d>`）。**`intent_id` 放在信封层，绝不放进 `intent`**——`intent` 的键必须严格匹配宿主白名单（`NativeAgentProtocol.java:26` 共 10 键），多一个键就是 400 `invalid_parameters`。 |
| Q2 | **每 actor 有序队列** | `agent.py:375` | `pending_intents: dict[str, deque[dict]]`；投递 = `append`，**永不覆盖**。 |
| Q3 | **全局 FIFO 消费** | `agent.py:636-662` | 消费时把各 actor 队列**按全局 `seq` 归并**后依次提交 → "按插入顺序消费"这句话这次才成立。 |
| Q4 | **每 actor 多指纹 TTL 表** | `agent.py:379` | `active_intents: dict[str, dict[str, float]]`（actor → {指纹: 最后提交墙钟}），一个 actor 可同时持有多个活跃指纹。 |

**常量（`config.py`，可环境变量覆盖）**：

```python
PENDING_QUEUE_MAX_PER_ACTOR = 8      # 每 actor 队列上限；超出丢最老的一条
MAX_SUBMITS_PER_TICK        = 16      # 单个主循环 tick 最多提交的意图数（防请求风暴，REV-R9）
INTENT_TTL_WALL_SEC         = 90      # 既有常量，不变（config.py:79）
```

**数据结构与伪代码**：

```python
# ---------- agent.py 状态区（替换 :373-379） ----------
from collections import defaultdict, deque

# actor_key -> deque[ intent_record ]（FIFO；投递永不覆盖）
pending_intents: dict[str, deque] = defaultdict(deque)
pending_intents_lock = threading.Lock()

# 全局递增序号（跨 actor 的投递顺序）
_intent_seq = itertools.count(1)

# actor_key -> { semantic_fp: last_submit_wall_ts }（每 actor 多指纹）
active_intents: dict[str, dict[str, float]] = {}


def _intent_actor_key(route: str, intent_body: dict) -> str:
    """Stable per-actor bucket key. Never used to *identify* an intent —
    it only groups the queue; uniqueness comes from intent_id."""
    if route == "actions":
        return str(intent_body.get("actorId") or f"unknown-{uuid.uuid4().hex[:6]}")
    subs = intent_body.get("subjects") or []
    return str(subs[0]) if subs else f"unknown-{uuid.uuid4().hex[:6]}"


def _semantic_fp(route: str, intent_body: dict, defer_ms: int | None) -> str:
    """Semantic fingerprint for cross-round dedup. NOTE: the unique
    intent_id is deliberately NOT part of it — otherwise every re-deposit
    would look new and the dedup protection would be lost."""
    return hashlib.sha256(
        json.dumps({"route": route, "intent": intent_body,
                    "deferUntilGameMs": defer_ms},
                   sort_keys=True, ensure_ascii=False).encode("utf-8")
    ).hexdigest()


def _deposit_intent(sdk_intent: dict, frame: int) -> str:
    """Queue one intent. NEVER overwrites an existing one (REV-H1)."""
    route = sdk_intent["route"]
    body = sdk_intent["intent"]
    defer_ms = sdk_intent.get("deferUntilGameMs")
    actor_key = _intent_actor_key(route, body)
    seq = next(_intent_seq)
    record = {
        "intent_id": f"{actor_key}#{seq:06d}",   # Q1: 信封级唯一 id
        "seq": seq,                              # Q3: 全局 FIFO 序
        "actor_key": actor_key,
        "route": route,
        "intent": body,
        "deferUntilGameMs": defer_ms,
        "semantic_fp": _semantic_fp(route, body, defer_ms),
        "deposited_wall": time.time(),
        "deposited_frame": frame,
    }
    with pending_intents_lock:
        q = pending_intents[actor_key]
        q.append(record)                        # ← 追加，不是覆盖
        while len(q) > config.PENDING_QUEUE_MAX_PER_ACTOR:
            dropped = q.popleft()
            audit({"note": "llm_intent_queue_overflow_dropped",
                   "intent_id": dropped["intent_id"], "frame": frame})
    return record["intent_id"]


def _drain_pending_intents(frame: int) -> list[dict]:
    """Pop queued intents in GLOBAL deposit order (seq ascending)."""
    with pending_intents_lock:
        batch = []
        for actor_key in list(pending_intents.keys()):
            q = pending_intents[actor_key]
            while q:
                batch.append(q.popleft())
            if not q:
                del pending_intents[actor_key]
    batch.sort(key=lambda r: r["seq"])            # Q3: 全局 FIFO
    if len(batch) > config.MAX_SUBMITS_PER_TICK:
        # 超限：剩余部分保留，下一 tick 继续。
        # ★ 逆序 appendleft：batch 是 seq 升序，逆序插入才能让 deque 仍保持升序（FIFO 不破）
        with pending_intents_lock:
            for rec in reversed(batch[config.MAX_SUBMITS_PER_TICK:]):
                pending_intents[rec["actor_key"]].appendleft(rec)
        batch = batch[:config.MAX_SUBMITS_PER_TICK]
    return batch
```

**消费循环（替换 `agent.py:636-670`）**：

```python
action_submitted = False
now_wall = time.time()
batch = _drain_pending_intents(frame)
for rec in batch:
    # 延迟放行：未到点不提交，但**保持在队列外**（转存 _deferred_intents）
    if rec["deferUntilGameMs"] is not None and game_ms < rec["deferUntilGameMs"]:
        _deferred_intents[rec["intent_id"]] = rec
        continue

    # 去重：同一 actor 的同一语义指纹在 TTL 内已提交过 → 跳过（刷新 TTL）
    fp = rec["semantic_fp"]
    actor_fp_map = active_intents.setdefault(rec["actor_key"], {})
    if fp in actor_fp_map:                                  # Q4: 每 actor 多指纹
        actor_fp_map[fp] = now_wall
        counts["dedupSkipped"] = counts.get("dedupSkipped", 0) + 1
        audit({"note": "llm_intent_dedup_skip", "actor": rec["actor_key"],
               "intent_id": rec["intent_id"], "frame": frame})
        continue

    rid, reply = submit(rec["route"], rec["intent"])
    action_submitted = True
    counts["llmConsumed"] += 1
    actor_fp_map[fp] = now_wall
    audit({"note": "llm_intent_submitted", "intent_id": rec["intent_id"],
           "actor": rec["actor_key"], "route": rec["route"],
           "kind": rec["intent"].get("kind", "?"), "request_id": rid, "frame": frame})

if batch:
    audit({"note": "llm_intents_consumed", "count": len(batch),
           "actors": [r["actor_key"] for r in batch][:10],
           "intent_ids": [r["intent_id"] for r in batch][:10],
           "frame": frame})
```

> **`llm_intents_consumed.count` 语义（v1.0.1 定死）**：= **本 tick 被消费（取出并处理）的意图条数**，包含被去重跳过与被转入 `_deferred_intents` 的条目；真正"提交成功"的条数另由 `counts["llmConsumed"]` 与 `llm_intent_submitted` note 记录。审查要求的断言"patrol 的 2 条 intent 都被 submit、两个不同 `requestId`"因此**不依赖** `llm_intents_consumed.count` 的口径，而是直接看 `llm_intent_submitted` note 的条数与 `request_id` 唯一性（见 §4.8.4.4）。

**协议安全性复核（Q1 的关键约束）**：
- `intent_id` **只在信封层**（`sdk_intent` 的顶层），`client.prepare(route, dict(intent, requestId=..., worldEpoch=...))` 收到的 `intent` 仍只含 10 键白名单内的字段 → **不会**触发 `invalid_parameters`。
- `requestId` 仍由 `submit()` 生成（`agent.py:414`：`sdk-p{playerId}-{nonce}-{submitted:05}`）→ **每条被提交的意图天然拿到不同 requestId**（这正是 REV-H1 断言所要求的"两个不同 requestId"）。

##### 4.8.4.3 降级层实现（`patrol` / `guard`）——**用真实 helper，不臆造函数**（REV-M5）

> **v1.0.0 的伪代码不可执行**：`_filter_mobile_combat` / `_clamped_point` / `_dist` 在 `strategy.py` 中 **0 命中**；真实 helper 是 `point()`（`:54`）、`owned()`（`:62`）、`valid()`（`:70`）、`_extract_point()`（`:136`）、`_require_subjects()`（`:144`）。v1.0.1 的伪代码**只用这些真实函数 + 显式类型判定**，可直接离线单测执行。

```python
# strategy.py 新增常量
PATROL_LEG_RADIUS = 120        # 去程点与单位的最小水平距离；小于此值视为原地巡逻
PATROL_MAX_LEGS   = 2          # 一次 patrol 最多 2 段（去 + 回）
GUARD_STANCE      = "defensive" # 合法值来自 tools.py:140 的 enum

# strategy.py 新增：显式"结构类型"判定（v1.0.1 关键修正）
# 现状 set_attack_mode 的过滤是"子串包含"判断（strategy.py:390-391）：
#   _structure_marks = ("commandCenter","Factory","extractor","turret","wall","Antinuke","nuke","Fabricator")
# 子串语义实测**漏网**：metalExtractor / refinery / builder / bunker 都不含上述子串
#   → 会被当作"可持姿态的移动战斗单位"下发 stance → 引擎 400 native_command_precondition
#     （_server_HANDOFF…:433）
STRUCTURE_TYPES = frozenset({
    "commandCenter", "landFactory", "airFactory", "seaFactory",
    "experimentalLandFactory", "metalExtractor", "refinery", "turret",
    "antiAirTurret", "laserDefence", "wall", "bunker", "fabricator",
    "repairbay", "AntiNukeLauncher", "NukeLauncher", "supportDepot",
})


def _is_structure(unit_type: str) -> bool:
    """Exact type-set judgement (v1.0.1). Substring matching is NOT used:
    it misses metalExtractor/refinery/builder/bunker and causes engine 400s."""
    t = str(unit_type or "")
    return t in STRUCTURE_TYPES or t.lower() in {s.lower() for s in STRUCTURE_TYPES}


def _mobile_combat_subjects(subjects, observation):
    """Keep only mobile combat units (structures AND builders are excluded:
    builders cannot hold a stance -> engine 400 native_command_precondition)."""
    ours = {u["id"]: u for u in owned(observation, observation.get("playerId", ""))}
    keep = []
    for sid in subjects:
        u = ours.get(sid)
        if u is None:
            continue
        t = str(u.get("type", ""))
        if _is_structure(t):
            continue
        if t == "builder":          # builder 不可持 stance、不可 attack_move 巡逻
            continue
        keep.append(sid)
    return keep


def _dist(a: dict, b: dict) -> float:
    """Euclidean distance between two {x,y} points. (v1.0.1: 本函数在
    strategy.py 中【不存在】,由本次新增;v1.0.0 的伪代码引用了一个不存在的同名函数)"""
    return ((float(a["x"]) - float(b["x"])) ** 2 + (float(a["y"]) - float(b["y"])) ** 2) ** 0.5


def _translate_patrol(args, menus, observation, world_map, world_epoch, state=None):
    subjects = _require_subjects(args, "patrol")
    home = _extract_point(args, world_map)          # ← 真实 helper，自动夹到地图内
    ours = {u["id"]: u for u in owned(observation, observation.get("playerId", ""))}
    out = []
    for sid in subjects:
        u = ours.get(sid)
        if u is None:
            raise ToolValidationError("patrol", "patrol_subject_not_owned",
                                      f"subjects={subjects}")
        cur = point(float(u.get("x", 0)), float(u.get("y", 0)), world_map)
        d = _dist(cur, home)
        if d < PATROL_LEG_RADIUS:
            # 目标点离得太近 → 没有可观测的位移，不下发（否则 H3/§6.4 无法取证）
            raise ToolValidationError(
                "patrol", "patrol_leg_too_short",
                f"subject={sid} dist={d:.0f}px < {PATROL_LEG_RADIUS}px "
                f"— pick a patrol point at least {PATROL_LEG_RADIUS}px away")
        out.append({"route": "commands",
                    "intent": {"subjects": [sid], "kind": "attack_move",
                               "queuePolicy": "append", "point": home}})
        out.append({"route": "commands",
                    "intent": {"subjects": [sid], "kind": "attack_move",
                               "queuePolicy": "append", "point": cur}})
    return out
```

> **返回值契约（v1.0.1 定死）**：`translate_tool_call` 返回的 list **元素个数 = 意图条数**。`patrol(subjects=[a])` → **2 条**；`patrol(subjects=[a,b])` → **4 条**（每 subject 一去一回）。这些条目带**相同 `subjects`**，但 `agent.py` 投递时会被分配**不同的 `intent_id`** 并进入**同一 actor 的同一条队列**（不会互相覆盖）。
> **注意**：`_translate_patrol` 返回的 list 元素**不含** `intent_id` —— `intent_id` 由 `agent.py` 的 `_deposit_intent()` 统一分配（信封层），translator 保持纯函数（不依赖 agent 状态）。

**为什么这样选形（Q2 裁决）**：
- `attack_move` 的 `queuePolicy` 支持 `append`（`capabilities-0.2.0.json:71-74`；`PROTOCOL.md:74` 说明 append 用 `packet.e` 稳定追加、h=false，不开放 GUI 的 h=true 近点合并特例）。
- **单程往返**而不是多点循环：SDK 无 waypoints 数组（`NativeAgentProtocol.java:26`），多点循环只能靠 LLM 周期性重发；往返 2 段是"一次 tool_call 就能看到完整位移"的最小可观测形态，最利于 H3 取证。
- 回程点用**单位当前坐标**而不是 `home`：这样"回"是回到出发位置，符合玩家直觉，且不依赖地图记忆。
- `PATROL_LEG_RADIUS=120` 的作用：防止 LLM 在原地发 patrol（无位移 → 无法取证 → H3 判据失败），并让 LLM 学会选一个足够远的点。

**guard 降级伪代码**：

```python
def _translate_guard(args, menus, observation, world_map, world_epoch, state=None):
    subjects = _require_subjects(args, "guard")
    home = _extract_point(args, world_map)
    combat = _mobile_combat_subjects(subjects, observation)   # 显式类型判定
    if not combat:
        raise ToolValidationError("guard", "no_combat_subject",
                                  f"subjects={subjects} — buildings/builders cannot guard")
    return [
        {"route": "commands",
         "intent": {"subjects": combat, "kind": "attack_move",
                    "queuePolicy": "replace", "point": home}},
        {"route": "commands",
         "intent": {"subjects": combat, "kind": "set_attack_mode",
                    "stance": GUARD_STANCE, "queuePolicy": "replace"}},
    ]
```

**为什么这样选形（Q2 裁决）**：
- `attack_move` 的 `queuePolicy` 支持 `append`（`capabilities-0.2.0.json:71-74`；`PROTOCOL.md:74` 说明 append 用 `packet.e` 稳定追加、h=false，不开放 GUI 的 h=true 近点合并特例）。
- **单程往返**而不是多点循环：SDK 无 waypoints 数组（`NativeAgentProtocol.java:26`），多点循环只能靠 LLM 周期性重发；往返 2 段是"一次 tool_call 就能看到完整位移"的最小可观测形态，最利于 H3 取证。
- 回程点用**单位当前坐标**而不是 `home`：这样"回"是回到出发位置，符合玩家直觉，且不依赖地图记忆。
- `PATROL_LEG_RADIUS=120` 的作用：防止 LLM 在原地发 patrol（无位移 → 无法取证 → H3 判据失败），并让 LLM 学会选一个足够远的点。
- `set_attack_mode` 的 `queuePolicy` **必须 replace**（`NativeAgentProtocol.java:35`；`capabilities-0.2.0.json:40-42`；`PROTOCOL.md:26`）。
- 两个意图包**顺序提交**（先 move 后 stance）—— 靠 §4.8.4.2 的全局 `seq` FIFO 保证（**不再**依赖 dict 插入顺序）。
- **建筑不可守**：v1.0.1 改用**显式类型集合** `STRUCTURE_TYPES` + 排除 `builder`（v1.0.0 复用 `strategy.py:390-402` 的子串过滤会漏掉 `metalExtractor`/`refinery`/`builder`/`bunker`，对 extractor/builder 下发 stance 必被引擎 400）。

##### 4.8.4.4 离线断言（**不跑游戏**就能判 REV-H1 成立，§12.1 L1 层）

> **位置**：断言脚本放在**本地** `g:\rwrts\re_workspace\`（只读加载服务器 `strategy.py`/`agent.py` 的副本），**不进入 `b11_agent/`**（避免超出 6 文件范围；REV-I4 要求实施报告明示）。
> **目的**：REV-H1 的重测标准（"patrol 与 guard 各 2 条 intent 均被 submit、两个不同 requestId"）**在开跑前就能判定**，不再压在唯一一局上（对应审查 residual_risk #1）。

```python
# 离线断言（伪代码；用假 observation / 假 submit，不连服务器、不跑游戏）
def test_patrol_two_intents_both_submitted():
    intents = strategy.translate_tool_call("patrol", {"subjects": ["317"], "point": {"x": 1200, "y": 900}},
                                           menus={}, observation=FAKE_OBS, world_map=FAKE_MAP)
    assert len(intents) == 2, len(intents)          # 去点 + 回原位
    assert intents[0]["intent"]["point"] != intents[1]["intent"]["point"]

    submitted = []
    agent._deposit_intent(intents[0], frame=1)
    agent._deposit_intent(intents[1], frame=1)
    batch = agent._drain_pending_intents(frame=1)
    assert len(batch) == 2, len(batch)              # ★ 队列不坍缩（v1.0.0 此处为 1）
    for rec in batch:
        rid, reply = fake_submit(rec["route"], rec["intent"])
        submitted.append(rid)
    assert len(submitted) == 2
    assert len(set(submitted)) == 2                  # ★ 两个不同 requestId
    assert submitted[0] != submitted[1]


def test_guard_two_intents_both_submitted():
    intents = strategy.translate_tool_call("guard", {"subjects": ["318"], "point": {"x": 900, "y": 800}},
                                           menus={}, observation=FAKE_OBS, world_map=FAKE_MAP)
    assert len(intents) == 2
    assert intents[0]["intent"]["kind"] == "attack_move"
    assert intents[1]["intent"]["kind"] == "set_attack_mode"
    # 同上：2 条都进队列、都被 submit、requestId 互不相同


def test_regression_old_behaviour_must_fail():
    """回归保护：把投递换成 v1.0.0 的 dict 覆盖写，本断言必须失败。"""
    # pending_intents[actor_key] = sdk_intent   → 第二条覆盖第一条
    # → len(batch) == 1 → test_patrol_two_intents_both_submitted() 失败
```

**判定标准**：以上 3 条断言**全绿** → REV-H1 成立、H3/§6.4 第 10/11 行可达 → 允许开跑；任一红 → **不允许开跑**（§12.1 的"L0/L1/L2 全绿才开跑"规则）。

**必须在 prompt 中标注 approximation**（C12）：§4.4 静态块 **I 段**已写明"patrol 近似 = …；guard 近似 = …"。同时两个 tool 的 `description` 里也各带一句 `APPROXIMATION ...`（§4.3.2）。

---

## 5. 模块职责

| 模块 | 职责 | 负责人 | 本任务改动 |
|---|---|---|---|
| `b11_agent/tools.py` | OpenAI function-call schema 定义（tool 清单与参数契约） | 工程师 | **改**：增 `repair`/`upgrade`/`patrol`/`guard`；改 `attack_move`（+`staging_ms`）；删 `rally_tool`；修 `expand` 描述；**`TOOLS` 由 10 → 14**（REV-H2） |
| `b11_agent/strategy.py` | tool_call → SDK 意图包的翻译层（校验 + 降级 + 意图包扩展） | 工程师 | **改**：新增 4 个 translator（`repair`/`upgrade`/`patrol`/`guard`）；新增 `build_reeval` 冷却门；`attack_move` 支持 `staging_ms` + 返回 `deferUntilGameMs`；**新增显式结构类型判定 `STRUCTURE_TYPES` / `_is_structure` / `_mobile_combat_subjects` / `_dist`**（REV-M5）；删 `_translate_rally`；`translate_tool_call` 增加可选 `state` 参数 |
| `b11_agent/prompt.py` | system prompt（静态规则段）+ 每帧 context（动态摘要段） | 工程师 | **改**：`SYSTEM_PROMPT` **整体替换**为 §4.4 静态块（3354 字符 ≈ 1328 token，REV-H5）；动态段新增 9 字段 + `unavailable_player_intents`；新增 `_KNOWLEDGE` 查表（供 `query`）；静态块须逐条满足 §4.4.2 / §4.4.3 的双向索引（REV-H6） |
| `b11_agent/agent.py` | 进程骨架、daemon、意图消费、提交、证据采集、日志 | 工程师 | **改**：**意图队列重设计**（Q1 信封级 `intent_id` / Q2 每 actor `deque` / Q3 全局 `seq` FIFO / Q4 每 actor 多指纹 TTL，§4.8.4.2，REV-H1）；meta 工具分流落库；`TranslationError` 接进 rejection 闭环；`action_id` 提取加 tool 维度（§4.7.1，REV-M9）；延迟放行队列 `_deferred_intents`（key 改 `intent_id`）；建造冷却门状态维护；逐动作证据写入 `evidence.jsonl`；指纹含 `deferUntilGameMs`；**不得改动 `agent.py:593-608`（2Hz pending 轮询）与 `agent.py:610-620`（2s 菜单缓存）**（R9） |
| `b11_agent/config.py` | 环境变量可覆盖的常量 | 工程师 | **改**：新增 `BUILD_REEVAL_MIN_MS` / `BUILD_REEVAL_MAX_MS` / `BUILD_EMERGENCY_RADIUS` / `STAGING_DEFAULT_MS` / `STAGING_MAX_MS` / `EVIDENCE_MAX_BYTES` / `PROMPT_STATIC_MAX_TOKENS` 等 |
| `b11_agent/config.py` | 环境变量可覆盖的常量 | 工程师 | **改**：新增 `BUILD_REEVAL_MIN_MS` / `BUILD_REEVAL_MAX_MS` / `BUILD_EMERGENCY_RADIUS` / `BUILD_FIRST_TARGET_FREE` / `STAGING_DEFAULT_MS` / `STAGING_MAX_MS` / `PATROL_LEG_RADIUS` / `PENDING_QUEUE_MAX_PER_ACTOR` / `MAX_SUBMITS_PER_TICK` / `EVIDENCE_MAX_BYTES` / `PROMPT_STATIC_MAX_TOKENS` |
| `b11_agent/llm_client.py` | DeepSeek function-calling HTTP 封装 | 工程师 | **允许改动（可选，REV-L5 口径澄清）**：现有 `call(messages, tools, user_id, timeout)`（`llm_client.py:59-64`）**已满足**本任务需要（`tools` + `tool_choice=auto`，`:87-98`）。**当前无 `max_tokens` 参数**（`:87-92` 的 payload 只含 model/messages/tools/tool_choice/thinking/user_id）——若实施中需要限制输出长度，**允许**在本文件追加一个可选 `max_tokens` 参数（向后兼容，默认 None）；**非必需项**，不作为任何 AC 判据 |
| SDK `agent-sdk/client.py` | 协议客户端（只读黑盒） | — | **不改**（C6；`agent.py:20-21` 的 "client.py never modified" 约束） |
| 宿主 Java（`NativeAgentProtocol` 等） | 协议校验与投影（只读） | — | **不改**（scope_out） |
| runner（`b09_game.py` / `b09_competition.py`） | 赛程编排与证据封存（只读） | — | **不改**（本任务只跑 1 局单 attempt，不需要 BO6 编排） |

---

## 6. 接口与数据契约

### 6.1 `translate_tool_call` 签名变更（唯一破坏性签名变更，向后兼容）

```python
def translate_tool_call(
    name: str,
    args: dict[str, Any],
    menus: dict[str, list[dict[str, Any]]],
    observation: dict[str, Any],
    world_map: dict[str, Any],
    world_epoch: str | None = None,
    state: dict[str, Any] | None = None,   # 新增：只读快照（agent_state）
) -> list[dict[str, Any]]:
    """→ [{"route": "commands"|"actions", "intent": {...},
           "deferUntilGameMs": int|None}]   # deferUntilGameMs 可选，仅 commands route

    ★ v1.0.1：translator 返回的 list **元素个数 = 意图条数**。
      `patrol(subjects=[a])` → 2 条；`patrol(subjects=[a,b])` → 4 条；`guard` → 2 条。
      translator **不生成** `intent_id`（保持纯函数），`intent_id` 由 agent.py 投递时分配（§4.8.4.2）。
    """
```

- `state` 缺省为 `None` 时所有新门控退化为"不启用"（保持旧调用点可用）。
- **唯一调用点**是 `agent.py:249-256`（已核实 `translate_strategy` 是另一条 legacy 路径，`strategy.py:497-572`，不受影响）。

### 6.2 意图包契约（v1.0.1：新增信封级 `intent_id`）

| 字段 | 层级 | 类型 | 约束 |
|---|---|---|---|
| `intent_id` | **信封层** | str | **v1.0.1 新增**。全局唯一，格式 `<actor_key>#<seq:06d>`。**由 `agent.py` 分配，不由 translator 生成**；**绝不能放进 `intent`**（否则 400 `invalid_parameters`）。用于：队列 FIFO 排序、证据逐条对账、`_deferred_intents` 键 |
| `route` | 信封层 | `"commands"` \| `"actions"` | `client.prepare` 只接受这两个（`client.py:104-105`） |
| `intent` | 信封层 | dict | 键必须落在 `NativeAgentProtocol.java:26` 的 **10 键**白名单内（`requestId, worldEpoch, subjects, kind, queuePolicy, point, targetId, buildType, tech, stance`）；`actions` route 的键集是 `:21` 的 **7 键**白名单（`requestId, worldEpoch, actorId, actionId, point, targetId, cancel`）。**v1.0.1 更正**：v1.0.0 写 11 / 8，实为 10 / 7（REV-M2） |
| `deferUntilGameMs` | 信封层 | int \| 缺省 | 仅 `commands` route；游戏毫秒时钟（`observe.gameTimeMs`）；缺省 = 立即提交 |
| `seq` | **agent 内部** | int | 全局投递序号（`itertools.count`），**不进入 SDK 请求**（仅用于 §4.8.4.2 的全局 FIFO 归并与审计） |

**kind ↔ 必填字段矩阵**（`NativeAgentProtocol.java:34` 强校验，违反即 400 `invalid_parameters`）：

| kind | point | targetId | buildType | stance | 允许的 queuePolicy |
|---|---|---|---|---|---|
| move | ✔ | ✘ | ✘ | ✘ | replace / append |
| stop | ✘ | ✘ | ✘ | ✘ | **replace only**（`:35`） |
| build | ✔ | ✘ | ✔ | ✘ | replace / append |
| repair | ✘ | ✔ | ✘ | ✘ | replace / append |
| set_attack_mode | ✘ | ✘ | ✘ | ✔ | **replace only**（`:35`） |
| attack | ✘ | ✔ | ✘ | ✘ | replace / append |
| attack_move | ✔ | ✘ | ✘ | ✘ | replace / append |

> 注意 `build` 允许带 `tech`（1..127，`NativeAgentProtocol.java:33`），但**只有 build 能带 tech**（`:36`）。

### 6.3 降级映射表（AC2 交付物，**17 行 = 9 原生 + 2 近似 + 5 不可达 + 1 meta**）

| 玩家意图 | SDK 0.2.0 落地方式 | 类别 | 本次实现的 tool | 证据 |
|---|---|---|---|---|
| 移动 | `kind=move` | 原生 | `move` | `NativeAgentProtocol.java:30` |
| 攻击移动 | `kind=attack_move` | 原生 | `attack_move` | `:30`；`capabilities:67-88` |
| 攻击 | `kind=attack` + targetId | 原生 | `attack_unit` | `:30,34`；`PROTOCOL.md:63` |
| 停止 | `kind=stop` | 原生 | `stop` | `:30,35` |
| 攻击姿态 | `kind=set_attack_mode` + stance | 原生 | `set_attack_mode` | `:30,34,35`；`capabilities:37-43` |
| 建造 | `kind=build` + buildType + point | 原生 | `build` | `:30,34`；`PROTOCOL.md:26` |
| 维修 | `kind=repair` + targetId | 原生 | **`repair`（新增）** | `:30,34`；`capabilities:29-36` |
| 生产 | `/v1/actions` actionId=`u_*`（popupQueue） | 原生 | `train` | `NativePlayerProjection.java:56`；实测 `u_builder/u_scout/u_c_tank/u_hoverTank/u_c_artillery` |
| 升级 | `/v1/actions` actionId=`110`（popupQueue, displayType=upgrade, cost 2000） | 原生 | **`upgrade`（新增）** | 实测 1975 次；`NativePlayerProjection.java:56` |
| **巡逻** | **无原生通道** → 近似：attack_move(去点) + attack_move(回原位)，append | **近似** | **`patrol`（新增）** | `NativeAgentProtocol.java:30`（kind 白名单无 patrol）；`capabilities:98-105` notClaimed |
| **守卫** | **无原生通道** → 近似：attack_move(到点) + set_attack_mode(defensive) | **近似** | **`guard`（新增）** | 同上 |
| **回收** | 菜单 `c_2`/`reclaimTarget` 存在但 supported=false → 不可达 | **不可达** | 无 tool，进 `unavailable_player_intents` | 实测 1076 次全部 `player_route_unverified`；`NativePlayerProjection.java:56,61` |
| **装入运输器** | 需非空 targetId → HTTP 层结构性不可达 | **不可达** | 无 tool | `NativeAgentProtocol.java:22`；`client.py:111-112` |
| **卸下** | 无菜单条目 | **不可达** | 无 tool | 实测 menu actionType 仅 4 种 |
| 集结点 | 菜单 `c_1`/`setRally` supported=false | **不可达** | **移除 tool**，进 `unavailable_player_intents` | 实测 1604 次全部 false；`_server_HANDOFF…:428` |
| 取消生产 | `unsupported_player_route` | **不可达** | 无 tool，进 unavailable | `_server_HANDOFF…:408` |
| 无语义标注 | 无游戏效果 | meta | `note` / `query` / `expand` | `strategy.py:120-122` |

### 6.4 逐动作证据契约（AC3 交付物，**v1.0.1 按可观测性分型**）

> **为什么必须分型（REV-H3 / REV-H4）**：SDK 0.2.0 **不提供**通用攻击/击杀完成评估器（`PROTOCOL.md:72`；`capabilities-0.2.0.json:58`、`:81`：`completionEvaluator=not_provided_for_damage_kill_or_general_military_completion`；`:98-104` 的 `notClaimed` 明确含 "request-specific military damage/death completion"）；`waypoints` **无稳定 requestId/taskToken**（`PROTOCOL.md:80`）；HTTP 404 = `unit_unavailable`（`PROTOCOL.md:52`），**不是**归因信号；unit 投影**没有 stance 字段**（`NativePlayerProjection.java:23-34`）。因此：
> - **请求级**伤害/死亡归因（"这条 attack 让目标掉了 25 HP"）**超出 SDK 边界 → 禁止**；
> - **不可观测动作**（`set_attack_mode`）**结构性**无法给出 events/state-samples 佐证 → AC3 必须**显式豁免**，否则验收不可判定。
>
> **v1.0.1 的三条硬规则**：
> 1. 每个动作至少给出 **1 条可判定证据**（`verdict` 非空、字段可复核）；证据分两型：**A 型（可观测）** 与 **B 型（仅提交）**。
> 2. **A 型**动作：`before/after` 快照差异 + `evidence.jsonl` 行号 + **至少一个** `events.jsonl` / `state-samples.jsonl` 佐证。
> 3. **B 型**动作：`verdict = "engine_submitted_only"`，**豁免** events/state-samples 佐证要求，但**必须**记录 `http_status`、`request_id`、`intent_id` 与"未收到 rejection"三要素。

**证据行 schema**（写入 `evidence.jsonl`，一行一**被提交**的意图）：

```json
{
  "ev": 1,
  "intent_id": "317#000042",
  "ts_wall": 1767225600.123,
  "frame": 5432,
  "game_ms": 87321,
  "request_id": "sdk-p0-2f1c9a-00042",
  "route": "commands",
  "kind": "attack_move",
  "subjects": ["317", "318"],
  "target_id": null,
  "point": {"x": 1030.0, "y": 1754.0},
  "staging_ms": 17000,
  "deferred": false,
  "http_status": 200,
  "submit_result": "engine_submitted",
  "evidence_type": "A",                 // A=可观测 / B=仅提交
  "before": {"t": 87321, "units": {"317": {"x": 990.0, "y": 1670.0, "hp": 210.0, "wp": 0, "pq": []}}},
  "after":  {"t": 87671, "units": {"317": {"x": 1004.5, "y": 1683.2, "hp": 210.0, "wp": 1, "pq": []}}},
  "verdict": "position_changed",
  "engine": {"waypoint_added": true, "executor_observed": true, "termination": "task_removed_unresolved"}
}
```

> **`intent_id` 与 `request_id` 的分工**：`intent_id`（§4.8.4.2 的信封级 id）标识**策略层产生的意图**；`request_id` 标识**HTTP 请求**（`agent.py:414` 生成，每条被提交意图唯一）。两者在 `evidence.jsonl` 里一一对应，实现"一条 tool_call → N 条意图 → N 个 requestId → N 条证据"的对账链。

**逐动作证据表模板（11 行 = 9 原生 + 2 近似）**（工程师跑完单局后填写，作为 AC3 交付物）：

| # | 动作（tool/kind） | 前后状态差异（可观测字段） | 证据来源文件 | 证据类型 | verdict | 备注 |
|---|---|---|---|---|---|---|
| 1 | `move` / kind=move | `units[id].x/y` 变化；`waypoints` 长度 0→1 | `evidence.jsonl` + `events.jsonl`(`waypoint_added`) + `state-samples.jsonl` | **A** | position_changed | 参考实测：`events.jsonl` 中 `waypoint_added` 86 次、`native_executor_entered` 86 次 |
| 2 | `attack_move` / kind=attack_move | `waypoints[].kind=attackMove` 出现；坐标位移 | 同上 | **A** | position_changed | 需新单局产生（研究轮从未提交过 attack_move） |
| 3 | `attack_unit` / kind=attack | **整局级弱信号**：己方总 HP / 敌方可见 HP 的整局变化；**不得**归因到单次请求 | `evidence.jsonl` + `state-samples.jsonl`（整局口径） | **B** | `engine_submitted` + `whole_game_hp_signal` | **v1.0.1 更正（REV-H3）**：v1.0.0 承诺"每请求 `hp_dropped`/`target_gone`"**超出 SDK 边界**。已知实证 HP 4000→3675（`_server_HANDOFF…:416`）是**整局观察**。**404 分支**：若 POST 返回 404（`unit_unavailable`，`PROTOCOL.md:52`）→ `http_status=404` + `verdict="unit_unavailable"`（**不是**攻击无效的归因），且不得据此写"目标已死" |
| 4 | `stop` / kind=stop | **observe 侧 `waypoints` 数组变空**为主证据；坐标不再变化 | `evidence.jsonl` + `state-samples.jsonl`；`events.jsonl`(`task_removed`) **仅作辅证** | **A** | queue_cleared | **v1.0.1 更正（REV-L6）**：events fact 无 requestId 语义（与 REV-H3 同源），因此**主证据取 observe 侧 waypoints 空数组**，events 只作辅证 |
| 5 | `set_attack_mode` | **无任何游戏内可观测字段**（stance 不在 observe DTO；实测 932 个 bridge 请求"stance"命中 0 次） | `evidence.jsonl`（`http_status` + `request_id` + `intent_id` + 无 rejection） | **B** | **engine_submitted_only** | **v1.0.1 明确豁免（REV-H4）**：本行**不要求** events/state-samples 佐证。另注：16 次 POST 中 10×400 `native_command_precondition`、6×200 但从未 poll → 建筑/builder 下发 stance 必被拒（§4.8.4.3 的显式类型判定即为此） |
| 6 | `build` / kind=build | 目标点出现新建筑（`ownedUnits` 增一条 type=extractor/landFactory…，`complete` 由 0→1）；builder 的 waypoints 由 build 变为空 | `evidence.jsonl` + `state-samples.jsonl` | **A** | building_landed | 参考实测：`waypoints` kind=build 38 次 |
| 7 | `repair`（新） / kind=repair | 目标 `hp` 上升；waypoints kind=repair 出现 | 同上 | **A** | hp_restored | 参考实测：waypoints kind=repair **163 次**（带 targetId）→ 引擎侧确实会产生 repair waypoint |
| 8 | `train`（produce） | `productionQueue[].progress` 上升 / `count` 变化 / 新单位出现在 ownedUnits | `evidence.jsonl` + `events.jsonl`(`native_production_operation_returned` / `native_product_returned`) + `state-samples.jsonl` | **A** | queue_advanced / unit_spawned | 参考实测：`productionQueue` 项 `{actionId,count,progress}` 72 次 |
| 9 | `upgrade`（新） / actions actionId=110 | 建筑 `tech` 上升（observe 里的 `tech` 字段）+ 菜单新增 T2 queueUnit | `evidence.jsonl` + `state-samples.jsonl` | **A** | tech_raised | observe 单位含 `tech` 字段（实测 `{"id":"3",...,"tech":1}`） |
| 10 | `patrol`（近似） | 坐标出现往返位移；waypoints 出现 2 段 attackMove（**两条 intent_id 各自一条证据**） | 同上 | **A** | position_changed | H3；**依赖 REV-H1 队列改造**（§4.8.4.2），否则只剩"回原位"→ 零位移 → 本行不可达 |
| 11 | `guard`（近似） | 坐标位移到目标点；后续位置稳定（第 2 条 `set_attack_mode` 意图记 **B 型**） | 同上 | **A**（第 1 条）/ **B**（第 2 条） | position_changed / engine_submitted_only | H3；同上，依赖队列改造 |

**AC3 判据（v1.0.1，与本表配套，§12.2 AC3 行同源）**：
- **A 型行（9 行中的 7 行 + patrol）**：必须同时给出 ① `evidence.jsonl` 行号 ② before/after 字段差异 ③ **至少一个** `events.jsonl` 或 `state-samples.jsonl` 佐证。
- **B 型行（`attack_unit`、`set_attack_mode`、`guard` 的第 2 条）**：必须给出 `http_status` + `request_id` + `intent_id` + "未收到 rejection"；**豁免** events/state-samples 佐证。
- **所有 11 行**：至少 1 条**可判定**证据；`verdict` 不得为空；**禁止**把"提交成功"写成"效果达成"。

### 6.5 `query` 工具的知识表（供 agent.py 落库）

`prompt.py` 新增模块级常量 `_KNOWLEDGE`（纯数据，来源 §10.2–§10.6）：

```python
_KNOWLEDGE = {
    "price": {
        "extractorT1": 700, "extractorT2": 1400, "landFactory": 900,
        "airFactory": 900, "seaFactory": 1500, "turret": 500,
        "antiAirTurret": 600, "repairbay": 2000, "c_tank": 350,
        "c_artillery": 900, "scout": 700, "builder": 200,
    },
    "roster": {
        "landFactory": {"T1": ["builder", "tank", "hoverTank", "artillery"],
                        "T2": ["hovercraft", "heavyTank", "heavyHoverTank", "laserTank"]},
        "airFactory":  {"T1": [], "T2": ["dropship", "gunShip", "amphibiousJet"]},
        "seaFactory":  {"T1": ["builderShip", "gunBoat", "missileShip", "hovercraft",
                               "battleShip", "attackSubmarine"]},
        "commandCenter": {"T1": ["builder"]},
    },
    "stats": {
        "c_tank": {"hp": 210, "range": 130, "damage": 25},
        "c_artillery": {"hp": 140, "range": 290, "damage": 1, "splash": True},
        "scout": {"hp": 350, "range": 350, "damage": 0},
    },
}
```

> 来源：`notes/unit_rules.md:79-104`（可建造/可生产/T2 价）、`§10.3/§10.6`（价格与性价比锚点）。**只放已实测/已记录的值**，不编造。

### 6.6 `evidence.jsonl` 契约

| 字段 | 值 |
|---|---|
| 路径 | `<out>/evidence.jsonl`（`out` 由 `b09_game.py:65` 传 `--out <native_dir>/role/public`） |
| 打开方式 | `open("x", encoding="utf-8")`（与 `agent.py:346-347` 一致，避免覆盖既有证据） |
| 写入 | 每条 `audit()`-style JSON 行，`json.dumps(..., ensure_ascii=False, allow_nan=False)`；**每行必含 `intent_id`**（§4.8.4.2）与 `request_id` |
| 凭据 | 走 `client.redact()`（同 `agent.py:402`），**必须**——`b09_game.py:114` 会扫描 attempt 目录全部文件找 token，命中即 `credential_leak_detected` |
| 上限 | `EVIDENCE_MAX_BYTES`（默认 64 MiB），超限置 `state["evidenceTruncated"]=True`（**不改** `state["logTruncated"]`，那是 public.jsonl 的语义） |
| 封存 | `b09_game.py:112` 的 `artifactsSHA256` 用 `attempt.rglob('*')` 全量哈希 → 新文件自动被封存；`b09_game.py:104-105` 只特判拷贝 events/engine-jobs，evidence.jsonl 留在 agent 的 public 目录内，**无需 runner 改动** |

**单局体积估算（v1.0.1 补，REV-L3：64 MiB 上限要有体积依据）**：

| 项 | 估算 | 依据 |
|---|---|---|
| 提交意图条数 | **≤ 600** | 单局 600s、有效决策 1.25s/次 → 理论上限 480 次/daemon×2；但受 `MAX_SUBMITS_PER_TICK=16`、去重、`INTENT_TTL_WALL_SEC=90` 与 fallback 互斥约束，实际提交量远低于 480。基线局实测 `submitted=158`（`_server_HANDOFF…:394`），v1.0.1 静态块变长会提高 LLM 产出条数，保守取 **≤ 600 条** |
| 单行字节数 | **≈ 700 B** | 上面的 schema 示例行约 640–780 字节（UTF-8，中文按 3 B/字）；`before/after` 只存被操作 subject 的快照（≤ 8 个单位 × ~60 B），**不存原始 observe payload** |
| 单局证据文件体积 | **≈ 0.4 MB** | 600 × 700 B ≈ 420 KB |
| 余量 | **64 MiB / 0.4 MB ≈ 160×** | 即使行数与体积都超预期 10 倍仍不截断 |
| 结论 | **64 MiB 上限足够，无需下调**；但仍保留 `evidenceTruncated` 标志与"截断即 AC3 判负"的规则 | — |

---

## 7. 技术选型及理由

| 选择 | 理由 | 备选方案（未选原因） |
|---|---|---|
| **纯 prompt 静态规则 + 动态摘要两段式** | 静态段不变（可缓存、可审计、便于 AC1 的"规则→来源"映射）；动态段每帧变（phase/build_window/threat/plan）。二者共享同一份 `build_context` 通道，零新依赖 | 纯静态：无法表达"现在是建造窗口吗"；纯动态：每轮重发 1900 tokens 规则，延迟与成本不可接受（`prompt.py:1-9` 的 2–4s 延迟预算） |
| **建造节拍 = 冷却门 + `build_window` 显式暴露** | 原版 270s 是"重评周期"不是"禁建期"；照搬会让 LLM 整局只造 2 座建筑，AC5 必失败。冷却门 + 显式字段让 LLM 能"感知"节奏 | 照搬 270s：AC5 不可达；纯 prompt 软约束：LLM 不遵守（history 无累积，每轮只有当轮上下文，`prompt.py:1-9`） |
| **集结 = `deferUntilGameMs` 延迟放行（代码侧）** | LLM 无记忆（每轮独立上下文），把 17s 放 LLM 侧必然失效；放代码侧是唯一可靠方案 | 纯 prompt："等 17 秒再出击" → LLM 做不到；`queuePolicy=append` 排队：语义不同（append 是路点队列不是延迟） |
| **patrol 近似 = 单程往返（去点 + 回原位）** | 一次 tool_call 产生完整可观测位移 → H3 判据可判定；不依赖 LLM 跨轮记忆；不违反 kind 白名单 | 多点循环：需 LLM 周期重发，位移不可观测；纯 `move` 到点：不是往返，不满足"巡逻"直觉 |
| **guard 近似 = attack_move + set_attack_mode(defensive)** | 两个 kind 都在 7 白名单内；stance replace 语义明确；不涉及"跟随目标"（不可达） | 纯 `stop`：单位根本到不了守卫点 |
| **rally 移除（而非保留/改语义）** | setRally 永远 supported=false（实测 1604 次）→ 保留必然 400；改语义 = 造一个新 tool 名，与"SDK 可达命令"无关 | 保留：污染 rejection 统计 + 误导 LLM；改语义：等于自造能力，违反 C13 |
| **证据写独立 `evidence.jsonl`** | `public.jsonl` 有 32MiB 硬截断（`agent.py:404-410`），长局会丢决策链；独立文件 + 紧凑行（无原始 observe payload）体积可控 | 只用 public.jsonl：AC3/AC4 在长局失效；往 public.jsonl 塞全量 observe：加剧截断 |
| **证据从"已有 observe 快照"做 diff，零新增 HTTP** | C14 硬约束；1× 实测 31 req/s（`_server_HANDOFF…:456`），加轮询会回到请求风暴坑 | 额外轮询 `/v1/observe`：违反 C14 且有风暴风险；只读引擎 events：只能在局后用，无法做前后 diff |
| **`translate_tool_call` 增加可选 `state` 参数** | 冷却门/集结/元数据都需要读 agent_state；保持向后兼容（默认 None = 门控关闭）；避免把 state 做成全局变量 | 全局单例：并发双 daemon 下有竞态；把 state 塞进 `observation`：污染 SDK DTO 语义 |
| **`deferUntilGameMs` 放在意图包顶层而非 intent 内** | `intent` 的键必须严格匹配宿主白名单（`NativeAgentProtocol.java:26`），多一个键就是 400 `invalid_parameters` | 塞进 intent：必然 400 |
| **意图队列：每 actor `deque` + 信封级 `intent_id` + 全局 `seq` FIFO**（v1.0.1 取代 v1.0.0 的"按 actor 覆盖 + dict 插入顺序"） | 覆盖写会让 `patrol`/`guard` 的多段语义互相顶掉（REV-H1）；信封级 id 不污染协议白名单；`seq` 给出跨 actor 的确定顺序；每 actor 多指纹保留跨轮去重保护 | 见 §7.1 的三条更简替代方案对照 |
| **`set_attack_mode` 的结构过滤改为显式类型集合**（`STRUCTURE_TYPES`） | 现状子串过滤（`strategy.py:390-391`）漏掉 `metalExtractor`/`refinery`/`builder`/`bunker` → 对 extractor/builder 下发 stance 必被引擎 400（REV-M5） | 扩子串标记表：漏网类型只能靠逐个补字符串，仍会漏；交给引擎报错：污染 rejection 统计且 LLM 学不到 |

### 7.1 更简替代方案对照（v1.0.1 补，REV-L4：§7 必须评估"更简单"的路线）

> REV-H1 的原假设有 3 条更简路线。逐条评估后**全部否决**，理由写明，避免"为什么不用更简单的"成为复审盲区。

| # | 更简方案 | 改动量 | 为什么不用 |
|---|---|---|---|
| A | **patrol / guard 保持不可达**：不新增这 2 个 tool，只在 prompt 里写"本 SDK 无法巡逻/守卫" | 最小（0 translator、0 队列改造） | ① 直接放弃 §9.10 的两条"近似"玩家意图 → AC2 的"2 近似"归零；② §4.4 **I 段**的近似说明与知识文档 §9.10 脱节；③ 人类分布里 patrol 0.8% + guard 0.8% = 1.6% 的意图永远无法表达（§4.4-G 明列了这两类） |
| B | **patrol 降级为单段 append**（只 attack_move 去点，回程交给 LLM 下一轮重发） | 中（1 translator，无多段队列） | ① 单段只有"去"没有"回"，不构成"巡逻"语义；② 但**仍然需要**多意图队列的另一半：`guard` 仍是 2 条意图（attack_move + set_attack_mode），若不改造队列照样坍缩 → **不能解决 REV-H1**，只是把问题推给 guard |
| C | **意图队列按 `requestId` 键**（在 `submit()` 之后再按 requestId 去重/排队） | 中（改 `submit()` 与 `pending` 结构） | ① `requestId` 在 `submit()` 时才生成（`agent.py:414`），而**坍缩发生在 `submit()` 之前**（`pending_intents[actor_key] = sdk_intent`）→ 按 requestId 键**救不了**投递阶段；② `pending` 字典（`agent.py:428`）是"待 poll 的 HTTP 请求"，语义与"待投递的策略意图"不同，混用会让 2Hz 轮询（R9）受影响 |
| D（本文采用） | **每 actor 有序队列 + 信封级 `intent_id` + 全局 `seq` FIFO + 每 actor 多指纹 TTL** | 中偏大（`agent.py` 状态区 + 投递 + 消费三处） | —— 唯一能在**投递阶段**阻止覆盖、同时保留跨轮去重与 2Hz 轮询语义的方案；且给出**离线可验证**的断言（§4.8.4.4），不必等唯一一局 |

---

## 8. 核心假设与最小验证（门禁 B，必填）

> 门禁 B 规则（任务卡 §7）：H1–H6 的探针在**单局内**完成（成本 ≤15 分钟），未出结论不得进入正式实现；H7 在架构文档给判定。
> **本架构的处理**：H1–H6 的探针全部落到**同一局**内（单局硬规则），因此 §10 的实施步骤把"实现 → 单局 → 出证据"合并为一个验证闭环，且**每条假设都给出了可在该局内直接判定的方法**。若某条在该局内无法判定，明确标注"本局不可判定 → 记为风险"。

| # | 假设 | 类型 | 验证状态（本轮） | 探针计划（做什么 / 预估耗时 / 判定标准） | 结论 |
|---|---|---|---|---|---|
| **H1** | 注入建造评分表 + 人类操作分布后，LLM 动作序列接近人类（move 占比显著高于 76%，attack 低于 8%） | 结构有效性 | `unverified_minimal_probe`（本轮无游戏运行） | **做什么**：单局跑完后从 `evidence.jsonl` 统计 tool→人类 14 类语义映射后的分布（**映射表在 §12.3**，不是 §4.4-G 脚注——REV-M4 更正）。**耗时**：局内 0（离线统计，<1 min）。**判定**：move ≥60% 且 attack ≤15% → 成立；否则按 §10 步骤 8 调整规则表述（把 G 段的基准数字从静态常量改成"每轮重复一次"）后复测。**分母**：用口径 ① 的 **336,741**（含 616 条未归因残差，REV-I2）。**风险**：若 LLM 把 G 段读成"要 attack 75%"会反向；缓解：G 段措辞已明确"攻击指令很少，不要把多下 attack 当美德"。 | **未验证 + 风险**：LLM 对百分比类指令的遵循度未实测 |
| **H2** | 玩家级规则（开局脚本）让 LLM 在开局走出正确序列：至少 1 extractor + 1 工厂 + 首批兵 | 结构有效性 | `unverified_minimal_probe` | **做什么**：按 `observe.gameTimeMs` 切片统计三个首次出现时点：`metalExtractor` 且 `complete>=1`；`landFactory` 且 `complete>=1`；首个非建筑非 builder 单位（tank/c_tank 等）。用 `evidence.jsonl` + `state-samples.jsonl`（每 300 帧）双源核对。**耗时**：局内 0（离线统计）。**判定**（任务卡 §7 H2）：extractor ≤30s、工厂 ≤60s、首批兵 ≤90s → 成立。**帧换算**：16ms/帧（实测 frame 300 ↔ 4800ms）→ 30s=1875 帧 / 60s=3750 帧 / 90s=5625 帧。**风险**：地图是 `[p2]Small_Island`（2p 小岛），矿点少、无海 → "海图禁止项"不可测；开局脚本按陆图写。 | **未验证 + 风险**：小岛图开局节奏与 §10.3 的通用脚本可能不一致；缓解：H2 判据是"结构正确"而非"时间精确"，超时可放宽但必须记录 |
| **H3** | patrol / guard 的降级近似能在游戏内观测到**位置变化**证据 | 数据可行性 | `unverified_minimal_probe`；**降级路径本身已静态确认合法**（attack_move append 合法：`capabilities-0.2.0.json:71-74`、`PROTOCOL.md:74`）；**新增前置依赖**：必须先通过 **H8**（REV-H1 队列改造）——否则 patrol 只剩"回原位"（零位移）、guard 只剩 `set_attack_mode`（无位移），本假设**结构性不可达** | **做什么**：① **先跑 §4.8.4.4 的 3 条离线断言**（不开跑游戏即可判队列不坍缩）；② 单局内至少触发 1 次 `patrol` + 1 次 `guard`；③ 比对 `evidence.jsonl` 中该 subject 的 `before.x/y` vs `after.x/y`，位移 > `PATROL_LEG_RADIUS`(120px)，且该 subject 有 **2 条** `intent_id` 各自的证据。**耗时**：离线断言 <5 min；局内统计 0。**判定**：离线断言全绿 **且** ≥1 类近似产生可观测位置变化 → 成立；两类都无位移 → 该 tool 移出可用集并回退到"只在 prompt 标注不可用"。**注意**：必须保证 LLM 至少调用一次 → 实施步骤 6 的 prompt 在开局 90s 内显式引导一次 patrol/guard 演练（见 §10.1），否则 H3 变成"没测"。 | **未验证 + 风险**：LLM 可能整局不调用 patrol/guard；**v1.0.1 已把"队列不坍缩"从单局风险前移为离线断言** |
| **H4** | 显式 `unavailable` 清单能让 LLM 对不可达动作的试错次数下降 | 结构有效性 | `unverified_minimal_probe` | **做什么**：统计 `evidence.jsonl` + `public.jsonl` 中：(a) `rejections` 里 reason 含 `no_verified_player_route` / `reclaim` / `load` / `setRally` / `cancel` 的条数；(b) **重复签名数**——同一 `(tool, action_id)` 在 5 条环形缓冲中出现 ≥2 次的次数；(c) `unknown_tool` rejection 数（应为 0）；(d) `tool_calls` 中 `name=="rally"` 的条数（应为 0，rally 已移除）。**基线**：`_server_HANDOFF…:395` 记录 1× 局 `validation_error=3`（submitted=158）。**耗时**：局内 0（离线统计）。**判定**：不可达相关 rejection = 0 且 重复签名 = 0 且 unknown_tool = 0 → 成立。**对照**：与 `_server_HANDOFF…:395` 的 3 次 validation_error 及 phase2-funcall G01 A01 的 `counts` 对比。 | **未验证 + 风险**：基线样本量小（3 次），"显著下降"统计意义弱；裁决改为**绝对判据**（=0），不用相对显著性 |
| **H5** | LLM 自主对局能跑完一局，不触发 afk 锁步、不出现 `errorType` | 性能可行性 | `unverified_minimal_probe`；**已有邻近实证**：1× 局 `wallSeconds=625.3 / gameTimeMs=600000`（1.04×）、`errorType=None`、`failure=None`（`_server_HANDOFF…:393-395`）；G01 A01 `reason="world_closed"`、`llmDaemonsAlive=[true,false]`、`logTruncated=false`（本轮实测 `summary.json`） | **做什么**：跑完 1 局后查 ① `manifest.json` 的 **`failure == null`**（这是"整局是否正常结束"的主判据）；② `public.jsonl` / `events.jsonl` 中**不得出现** `Sharing control due to afk`；③ `summary.json` 的 `counts.llmConsumed > 0`、`submitted - fallbackSubmitted > 0`、`daemon_*_no_backend` 计数 = 0、`logTruncated=false`；④ `public.jsonl` 出现 `llm_intents_consumed` note；⑤ `wallSeconds/gameTimeMs ∈ [0.85, 1.20]`；⑥ `summary.json` 的 `latestRequests[requestId].effect`（若有）无异常值。**耗时**：局内 0（离线统计）。**判定**：全部满足 → 成立。**v1.0.1 判据更正（REV-M14）**：`summary.json` **根本没有 `errorType` 字段**（效果字段全在 `latestRequests[requestId]` 内），因此"errorType 不存在或 None"是**恒真**的伪判据 → 主判据改为 `manifest.failure == null` + afk 关键字扫描。 | **未验证 + 风险**：新 prompt 段变长（1328 vs 1038 token，净增 ≈290）→ LLM 延迟可能从 1–3s 升到 3–6s，需盯 `daemon_*_timeout` 计数 |
| **H6** | **9 个原生可达动作**（+2 近似 = §6.4 表 11 行）都能拿到**可判定**证据 | 数据可行性 | `unverified_minimal_probe`；**已部分预验证**：`waypoints` kind=repair 163 次 / build 38 次 / move 17 次（实测）；`productionQueue` 项 `{actionId,count,progress}` 72 次（实测）；`events.jsonl` 有 `waypoint_added`/`native_executor_entered`/`native_production_operation_returned`/`native_product_returned`（实测）。**未实测过的**：attack_move / attack / stop / set_attack_mode / upgrade 的可观测证据（研究轮 1,667 次提交里只有 move + build）。**v1.0.1 边界更正（REV-H3/H4）**：`attack` 的**请求级**伤害/死亡归因**超出 SDK 边界**（`PROTOCOL.md:72`；`capabilities:58/:81/:98-104`）；`set_attack_mode` **结构性不可观测**（stance 不在 observe DTO） | **做什么**：单局内对每个动作至少成功提交 1 次（§6.4 表 **11 行**）；逐行填"前后状态差异 + 证据文件路径 + 证据类型（A/B）+ verdict"。**耗时**：局内 0（离线统计）+ 局内需引导 LLM 覆盖 11 行（见 §10.1）。**判定（v1.0.1）**：**每个动作 ≥1 条可判定证据**——A 型行必须给出 `evidence.jsonl` 行号 + before/after 差异 + **至少一个** `events.jsonl`/`state-samples.jsonl` 佐证；B 型行（`attack_unit`、`set_attack_mode`、`guard` 第 2 条）给 `engine_submitted_only` 并**豁免** events/state-samples 佐证，但必须有 `http_status` + `request_id` + `intent_id` + 无 rejection。**未覆盖的动作** = 明确记 "未触发"，**不伪造、不判失败**。 | **未验证 + 风险**：11 行在同一局内被 LLM 全部覆盖的概率不高 → 缓解：§10.1 的"动作覆盖引导"；B 型豁免使"可判定性"不再依赖不可观测字段 |
| **H7** | `rally` tool 的处置（移除 vs 改语义）不影响现有链路 | 结构有效性 | **`verified`（架构判定，判定依据已实测）** | **判定过程**：(1) 全库 1604 次 `setRally` 菜单条目全部 `supported=false` / `player_route_unverified` → 提交必 400；(2) `NativePlayerProjection.java:56` 的 supported 白名单 `{none,popupQueue,targetGround}` 不含 setRally；(3) 现有 `_translate_rally`（`strategy.py:429-431`）在找不到 supported 条目时**静默返回 `[]`**，LLM 收不到任何反馈，且因"每轮必须至少一个动作工具"（`prompt.py:55-57`）会被判为无动作 → fallback 接管；(4) `TOOLS` 里本就无 rally（实测 `TOOL_COUNT 10`），`_server_HANDOFF…:428` 记录"已因必 400 移除"，只是死代码未清。**裁决：移除**（`tools.py:205-218` 函数、`strategy.py:119` dispatch、`strategy.py:414-441` translator），并在 prompt 的 `unavailable_player_intents` 显式声明 `setRally`。**验证方式（局内）**：单局跑完后查 `public.jsonl` / `evidence.jsonl` 中 `tool_calls` 名称集合不含 `rally`、`rejections` 中无 `setRally`/`unverified_player_packet_semantics` 相关条数。**判定**：无 setRally rejection 且 tool_calls 无 `rally` → 成立。**耗时**：局内 0。 | **成立（判定：移除）**；局内零 rejection 作为验收项 |

| **H8**（v1.0.1 新增） | **同一 tool_call 产生的多条意图不会互相覆盖**：每条意图有唯一 `intent_id`、按投递顺序 FIFO 提交、各自拿到不同 `requestId` | 结构有效性 | **`unverified`（本轮无游戏运行）**，但**可离线判定**（不依赖单局） | **做什么**：跑 §4.8.4.4 的 **3 条离线断言**（用假 `observation` + 假 `submit`，不连服务器、不跑游戏）：① `patrol` 返回 2 条 → 投递后一次 drain 得到 2 条 → 2 次 submit → **2 个不同 requestId**；② `guard` 返回 2 条 → 同上；③ **回归保护**：把投递换成 v1.0.0 的 `pending_intents[actor_key] = sdk_intent` 覆盖写，断言 ① **必须失败**（batch 长度变 1）。**耗时**：< 5 min（纯本地）。**判定**：3 条断言**全绿** → 成立；任一红 → **不允许开跑**（这是 REV-H1 的重测标准，也是 §6.4 第 10/11 行与 H3 的前置条件）。 | **未验证 + 风险**：实现时若把 `intent_id` 误放进 `intent` 内 → 引擎 400 `invalid_parameters`（§4.8.4.2 已给出正确位置）；离线断言已覆盖该类错误 |

### 8.0 v1.0.1：审查项 → 本文落点索引（复审用）

> 便于复审逐条核对。**完整版**（含"如何满足重测标准"的逐项说明）见 **§13.2**；本表只给落点。

| 审查项 | 本文落点 | 审查项 | 本文落点 |
|---|---|---|---|
| REV-H1 多意图坍缩 | **§4.8.4.1–§4.8.4.4**（Q1–Q4 + 离线断言）、§2.2 G10、§3.2、§3.4、§8 H8、§12.2 AC2/AC3 | REV-M7 spec 字段级定义 | **§10.2**（字段级模板 + `safetyWallSeconds=660` 依据） |
| REV-H2 工具数 12→14 | **§4.3.1**（14 行表 + 计数自检）、§3.2、§5、§9、§12.2 AC2、§13、§14 | REV-M8 备份目录越界 | **§10 步骤 0**（备份移出 `b11_agent/`）、§12.2 AC9 |
| REV-H3 attack 证据越界 | **§6.4 第 3 行 + AC3 判据**（整局弱信号 + 404 分支）、§3.2 边界行 | REV-M9 action_id 提取 | **§4.7.1**（按 tool 分派）、§8 H4 |
| REV-H4 set_attack_mode 不可判定 | **§6.4 证据 A/B 分型 + 第 5 行 + AC3 判据**、§12.2 AC3 | REV-M10 AC 降级授权 | **§12.4 恢复硬门**、§13.2（需产品经理书面确认） |
| REV-H5 token 预算冲突 | **§4.4.1**（替换范围 + 复算表：3354 字符 ≈ 1328 token）、§10 步骤 3 | REV-M11 门禁 A 行锚点 | **§3.1 B1–B4**（重建后行号） |
| REV-H6 AC1 双向断裂 | **§4.4.2**（7 条硬规则承接表）、**§4.4.3**（6 条承诺规则索引）、§8.1 映射总表、§12.2 AC1 | REV-M12 "损坏"措辞过期 | **§3.1 B1**、§3.4、§11 R11/R12、附录 B |
| REV-M1 计数口径 | §4.3.1（14）、§6.3（17 行）、§6.4（11 行）、§12.3（13 行）、§6.2（10/7 键）、§8 H6（9 动作） | REV-M13 spec-SHA 路径定级 | **§10.2**（规范路径 = `b09_game.py` 单局）、§11 R3、§12.2 AC9 |
| REV-M2 协议白名单键数 | **§6.2**（10 键 / 7 键） | REV-M14 AC4/AC7 判据空转 | **§12.2 AC4/AC7**、§8 H5 |
| REV-M3 llm_client SHA | **§3.2**（`e0ef9eea…9a49`） | REV-L1 §4.8.3 文案 | **§4.8.3**（1 个意图包） |
| REV-M4 AC6 不可复现 | **§12.2 AC6**（引 §10.1、写死样本定义、映射表 §12.3）、§10.1（5.1%）、§3.5（残差 616） | REV-L2 词表行号 | **§4.7**（逐条行号） |
| REV-M5 伪代码不可实现 | **§4.8.4.3**（真实 helper + 显式类型判定） | REV-L3 evidence 体积依据 | **§6.6**（单局 ≈0.4 MB，160× 余量） |
| REV-M6 价格与知识文档冲突 | **§6.5**（逐条来源行号）、§4.4 E 段（海厂 1000） | REV-L4 更简替代方案 | **§7.1**（A/B/C 三条替代方案对照） |
| | | REV-L5 `max_tokens` 口径 | **§5**（`llm_client.py` = 允许但非必需） |
| | | REV-L6 stop 归因 | **§6.4 第 4 行**（observe waypoints 空数组为主证据） |
| | | REV-I1–I6 | §2.2（I1 事实已复核）、§3.5（I2 残差）、§13.3（I3 证据边界 / I4 脚本位置 / I5 `__pycache__` / I6 重编号结论） |

### 8.1 门禁 B 附：本轮已实际证伪 / 已修正的假设

| 假设 | 状态 | 修正后的假设 |
|---|---|---|
| T-001 H1「patrol / guard 可走 popupQueue/targetGround」 | **已证伪**（本轮加枚举级证据） | `u` 枚举（`units/a/u.class` 常量池）含 `none/placeBuilding/popupQueue/setRally/reclaimTarget/repairTarget/targetGround/attackMove/infoOnly/pingMap/directToAction/guardUnit/patrol`；`av` 枚举（`units/av.class`）含 `move/attack/build/repair/patrol/reclaim/loadInto/loadUp/guard/guardAt/follow/...`。**但**：`NativeActionChannel.java:50` 的菜单只取 `owner.N()`；`units/a/i.java`（patrol 动作类，`super("c_9")`，`e()`→`u.m`）**只在 `gameFramework/f/g.java`（GUI 右键菜单层）被 `new`**（全 jar 唯一构造点）。→ patrol/guard 在 HTTP 层结构性不可达，与 T-001 结论一致，且证据更强。 |
| 「`rally` 可改语义复用」 | **不可行** | setRally 不在 supported 白名单，`c_1` 实测 400 → 裁决为**移除** |
| 「`reclaim/load_into/load_up` 有路」 | **结构性不可达** | `NativeAgentProtocol.java:22` + `client.py:111-112` → 不可达，进 `unavailable_player_intents` |
| 「任务卡所述 11 个 tool」 | **不成立** | 实测 `TOOL_COUNT 10`（无 rally）；且 `prompt.py:55-57,68-69` 提到 `upgrade`/`repair` 工具但 `tools.py` 里**也没有** → 本架构补齐 |
| 「人类分布 attack 7.7% / attack_move 2.0%」 | **口径不一致** | 统一用 `_remote_HANDOFF.md:1010` 的全量 336,741 口径（attack 7.8%、attackMove 1.6%），并在文档显式标注差异 |

---

## 9. 影响文件范围

| 文件 | 改动类型 | 说明 |
|---|---|---|
| `/root/rw/b09_probe/sdk/b11_agent/tools.py` | **改** | 增 `repair_tool` / `upgrade_tool` / `patrol_tool` / `guard_tool`；改 `attack_move_tool`（+`staging_ms`）；删 `rally_tool`（`:205-218`）；修 `expand_tool` 描述；**`TOOLS` 10 → 14**（REV-H2） |
| `/root/rw/b09_probe/sdk/b11_agent/strategy.py` | **改** | 删 `_translate_rally`（`:414-441`）与 dispatch 项（`:119`）；新增 `_translate_repair` / `_translate_upgrade` / `_translate_patrol` / `_translate_guard`；`_translate_attack_move` 支持 `staging_ms` 并返回 `deferUntilGameMs`；新增 `build_reeval` 冷却门与 `state` 参数；**新增显式结构类型判定 `STRUCTURE_TYPES` / `_is_structure` / `_mobile_combat_subjects` / `_dist`**（REV-M5）；新增 `unknown_tool` 相关错误处理配合 agent.py |
| `/root/rw/b09_probe/sdk/b11_agent/prompt.py` | **改** | `SYSTEM_PROMPT` **整体替换**为 §4.4 静态块（3354 字符 ≈ 1328 token，REV-H5；须逐条满足 §4.4.2 / §4.4.3 双向索引，REV-H6）；`build_context` 新增 9 个动态字段 + `unavailable_player_intents` + 裁剪优先级；新增 `_KNOWLEDGE` 常量（价格按 §6.5 校正） |
| `/root/rw/b09_probe/sdk/b11_agent/agent.py` | **改** | **意图队列重设计**（信封级 `intent_id` / 每 actor `deque` / 全局 `seq` FIFO / 每 actor 多指纹 TTL，§4.8.4.2，REV-H1）；meta 工具分流落库；`TranslationError` → `_append_rejection`；`action_id` 提取加 tool 维度（§4.7.1，REV-M9）；`_deferred_intents` 延迟放行队列（key 改 `intent_id`）；`_build_window_until_ms` 状态维护；证据写入 `evidence.jsonl` + 前后快照 diff（含 `intent_id` 字段）；指纹含 `deferUntilGameMs`。**禁改区**：`agent.py:593-608`（2Hz pending 轮询）、`agent.py:610-620`（2s 菜单缓存）——R9 |
| `/root/rw/b09_probe/sdk/b11_agent/config.py` | **改** | 新增 `BUILD_REEVAL_MIN_MS` / `BUILD_REEVAL_MAX_MS` / `BUILD_EMERGENCY_RADIUS` / `BUILD_FIRST_TARGET_FREE` / `STAGING_DEFAULT_MS` / `STAGING_MAX_MS` / `PATROL_LEG_RADIUS` / `PENDING_QUEUE_MAX_PER_ACTOR` / `MAX_SUBMITS_PER_TICK` / `EVIDENCE_MAX_BYTES` / `PROMPT_STATIC_MAX_TOKENS` |
| `/root/rw/b09_probe/sdk/b11_agent/llm_client.py` | **不改（可选改）** | 现有 `call()` 已满足（`llm_client.py:59-64`、`:87-98`）；若需限制输出长度，**允许**追加可选 `max_tokens`（向后兼容，默认 None），**非必需项**（REV-L5） |
| SDK `agent-sdk/client.py` / `capabilities-0.2.0.json` / `PROTOCOL.md` | **不改** | scope_out（红线：C6 / scope_out 条款） |
| 宿主 Java（`NativeAgentProtocol.java` 等）/ `game-lib.jar` | **不改** | scope_out；`JAR_SHA=8a550a37…deec9` 保持 |
| `scripts/b09_game.py` / `b09_competition.py` / `b09_common.py` | **不改** | 只跑 1 局单 attempt，直接用 `b09_game.py --spec … --attempt-dir …` |
| `configs/b11-bo6-llm.json` | **不改** | BO6 配置，本任务不跑 BO6 |
| `research/rounds/phase2-funcall/**` | **不改** | 历史冻结证据，只读参考 |

**改动统计**：6 个文件、全部在唯一可改区；无新增依赖（纯标准库 + 已有 `requests` 可选路径）；无新增 HTTP 端点；无新增线程（复用现有两个 daemon 线程 + 主循环）。

---

## 10. 实施步骤

> 原则：**先离线自检（不跑游戏）→ 再单局验证（只跑 1 局）**。每步都有"不跑满局"的验证方式。

| 步 | 内容 | 产出 | 验证方式（不跑满局） | 预估耗时 |
|---|---|---|---|---|
| **0. 基线快照（回滚包）** | 记录 6 文件当前 SHA256；**把 6 文件复制到 `/root/rw/b09_probe/sdk/.bak-20261208-002/`**（**在 `b11_agent/` 之外**——REV-M8：备份建在唯一可改区内会让 AC9 的"树内只变 6 个 `.py`"必然变红）；抄 `summary.json` / `public.jsonl` 关键指标进实施报告；**先 `rm -rf b11_agent/__pycache__`**（REV-I5：服务器现况确有 `__pycache__`（mtime 2026-12-08 12:13），旧字节码会让步骤 4 的 import 自检读到旧代码） | `baseline-sha.txt` + `.bak-20261208-002/`（在 `b11_agent/` 外） | `sha256sum b11_agent/*.py` 与 §3.2 表逐行核对一致；`ls b11_agent/` 与步骤 0 前的文件清单一致（无新增） | 5 min |
| **1. `tools.py`** | 按 §4.3.2 增 4 个 tool、改 `attack_move`、删 `rally_tool`、修 `expand` 描述 | `tools.py` 改后版本 | **离线自检**：`python3 -c "import tools; print([t['function']['name'] for t in tools.TOOLS])"` → **期望 14 个且不含 `rally`**（REV-H2；不是 12）；再对每个 tool 的 schema 做 `jsonschema` 轻校验（`additionalProperties=False` + required 非空） | 20 min |
| **2. `strategy.py`** | 按 §4.8.4.3 增 4 个 translator（含**显式结构类型判定** `STRUCTURE_TYPES` / `_is_structure` / `_mobile_combat_subjects` / `_dist`）、删 `_translate_rally`、加冷却门与 `deferUntilGameMs`、`state` 参数 | `strategy.py` 改后版本 | **离线自检（自写 mock 单测，不碰游戏）**：构造 3 组假 `observation`/`menus`（正常 build / 冷却门内 build / 无 upgrade 菜单），断言 `translate_tool_call` 分别返回意图包 / 抛 `ToolValidationError("build_reeval_cooldown")` / 抛 `ToolValidationError("upgrade_not_in_menu")`；断言 `patrol` 返回 **2** 个 append 意图包、`guard` 返回 attack_move + set_attack_mode(replace)；断言 `_is_structure("metalExtractor")/("refinery")/("bunker")` 均为 True、`_is_structure("c_tank")` 为 False（REV-M5）。**测试脚本放本地 `g:\rwrts\re_workspace\`（只读服务器文件），不新增测试文件到 `b11_agent/`**（REV-I4） | 60 min |
| **2b. `agent.py` 队列改造 + 离线断言（REV-H1）** | 按 §4.8.4.2 实现 Q1–Q4（信封级 `intent_id` / 每 actor `deque` / 全局 `seq` FIFO / 每 actor 多指纹 TTL）；`action_id` 提取按 §4.7.1 加 tool 维度 | `agent.py` 改后版本 + 断言输出 | **离线断言（§4.8.4.4 的 3 条，必须全绿才允许开跑）**：① `patrol` 2 条意图 → 一次 drain 得 2 条 → 2 次 submit → **2 个不同 requestId**；② `guard` 2 条同理；③ **回归保护**：把投递换成 v1.0.0 覆盖写时断言 ① **必须失败**（batch 长度 = 1）。同时断言 `intent_id` **不在** `intent` 字典内（否则必然 400 `invalid_parameters`） | 60 min |
| **3. `prompt.py`** | `SYSTEM_PROMPT` **整体替换**为 §4.4 静态块（REV-H5）；动态段加 9 字段 + `unavailable_player_intents`；加 `_KNOWLEDGE`（价格按 §6.5） | `prompt.py` 改后版本 | **离线自检**：`python3 -c "import prompt; s=prompt.SYSTEM_PROMPT; print(len(s))"` → 字符数应 ≈ **3354**；token 估算（**中文 × 0.7 + 其余 ÷ 4**，与 §4.4.1 同一估算器）应 ≈ **1328**，落在 **[900, 1900]**；再构造一份假 `observe` 调 `build_context`，断言输出含 `build_window=`、`unavailable_player_intents`、`phase=` 三段；**逐条核对 §4.4.2（7 条硬规则）与 §4.4.3（6 条承诺规则）在 `SYSTEM_PROMPT` 中都能 grep 到**（REV-H6） | 60 min |
| **4. `agent.py` 其余改动** | meta 分流落库；`TranslationError` → rejection；`_deferred_intents`；`_build_window_until_ms`；`evidence.jsonl` + 前后 diff（含 `intent_id`）；指纹含 `deferUntilGameMs` | `agent.py` 改后版本 | **离线自检**：`python3 -m py_compile b11_agent/*.py`；再 `python3 -c "import agent"` 确认 import 无副作用（注意 `agent.py:80` 会做 SDK 路径探测，只读，无副作用）；**import 前后各跑一次 `rm -rf b11_agent/__pycache__`**（C2 + REV-I5）；**确认 `agent.py:593-608` 与 `agent.py:610-620` 两段字节未变**（R9） | 90 min |
| **5. `config.py`** | 加 13 个常量（含 `PENDING_QUEUE_MAX_PER_ACTOR` / `MAX_SUBMITS_PER_TICK`） | `config.py` 改后版本 | `python3 -c "import config; print(config.describe())"` 打印新值 | 10 min |
| **6. 静态联检 + 覆盖率清单** | 把 6 文件改动合并；逐条对照 §4.3/§4.4/§6.3/§6.4/§14 逐项打勾；产出"**9 个原生动作 + 2 个近似 = §6.4 表 11 行**"的覆盖清单，标注哪些需要在局内引导 LLM 触发 | `selfcheck.md`（本地，不入 `b11_agent/`） | 逐条自检表全绿（§14）；**不跑游戏** | 30 min |
| **7. 单局运行（唯一一次）** | 新建 attempt-dir（**改动完成之后**再建，见 §10.2 的 REV-M13 更正）；`rm -rf tmp/b09/* build/b09/*`（C3）；内联 `DEEPSEEK_API_KEY`（C4）；`b06_agent.py` 不动，只跑 `b11_agent/agent.py` | 1 局证据 | 见步骤 8 | 12–20 min（`safetyGameMs=600000` 1× 实时） |
| **8. 证据整理 + 判定** | 产出逐动作证据表（§6.4，**11 行**，含 A/B 证据类型）、动作分布表（口径 ①，分母 336,741）、H1–H8 判定、AC1–AC9 勾选 | `ACCEPTANCE.md`（本地 `g:\rwrts\knowledge\execution_records\`） | 全部按 §12 判据 | 30 min |
| **9. 收尾** | 更新 spec/BO6 侧的 SHA 同步说明（§11 R3）；把 `evidence.jsonl` 路径与判定写入实施报告 | 实施报告 | `sha256sum` 与新 SHA 一致 | 15 min |

### 10.1 单局运行的"动作覆盖引导"（保证 H3/H6 可判定）

由于 LLM 是自主的，不能保证一局内覆盖 9+2 个动作，因此 **prompt 里加一段显式覆盖引导**（只在开局前 90 秒生效，之后自动消失，避免污染整局行为）：

```
## 动作覆盖提醒（仅开局前 90 秒显示）
- 你还没有做过这些动作，请各做一次以验证链路可用：
  repair（修一个受损单位）、upgrade（升级你的 landFactory）、
  patrol（选一个离单位 120px 以上的点做一次往返）、guard（派兵守住一个路口）
- 每次只做一件，做完就不必重复。
```

实现：`prompt.py` 的 `build_context` 按 `gameTimeMs < 90_000` 追加该段。

> **风险与缓解（v1.0.1 数字更正，REV-M4）**：这段会轻微抬高开局的动作多样性，可能与 H1（move 占比 ≥60%）冲突。**实测污染量级**：引导只列 **4 个动作各 1 次 = 4 个动作**，而基线局 `llmConsumed=79`（`_server_HANDOFF…:394`）→ **4 / 79 ≈ 5.1%**（**不是 v1.0.0 写的 "<1%"**——低估了一个数量级）。且这 4 个动作（repair / upgrade / patrol / guard）在人类 14 类里**不是 `move` 类**，会稀释 move 占比。**缓解**：H1 的判定在**剔除该引导窗口（`gameTimeMs < 90_000`）后的样本**上计算；AC6 的样本定义与剔除规则写死在 §12.2 AC6。

### 10.2 单局运行的最小命令序列（骨架）

```bash
# 0) 前置：清理（服务器）
cd /root/rw/b09_probe/sdk
rm -rf tmp/b09/* build/b09/*                     # C3
rm -rf b11_agent/__pycache__                    # C2

# 1) 取 SHA（写进实施报告）
sha256sum b11_agent/{agent,config,llm_client,prompt,strategy,tools}.py

# 2) 生成单局 spec（不改 BO6 基线；新建目录；字段级模板见下）
#    ★ 必须在 6 文件改完之后再生成（REV-M13 更正，见下方"路径定级"）

# 3) 跑（DEEPSEEK_API_KEY 内联进进程 env —— C4；.env 无效）
python3 scripts/b09_game.py --spec <新 spec> --attempt-dir <新 attempt-dir>
```

> **不跑 BO6**：`b09_competition.py` 会跑 6 局（`b09_competition.py:14` 强制 `len(schedule)==6`）→ 本任务**直接用 `b09_game.py` 跑单 attempt**，不经过 competition 编排。

#### 10.2.1 单局 spec 的字段级模板（v1.0.1 新增，REV-M7）

**`b09_game.py` 单局路径实际读取的字段**（读完即知哪些字段必须填对）：

| spec 字段 | 是否被读 | 读取位置 | 说明 |
|---|---|---|---|
| `runId` | **是** | `:20` | 决定 `tmp/b09/<runId>` 与 `build/b09/<runId>` 的目录名（`exist_ok=False` → 撞名直接失败） |
| `matchId` / `gameId` / `attemptId` | **是** | `:28`（写进 manifest） | 三个都必须有 |
| `assignment` | **是** | `:45`、`:54`、`:59` | 结构：`{"host":{"entrant","slot"}, "join":{"entrant","slot"}}`；`slot` 必须与 `ready.json` 的 `playerId` 对应（`:59` 否则 `native_slot_assignment_mismatch`） |
| `entrants` | **是** | `:62` | `{"<entrant id>": {"script": "<相对 ROOT 的脚本路径>"}}`；`script` 必须存在 |
| `config` | **是** | `:25`、`:45`…`:64`、`:83` | 关键子键：`safetyGameMs`（`-Db07.gameMs`）、`safetyWallSeconds`（`-Db07.wallSeconds` **与** agent 端 `B06_CLIENT_WALL`）、`outerRateMultiplier`（`-Db07.outerRateMultiplier`） |
| `config['schedule']` | **否** | —— | **单局路径不读**（只有 `b09_competition.py` 用）。v1.0.0 提到"改 schedule"属误述，已删 |
| `entrants[].SHA256` | **否**（单局） | `:66` 只**记录**实际 SHA | `b09_game.py` **从不比对** spec 内 SHA，只把实际 SHA 写进 `manifest.processes[role].agent.SHA256` → **非硬阻断**，但必须人工填写正确（AC9） |

**模板（以 `configs/b11-bo6-llm.json` 为底，只改标 ★ 的行）**：

```json
{
  "matchId": "T-20261208-002-G01",
  "gameId": "G01",
  "attemptId": "A01",
  "runId": "b09-T-20261208-002-G01-<unixtime>",
  "assignment": {
    "host": {"entrant": "benchmark-a", "slot": 0},
    "join": {"entrant": "benchmark-b", "slot": 1}
  },
  "entrants": {
    "benchmark-a": {"id": "benchmark-a", "script": "b11_agent/agent.py", "SHA256": "<★ 改完 agent.py 后的 sha256>"},
    "benchmark-b": {"id": "benchmark-b", "script": "agent-sdk/reference_agent.py", "SHA256": "<★ reference_agent.py 的 sha256>"}
  },
  "config": {
    "jarSHA256": "8a550a37e2d8a5430866090d4e7d5892f9010b47f52a5a09350fc66c620deec9",
    "mapSHA256": "e47e5ab897311532d0340e4c21a5157859a7cb3f6fafa7863bd98a718bb2099e",
    "players": 2, "startingCredits": 4000, "fog": "LOS",
    "incomeMultiplier": 1.0, "nativeSpeedField": 1.0,
    "outerRateMultiplier": 1,        "★ 1（1× 实时；BO6 配置里是 0）
    "safetyGameMs": 600000,          "★ 600000（10 分钟游戏时长）
    "safetyWallSeconds": 660         "★ 660（不是 650；依据见下）
  }
}
```

**`safetyWallSeconds=660` 的依据与算术（REV-M7）**：

| 项 | 值 | 来源 |
|---|---|---|
| 1× 成功局实测墙钟 | `wallSeconds=625.3` | `_server_HANDOFF…:393` |
| 同局游戏时长 | `gameTimeMs=600000` | 同上 |
| runner watchdog | `safetyWallSeconds + 25` | `b09_game.py:83` |
| agent 客户端墙 | `safetyWallSeconds + 30` | `b09_game.py:64`（`B06_CLIENT_WALL`） |
| **取 660 的理由** | 660 − 600 = **60 s 余量** ≥ 实测超出量（625.3 − 600 = 25.3 s）的 **2 倍**；且 `+30` 的客户端墙 = 690 s 明显大于 625.3 s 实测 | 已知 1× 成功局用的是 660（`_server_HANDOFF…:391`） |
| 若用 650（BO6 默认） | 650 − 600 = 50 s 余量，仅 1.98× 实测超出量，且客户端墙 680 s 距 625.3 s 只有 55 s 缓冲 | **不够保守** → v1.0.1 改用 **660** |
| **`schedule` 字段** | **单局路径不读**，模板中**不写** | `b09_game.py` 只读 `assignment`/`entrants`/`config`（`:25`、`:28`、`:62`） |

**路径定级与 R3 ⑤ 的更正（REV-M13）**：
- **规范路径 = `b09_game.py` 单局**（不经 competition）。此路径下 `entrants[].SHA256` **没有机器校验**（`b09_game.py:66` 只记录实际 SHA）→ spec 内 SHA 是**人工填写项**，AC9 需按"人工填写 + `manifest.processes[role].agent.SHA256` 人工比对"判定。
- **v1.0.0 的 R3 ⑤ 写反了**：它写"**必须在改动前就新建 match-dir**"，但 competition 的 `pins()`（`b09_competition.py:24-26`）会把 `b11_agent/agent.py` 的哈希固化进 `state['sourceSHA256']`，`verify_state`（`:38-39`）逐文件比对 → **改动后再建 match-dir 才会一致**；若真按 v1.0.0 照做（改动前建），`verify_state` 必抛 `frozen_competition_source_changed`。**v1.0.1 更正为：先改完 6 文件 → 再生成 spec → 再跑。**
- 本任务**不走** competition 分支（`b09_competition.py:14` 强制 6 局）；上面的 pins/verify 说明仅用于澄清"为什么改完再建"。

---

## 11. 风险与回滚方案

| # | 风险 | 影响 | 缓解措施 | 回滚方式 |
|---|---|---|---|---|
| **R1** | `public.jsonl` 32MiB 截断（`agent.py:404-410`）导致**长局后段决策链与证据丢失** | AC3/AC4 在长局失效 | 决策链与逐动作证据**双写** `evidence.jsonl`（独立 64MiB 上限，无原始 observe payload，体积可控）；`summary.json` 增设 `evidenceTruncated` 标志 | 关闭 `evidence.jsonl` 写入（config 开关）即回到现状 |
| **R2** | 服务器 `sdk/` **不是 git 仓库**（实测 `fatal: not a git repository`）→ 无 `git checkout` 可用 | 改坏无法一键回退 | 步骤 0 建 **`/root/rw/b09_probe/sdk/.bak-20261208-002/`** 副本（在 `b11_agent/` **之外**，REV-M8）+ `baseline-sha.txt`；**每次改动后**写 `sha256sum` | 从 `.bak-20261208-002/` 覆盖回原文件 + `sha256sum` 核对 |
| **R3** | `AGENT_SHA` / spec 内 benchmark-a SHA 不同步：spec 里是**历史** `f871bee0…`（`A01-spec.json:57`），当前 agent.py 是 `a07fc50a…` | 提交与验证时 SHA 校验失败 | **同步步骤**：① 改完 6 文件后 `sha256sum b11_agent/agent.py` 得新 SHA；② **改完之后**新建本任务的 spec（**不改** `research/rounds/phase2-funcall/`），`entrants[benchmark-a].SHA256` 填新 SHA；③ 若走 competition 编排，`b09_competition.py:96` 在 `create` 时会**按实际文件重算** `entrants[].SHA256`，因此**新 match-dir 自动一致，无需手改**；④ `b09_competition.py:24-26` 的 `pins()` 会把 `b11_agent/agent.py` 的哈希固化进 `state['sourceSHA256']`；⑤ `b09_competition.py:38-39` 的 `verify_state` 会逐文件校验 `sha(ROOT/path)==h`，不匹配抛 `frozen_competition_source_changed` → **因此必须"先改完、再新建 match-dir"**（**v1.0.1 更正**：v1.0.0 写的"必须在改动前就新建 match-dir"是**反的**，照做必抛异常，REV-M13）；⑥ `b09_game.py:66` 在 manifest 里记录实际 agent SHA（单局路径**只记录、不比对**）；⑦ `b09_game.py:110` 的 `sourceSHA256After` / `sourceWindowStable` 证明改动未发生在对局窗口内 | 恢复旧 6 文件后 `sha256sum` 回到 `f871bee0…`（旧 agent.py）或指定的备份版本；新建另一个 attempt-dir 重跑（单局不可重试，见 §11 残差风险） |
| **R4** | prompt 静态段从 **1038 token** 涨到 **1328 token**（净增 ≈290）→ LLM 延迟上升、可能超时（`config.LLM_TIMEOUT_SEC=8`） | daemon 超时 → fallback 接管 → H5 失败 | token 预算硬约束（§4.4.1：≤3400 字符 / ≤1900 token，当前 3354 / 1328，余量 572 token）；步骤 3 用**同一估算器**复算；单局统计 `daemon_*_timeout` 计数 | 缩短静态段（先砍 D 段评分表的次要行，再砍 E 段），或把 D/E 段挪到"首次建造时"才注入 |
| **R5** | 近似语义误导 LLM（以为 patrol 是原生巡逻） | LLM 反复调用且期待错误效果 | C12：tool `description` 与 §4.4 静态块 **I 段** **双重标注 approximation**；H3 局内取证 | 把 `patrol`/`guard` 移出 TOOLS，退回纯 unavailable（见 §7.1 方案 A） |
| **R6** | 建造冷却门挡住紧急建造（守家/防空） | 打不过 → AC5/H5 受影响 | 紧急解除半径 500px（`BUILD_EMERGENCY_RADIUS`）；首次 extractor/工厂豁免；阈值全在 `config.py` 可调 | 把 `BUILD_REEVAL_MIN_MS` 设为 0（等于关闭门控） |
| **R7** | 集结延迟导致进攻迟滞（17s 内在敌人已到时还按兵不动） | 战局不利 | `staging_ms` 由 LLM 显式给，默认 0（立即）；防御/骚扰场景 LLM 不传；`STAGING_MAX_MS=120000` 兜底 | 把 `STAGING_DEFAULT_MS` 设为 0 |
| **R8** | 未知 tool 名 → `TranslationError` 不进闭环 → LLM 无限重试（现状 `agent.py:267-272`） | 浪费回合与 token，且可能让整轮判为无动作 | §4.7 修复：也写 rejection；prompt 静态段补"工具名必须来自工具列表" | 该修复独立，回滚只需还原 `agent.py` 的 5 行 |
| **R9** | 请求风暴回归（菜单缓存被改坏） | 假卡死（曾 200+ req/s） | `agent.py:610-620` 的 2s 缓存与 `agent.py:593-608` 的 2Hz pending **本次不改**；证据采集**零新增 HTTP**（只 diff 已有 observe 快照） | 还原 `agent.py` 的主循环段 |
| **R10** | 证据采集影响对局（C14 违规） | 对局失真 | 证据只从**已获取**的 `observe` 快照做 diff；不新增轮询、不改提交时序；`evidence.jsonl` 写入在主循环末尾，不阻塞 | 关闭 evidence 写入开关 |
| **R11** | **`g:\铁锈战争终极知识文档.md` 本地文件已损坏**（实测 `len=52889`, LF=0, 全 0xFF 字节） | §10 原文不可读，AC1 的"可追溯到 §10"无法现场复核 | 本架构已把 §10 关键内容（行 505–704）从会话 transcript **完整恢复**到 `g:\rwrts\re_workspace\_knowledge_s10.md`，并与本轮**独立逆向复核**逐条吻合（建造评分表 0.98/0.58/0.55/0.4/0.25、0.8/0.46、0.3/0.1、0.48/0.29、0.47/0.35/0.025、0.018、0.02、0.42/0.3/0.02、0.11/0.07、0.06/0.05、0.04/0.03 ← `i.java:228-332`；节拍 80/250/25 ← `a.java:979,1013,1026`；17s ← `g.java:486`；难度倍率 ← `n.java:938-952`；1300 门槛 ← `i.java:1045,1144`；12 基地 ← `i.java:1098`；4 个一批 ← `i.java:1152-1168`；30% 回收 ← `i.java:832`；修理距离<2 ← `i.java:862`；兵种权重 10.0f ← `d.java:38-40`） | **建议人类从备份恢复该文件**（不影响本任务实施，因架构已固化引用与交叉验证）；恢复后复核 §10.2 评分表数值一致即可 |
| **R12** | 本地 `_srv_cache/` 旧副本全 0xFF 损坏（本次已用 base64 重新抓取到 `_srv_cache2/`） | 若工程师照抄旧副本会引入乱码 | 只使用 `_srv_cache2/`；且**任何情况下以服务器上的文件为准**（SHA 校验） | 重新 base64 抓取 |
| **R13** | 新开 match-dir 时 `b09_game.py:20-21` 的 `work/build` 目录 `exist_ok=False` → 撞名直接失败 | 开跑失败 | 跑前 `rm -rf tmp/b09/* build/b09/*`（C3）；新 match-id 带时间戳 | 换 match-id |
| **R14** | `b09_game.py:114` 的凭据泄漏扫描命中 `evidence.jsonl` → `credential_leak_detected` → 整局作废 | 跑废 | `evidence.jsonl` 的每行都过 `client.redact()`（同 `agent.py:402`）；且证据内容只含 id/坐标/HP，不含 token | 删文件重跑（但需重建 attempt-dir） |
| **R15**（v1.0.1 新增） | **单局不可重试**：项目硬规则"只跑 1 局"，全部探针压在一局上 | 任一实现缺陷都会浪费唯一一局 | **v1.0.1 把可离线判定的部分全部前移**：§4.8.4.4 的 3 条队列断言（REV-H1）、步骤 2 的 translator 断言、步骤 3 的 prompt 双索引核对、§12.1 L0/L1/L2 全绿才允许开跑 | 修复后**需重跑**（但本任务只允许 1 局 → 失败即升级人类决策） |
| **R16**（v1.0.1 新增） | **证据越界**：把"提交成功"写成"效果达成"，或对 `attack` 做请求级伤害归因 | 验收结论不可信、误导后续决策 | §6.4 的 **A/B 证据分型**：B 型动作显式记 `engine_submitted_only`；`attack` 只允许整局级 HP 弱信号 + 404 分支；§12.2 AC3 要求"每动作 ≥1 条**可判定**证据" | 把越界行改判为 B 型并补 `engine_submitted` |

---

## 12. 测试策略与验收标准

### 12.1 测试分层

| 层 | 方法 | 是否跑游戏 | 覆盖 |
|---|---|---|---|
| **L0 静态自检** | `python3 -m py_compile b11_agent/*.py`；`import tools/strategy/prompt/agent`；TOOLS 名单断言；schema 轻校验 | 否 | 语法、导入、tool 清单、schema 完整性 |
| **L1 单元级 mock** | 本地脚本读服务器 `strategy.py`/`prompt.py`/`agent.py`（只读副本），构造假 `observation`/`menus`/`world_map`，断言 translator 与 `build_context` 的输出/异常；**含 §4.8.4.4 的 3 条意图队列断言（REV-H1）** | 否 | 4 个新 translator、冷却门、`deferUntilGameMs`、`unavailable_player_intents` 段、动态字段、**多意图不坍缩 + 不同 requestId** |
| **L2 协议级** | 对 `agent-sdk/client.py` 的 `prepare()` 断言：所有 `intent` 的键都在 `NativeAgentProtocol.java:26` 的 **10 键**白名单内（`actions` route 为 `:21` 的 **7 键**）；`kind`/`point`/`targetId`/`buildType`/`stance` 组合满足 `:34`；`stop`/`set_attack_mode` 的 `queuePolicy` 为 `replace`；**`intent_id` 不得出现在 `intent` 内** | 否 | 避免整局被 400 打死 |
| **L3 单局集成** | **只跑 1 局**（`b09_game.py` 单 attempt，1× 实时，600s） | **是（唯一一次）** | AC1–AC9 的实测判定 |
| **L4 离线取证** | 从 `evidence.jsonl` / `public.jsonl` / `events.jsonl` / `state-samples.jsonl` / `summary.json` / `manifest.json` 出统计表 | 否 | 逐动作证据表、动作分布、H1–H8 判定 |

> **门禁 B 的探针全部落在 L3+L4**（单局内，成本 ≤15 分钟的离线统计 + 一次 12–20 分钟的单局）。所有 L0/L1/L2 检查在跑局前完成 —— **若 L0/L1/L2 有红项，不允许开跑**。

### 12.2 验收标准（对应任务卡 AC1–AC9）

| # | 标准 | 验证层 | 判定标准（可机械执行） |
|---|---|---|---|
| **AC1** | prompt 含玩家级决策规则，每条可追溯到 §10 / 原版 AI 逆向 / 实测数据 | L1 + L3 | 架构文档 §4.4 已给"规则 → 来源"映射（每个小节末尾的 `[来源：…]`）；`prompt.py` diff 中每条规则可与 §4.4 对应；`prompt.py` 含 §4.4-I 的 `unavailable_player_intents` 段 |
| **AC2** | 降级映射实现完成：9 原生 + 2 近似 + 3+ 不可达（显式 unavailable） | L1 + L3 | §6.3 的 16 行映射表逐行有实现或显式 unavailable；`TOOLS` 名单 = 12（不含 `rally`）；`strategy.py` 无 `_translate_rally`；`prompt.py` 的 `unavailable_player_intents` 含 reclaim/load_into/load_up/setRally/cancel 5 项 |
| **AC3** | 9 个原生可达动作各有游戏内状态变化证据（逐动作证据表：动作 → 前后差异 → 证据文件路径） | L3 + L4 | §6.4 表 11 行全部填满；每行有 `evidence.jsonl` 行号 + 至少一个 `events.jsonl`/`state-samples.jsonl` 佐证；无法观测的**明确标注** `engine_submitted_only`（H6 允许） |
| **AC4** | 单局由 LLM 自主决策完成，决策链在 `public.jsonl` 留痕 | L3 + L4 | `public.jsonl` 含 `daemon_*_tool_calls`（含 `names` 列表）与 `llm_intents_consumed`；`evidence.jsonl` 含 ≥20 条 `ev=1` 证据行；`summary.json` 的 `counts.llmConsumed > 0`；`submitted - fallbackSubmitted > 0`；**无任何脚本直发的旁路**（不存在自动 build/train 的代码路径 —— 代码评审确认） |
| **AC5** | 开局正确性达标（H2 判据） | L4 | `extractor`（`complete>=1`）≤30s；`landFactory`（`complete>=1`）≤60s；首个战斗单位 ≤90s（用 `gameTimeMs`；帧换算 16ms/帧）。任一超时 → 记录实测值并归因（credits 不足 / builder 忙 / LLM 未按规则） |
| **AC6** | 动作分布接近人类（H1 判据） | L4 | 用 §4.4-G 脚注的 LLM-tool→人类 14 类语义映射，口径 ①（336,741 全量）计算：**move ≥60%** 且 **attack ≤15%** → 成立。计算时**剔除** §10.1 开局 90s 覆盖引导窗口的样本 |
| **AC7** | 单局验收合规 | L3 | `summary.json`：`errorType` 不存在或 None、`failure` 不存在或 None、`counts.submitted - fallbackSubmitted > 0`、`llm_intents_consumed` 存在、`daemon_*_no_backend` 计数 0、`logTruncated` 为 false（或 evidence.jsonl 未截断）；`manifest.json`：`failure == null` |
| **AC8** | 旧判据 `fallbackSubmitted<86` 不再作为验收依据 | 文档 + 代码 | 实施报告与验收表中**不出现** `fallbackSubmitted < 86`；`prompt.py`/`agent.py`/`config.py` 中无该常量或注释 |
| **AC9** | 改动仅限 `b11_agent/` 6 文件；`AGENT_SHA` 更新后与 spec 内 benchmark-a 一致 | L0 + L4 | `sha256sum` 前后 diff 只含 6 个文件；新 spec 的 `entrants[benchmark-a].SHA256` == 当前 `agent.py` 的 sha256（§11 R3 同步步骤 ②/③）；`manifest.json` 的 `processes[role].agent.SHA256` 与之一致 |

### 12.3 动作分布口径细则（LLM tool → 人类 14 类语义）

| LLM tool | 人类语义类 | 归类规则 |
|---|---|---|
| `move` | `move` | 直接映射 |
| `attack_move` | `attackMove` | 直接映射 |
| `attack_unit` | `attack` | 直接映射 |
| `build` | `build` | 直接映射 |
| `train` | `produce` | 直接映射 |
| `repair` | `repair` | 直接映射 |
| `upgrade` | `upgrade` | 直接映射 |
| `patrol` | `patrol` | 近似实现，但语义归 patrol（并在报告中标注"近似"） |
| `guard` | `guard` | 同上 |
| `stop` | `unclassified`（人类 14 类无独立 stop） | 计入分母、单独列示 |
| `set_attack_mode` | `unclassified` | 同上 |
| `expand` / `note` / `query` | **不计入** | meta，无游戏效果（`strategy.py:120-122`） |
| 未识别的 tool 名 | `unknown` | 计入分母（人类口径也有 unknown 0.79%） |

**口径说明**：`stop` 与 `set_attack_mode` 在人类 14 类里没有独立类别（人类停止靠"不再发指令"）。本设计把它们归入 `unclassified` 并**单独列示占比**，避免它们虚增 `move` 占比。

### 12.4 通过标准（v1.0.1：AC3/AC5/AC6 恢复为硬门）

- **L0/L1/L2 全绿**（否则不开跑）——其中 L1 必须包含 §4.8.4.4 的 **3 条意图队列断言**（REV-H1）；
- **L3** 跑完 1 局且 **AC7 全绿**；
- **AC1–AC9 全部为硬门**：任一未达标即**返工**，不设"允许未达标但给归因"的例外。

> **v1.0.1 更正（REV-M10）**：v1.0.0 把 **AC3 / AC5 / AC6** 单方面降级为"允许未达标但必须给出实测值与归因"。任务卡 §8（`T-20261208-002.md:99-102`）**未授权**该降级，且 AC3 恰是 objective 3 的核心。v1.0.1 **恢复三条为硬门**。
> **若产品经理坚持保留"软门"**：必须在 `T-20261208-002.md` 或书面确认件中**明确记录授权**（谁、何时、授权哪几条、验收口径如何改），并同步修订本文 §12.2 与 §12.4；**在拿到该书面确认之前，一律按硬门执行**（§13.2 的 REV-M10 行记录此状态）。
- 返工上限 **2 轮**（任务卡 §11）。本轮为**第 1 轮返工**（`retry_count` 0 → 1）；若第 2 轮仍不通过 → 升级人类决策。

### 12.5 残差风险与不可测项（v1.0.1 补，与 §8 的 residual 对齐）

| # | 残差 | 影响 | 处置 |
|---|---|---|---|
| D1 | **单局不可重试**：H1–H8 的局内探针全压在唯一一局上 | 任一实现缺陷浪费唯一一局 | v1.0.1 把 REV-H1 的判定前移为**离线断言**（§4.8.4.4）；其余不可离线的部分仍属残差 |
| D2 | **SDK `notClaimed` 边界**：请求级伤害/死亡完成不可得 | "攻击有效性"结论不得越界 | §6.4 第 3 行只给整局弱信号 + `engine_submitted`；结论措辞必须写"提交成功"而非"造成伤害" |
| D3 | **地图不可测项**：`[p2]Small_Island` 无海、矿点少 | 静态块 A 段的"海图禁止项"单局不可测 | H2 判据按"结构正确"而非"时间精确"；不可测项在报告中显式标注"本局不可测" |
| D4 | **prompt 变长风险**：静态段 1038 → 1328 token（+280） | 双 daemon（有效 1.25s/决策）对 `LLM_TIMEOUT_SEC=8` 余量变小 | 单局统计 `daemon_*_timeout`；超出则按 §11 R4 回滚（先砍 D/E 段） |
| D5 | **凭据扫描**：`evidence.jsonl` 落在 attempt 目录内，`b09_game.py:113-114` 全目录扫 token | 命中即整局作废 | 每行走 `client.redact()`（`agent.py:402`） |
| D6 | **未复核的作者统计**：§3.2 的 26 文件扫描类数字（waypoint kind 163/38/17、attack POST 4×404、stance 命中 0 次等）**采信上游陈述，本轮未复现** | 这些数字支撑 §6.4 的"参考实测"列 | 实施时在单局产物中复核一次；复核前不作为硬判据 |

---

## 13. 变更记录

| 版本 | 日期 | 变更 | 作者 |
|---|---|---|---|
| 1.0.0 | 2026-12-08 | 首版。基于 T-20261208-002 任务卡 + T-20261208-001 §13/A11–A15 + 知识文档 §10 + 原版 AI 逆向 + 服务器只读代码/日志扫描，产出 13 章可编码架构。核心裁决：① `rally` 移除（H7）；② 新增 `repair`/`upgrade` 原生 tool + `patrol`/`guard` 近似 tool（TOOLS 10→12）；③ 建造节拍映射为 `build_window` 冷却门、17s 集结映射为 `deferUntilGameMs` 延迟放行；④ 证据双写 `evidence.jsonl` 以规避 32MiB 截断；⑤ 修正任务卡"11 个 tool"与"人类分布 attack 7.7%/attack_move 2.0%"两处口径。 | architect |

---

## 14. v1.0.1 机械自检清单（实施方逐条打勾；全绿才允许开跑）

> **用途**：把 §13.2 的 32 项返工转成**可执行**的检查项。层别沿用 §12.1（L0 静态 / L1 单元 mock / L2 协议 / L3 单局 / L4 离线取证）。
> **执行位置**：L0/L1/L2 在服务器 + 本地 mock 脚本；L3/L4 在单局产物上。**测试脚本一律放本地 `g:\rwrts\re_workspace\`，不进入 `b11_agent/`**（REV-I4）。

| # | 层 | 检查项 | 方法 / 命令 | 期望结果 | 对应审查项 |
|---|---|---|---|---|---|
| C01 | L0 | 工具数 = 14 且不含 `rally` | `python3 -c "import tools;n=[t['function']['name'] for t in tools.TOOLS];print(len(n),n)"` | `14`，名单与 §4.3.1 一致，无 `rally` | REV-H2 |
| C02 | L0 | 14 个 tool 的 schema 合法 | `jsonschema` 轻校验：`additionalProperties=false` 且 `required` 非空 | 14/14 通过 | REV-H2 |
| C03 | L0 | `_translate_rally` 与 `"rally"` dispatch 已删 | `grep -n "rally" b11_agent/strategy.py b11_agent/tools.py` | 无 `_translate_rally`、无 dispatch 项；`tools.py` 无 `rally_tool` 定义 | §4.3.3 |
| C04 | L0 | 静态段字符数 / token 预算 | `python3 -c "import prompt;s=prompt.SYSTEM_PROMPT;print(len(s))"` + §4.4.1 估算器 | 字符 ≈ **3354**（≤3400），token ≈ **1328** ∈ [900,1900] | REV-H5 |
| C05 | L1 | **7 条现役硬规则**逐条可 grep | 对 `prompt.py` 的 `SYSTEM_PROMPT` grep：busy>0 / 至少一个动作工具 / 整数坐标 / tool_calls / expires_at_tick / unavailable / queueUnit | **7/7** 命中 | REV-H6 |
| C06 | L1 | **6 条 §4.8.1 承诺规则**逐条可 grep | grep：8成attack_move / <=12个 / 最多排4个 / 等概率 / 不要用陆兵硬啃 / 只派最近的 builder | **6/6** 命中 | REV-H6 |
| C07 | L1 | 9 条 checklist 去向完整 | 对照 §4.4.2 第二张表逐条 grep | **9/9** 有落点 | REV-H6 |
| C08 | L1 | **`patrol` 返回 2 条意图** | mock：`translate_tool_call("patrol", {subjects:["317"], point:{x:1200,y:900}}, …)` | `len == 2`，两意图 `point` 不同 | REV-H1 / H3 |
| C09 | L1 | **`guard` 返回 2 条意图** | mock：`translate_tool_call("guard", …)` | `len == 2`，kind 依次 `attack_move` / `set_attack_mode` | REV-H1 / H3 |
| C10 | L1 | **队列不坍缩**（核心） | 投递 2 条 → `_drain_pending_intents()` | batch 长度 = **2**（v1.0.0 覆盖写为 1） | REV-H1 |
| C11 | L1 | **两个不同 requestId** | 对 batch 中 2 条调 `fake_submit` | 2 个 requestId **互不相同** | REV-H1 |
| C12 | L1 | **回归保护断言** | 把投递换成 `pending_intents[actor_key]=intent` | C10 **必须失败**（batch 长度 = 1） | REV-H1 |
| C13 | L1 | `intent_id` 不在 `intent` 内 | 检查 `_deposit_intent` 产出的 `record["intent"]` 键集 | 与 §6.2 的 10 键白名单一致，无 `intent_id` | REV-H1（协议安全） |
| C14 | L1 | 显式结构判定生效 | `_is_structure("metalExtractor"/"refinery"/"builder"/"bunker")` / `_is_structure("c_tank")` | 前 4 项全 True、`c_tank` False | REV-M5 |
| C15 | L1 | 冷却门与 upgrade 菜单校验 | mock：冷却门内 build / 无 upgrade 菜单 | 分别抛 `build_reeval_cooldown` / `upgrade_not_in_menu` | §4.8.2 |
| C16 | L1 | `TranslationError` 进 rejection 闭环 | mock：未知 tool 名 | `last_rejections` 出现 `unknown_tool:*` | G5 / §4.7 |
| C17 | L1 | `action_id` 提取带 tool 维度 | 对 repair/patrol/guard/move 各调一次提取 | 分别为 `target_id` / `subjects[0]` / `subjects[0]` / `subjects[0]`，**非空串** | REV-M9 |
| C18 | L1 | 动态摘要 9 字段齐备 | mock `build_context` | 输出含 `phase=`、`build_window=`、`unavailable_player_intents` 等 | §4.5 |
| C19 | L2 | intent 键集符合协议白名单 | 对所有 translator 输出跑 `client.prepare` 前置断言 | commands ⊆ **10 键**、actions ⊆ **7 键** | REV-M2 |
| C20 | L2 | kind ↔ 字段矩阵成立 | 断言 `NativeAgentProtocol.java:34` 的 7 条规则 | 全部满足；`stop`/`set_attack_mode` 仅 `replace` | §6.2 |
| C21 | L2 | 价格表与知识文档一致 | 比对 `_KNOWLEDGE["price"]` 与 §6.5 表 | builder 500 / landFactory 700 / airFactory 1000 / seaFactory 1000 / tank 350 / artillery 900 | REV-M6 |
| C22 | L0 | **禁改区未被动** | `diff` 改动前的 `agent.py:593-620` 段 | 2Hz pending 与 2s 菜单缓存**字节未变** | R9 |
| C23 | L0 | 备份目录在 `b11_agent/` 之外 | `ls /root/rw/b09_probe/sdk/.bak-20261208-002/` | 存在；`ls b11_agent/` **无新增文件** | REV-M8 |
| C24 | L0 | `__pycache__` 已清理 | `ls b11_agent/` | 无 `__pycache__` | REV-I5 |
| C25 | L0 | 改动文件数 = 6 | `sha256sum` 前后 diff | 仅 6 个 `.py` 变化 | REV-M8 / AC9 |
| C26 | L3 | 意图队列在线生效 | `public.jsonl` 的 `llm_intent_submitted` note | 存在，且同一 `subjects` 的多条意图有**不同 `intent_id`** 与**不同 `request_id`** | REV-H1 |
| C27 | L3 | `llm_intents_consumed` 存在 | `public.jsonl` | 存在，`count` 与该 tick 处理条数一致 | §4.8.4.2 |
| C28 | L4 | 证据表 11 行填满 | §6.4 表 | 11 行均有 `verdict` + 证据类型 A/B | REV-H3/H4 |
| C29 | L4 | A 型行有双源佐证 | 逐行查 `events.jsonl`/`state-samples.jsonl` | A 型行 ≥1 个佐证；B 型行**不要求** | REV-H4 |
| C30 | L4 | `attack` 行无请求级归因 | 检索 `hp_dropped`/`target_gone` | **0 命中**；只有整局弱信号与 404 分支 | REV-H3 |
| C31 | L4 | AC4 证据计数 | 统计"可判定证据行" | ≥20 且覆盖 AC3 动作 | REV-M14 |
| C32 | L4 | AC6 样本定义落地 | 报告中同时给出含/剔除引导窗口两组数字 | 两组都在；剔除窗口 = `gameTimeMs < 90_000` | REV-M4 |
| C33 | L4 | AC7 主判据 | `manifest.json` 的 `failure` | `null`；`public.jsonl` 无 `Sharing control due to afk` | REV-M14 |
| C34 | L4 | AC9 SHA 一致性 | 人工比对 spec / manifest / 磁盘 | 三处 `agent.py` SHA 相同 | REV-M13 |
| C35 | L4 | 旧判据已清除 | grep 报告与源码 | 无 `fallbackSubmitted < 86` | AC8 |
| C36 | L4 | 文档"损坏"措辞已清 | grep `铁锈战争终极知识文档` 上下文 | 只剩"健康可读 + SHA `80d0d207…88fb`"；**无 0xFF 副本引用** | REV-M12 |

**自检结论栏（实施方填写）**：

| 项 | 结论 | 执行时间 | 执行人 | 备注 |
|---|---|---|---|---|
| C01–C07（L0/L1） | ☐ 全绿 ☐ 有红项 | | | 红项 → **不开跑** |
| C08–C18（L1） | ☐ 全绿 ☐ 有红项 | | | C10–C12 红 → **不开跑** |
| C19–C25（L0/L2） | ☐ 全绿 ☐ 有红项 | | | 红项 → **不开跑** |
| C26–C36（L3/L4） | ☐ 全绿 ☐ 有红项 | | | 红项 → 按 §12.4 返工 |

---

## 附录 A：9 个核心设计问题的裁决索引

| # | 问题 | 裁决 | 章节 |
|---|---|---|---|
| 1 | prompt 注入方式与时间尺度映射 | 静态段（§4.4 静态块 A–J，逐条带来源）+ 动态段（§4.5，9 字段 + unavailable 段）；时间尺度按"周期 → 条件触发 + 冷却门"映射 | §4.4、§4.5、§4.8 |
| 2 | 降级层精确参数 | patrol：`PATROL_LEG_RADIUS=120`、2 段 append（去点 + 回原位）；guard：`attack_move(replace)` + `set_attack_mode(defensive, replace)`；**用真实 helper + 显式结构类型判定**；均在 prompt 标注 approximation；**依赖 §4.8.4.2 的有序队列** | §4.8.4.3、§4.8.4.4、§6.3 |
| 3 | tool schema 增删改含 rally 裁决 | 增 `repair`/`upgrade`/`patrol`/`guard`；改 `attack_move`(+`staging_ms`)；删 `rally`（函数 + dispatch + translator）；修 `expand` 描述；**TOOLS 10 → 14** | §4.3 |
| 4 | 逐动作证据采集表 | **11 行**（9 原生 + 2 近似）证据表，**按可观测性分 A/B 型**（B 型豁免 events/state-samples 佐证）+ `evidence.jsonl` 行 schema（含 `intent_id`）+ 引擎侧交叉验证 | §6.4、§6.6 |
| 5 | H2 开局校验方法 | 以 `observe.gameTimeMs` 切片统计三个首次出现时点（extractor/工厂/首批兵）；16ms/帧换算；小岛图风险已标注 | §8 H2 |
| 6 | 动作分布可比口径 | LLM tool → 人类 14 类语义的映射表（**§12.3**）+ 口径 ①（336,741 全量，残差 616）+ **剔除 §10.1 开局 90s 引导窗口** | §12.3、§3.5、§12.2 AC6 |
| 7 | 失败降级闭环 | 完整闭环图（含 `TranslationError` 缺口修复）+ **17 条** rejection reason 词表与纠正语（逐条行号）+ **按 tool 分派的 `action_id` 提取** | §4.7、§4.7.1 |
| 8 | 实施步骤 + 验证方式 | **11 步**（0 基线快照 → 1 tools → 2 strategy → **2b 队列改造 + 离线断言** → 3 prompt → 4 agent 其余 → 5 config → 6 静态联检 → 7 单局 → 8 取证 → 9 收尾）；L0/L1/L2 离线自检 → 唯一次 L3 单局 → L4 离线取证；单局命令骨架 + **spec 字段级模板** | §10、§10.2.1、§12.1 |
| 9 | 风险与回滚含 AGENT_SHA 同步 | **16 条**风险；R3 给出 7 步 SHA 同步流程（**先改完再新建 attempt-dir**、`b09_competition.py:96` 自动重算、`pins()`/`verify_state` 校验、`manifest` 记录）；R2 给出无 git 时的文件副本回滚法（备份在 `b11_agent/` 之外）；R15/R16 为 v1.0.1 新增 | §11 |

## 附录 B：本轮实际执行的只读操作清单（供审查复核）

| 类别 | 操作 | 结果 |
|---|---|---|
| 服务器只读 | `base64` 抓取 `b11_agent/6 文件`、`agent-sdk/{client.py,PROTOCOL.md,capabilities-0.2.0.json,agent-api-0.2.0.json}`、`scripts/{b09_game,b09_competition,b09_common}.py`、`configs/b11-bo6-llm.json`、`scripts/{NativeAgentProtocol,NativePlayerProjection,NativeActionChannel}.java` | 全部成功（存 `g:\rwrts\re_workspace\_srv_cache2\`） |
| 服务器只读 | `sha256sum b11_agent/*.py`；`python3 -c "import tools; print(len(tools.TOOLS))"`；`git status`（确认非 git 仓库）；`grep` Java 白名单行；`cat` spec/config | 已记入 §3.2 |
| 服务器只读 | 扫描 26 个 `public.jsonl`：actionType/displayType/supported 分布、upgrade/queueUnit actionId 集合、waypoint kind 分布、productionQueue 字段、提交的 kind 分布、HTTP 错误分布 | 已记入 §3.2 |
| 服务器只读 | 读 `events.jsonl` 的 fact 枚举 + 样本、`state-samples.jsonl` 两份样本、`summary.json` 全部键 | 已记入 §3.2、§6.4 |
| 本地只读 | `decompiled/game/a/{a,i,g,n,d}.java`、`game/n.java`、`units/a/{i,t,u}.java`、`game/units/av.java`；用 Python 解析 jar 常量池取 `u`/`av` 枚举串 | 已记入 §8.1 |
| 本地只读 | `铁锈战争终极知识文档.md`（**已损坏**，从 transcript 恢复 §10）、`T-20261208-001.md`、`AGENT_PROMPT.md`、`_server_HANDOFF_llm_agent_20261208.md`、`_remote_HANDOFF.md`、`notes/{unit_rules,replay_protocol_v2}.md`、`ai-team-workflow/SKILL.md` + `templates/architecture-document.md` | 已记入 §3.1 |
| **未做（明确禁止）** | 跑游戏 / 跑 BO6 / kill 进程 / 碰 cpuset 0-1 / 改服务器任何文件 / 改 SDK `client.py` / 改宿主 Java / 改 `game-lib.jar` | — |
