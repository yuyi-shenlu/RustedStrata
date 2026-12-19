# 实现报告：T-20261218-004 B11 分支 MLP policy-prior shadow v2 接入

- **task_id**: `T-20261218-004`
- **doc_id**: `IMP-20261218-004-MLP-SHADOW-V2`
- **完成时间**: 2026-12-18 16:05 +08:00（v1.1 更新 16:15：新增 §9 受控对局验收、§10 待办）
- **状态**: DONE（部署 + P1/P3/P4/P5 证据齐备；受控真实对局 `mlp-shadow-v2-20261218-A01` 已完成，postcheck 28/28 PASS，见 §9）
- **人类指令**: 「开干」+「你直接把 B11 分支代码拿过来，因为现在有专门的agent在负责llm层面的策略优化」；2026-12-18 16:02「这个作为待办，现在先跑一个真实对局验证」
- **分支目录**: `/root/rw/b11_hybrid_dify/`
- **架构基线**: `ARCH-20261217-001-MLP-SHADOW-PROPOSER.md v1.0`（shadow-hook 契约）+ T-20261218-002 续作 SDK-only v2 模型（625d→609d 修订，见 §2）

---

## 1. 一句话结果

把 SDK-only 时序 MLP（609 维，test macro-F1 0.3921 / bcp3-10 0.4173）接成了 B11 分支的 **shadow-only 候选打分器**：默认 `POLICY_PRIOR_MODE=off` 零改动；同时打开 `B11_DECISION_SHADOW=1` 与 `B11_POLICY_PRIOR_MODE=shadow` 后，只向 `decision_shadow.jsonl` 的每条记录追加 `mlp_prior` 字段，不改候选、意图、payload、LLM 调用。特征复现与离线训练逐维完全一致（max|Δ|=0.0），服务器加载/推理通过，单测 27/27、既有自检 13 项基线 FAIL 集合不变。

---

## 2. 为什么不是 ARCH v1.0 的 e11 625 维

| 项 | ARCH-20261217-001 v1.0 设计 | 实际落地（本轮） |
|---|---|---|
| 模型 | e11 625 维（含 act 计数、动作历史、非 SDK 特征） | `mlp_probe_sdk_v2.pt` 609 维，**仅 SDK `/v1/observe` 官方字段** |
| 特征 | 基础 160 + delta 178 + act 26 + act 差分 66 + history 195 | base 302（361 原始中训练有效列）+ lag-1 delta 302 + has_prev 1 + time 4 |
| 运行时可得性 | 465/625 维依赖运行时拿不到的历史/act 字符串 → 已被 T-20261218-001/002 证伪 | observe 当前帧 + 上一帧即可算子集；P1 逐维一致 |
| 指标 | e11 0.4440（强特征，含非 SDK 字段，不可落地） | test macro-F1 **0.3921** / bcp3-10 **0.4173**（majority 0.0722；已追平 e13 0.3838/0.4132） |
| 契约 | `mlp-prior-shadow/1`、双门控、默认 off、只写 shadow、tiebreak 不实现 | 完全沿用；`feature_version` 更新为 `sdk-v2-temporal-609d/1` |

候选分数口径沿用离线 `candidate_eval` 代理定义：**skill 分数 = 该 skill 对应动作类别（见 spec `skill_actions`）的 softmax 概率之和**；`rule_scores` 为 `rule_router` 原分数。

---

## 3. 变更清单（服务器分支）

### 3.1 修改（备份在 `code/backups/mlp_shadow_v2_20261218/`）

| 文件 | 改前 SHA256 | 改后 SHA256 | 变更 |
|---|---|---|---|
| `code/b11_agent/agent.py` | `edaa0840d643de8c…` | `7a3bac1390875147…` | +117 行 / 9 hunks：helpers、daemon `_shadow_cycle["mlp_prior"]`、主循环帧概率缓存、3 处 shadow record 挂载 |
| `code/b11_agent/config.py` | `27b6511add28cfe2…` | `bcc7caa361abd8f6…` | +16 行：`POLICY_PRIOR_MODE`（env `B11_POLICY_PRIOR_MODE`，默认 off；合法 off/shadow/tiebreak）、`POLICY_PRIOR_WEIGHTS_DIR` |

### 3.2 新增

| 文件 | 大小 | SHA256（前 16 位） | 说明 |
|---|---|---|---|
| `code/b11_agent/mlp_feature_adapter.py` | 19,300 B / 504 行 | `95a6aa5a34c4d7dd` | 609 维运行时适配器；无 torch；`FeatureAdapterError` fail-visible；重复同帧幂等、game_key 变化重置 lag-1 |
| `code/b11_agent/mlp_scorer.py` | 10,600 B / 240 行 | `05fbeddc45215e0f` | `PriorScorer`：SHA256 校验、`torch.load`（先权重 `weights_only=True`）、13 类 softmax、候选聚合、`mlp_prior` 构造、`stub_prior` |
| `code/b11_agent/test_mlp_shadow_v2.py` | 11,658 B / 228 行 | `25294f9bb54630cd` | 27 项单测/集成测试（适配器、打分器、篡改拒载、agent 双门控/tiebreak/append） |
| `policy_prior_weights/adapter_spec.json` | 61,013 B | `e46ce839ef59fbb4` | 归一化参数（base/delta/time）、标签、skill_actions、模型 SHA、指标 |
| `policy_prior_weights/mlp_probe_sdk_v2.pt` | 765,922 B | `35f03e6cf69e83d4` | v2 checkpoint（in_dim=609, hidden=256, params=190,733, best_epoch=7） |
| `policy_prior_weights/metrics_probe_sdk_v2.json` | 87,774 B | `e49af4e31ba2e1c6` | 离线训练指标原件 |
| `policy_prior_weights/SHA256SUMS` | 265 B | `96e332941c11d183` | 上述 3 文件 SHA256 |

### 3.3 运行时行为

- **默认**：`POLICY_PRIOR_MODE=off`、`DECISION_SHADOW_ENABLED=False` → 不 import `mlp_scorer`/torch、不算特征、不改任何记录（`_attach_mlp_prior` 直接返回原 record）。
- **开启条件**：`B11_DECISION_SHADOW=1` 且 `B11_POLICY_PRIOR_MODE=shadow`：
  1. 主循环每次 observe 后（约 10Hz）调用 `PriorScorer.score_frame(observation, frame)`，缓存 `state["_mlp_frame"]`（含 13 类 probs、耗时、`obs_frame`、`prev_valid`）；异常隔离，失败只落 `status=degraded/error`；
  2. daemon 在 `rule_router` 候选确定后 `_policy_prior_cycle_prior` 按候选 skill 聚合概率，写入 `_shadow_cycle["mlp_prior"]`；
  3. `decision_shadow.jsonl` 每条记录附加 `mlp_prior`（仅 D3 日志通道），不进入候选/意图/payload/LLM 输入。
- **tiebreak 模式**：不实现推理，返回 `status=skipped, reasons=["tiebreak_not_implemented"], scores=[]`。
- **`mlp_prior` 字段**：`schema=mlp-prior-shadow/1, model_sha256, feature_version, status(ok|skipped|degraded|error), reasons[], candidate_ids[], scores[], rule_scores[], latency_ms` + 只读溯源 `obs_frame`, `prev_valid`（仅 ok 时）。
- 真实 `rule_router` 候选端到端示例（fixture 首帧）：
  ```json
  {"schema":"mlp-prior-shadow/1","model_sha256":"35f03e6c…","feature_version":"sdk-v2-temporal-609d/1",
   "candidate_ids":["10_opening_economy"],"status":"ok","reasons":[],
   "scores":[0.985978],"rule_scores":[60.0],"latency_ms":0.909,"obs_frame":45,"prev_valid":false}
  ```

---

## 4. 门禁 B 探针结果（P1/P3/P4/P5）

| 探针 | 条件/样本 | 结果 |
|---|---|---|
| **P1 特征一致性（本地）** | 129 局 / 31,296 完整对局序列行，与离线 `obs_sdk_v2_temporal.npz` 的 `feat`/`delta`/`prev_valid` + 训练归一化逐维比对 | **PASS**：vector `max|Δ|=0.0`（base/delta/has_prev/time 均为 0.0），超 1e-4 行数 0；重复同帧幂等 True；模型 probs `max|Δ|=5.36e-7`（2000 行） |
| **P1 特征一致性（服务器）** | 服务器 Python 3.11.2 / numpy 2.4.6 / torch 2.5.1+cpu，3 局 1,168 行 fixture | **PASS**：vector `max|Δ|=0.0`，probs `max|Δ|=7.15e-7`，status_bad=0 |
| **P3 加载兼容** | 服务器 torch 2.5.1+cpu，`torch.load` 先 `weights_only=True` | **PASS**：`weights_only=True` 成功，加载 0.01s（无需降级 False） |
| **P4 延迟** | 服务器 1,000 次全路径（新帧→row_features+delta+归一+前向），预热 100 | **PASS**：p50 **0.297ms** / p95 **0.397ms** / p99 0.433ms / max 0.495ms；仅前向均值 0.15ms（门槛 p95<10ms） |
| **P2 身份/完整性** | `SHA256SUMS` + `adapter_spec.json` 内 `model_sha256` | **PASS**：3 文件 SHA 全 ok；model `35f03e6c…`；篡改 +1 字节被 `PriorError` 拒绝 |
| **P5 零决策影响** | 27 项单测（off 无字段/不激活、shadow 仅加 `mlp_prior`、候选列表深比较不变、append 落盘、degraded 空分、tiebreak 仅 skipped、缺帧 skipped） | **PASS 27/27**（本地与服务器同结果） |
| **既有回归** | 服务器 `run_selfcheck.py`（含并行 T-20261218-003 新增 C27/C28，共 156 项） | **143/156 PASS, 13 FAIL**；13 项 FAIL 集合与快照基线逐项一致（`C7a,C7c,C7f,C10a,C15f,C16a,C16d,C20f,C20h,C21b,C21c,C21f,C22b`），C26f 回归汇总 PASS，无新增 FAIL |

> 说明：先前口径 136/149 来自 T-20261218-003 完成前快照；本轮基于 15:44 最新分支快照（`run_selfcheck.py` SHA `f4f721f5…`，156 项），13 项基线 FAIL 集合未变。

---

## 5. 合规与回滚

- ✅ 未改主线 `/root/rw/b09_probe/sdk/b11_agent/`、`agent-sdk` 链接目标、`policy_prior/`（P5 冻结）、`skills/`、`mechanics_table.json`；
- ✅ 未改并行 agent 的 LLM 策略线内容（基于其 15:38 最新快照做纯增量补丁，只新增 mlp 相关文件与开关）；
- ✅ 未启动游戏/Dify/训练；`pairs_v2` mtime 仍为 2026-12-05 19:54 未触碰；未跑受控对局；
- ✅ 服务器磁盘 7.0GiB 可用（93% used），本轮新增约 12.2MB（权重 0.93MB + verification 11.2MB）；
- **回滚**：`B11_POLICY_PRIOR_MODE=off`（默认）即零生效；彻底回滚用 `code/backups/mlp_shadow_v2_20261218/{agent.py,config.py}.bak-20261218-pre-mlp-v2` 覆盖并删除新增文件与 `policy_prior_weights/`（prefix 记录于 `hashes_before.txt`）。

---

## 6. 启用方式与下一步

- 受控对局验证（**已于 2026-12-18 16:06–16:11 执行，结果见 §9**）：
  ```bash
  export B11_DECISION_SHADOW=1
  export B11_POLICY_PRIOR_MODE=shadow
  # 可选 B11_POLICY_PRIOR_WEIGHTS_DIR=/root/rw/b11_hybrid_dify/policy_prior_weights
  ```
  预期：`<out>/decision_shadow.jsonl` 出现 `mlp_prior`，`status=ok`，`scores` 与 `candidate_ids` 等长，`rule_scores` 与候选一致；payload/意图/候选不变（off/on 逐字段对照）。
- 已知限制：训练集 observe 相邻帧间隔中位 60 帧；运行时主循环约 10Hz（约 37 帧/次 @375fps），lag-1 delta 分布接近但不完全等同，需在首局受控对局里确认 `prev_valid` 比例与分数分布（§9：首局 1,497/1,497 全部 `prev_valid=true`）；
- 未做 tiebreak；MLP 目前只作为影子观测，不参与决策；影子日志沿用 D3 20MB 上限。
- 待办（人类 16:02 指定，见 §10）：①离线评估 v2 模型候选排序命中；②是否做 tiebreak 另案评审。

---

## 7. 文件索引

- 服务器：`/root/rw/b11_hybrid_dify/code/b11_agent/{agent.py,config.py,mlp_feature_adapter.py,mlp_scorer.py,test_mlp_shadow_v2.py}`；`/root/rw/b11_hybrid_dify/policy_prior_weights/`；`/root/rw/b11_hybrid_dify/verification/mlp_shadow_v2/{probe_sample.jsonl,probe_expected.npz,probe_meta.json,server_probe_report.json}`；`/root/rw/b11_hybrid_dify/code/backups/mlp_shadow_v2_20261218/`；交接 `HANDOFF-20261218-MLP-SHADOW-V2.md`
- 本地：`D:\rwrts_recovery\work_b11_mlp\{mlp_feature_adapter.py, mlp_scorer.py, test_mlp_shadow_v2.py, build_runtime_spec.py, probe_p1_parity.py, probe_p1_report.json, server_probe_p3p4.py, server_probe_report.json, server_selfcheck_out.txt, snapshot_20261218\branch\...}`
- 任务卡：`knowledge/requirements_design/task-card-T-20261218-004-MLP-SHADOW-V2.md`

## 8. 变更日志

| 时间 | 版本 | 变更 |
|---|---|---|
| 2026-12-18 16:05 | v1.0 | 首版：部署、P1/P3/P4/P5 证据、自检回归、启用/回滚说明 |
| 2026-12-18 16:15 | v1.1 | 新增 §9 受控真实对局验收（mlp-shadow-v2-20261218-A01，28/28 PASS）与 §10 待办（人类 16:02 指定） |

---

## 9. 受控真实对局运行时验收（`mlp-shadow-v2-20261218-A01`，2026-12-18 16:06–16:11）

- **批准**：人类 2026-12-18 16:02「这个作为待办，现在先跑一个真实对局验证」（①② 记入 §10 待办）。
- **对局**：`/root/rw/b09_probe/sdk/research/rounds/mlp-shadow-v2-20261218/A01-spec.json`，单局 G01，Small Island 1x realtime，b11_hybrid_dify 分支（host / benchmark-a）vs reference_agent（join / benchmark-b），`safetyWall=300s`。
  - manifest：`failure=null`、`sourceWindowStable=true`、`startedAt=2026-12-18T08:06:36Z`、`endedAt=2026-12-18T08:11:21Z`（本地 16:06:36–16:11:21）；`reason=world_closed`，wall 274.4s（世界提前关闭，未到 300s 安全墙；无 `agentShutdownTimeouts` / `forcedNativeCleanup`）。
- **运行环境**：`B11_DECISION_SHADOW=1 B11_POLICY_PRIOR_MODE=shadow B11_POLICY_PRIOR_WEIGHTS_DIR=/root/rw/b11_hybrid_dify/policy_prior_weights`；其余沿用 T-003 单局口径（`B11_CTX_MODE=history`、`B11_RECEIPT_MODE=semantic`、`B11_CTX_RECEIPT_MAX=10`、`B11_RECEIPT_MAX_CHARS=1600`、`B11_RECEIPT_TTL_SEC=90`）；LLM = DeepSeek `deepseek-flash`。
- **代码身份**：启动前 weights `SHA256SUMS` 预检 3 文件全 OK；`summary.json.sourceSHA256` 中 `b11:agent.py=7a3bac13…`、`b11:config.py=bcc7caa3…`、`b11:strategy.py=fea0ec21…`、`b11:prompt.py=416501ef…`、`b11:tools.py=a1575b4e…`、`b11:llm_client.py=c5144d3d…`，与部署一致（运行期间未改动）。
- **证据路径**：服务器 `research/attempts/mlp-shadow-v2-20261218-A01/native/host/public/{decision_shadow.jsonl,summary.json,telemetry.jsonl}` + `manifest.json`；本地副本 `D:\rwrts_recovery\work_b11_mlp\verification\mlp_shadow_v2\live_game_20261218\`（含 `postcheck_out.txt` / `postcheck_report.json`）；启动脚本 `D:\rwrts_recovery\work_b11_mlp\launch_mlp_shadow_v2.sh`；验收脚本 `D:\rwrts_recovery\work_b11_mlp\postcheck_mlp_shadow_v2.py`。
- **验收结果（`postcheck` 28/28 PASS）**：
  - `decision_shadow.jsonl` 1,527 行全部 JSON 合法、全部带 `mlp_prior`；记录键集合 = 旧影子记录键 + `mlp_prior`（唯一新增字段；与 `ds-validation-20261218-A01` 影子日志对照）。
  - `mlp_prior.status`：**ok 1,497 / skipped 30 / degraded 0 / error 0**；30 条 skipped 全部为开局 `no_frame_cache`（主循环尚未产出第一帧分数前的 daemon 周期，`scores=[]`、`rule_scores` 仍对齐候选）。
  - 1,497/1,497 ok 记录：`schema=mlp-prior-shadow/1`、`feature_version=sdk-v2-temporal-609d/1`、`model_sha256=35f03e6c…`（skipped stub 为 null）；`candidate_ids == skill_candidates`（1,527/1,527）；`scores` 与 `candidate_ids`/`rule_scores` 等长，且全为 [0,1] 有限值；**`prev_valid=true` 1,497/1,497**（lag-1 差分在运行时每周期均有效）。
  - 推理延迟（分块 `latency_ms`，含特征构造 + 前向）：**p50 1.272 ms、p95 2.413 ms、p99 4.147 ms、max 4.498 ms**。
  - 候选数分布：1 个 78、2 个 847、3 个 437、4 个 165；每条记录最高候选分 mean 0.761 / median 0.742 / min 0.152 / max 0.974。
  - 排序观测（供 §10-① 参考）：多候选记录中规则 top1 与模型 top1 一致 **971/1,419（68.4%）**；规则 top1 分布 `10_opening_economy` 727 / `20_expansion` 298 / `60_defense` 278 / `70_combat_attack` 76 / `40_production` 40；模型 top1 分布 `10_opening_economy` 1,065 / `60_defense` 325 / `50_recon` 29。
  - **零泄漏**：`mlp_prior` 与模型 SHA 字符串只出现在 `decision_shadow.jsonl`；`summary.json` / `public.jsonl` / `telemetry.jsonl` / `evidence.jsonl` 中计数均为 0；host/join `client.log`、`agent.jsonl` 无 Traceback、无 `mlp_prior`。
  - **决策链行为正常**：LLM 两 daemon 全程存活；`llmConsumed=114`（build 46 / produce 31 / attack_move 13 / set_attack_mode 6 / attack 16 / move 2）；`evidenceRows A=108 B=6`；DeepSeek 138 calls；与 T-003 单局（91 意图 / 300s）及 ds-validation（99 意图）同量级，无过载或退化迹象。
- **结论**：MLP shadow v2 运行时端到端验收通过；默认仍为 `off`，MLP 仅写入影子日志，不参与决策。

## 10. 待办（人类 2026-12-18 16:02 指定，后续排期，本轮不执行）

1. **离线评估 v2 模型给候选排序的效果**：用 v2 temporal 609d 模型离线评估给 `rule_router` 候选排序的命中（candidate proxy，对照现有规则排序/实际选择）；本轮真局统计（规则 top1 与模型 top1 一致 68.4%）仅作参考基线。
2. **评估是否实现 tiebreak**：让模型参与最终选择；当前 `B11_POLICY_PRIOR_MODE=tiebreak` 只返回 `skipped / tiebreak_not_implemented`，不生效；需另案评审（含门控、回滚与对局抽检方案）。
