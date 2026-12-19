# 交接文档：长周期排程 + 自适应休眠（T-20261219-001 / T-20261219-002）

- **doc_id**: `HANDOFF-20261219-SCHEDULING`
- **交接时间**: 2026-12-19 00:50 (+08:00)
- **项目**: B11 LLM Agent —— 让 Agent 学会打一局《铁锈战争》
- **分支目录**: `/root/rw/b11_hybrid_dify/`
- **主线目录（只读，不改动）**: `/root/rw/b09_probe/sdk/b11_agent/`
- **涉及任务**: `T-20261219-001`（最小版：`defer_sec` + `append` 参数透传）、`T-20261219-002`（角色手册强化 + 资金不足自动延迟 + `replan_after_sec` + 自适应休眠）
- **状态**: 实现完成 + 单局验证完成（A02、A03）；**独立执行审查未做**（本轮未安排）；未修改 skills/、主线、机制表、policy_prior
- **前序交接**: `HANDOFF-20261217-B11-HYBRID-DIFY.md` §12（角色分工）、`HANDOFF-20261218-ROLE-SPLIT.md`

---

## 1. 一句话

把 LLM 从“每 2.5 秒醒一次、被迫每轮发动作”改成**一次调用排长计划**：动作工具支持 `defer_sec`（预约未来时点）和 `append=true`（给同一单位队列追加不覆盖）；余额不足且没写 defer 时策略层自动按 `income_rate` 估算改期；`select_skill` 可带 `replan_after_sec` 由 LLM 决定下次调用间隔，安静期休眠 8~15 秒、交战压回 2.5 秒，敌人出现/己方掉血/被拒变化/己方损失/回执被拒时即时唤醒。

## 2. 改动文件与 SHA

| 文件 | 改前 SHA（T-005 后） | 改后 SHA（当前） |
|---|---|---|
| `agent.py` | `8d64baf4ba66dfb28a44b5e9cf135a1ca14567ad613abbb3e6ff855013ec1bef` | `7fa79c345198ad1d85bd2700663f68f08b1226574046a096d74d86a12d88e017` |
| `config.py` | `65e49377ee4188671f502fd32676489256e65e33956604e83986c94fd677b24e` | `b83a60316a0b4963eac549b8d7fe47d49e882b1a63a90fd44c8eca969ae1ddd7` |
| `tools.py` | `a1575b4e7cf6449c27d17b31de3ee2a6d436621d275ffa08f4d6c992eef44d2d` | `4aa247a9fce6e9a61af1aebccab89b65b5adc00ab3d775325d65e738582b3064` |
| `strategy.py` | `fea0ec219ccd281969da0f3722e860dd6ff4758dd1963835d170178200fa7ea5` | `f4ce031f0cd70a113821787feb80b4931703d6dc723446a4ecad4da74f517ec1` |
| `roles/economy_commander.md` | `ff0471d4e18aa56b8477922ec9a2c4437e697d9ffe85a25a8d2260d79352d42f` | `f3b59dc722e43bd27ae1d5a1c542711cc4ed3808f582adbc93437db6c34e4f39` |
| `roles/military_commander.md` | `6271608270b660379201417eab5412408aa921f909752bfe9c4e1af60cefe659` | `bcefab29ffe2ef5c0b41f6e5351cb5c2bde32ad31d366afed7851e2c98b96c09` |
| `test_schedule_args.py` | 新建（36 PASS） | `5d242903ab0044468937e5e4d6d95f0be2792a9e5ec22f1b35db44c1412d4bc8` |
| `prompt.py` | 未改 | `12d74a62a327976e397c225d04f82686859bc54af11ff06f2b104a0263056889` |
| `run_selfcheck.py` / `llm_client.py` | 未改 | `8e12ebd4…` / `c5144d3d…` |

- 改前备份：`/root/rw/b11_hybrid_dify/code/backups/scheduling_20261219/`（7 文件 + `hashes_before.json` + `hashes_after.json`；另保留临时备份 `/tmp/b11_backup_20261219/`）
- **未改**：`skills/` 树 44 文件、主线 9 py、`mechanics_table.json`、`policy_prior/`、`test_role_split.py`、`test_ctx_cache.py`

## 3. 开关、默认值与回滚

| 环境变量 | 默认 | 说明 |
|---|---|---|
| `B11_LLM_ADAPTIVE_SLEEP` | `"0"`（关） | A03 验证时显式设为 `1`；默认关以保证 W7/回归环境逐字节不变 |
| `B11_LLM_IDLE_INTERVAL_SEC` | `8` | 安静期默认休眠秒数，clamp `[2.5, 30]`；LLM 给了 `replan_after_sec` 时优先用 LLM 值 |
| `B11_LLM_ADAPTIVE_COMBAT_INTERVAL_SEC` | `2.5` | 交战期（可见敌人或完整单位受损）上限，clamp `[2.5, 10]`；即使 LLM 设更大也会压到此值 |
| `LLM_ADAPTIVE_MAX_SEC`（代码常量） | `30` | `replan_after_sec` 上限 |
| `B11_ROLE_SPLIT` / `B11_CTX_MODE` / `B11_RECEIPT_MODE` | 沿用 | 不变 |

- 回滚：不设 `B11_LLM_ADAPTIVE_SLEEP`（默认关）即恢复固定 2.5s 休眠；`defer_sec/append/replan_after_sec` 全部是**可选参数**，不传时行为与改前一致；代码回滚可用 `code/backups/scheduling_20261219/` 7 文件覆盖 + 删 `test_schedule_args.py` 并清 `__pycache__`。
- legacy 工具列表 `tools.TOOLS` 与 `tools.SKILL_TOOL` 保持**逐字节不变**（C7b golden / 回滚等价）；排程字段只加在活跃 Skill 路径 `tools_for_skills()` 返回的深拷贝副本上。

## 4. 机制要点

### 4.1 T-20261219-001（最小参数透传）

- `tools.py`：`tools_for_skills()` 对 `SKILL_TOOL` 增加可选 `replan_after_sec`（number 2.5~30）；对 `build/move/attack_move/attack_unit/repair` 增加 `defer_sec`（0~90s）与 `append`（bool）；对 `train/upgrade` 只加 `defer_sec`；描述同步补充排程说明。
- `strategy.py`：
  - `defer_sec` → bundle 顶层 `defer_until_game_ms = observation.gameTimeMs + defer_sec*1000`，同时记 `defer_sec` 供提交时重基；非法值（非数字/bool/NaN/Inf）抛 `ToolValidationError`，>90s 截断到 90s。
  - `append` 解析（bool / `"true"`/`"1"`/`"yes"`/`"on"` / 数字）→ `intent.queuePolicy = "append"`，默认仍 `"replace"`；wire 意图体字段未新增，不污染 SDK 白名单。
  - 意图体未知字段零泄漏（有单测）。

### 4.2 T-20261219-002（提示强化 + 自动延迟 + 自适应）

- **角色手册**：两份手册“工具调用与参数纪律”新增长周期排程三条：资金不足时 `defer_sec = ceil((cost-credits)/收入)` 预约（不允许只写 note 等）；同一 builder 连续建多处时一次发多条 build、后续带 `append=true`；无敌情在 `select_skill` 带 `replan_after_sec`（10~20），交战 2.5~5。两手册互不越界/字数/禁词仍通过 `test_role_split` T02/T12。
- **自动延迟兜底（翻译期）**：`train/upgrade/build` 若 LLM 未写 `defer_sec` 且菜单项 `cost.known=true`、`credits < cost`，用 `income_rate(ledger)` 估算 `sec = (cost-credits)/rate + 0.5s`（下限 1s、上限 90s；ring 不足时兜底 100/s），挂 `defer_until_game_ms`，bundle 标 `auto_defer_reason="insufficient_credits"`；显式 `defer_sec` 优先，不自动覆盖。
  - 说明：A02 排查发现 actions 400 全部是 `native_unavailable_predictive` 而非余额不足回执，因此兜底放在**翻译阶段**（用菜单 cost + 当前 credits 预测），不是 HTTP 400 重试。
- **提交期重基 & 去重**：`agent.py` 解析 bundle 时用最新 `agent_state["_shared_observe"].gameTimeMs` 重新计算 `defer_ms = now + defer_sec*1000`（抵消 API 往返约 1.2s 误差）；自动延迟意图若与 `deferred_intents` 已有同 route+intent_body 则丢弃，receipt 置 dropped，审计 `daemon_X_auto_defer_duplicate_skipped`；自动延迟写独立审计 `daemon_X_auto_deferred`（不改既有 `intent_deposited` 字段）。
- **replan_after_sec**：`agent.py` 从每轮 `tool_calls` 里解析 `select_skill.args.replan_after_sec`，clamp `[2.5, 30]`，作为该轮休眠目标。
- **自适应休眠**（`make_llm_daemon` 内 `_adaptive_sleep`）：
  - `B11_LLM_ADAPTIVE_SLEEP` 关闭时仍 `time.sleep(interval)`；
  - 开启时：若 `visibleEnemies` 非空或**完整单位**（`complete` 为真）`hp<maxHp-0.5` → 交战态，目标 = min(replan 或 2.5, `LLM_ADAPTIVE_COMBAT_INTERVAL_SEC`)；否则安静态 = replan 或 `LLM_IDLE_INTERVAL_SEC`；
  - 按 0.5s 分片睡，每片对比快照触发提前唤醒：`enemy_visible_changed`（可见敌人 id/type 集合变）、`own_unit_lost`、`own_unit_damaged`（hp 下降）、`rejection_changed`（last_rejections 变）、`receipt_rejected`（新出现 rejected/dropped/error 回执）；每轮写审计 `daemon_X_adaptive_sleep`（planned_sec/slept_sec/wake_reason/combat/frame）。

## 5. 测试结果（服务器实测）

| 测试 | 结果 |
|---|---|
| `python3 -B test_schedule_args.py` | **36 PASS / 0 failed**（schema 覆盖、默认 replace、defer clamp/非法值、append 解析、自动延迟、显式优先、wire 白名单、legacy 无排程字段、主动 select_skill 有 replan 且 legacy SKILL_TOOL 不变） |
| `python3 -B test_role_split.py` | **13/13 PASS** |
| `python3 -B test_ctx_cache.py` | **ALL PASS** |
| `python3 -B run_selfcheck.py` | **155/168 PASS + 13 FAIL**；FAIL 集合 `C7a C7c C7f C10a C15f C16a C16d C20f C20h C21b C21c C21f C22b` 与改前基线逐项一致，**无新增** |

- 跑完自检后已清理 `code/b11_agent/__pycache__`。

## 6. 单局验证记录（Small Island 1× 实时，safetyWall=300s，对手 reference_agent）

### A01 — 角色分工 L4 基线（2026-12-18 23:16 +08，本轮之前）

- spec：`research/rounds/ctx-role-split-20261218/A01-spec.json`；产物：`tmp/b09/ctx-role-split-20261218-A01-attempt-001/`
- 结果：failure=null，wall=300.18s，无 LLM 错误/超时；153 次调用（A77/B76），134 条意图；prompt 3,422,397 / cached 2,854,400（83.4%）/ completion 27,315，约 0.734 元；
- 角色指标全部达方向性门槛：B 军事类 93.1%、A 经济类 100% 且无攻击动作、无动作周期 22.4%、跨 daemon 同签名重复 0、cached 83.4%、prefix 两种（economy 34,349 `60f44ac6…` / military 31,417 `cb993fdd…`）；
- 终局：P0 14 单位，P1 仅剩 CC（796/4000 血，被打掉 80%），300s 墙到点。

### A02 — T-20261219-001 最小版验证（2026-12-19 00:19 +08）

- env：`B11_ROLE_SPLIT=1 B11_CTX_MODE=history B11_RECEIPT_MODE=semantic`（自适应关）
- spec：`research/rounds/ctx-role-split-20261218/A02-spec.json`；产物：`tmp/b09/ctx-role-split-20261218-A02-attempt-001/`
- 结果：failure=null，wall=300.18s，无 LLM 错误/超时；148 次调用（A73/B75），125 条意图；prompt 3,437,319 / cached 2,917,888（84.9%）/ completion 29,027，约 0.694 元；
- **`append`**：B 主动用 3 次（`attack_move` #15/#201/#288，t=76.8/161.4/237.4s），请求体确认 `queuePolicy:"append"`，HTTP 200 全部受理；另有 1 条旧 patrol/guard 自带 append。**A 0 次 `build append`**。
- **`defer_sec`**：0 次（0/125 意图，`deferred_intents_released` 0）——LLM 没采纳，只靠可选参数 + 手册一行不够。
- 终局：P0 16 单位，P1 仅剩 CC（2715/4000 血，被打掉 32%），300s 墙到点。
- 顺带发现：t≈214.7s A 与 B 同帧对同一工厂 #9 下生产指令（A 造小坦、B 造侦察），跨线程工厂队列冲突。

### A03 — T-20261219-002 综合验证（2026-12-19 00:32 +08）

- env：`B11_ROLE_SPLIT=1 B11_CTX_MODE=history B11_RECEIPT_MODE=semantic B11_LLM_ADAPTIVE_SLEEP=1 B11_LLM_IDLE_INTERVAL_SEC=8`
- spec：`research/rounds/ctx-role-split-20261218/A03-spec.json`；产物：`tmp/b09/ctx-role-split-20261218-A03-attempt-001/`
- 结果：failure=null，wall=300.21s，无 LLM 错误/超时；**134 次调用（A65/B71）**，124 条意图（build 19 / produce 35 / upgrade 4 / attack_move 36 / attack 26 / move 3 / repair 1）；prompt 3,172,366 / cached 2,673,408（84.3%）/ completion 28,251，约 **0.665 元**；HTTP 200 106 / 400 11 / 404 5（另 2 条未提交）；空响应 2；
- **`replan_after_sec`**：A 56 次（中位 12s），B 69 次（中位 4s；安静期先 15s，交战后 3~5s）；
- **自适应休眠**：安静期（combat=False）22 次，planned 中位 12s、slept 中位 9.75s，共睡 189.5s；交战期 112 次，planned 中位 2.5s、slept 中位 1.0s，共睡 138.5s；唤醒原因：`own_unit_damaged` 52、`enemy_visible_changed` 18、`rejection_changed` 16、`own_unit_lost` 13、`timer` 35。总调用 134，低于 A01（153）与 A02（148），但本局 100s 后长时间交战，自适应被压回 2.5s + 事件唤醒，总降幅约 10%（安静期约降 2/3）。
- **`defer_sec`**：显式调用 12 次（build 2、train 6、upgrade 4）；其中 4 次 upgrade 因 LLM 写了不存在的 actionId（`extractorT2_0` / `110`）被 `action_not_in_actor_menu` 验证拦截；有效显式延迟 8 条。
- **自动延迟兜底**：触发 5 次（build 3、produce 2），0 次重复跳过；全部到点释放，3 次 200 成功、2 次 400（目标已不可用）。
- **延迟汇总**：deposited with defer = 13（8 显式 + 5 自动）；`deferred_intents_released` 11 次释放 11 条（8 条 200、3 条 400），2 条（t≈288/292s）到 300s 墙尚未释放。
- **`append`**：B 主动用 5 次（全 `attack_move`，t=149/222×2/249/285s），请求体 `queuePolicy:"append"` HTTP 200；连旧 patrol/guard 共 6 条 append 请求全部 200。**A 仍 0 次 `build append`**（builder 连续建矿链未被 LLM 触发实测）。
- 验证错误：4 次 `daemon_A_tool_validation_error`，全是 upgrade 的 actionId 不存在（非排程 bug）。
- 终局：P0 **18 单位**（2 矿 T2、1 矿 T1、2 陆厂、3 炮塔、4 builder、5 小坦），P1 仅剩 CC（**2225/4000 血，被打掉 44%**），300s 墙到点。

## 7. 红线复核

- `skills/` 树 44 文件零改动；`mechanics_table.json`、`policy_prior/`、主线 `/root/rw/b09_probe/sdk/b11_agent/` 零改动；
- `prompt.py`、`run_selfcheck.py`、`llm_client.py`、`test_role_split.py` 未改；
- legacy W7 工具列表 `tools.TOOLS` / `tools.SKILL_TOOL` 未加任何排程字段（C7b golden 保持 PASS）；
- 自适应默认关，不改变既有测试/回滚路径；新增可选参数不传时行为同改前。

## 8. 已知问题 / 遗留

| 问题 | 说明 | 建议 |
|---|---|---|
| A 未用 `build append` | 手册已写但 LLM 一次没用，builder 链式建造未实测 | 下一轮给更强模板或策略层同 builder 自动 append 下一处矿 |
| upgrade actionId 幻觉 | A 4 次 upgrade 写了 `extractorT2_0`/`110`，被校验拒 | 在上下文里直接给可用 actionId 列表/让 LLM 复制菜单 id |
| deferred 释放后 400 | 11 条释放中 3 条 400（目标/位置/工厂当时不可用） | 释放时检查目标有效性或失败后有限重试 |
| 交战期调用节流有限 | 交战 2.5s + 掉血等事件频繁唤醒，A03 总调用只降约 10% | 可考虑合并同类伤害事件、交战冷却或更细的唤醒抑制 |
| A/B 共享工厂冲突 | A02 t≈214.7s 两线程同帧对同一厂 #9 下 train（A03 未专门检查） | 跨线程工厂占用互斥 |
| W7 anchor NameError | 既有且未修（`SKILL_LAYER_ENABLED=False`） | 见 task-card-T-20261218-006 |
| `__pycache__` | 每跑 `run_selfcheck.py` 会重建 | 每次跑完 `rm -rf code/b11_agent/__pycache__` |
| 独立审查未做 | 本轮无独立执行审查记录 | 如流程要求，另开审查 |
| 产物位置 | A01/A02/A03 都在 `sdk/tmp/b09/…-attempt-001/`，未复制到 `research/attempts/` | 如需归档按既有流程搬移 |

## 9. 下一步建议（均需人类批准）

1. 决定是否把 `B11_LLM_ADAPTIVE_SLEEP` 默认改为 `1`（目前默认 `0`，验证局显式开）。
2. 强化 `build append`（模板或策略层自动排队）并复测 builder 连续建造。
3. 修 upgrade actionId 幻觉与 deferred 释放后 400。
4. 给自适应休眠补离线单测（模拟共享 observe 变化触发各 wake_reason）。
5. 处理 A/B 共享工厂队列冲突。
6. 若流程需要，补独立执行审查并归档。

## 10. 证据与文件位置

- specs：`/root/rw/b09_probe/sdk/research/rounds/ctx-role-split-20261218/A01-spec.json`、`A02-spec.json`、`A03-spec.json`
- 尝试目录：`/root/rw/b09_probe/sdk/tmp/b09/ctx-role-split-20261218-{A01,A02,A03}-attempt-001/`（`native/host/public/{public.jsonl,summary.json,evidence.jsonl}`、`native/host/state-samples.jsonl`、`run-state.json`）
- 改前备份：`/root/rw/b11_hybrid_dify/code/backups/scheduling_20261219/`（含 `hashes_before.json` / `hashes_after.json`）
- 回归脚本：`/root/rw/b11_hybrid_dify/code/b11_agent/test_schedule_args.py`
- 本轮临时分析脚本：`/tmp/an_a03.py`、`/tmp/mon_a03.py`、`/tmp/mon_a02.py`、`/tmp/an_a02*.py`；运行日志 `/tmp/b09-a02-run.log`、`/tmp/b09-a03-run.log`
- 本地 Windows 导出（供人看）：`d:\rwrts\llm_trace_ctx-role-split-20261218-A01\`（含 `index.html` 左右对照页）
