# 实现报告 — 意图层落地（IMPL-20261209-002）

```yaml
report_id: IMPL-20261209-002-PLAYER-INTENT-LAYER
task_id: T-20261208-002
architecture_baseline_version: ARCH-20261208-002-PLAYER-INTENT-LAYER (v1.0.2, approved)
review_baseline: REV-20261208-002-ARCH-03 (PASS)
implementer: engineer-b11
implemented_at: 2026-12-09
server: 189.24.93.63
server_dir: /root/rw/b09_probe/sdk/b11_agent/
backup_dir: /root/rw/b09_probe/sdk/b11_agent_backup_impl20261209/
game_run: 未运行（本轮只做代码实现 + 离线自检，单局覆盖验证留待后续阶段）
```

---

## 1. changed_files（修改前后 SHA256）

| 文件 | 修改前 SHA256（=服务器原文件=备份目录） | 修改后 SHA256（=本地上传件，已双向核对） | 大小变化 |
|---|---|---|---|
| `agent.py` | `a07fc50a442d96a6828940baa0d776d2fd6e685cbbf3a0285e76eba2581424e3` | `77141348990132145b0e1b71effc22c3b7667d4ac5a1b6000b16b1307770a0cc` | 35132 → 42863 B |
| `config.py` | `609c4cdf28674730b10a1ae7dbe0885c5cbfcd510eaac6dc2106852b5dd60e6e` | `de2df2ca3e2452973167f2cee766cf502260bb4a50a27cd5bf7e929e91f9d646` | 5913 → 6768 B |
| `tools.py` | `56c1484fc8d35879d1823f31230578d15b6d18f740b8ae519b8a63f98e1702b9` | `2126c222bbeeef66f1fde174a0218970b48abc3a25f25201303e4bb306203e7b` | 10710 → 14138 B |
| `strategy.py` | `de5c1afb42c8b6443aefdbfe04cd0a4132212391ed32d26870be5ec0bcb1cfec` | `a40e85b6afd5d07da02140d69f6c1fb89c78bb76aaf00ce3f55b86e7d79559ad` | 22341 → 28505 B |
| `prompt.py` | `ac9362a9e1d14ce7865d6f0ce5800d52efcd0f2f8fea44f201b950d49eda23bb` | `c86beaddfbcbc8d37297c7af3ee4a9406e01f98ff8a2f8ad85d771cc754aba1a` | 11558 → 13051 B |
| `llm_client.py` | **未修改**，SHA 保持 `e0ef9eeabda4374788d35882618fd637061995239dbb5c6c9f5ab26ec0049a49`（架构 §5 要求） | 同左 | 不变 |
| `idle_agent.py` | **未修改**（不在 approved_scope 6 个 .py 清单内，见 deviations D1），SHA `e9e49edfd73df1083ff95cd14ed7efde7fd3c2818e3c0190afd969e41598c71f` | 同左 | 不变 |

上传前服务器核对：`agent.py` 修改前 SHA 与架构文档 §1 记录的 `a07fc50a…` 完全一致；5 个待改文件已 `cp -p` 到备份目录，备份目录 SHA 与原文件逐一相同（见 §4 服务器输出）。`__pycache__` 已在实施前清理、自检后再次清理（最终 `ls -la` 中无 `__pycache__`）。

服务器目录中另有一个历史文件 `agent.py.bak_phase2_crash`（29639 B，2026-12-07 22:37，早于本轮基线），不在 approved_scope 内，未触碰、未删除，仅记录。

## 2. change_summary（按架构文档章节对应）

### 2.1 §10 W1 队列与作用域（agent.py + config.py）
- `main()` 内声明全部队列状态（全部闭包作用域，无模块级状态）：
  `pending_intents: dict[str, deque]`、`pending_intents_lock`、`deferred_intents: list`、`deferred_lock`、`seq_counter = itertools.count(1)`、`active_intents: dict[str, dict[str, float]]`（嵌套两层）。
- `make_llm_daemon` 新签名按 §6.2 扩为 9 参数（`daemon_id, user_id, agent_state, pending_intents, pending_intents_lock, deferred_intents, deferred_lock, seq_counter, audit`）；两处 daemon 线程创建点（原 :514-516 / :531-533）均改为完整传参。
- 原 :281-292 的覆盖写 `pending_intents[actor_key] = sdk_intent` 改为 **IntentEnvelope append**：每个 SDK intent 包装为 `{intent_id, seq, actor_key, route, intent, defer_until_game_ms}`（§6.1），立即意图 append 进 `pending_intents[actor_key]` 的 deque，带 `defer_until_game_ms` 的进 `deferred_intents`；同一 actor 的多条意图（patrol/guard 两段）不再互相顶掉。
- `intent_id`（`i-000001` 格式）与 `seq` 只存在于 envelope 层，不进入 `intent` 的 10 键白名单。
- config.py 新增队列上限常量：`PENDING_QUEUE_MAX_PER_ACTOR`（默认 8，env `B11_PENDING_QUEUE_MAX_PER_ACTOR`）与 `DEFERRED_QUEUE_MAX`（默认 64，env `B11_DEFERRED_QUEUE_MAX`）；超限丢最旧并在 audit 落 `*_overflow_drop_oldest`。
- W1 自检（§10 W1）：服务器 `grep -n '_deferred_intents\|agent._deposit_intent\|to_consume' agent.py` 输出 `GREP_CLEAN`（零命中）。

### 2.2 §10 W2 主循环闭合（agent.py）
- 原 :638-640 快照消费改为 §6.3 契约：① deferred 按 `game_ms >= defer_until_game_ms` 放行（audit `deferred_intents_released`）→ ② 按全局 seq 归并 `batch`（跨 actor `pop` + `sort(key=seq)`）→ ③ 逐 envelope 消费。
- 原 :646-662 单指纹改为 **嵌套多指纹去重**：`active_intents[actor][fp] = now_wall`；命中相同指纹只刷新 TTL 并 audit `llm_intent_dedup_skip`；新指纹才 `submit()`，每条 envelope 一个 request_id（submit() 本身未改，仍由 `main()` 闭包提供）。
- 原 :664-670 audit 改为 `{"note": "llm_intents_consumed", "count": len(batch), "intent_ids": [...], "frame": ...}`（保留 AC7 要求的 `llm_intents_consumed` 事件名）。
- 原 :673-678 TTL 清理改为 §6.4 两层嵌套清理（fp 过期删除 → 空 actor 删除），audit `llm_intents_expired` 带 `count` 与 `fps`。
- 原 :681-682 fallback 抑制改为 `if any(active_intents.values()):`。
- 原 :717-735 telemetry 按 §6.5：`consumedThisTick=len(batch)`、`pendingIntentsDepth=sum(len(q) for q in pending_intents.values())+len(deferred_intents)`（持锁读取）、`activeActors=len(active_intents)`；保留原有 `submitted/fallbackSubmitted/llmConsumed` 字段；`to_consume` 全文件零残留。

### 2.3 §10 W3 工具与降级（tools.py / strategy.py / prompt.py）
- tools.py：TOOLS 10 → **14**，新增 `repair / upgrade / patrol / guard` 四个 tool schema；`rally_tool` 定义与 `rally` 工具彻底删除（原 TOOLS 中本就没有 rally，schema 定义函数也已删除）；docstring 更新。
- strategy.py：dispatch 删除 `rally`、新增 `patrol/guard/repair/upgrade` 四个 translator：
  - `_translate_patrol`：拆为两段 attack_move（去程 `queuePolicy=replace` 到目标点，回程 `queuePolicy=append` 回首个移动主体的当前坐标）；`loops` 1–3 可选（默认 1）；结构体/建筑被过滤（新 helper `_mobile_subjects`，与 set_attack_mode 共用同一 `_structure_marks` 清单）。
  - `_translate_guard`：拆为 attack_move 到点（append）+ `set_attack_mode defensive`（replace）两条 envelope。
  - `_translate_repair`：commands 路由 `kind=repair + targetId`，校验 target 必须在己方 ownedUnits 内。
  - `_translate_upgrade`：actions 路由，校验 actor 在己方、actionId 在 actor 当前菜单中且为 upgrade 类、`valid()`（visible/locked=false/available）且 supported。
  - `_translate_set_attack_mode` 重构为复用 `_mobile_subjects`（行为不变）。
  - 兼容层 `parse_llm_json / translate_strategy`（phase-1）未动。
- prompt.py：SYSTEM_PROMPT 整体替换（§10 W3）：新增「可用动作与不可用动作（硬边界）」段——显式标注 `reclaim / load_into / load_up` 结构性不可用、`rally` 已移除及其替代语义（进攻节奏由 attack_move/move 时机控制）；新增「近似动作（approximation）」段说明 patrol/guard 的两段降解及其局限（行进中会自动交战、非无声绕圈；guard 到点后 defensive 驻守）；Tool 使用规则更新为 14 工具并加入 patrol/guard/upgrade/repair 的参数约束与队列 FIFO 说明；人类分布锚点（move 类 ~76%、attack 点名 <8%）保留并可追溯至任务卡 B11 依据；删除了已失效的 `expires_at_tick` 段（工具 schema 中不存在该字段，属遗留误导文本）。

### 2.4 §10 W4 证据与 AC6（agent.py）
- 新增 `evidence.jsonl`（out 目录，模式 "x"）：每条 LLM 已提交 envelope 一行，字段含 `intent_id / request_id / seq / actor / route / kind / frame / gameTimeMs / httpStatus / result / evidenceType`。
- A/B 型证据分型（§12.2）：`stop / set_attack_mode` 为 B 型，行内带 `"engine_submitted_only": true`，不伪造状态差异；其余 kind 为 A 型（要求后续阶段采集前后状态差异）。reclaim/load_into/load_up 不会被提交，天然无 evidence 行（由 prompt unavailable 清单承担拒绝闭环）。
- AC6 同总体判据数据支撑：`summary.json` 新增 `llmSubmittedEnvelopes`（=llmConsumed，分母）、`llmSubmittedByKind`（逐 kind 计数，分子）、`evidenceRows`（A/B 行数）；telemetry 每行带 `evidenceRows`。336,741 人类基线不出现在任何分母计算路径中，仅作对照。

### 2.5 明确未做的事（边界）
- 未跑游戏、未启动/停止任何进程、未调 LLM API、未读/未输出 DEEPSEEK_API_KEY 值。
- 未改 `client.py`、`agent-sdk/`、宿主 Java、BO6 基线、G: 盘、cpuset；未 kill 任何进程。
- 未动 `idle_agent.py`、`llm_client.py`、`README.md`、`agent.py.bak_phase2_crash`。
- 服务器上除 5 个 .py 覆盖、备份目录、`__pycache__` 清理外未创建/修改任何文件（自检脚本经 stdin 管道执行，未在服务器落盘）。

## 3. tests_executed（离线自检清单 + 真实输出摘录）

### 3.1 架构 §8.1 自检（本地，`D:\rwrts_recovery\verification\offline_selfcheck_v102.py`，针对只读快照，确认基线缺陷断言仍成立）

```text
CHECK baseline_static_defects_confirmed: PASS
CHECK ordered_queue_multi_intent: PASS
CHECK old_overwrite_regression_guard: PASS
CHECK deferred_intents_declared_written_read: PASS
CHECK nested_active_intents_ttl: PASS
CHECK telemetry_batch_and_depth: PASS
CHECK closure_scope_no_module_level_deposit: PASS
CHECK ac6_same_population_pass_case: PASS
CHECK ac6_same_population_fail_case: PASS
CHECK ac6_baseline_not_denominator: PASS
ALL_CHECKS_PASS
```

### 3.2 实现级自检（实现后代码；本地 Python 3.x 预跑 8 项，服务器 Python 3.11.2 全量 9 项；脚本经 stdin 执行，未在服务器创建文件）

服务器真实输出（CWD=`/root/rw/b09_probe/sdk/b11_agent/`）：

```text
CHECK static_no_old_defects: PASS            # to_consume/_deposit_intent/_deferred_intents 零残留；len(batch)/嵌套TTL/FIFO排序/deferred 放行/envelope 字段齐备
CHECK closure_scope_signature_v102: PASS     # make_llm_daemon 9 参数签名与 §6.2 完全一致；无模块级 deposit helper
CHECK config_ttl_and_queue_limits: PASS      # INTENT_TTL_WALL_SEC=30；队列上限常量存在
CHECK tools_14_no_rally: PASS                # 14 工具、无重名、rally 不存在、rally_tool 定义已删除
CHECK strategy_degradation_rules: PASS       # patrol=2 段(replace+append, 回程锚点=主体当前坐标, 结构体被过滤, loops=2→4 段); guard=2 段(attack_move append + defensive); 结构体-only guard 报 ToolValidationError; repair 校验 owned target; upgrade 校验菜单 upgrade 类 actionId; rally=unknown_tool; train 回归不变
CHECK queue_model_fifo_dedup_ttl_deferred: PASS  # 端到端模型: 4 envelope 全局 seq 有序提交、同指纹重发全去重、嵌套 TTL 只删过期、deferred 到期放行
CHECK ac6_evidence_instrumentation: PASS     # summary 暴露 llmSubmittedEnvelopes/llmSubmittedByKind/evidenceRows; A/B 分型与 engine_submitted_only 存在
CHECK prompt_unavailable_and_degradation: PASS
ALL_IMPL_CHECKS_PASS
```

（本地预跑时 `closure_scope_signature_v102` 为 SKIP——本机无 SDK `client.py`，`import agent` 不可用；该项在服务器全量通过。）

### 3.3 服务器静态检查真实输出

```text
python3 --version                  → Python 3.11.2
python3 -m py_compile agent.py config.py tools.py strategy.py prompt.py llm_client.py
                                   → PY_COMPILE_OK (rc=0)
grep -n '_deferred_intents\|agent._deposit_intent\|to_consume' agent.py
                                   → GREP_CLEAN（零命中，§10 W1 自检要求）
grep -n 'def make_llm_daemon' …    → 123:def make_llm_daemon( ；两处 daemon 创建点（:610/:628）均含 deferred_intents, deferred_lock, seq_counter, audit
```

### 3.4 服务器最终状态

- `__pycache__` 已清理（最终 `ls -la` 无 `__pycache__`）。
- 备份目录完好：`b11_agent_backup_impl20261209/agent.py` SHA 仍为 `a07fc50a…`。
- 修改后 7 个 .py SHA 见 §1 表（llm_client.py、idle_agent.py 未变）。

## 4. 服务器操作原始输出摘录（关键步骤）

```text
sha256_before:
  a07fc50a442d…2581424e3  agent.py     ← 与架构文档 §1 记录一致，基线未被漂移
  609c4cdf2867…dd60e6e    config.py
  e9e49edfd73d…41598c71f  idle_agent.py（未改）
  e0ef9eeabda4…ec0049a49  llm_client.py（未改）
  ac9362a9e1d1…eda23bb    prompt.py
  de5c1afb42c8…b0bcb1cfec strategy.py
  56c1484fc8d3…e1702b9    tools.py
mkdir backup: BACKUP_DIR_OK ; cp_backup: CP_OK
backup sha256 与原文件逐一相同（5/5）
ps aux | grep corrodinggames → 0（无游戏进程）
```

## 5. known_issues

1. **deferred 队列本轮无生产者**：rally 移除后，当前 strategy 不再产生任何带 `defer_until_game_ms` 的意图，机制保留且已通过模型自检，但运行期 `deferred_intents_released` 预计不会出现。按 §11 风险表，telemetry 的 `pendingIntentsDepth` 可监控其长期非零异常（长期非零 → 关闭延迟放行）。
2. **repair/upgrade 的引擎侧语义未实测**：repair 走 `kind=repair+targetId`、upgrade 走 actions 菜单 actionId，均为 T-20261208-001 判定的"原生可达"，但本轮不跑游戏，实际 200/字段白名单匹配留给单局验证（AC3/AC5 取证阶段）。
3. **patrol/guard 降级依赖 `queuePolicy=append` 的两段不被引擎合并**（T 卡 open_question 2 提到 PROTOCOL append 用 packet.e 稳定追加）。若单局中发现两段被合并/顶掉，fingerprint 去重会按设计允许重发，但取证时可能只见到一段位移——留待 H3 探针判定。
4. `agent.py.bak_phase2_crash`（历史遗留备份文件）留在服务器目录中，未触碰。

## 6. deviations（与架构文档的字面差异及处置）

| # | 偏差 | 处置 | 依据 |
|---|---|---|---|
| D1 | 快照/服务器实有 **7 个 .py**（多出 `idle_agent.py`），架构 approved_scope 写"6 个 .py" | 只改清单内的 6 个中的 5 个（llm_client.py 文档要求不改）；`idle_agent.py` 不改不删，原样保留 | 任务卡指示"以架构文档清单为准，不确定的文件不要改并说明" |
| D2 | 架构 §5 写 `INTENT_TTL_WALL_SEC`"已是 30"，实际基线默认是 **90** | 按架构 §11"TTL 从 30s 起"的意图改为默认 30（env 可覆盖），并在 config.py 注释中记录此偏差 | 架构意图明确为 30；改动在 approved_scope 内 |
| D3 | 架构 §5 写"工具数 10 → 14"，§10 W3 写"工具数 12 → 14"（文档内部不一致）；实测基线 TOOLS=10 且 rally 本就不在 TOOLS 里 | 以"10 → 14（+repair/upgrade/patrol/guard）"执行；rally_tool 定义函数一并删除以满足"删 rally" | 结果与两处表述的目标状态一致 |
| D4 | 架构 §8.1 自检脚本含 `baseline_static_defects_confirmed`（断言基线缺陷仍在特定行号），实现后对**新代码**不可能通过该项 | §3.1 对只读快照原样跑（PASS，证明行号未漂移）；对实现后代码新增实现级自检脚本（§3.2/§3.3），覆盖同一批闭合点 | 12.1 的"基线行号断言仍成立"由 3.1 满足 |
| D5 | prompt.py 删除了遗留的 `expires_at_tick` 段 | 该字段不在任何 tool schema 中（additionalProperties=false），属误导 LLM 的死文本；删除属于"整体替换静态段"授权范围 | §5/§10 W3 |
| D6 | §3.1 行号在实施前全部核验成立（无需调整定位）；实现后行号自然漂移（如 `def make_llm_daemon` 120→123），属实现预期 | 已记录实现后锚点：签名 :123、两处传参 :610/:628 | — |

## 7. remaining_work（移交后续阶段）

1. **单局覆盖验证（§10 W5 / §12.2 / AC3·AC5·AC6·AC7）**：跑 1 局，逐动作采集游戏内状态变化证据（A 型证据前后状态差异；B 型 stop/set_attack_mode 记 `engine_submitted_only`），统计 AC6（分母=evidence.jsonl 中 LLM 已提交 envelope 数，move≥60%、attack≤15%）。跑前清 `__pycache__` 与旧 work/build，API key 内联 env，不碰 cpuset 0-1。
2. H3 探针：patrol 两段 attack_move 是否产生往返位移、guard 是否产生位移+stance 变更（§12.2）。
3. H2/H1：开局正确性（extractor≤30s、工厂≤60s、首批兵≤90s）与动作分布对照。
4. AC9：`AGENT_SHA` 更新后与 spec 内 benchmark-a 一致性比对（跑局时由 runner 记录的 sourceSHA256 核对 §1 表）。
5. 若人类要求关闭 REV-02 继承的 MEDIUM/LOW 项（I-02），需另开任务。

---

*本报告不含任何密码或密钥；服务器凭据仅存在于 %TEMP% 临时脚本中，未写入本工作区任何文件。*
