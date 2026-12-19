# 交接文档：obs-sdk-v1 数据 schema 对齐（T-20261218-001 完成）

- **doc_id**: `HANDOFF-20261218-OBS-SDK-V1`
- **交接时间**: 2026-12-18 +08:00
- **项目**: B11 LLM Agent —— MLP shadow proposer 前置基础设施修复
- **关联任务**: T-20261217-001（MLP shadow proposer，HUMAN_DECISION 冻结中）、T-20261218-001（本任务，已完成实施）
- **冻结架构**: `ARCH-20261218-001-OBS-SDK-V1.md v1.1 FROZEN`（执行审查 PASS，人类批准）
- **工作流**: ai-team-workflow（产品经理 → 架构师 → 执行审查 → 工程师）

---

## 0. 30 秒上手

1. **MLP shadow 接入被卡住的根因已修复到数据层**：训练数据 pairs_v2 obs-v1 schema 与运行时 SDK `/v1/observe` schema 结构性不匹配，本任务产出了对齐版导出器 `pair_replay_obs_sdk.py` 和 143,954 条 obs-sdk-v1 数据。
2. **产物全在本地 Windows `D:\rwrts_recovery\work_obs_sdk\`**，服务器上零新增数据文件、零代码改动。
3. **pairs_v2 原数据未动**（observations.jsonl / actions.jsonl SHA 未变），新旧数据并存，下游可自行选择。
4. **下一步**：人类决策是否从完整采集目录（3533 视角）重导出对齐版（当前仅覆盖 out_clean3+capture_home 的 346 视角），以及是否补 actions 配对、跑 baseline MLP 探针训练。

---

## 1. 为什么有这个任务（根因链）

T-20261217-001 MLP shadow proposer 两次 REWORK 均 P1 探针 FAIL：

| 轮次 | 模型 | 失败点 |
|---|---|---|
| REWORK #1 | e11 625 维 | history 195 维：离线用 actions.jsonl 的 action_type **事件**，运行时只有 observe 的 **状态** |
| REWORK #2 | e13 430 维（训练成功，macro-F1 0.4132） | acts 段 92 维：SDK observe 的 units **无 `act` 字段**（只有 waypoints/tasks/productionQueue） |

**实锤根因**：`pairs_v2 obs-v1 schema ≠ SDK observe schema`——pairs_v2 的 `self{funds,income,expense}`、`counts`、`fog`、`trainable`、`map`、units `.act/.bld/.queue/.dir` 等字段在 SDK observe 中**完全不存在**。不是模型维数选择问题，是训练-运行时数据源结构性不匹配。

完整根因证据见本地：`D:\rwrts_recovery\knowledge\execution_records\implementation-report-T-20261217-001.md`

---

## 2. 本任务成果（T-20261218-001）

### 2.1 核心产出（本地 Windows `D:\rwrts_recovery\work_obs_sdk\`）

| 文件 | 说明 | SHA256（前 16 位） |
|---|---|---|
| `pair_replay_obs_sdk.py` | 主导出器，544 行（parse_act + unit_rec_sdk + snapshot_obs_sdk + validate_obs + 流式 I/O） | `128b8abb...` |
| `pairs_sdk/observations_sdk.jsonl` | **143,954 obs，811.9 MB**，schema=obs-sdk-v1 | `5ec588fe...` |
| `pairs_sdk/summary.json` | 导出元数据 | `7bc68189...` |
| `test_pair_replay_obs_sdk.py` | 单元测试 8/8 PASS（12 parse_act 用例 + 端到端 mock） | `d57a666e...` |
| `full_export_v2.py` | 全量导出入口（一次 cat 流式优化，1504 obs/s） | — |

### 2.2 obs-sdk-v1 schema（与 SDK observe 对齐）

- **顶层 7 必需字段**：`frame`, `gameTimeMs`, `playerId`, `worldEpoch`, `resources{credits}`, `ownedUnits[]`, `visibleEnemies[]`
- **ownedUnits 11 字段**：`id, type, playerId, complete, tasks, waypoints, productionQueue, hp, maxHp, x, y`
- **visibleEnemies 7 字段**：`id, type, playerId, hp, maxHp, x, y`（**无** tasks/waypoints/productionQueue，与真实运行时一致）
- **关键映射**：`tick→frame`、`timeMs→gameTimeMs`、`team.funds→resources.credits`、`own→ownedUnits`、`enemy→visibleEnemies`、units `queue→productionQueue`、`t→type`
- **act 解析**：快照 `act` 字符串（2317 种唯一值）→ `waypoints`（move@/attackMove@/patrol@/build@/reclaim@/attack@/repair@）+ `tasks`（attack→/guard→/repair→/stop→），覆盖率 **100%**（parse_failed=0）
- **complete 推导**：`0 if bld else 1`（建造中→0 被 strategy.py `owned()` 排除；已完成含受损→1）
- **buildType fallback**：`build@(x,y)` 从 `productionQueue[0]["t"]` 推断
- **worldEpoch 合成**：`f"{matchId}_{playerIndex}_rw"`（同一局同一 player 全帧稳定）
- **原始信息保留**：`units._extra.act` 等快照原始字段不丢弃

### 2.3 探针与验证（全 PASS）

| 探针 | 结果 |
|---|---|
| P0 act 解析覆盖率（37,260 实例 / 2317 唯一值） | **100%**（阈值 ≥99.9%） |
| P2 10 局小批量 JSON Schema | **0 errors**（4,497 obs） |
| P1 ownedUnits 字段覆盖 | **100%**（1,974,505 units × 11 字段） |
| P1 visibleEnemies 字段覆盖 | **100%**（637,250 units × 7 字段，0 违规字段） |
| strategy.py `owned()` 过滤一致性 | ✅ 建造中单位被正确排除 |
| 全量导出 | 346 快照文件 → 143,954 obs，95.7s，JSON Schema 0 errors |
| 单元测试 | 8/8 PASS |

---

## 3. 已知缺口（重要，下游必读）

| # | 缺口 | 说明 |
|---|---|---|
| 1 | **数据范围差异** | obs-sdk-v1 143,954 obs（out_clean3+capture_home，346 视角）vs pairs_v2 641,415 obs（3533 视角）。差异是**采集源范围**不同，非代码问题。pairs_v2 的 replay_coverage 中大量 `小岛 (编号)` replay 的快照不在 out_clean3，需从更广采集目录定位后重导出 |
| 2 | **actions 未配对** | `actions_sdk.jsonl` 未生成。架构决策 actions 保持原逻辑（复用 pair_replay_obs.py L240-320 tick 对齐），但本次未实现。MLP 训练前必须补齐 |
| 3 | **baseline MLP 未跑** | Step 6（1 epoch 探针训练）未执行，等数据范围决策 |
| 4 | **真实运行时对齐未验证** | 无游戏运行时访问，obs-sdk-v1 与真实 `/v1/observe` 的端到端一致性未做集成测试（仅做了 schema/字段级对齐验证） |
| 5 | **visibleEnemies 未做 fog 裁剪** | 架构 H11（unverified_high_risk）：快照 enemy 全量导出（含不可见），下游训练时需自行用 `_extra.fog` 裁剪或接受噪声 |

---

## 4. 下一步（待人类决策）

1. **是否从完整采集目录重导出？** 从 pairs_v2 `summary.json` 的 replay_coverage 提取全量 game_id → 定位对应 snapshots.ndjson（可能分布在多个采集目录）→ 同一导出器重跑，目标 ~641K obs。
2. **actions 配对实现**：复用现有 actions.jsonl（1,121,265 条）直接 join obs-sdk-v1（按 game_id+tick），还是重跑配对逻辑。
3. **baseline MLP 探针**：用 obs-sdk-v1 + actions 跑 1 epoch 验证 loss 走势，通过后再恢复 T-20261217-001（MLP shadow 接入，需重新设计特征集，只用 SDK observe 可得字段）。
4. **服务器 torch 升级 ≥2.6**（次要）：torch 2.5.1 `weights_only=True` 加载旧 checkpoint 失败（CVE-2025-32434 路径），当前用 `weights_only=False`（仅可信本地文件）。

---

## 5. 红线合规确认

- ✅ pairs_v2 / pairs_full / models/bc_v2 全部未触碰（SHA 未变）
- ✅ 主线 `/root/rw/b09_probe/sdk/b11_agent/` 未动
- ✅ P4/P5 冻结文件（mechanics_table.json / policy_prior/）未动
- ✅ 分支 `code/b11_agent/` 未动（agent.py/config.py SHA 与任务前一致；config.py 10:34 改动为并行任务 DESIGN-20261218-B11-CTX-CACHE 所为，与本任务无关）
- ✅ 未启动游戏/Dify/训练/采集；服务器零新增数据文件
- ✅ 全部导出计算在本地 Windows 执行，服务器仅 cat/find 只读

## 6. 关键文件索引

**本地知识库**（`D:\rwrts_recovery\knowledge\`）：
- `requirements_design/task-card-T-20261218-001.md` — 任务卡
- `requirements_design/ARCH-20261218-001-OBS-SDK-V1.md` — 冻结架构 v1.1
- `execution_records/REVIEW-20261218-001-ARCH.md` + `REVIEW-20261218-001-ARCH-v1.1-RECHECK.md` — 执行审查（PASS）
- `execution_records/implementation-report-T-20261218-001.md` — 完整实现报告
- `requirements_design/task-card-T-20261217-001.md` — MLP 主任务卡（HUMAN_DECISION，等数据就绪后恢复）

**服务器**：本文件 `/root/rw/b11_hybrid_dify/HANDOFF-20261218-OBS-SDK-V1.md`；前序 `HANDOFF-20261217-B11-HYBRID-DIFY.md`（§10 增补指向本文档）

---

## 变更日志

| 时间 | 版本 | 变更 |
|---|---|---|
| 2026-12-18 | v1.0 | 初版交接：T-20261218-001 实施完成，产物/缺口/下一步记录 |
