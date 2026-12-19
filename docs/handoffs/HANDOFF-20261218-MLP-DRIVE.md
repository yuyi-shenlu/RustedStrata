# 实现报告：T-20261218-005 MLP 实盘驱动模式（`POLICY_PRIOR_MODE=drive`）单局验证

- **版本**: v1.0（2026-12-18 16:35 +08:00）
- **任务卡**: `task-card-T-20261218-005-MLP-DRIVE-MODE.md`
- **人类指令**: 「现在让mlp实际去打一局 你给我实时汇报对局情况」（2026-12-18 16:23）

## 1. 一句话结果

新增 `drive` 模式（MLP 从规则候选中选技能、LLM 只能在所选技能工具范围内落单），在受控对局 `mlp-drive-20261218-A01` 跑满 300s；链路端到端生效（153 次 MLP 选技能、537/537 次 `skill_selected == MLP 首选`、拦截 4 次越权 `upgrade`、影子日志 1,558 条零泄漏、延迟 p95 2.3ms），但暴露出**打分口径的集合包含支配缺陷**：`10_opening_economy` 的动作集合包含 `40_production/20_expansion`，导致 MLP 全程只选经济（153/153），整局没有任何战斗命令。

## 2. 语义口径（重要）

MLP 的输出是 13 类动作类型概率，只能对 `rule_router` 候选技能打分，**不能生成动作参数**。因此 `drive` 并非"纯 MLP 无 LLM"，而是：

- MLP：每周期在完整候选集上取 `scores` 最大的候选技能 → 作为本周期唯一技能；
- LLM：降级为执行器，被要求 `select_skill(锁定技能)` 且只能调用该技能在 `skills/_shared/tool_scopes.md` 中允许的工具；越权动作被丢弃并记 `drive_out_of_scope`；
- MLP 无帧缓存 / degraded / 无候选 → 该周期 idle，不回落 LLM 自由决策，也不猜测；
- 双门控不变：`B11_DECISION_SHADOW=1` 且 `B11_POLICY_PRIOR_MODE=drive`。

## 3. 变更清单（服务器 `/root/rw/b11_hybrid_dify/code/b11_agent/`）

| 文件 | 赛前（T-004） | 本局运行版 | 当前（战后修复） | 说明 |
|---|---|---|---|---|
| `agent.py` | `7a3bac13…` | `d2e31949…` | `87cf7455…` | +170 行：helpers `_drive_choose_skill`/`_drive_filter_tool_calls`；daemon drive 选技能块（在 shadow 记录块之后、LLM 调用之前，先保留完整候选给影子日志，再裁剪 `candidates` 并给 `context` 追加 `[MLP_DRIVE]` 指令）；响应过滤块（在原始 `tool_calls` 审计之后、`validate_skill_scope` 之前）；`_policy_prior_mode/_active/_cycle_prior` 与主循环 `_mlp_frame` 纳入 `drive`。战后修复只改 `drive_idle` 审计键 `status`→`prior_status` |
| `config.py` | `bcc7caa3…` | `c39156a3…` | `c39156a3…` | 合法值加 `drive`；默认仍 `off` |
| `test_mlp_drive.py` | — | `e4d5ce6f…` | `e4d5ce6f…` | 新增 12 项 |

备份：`code/backups/mlp_drive_20261218/{agent.py.bak-pre-drive（7a3bac13…）, config.py.bak-pre-drive（bcc7caa3…）, agent.py.drive-run-d2e31949}`。
回滚：拷回两个 `.bak-pre-drive` 即回到 T-004 完成态。

## 4. 测试与探针

| 项目 | 结果 |
|---|---|
| `test_mlp_drive.py` 本地 / 服务器 | 12/12、12/12 PASS |
| `test_mlp_shadow_v2.py` 本地 / 服务器 | 27/27、27/27 PASS |
| `run_selfcheck.py`（服务器，打完补丁后） | 143/156 PASS，13 FAIL 与基线集合逐项一致 |
| 默认值 | `POLICY_PRIOR_MODE=off`、`DECISION_SHADOW=False`（环境变量未持久化） |

## 5. 真实对局 `mlp-drive-20261218-A01`

- 时间：16:26:27 → 16:31:37（wall 300.1s，触及 300s 安全墙，`reason=world_closed`）；`manifest.failure=null`、`sourceWindowStable=true`；B11 host vs reference_agent，Small Island 1x；环境 `B11_DECISION_SHADOW=1 B11_POLICY_PRIOR_MODE=drive B11_CTX_MODE=history B11_RECEIPT_MODE=semantic`。
- host 提交 **67** 条意图：build 23、produce 43、move 1（**零 attack/attack_move/set_attack_mode**）；LLM 调用 153 次、tokens 4,904,140（prompt 4,882,821 / cached 4,096,256 / completion 21,319）。join 提交 3 条（与上局 4 条同量级）。
- 驱动：`drive_pick` 153 次**全部**为 `10_opening_economy`；`drive_override` 153 次；`no_action` 80（LLM 响应里没有落在锁定技能作用域内的动作 → 该周期不出单）；越权丢弃 `upgrade`×4（`drive_out_of_scope`）；`drive_idle` 0 条（见 §6 战后修复）。
- 影子日志：1,558 条（`ok` 1,516、`skipped/no_frame_cache` 42）；`mlp_prior.candidate_ids == skill_candidates` 1,558/1,558；`ok` 记录 `scores/rule_scores/candidate_ids` 等长 1,516/1,516、分数∈[0,1]、`model_sha256` 全部 `35f03e6c…`；`prev_valid=true` 1,516/1,516；`skill_selected` 537 条全为 `10_opening_economy`，与 MLP 首选一致 537/537。
- 推理延迟：p50 1.123ms、p95 2.336ms、p99 7.223ms、max 22.721ms（1 次尖峰 >10ms，p95 仍远低于门槛）。
- 泄漏检查：`mlp_prior` 与模型 SHA 在 `summary/telemetry/evidence/public` 中均 0 命中。
- 候选集：2 个 1,129 次、1 个 153、4 个 192、3 个 42；出现过的技能只有 `10/20/30/40/80`（**从未出现 70_combat_attack、60_defense、50_recon、90_emergency**）。
- 对照上一局（shadow，LLM 自由决策，274.4s）：114 条意图，含 attack 16 / attack_move 13 / set_attack_mode 6 / build 46 / produce 31 / move 2。**注意**：两局对手相同但局面/时长不同，不能直接当胜负 A/B。

## 6. 问题与修复

- **打分口径集合包含支配**：`scores[skill] = Σ_{a∈skill_actions(skill)} P(a)`。
  - `10_opening_economy{ build, move, produce } ⊇ 40_production{ produce }`、`⊇ 20_expansion{ build, move }`：双候选记录 1,356 条中 `10 > 40` **恒成立**；
  - 同理 `90_emergency ⊇ 60_defense`（以及 `70_combat_attack{attack,attack_move,move}` 与 60/90 有交集关系）；
  - 结果：候选里只要有 `10`，MLP 实质必然选 `10`。决策确实发生了改变——例如 tick 11972 规则分 `30_tech_upgrade 55 > 20_expansion 50 > 10/40 45`，MLP 分给 `10` 0.599 最高、`30` 只有 0.380，drive 于是选了 `10`——但方向被口径锁死。
- **战场刺激不足**：`rule_router` 本局未产出战斗类候选（可能因 MLP 锁经济、无接敌触发），故 drive 局没有战斗指令。下一轮若继续 drive 实验，需要先解决打分口径 + 在候选里包含战斗技能的情况下观察。
- **审计键名冲突（已修复）**：`drive_idle` 审计行原先写 `"status": prior_status`（字符串），`audit()` 把 `status` 当 HTTP 状态码执行 `>= 400`，在 frame=0 帧缓存未就绪时抛出 `TypeError: '>=' not supported between instances of 'str' and 'int'`，每个 daemon 各 1 条 `uncaught_exception`（catch-all 睡 5s 自动恢复，缓存就绪后不再进入 idle 分支）。战后把键名改为 `prior_status`，已上传（`agent.py 87cf7455…`）并复测 12/12、27/27 PASS；不影响本局行为（仅审计路径）。

## 7. 产物索引

- 服务器 attempt：`/root/rw/b09_probe/sdk/research/attempts/mlp-drive-20261218-A01/`；spec：`research/rounds/mlp-drive-20261218/A01-spec.json`
- 本地证据：`D:/rwrts_recovery/work_b11_mlp/drive_20261218/evidence/`（manifest、decision_shadow.jsonl、summary.json、telemetry.jsonl、evidence.jsonl、public.jsonl）
- 脚本：`work_b11_mlp/launch_mlp_drive_20261218.sh`；`drive_20261218/patch_drive.py`；`drive_20261218/agent_drive_prod.py`（当前部署版）；`drive_20261218/code/b11_agent/test_mlp_drive.py`；收尾分析输出 `drive_20261218/server_postcheck.txt`
- 服务器文档：`/root/rw/b11_hybrid_dify/HANDOFF-20261218-MLP-DRIVE.md`

## 8. 变更日志

| 时间 | 版本 | 说明 |
|---|---|---|
| 2026-12-18 16:35 | v1.0 | 首版：drive 实现/测试/单局验证/缺陷与修复/产物索引 |
