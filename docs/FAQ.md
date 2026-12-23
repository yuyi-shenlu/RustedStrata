# 项目 FAQ

> **文档版本**：v1.3 | 2026-12-18 建立；2026-12-21 增补 Q4（整体架构）、Q5（为什么早期不上完整 LSTM）、Q6（传统 AI 架构解中期决策）；2026-12-22 增补 Q7（进化算法与遗传算法）、Q8（规则层决策树的生成与在线重训）、Q9（kNN 与决策树分工）；2026-12-23 增补 Q10（GBDT+胜率头+弃权+战略状态机 v2）、Q11（g18–g22 真人实战）、Q12（数据规模口径）、Q13（DNN v1.4 与 15 项门槛）、Q14（训练/对战/LLM 时间与成本）、Q15（法律与合规红线）、Q16（DNN v1.4 真局接入 0 胜 6 负）
> **维护规则**：每个问题给两版答案——**人话版**（给非本模块同事/汇报用）与**专业版**（给实现/评审用，带字段口径、公式、出处）。答案里的数字必须能在仓库文件/日志里复核。
> **相关根文档**：`ARCHITECTURE.md`（§0 项目根本原则、§0.3 人类基线标准）

---

## Q1. MLP 项目的 625 维特征组合基于什么产生？

### 人话版（30 秒）

MLP 看不到游戏画面，它每做一个判断，输入的是**把当前这一帧战场翻译成的一串数字**。625 就是这串数字的长度。这 625 个数字不是拍脑袋定的，是**从已有规则特征出发、靠离线消融实验一块一块加出来的**，共五块：

1. **当前这一帧有什么**（160 维）：P5 策略先验已经定好的 100 个局面字段（单位基础、战斗武器、经济生产、地图视野 4 组）。每个字段拆成"具体数值"和"这一项当前有没有数据"两列，去掉全程不变的死列后，剩 84 个数值 + 76 个有效标记。
2. **和上一帧比变了多少**（178 维）：这 100 个字段"此刻 − 上一刻"的差值（89 个有效变化列 + 89 个"能否算变化"的标记）。
3. **我的单位现在在干什么**（26 维）：按待命/移动/攻击/建造/修理…统计当前指令计数，40 个候选列里剔掉全 0 的，留 26 个。
4. **这些动作计数和上一帧比变了多少**（66 维）：26 个差值列 + 40 个有效标记。
5. **最近 15 帧我分别做了什么动作**（195 维）：15 步 × 13 类动作（移动/攻击/建造/生产…）的 0/1 标记。

加起来：**160 + 178 + 26 + 66 + 195 = 625**。

一句话：**"当前局面 + 帧间变化 + 单位在干啥 + 动作变化 + 最近 15 步动作记忆"**，全部来自真实对局观测数据（`pairs_v2`，1,631 局 / 641,415 帧观测 / 112 万条动作标签），按局切分训练。

每加一块都有离线指标支撑（macro-F1）：纯 160 维 0.171 → 加 15 步历史 0.265 → 加帧间差分 0.299 → 加动作计数 0.369 → 加动作差分 **0.409**（这是 e11 625 维的来历）。

**注意**：625 维是**离线研究版**（e11）的特征，线上现在跑的是 **609 维**（sdk-v2-temporal-609d）——因为第 3/4/5 块（动作计数、动作差分、15 步历史）在线上实时 SDK 的 `/v1/observe` 里拿不到，运行时复现不了；线上版只用官方字段 + 缓存上一帧能算出来的部分（302 base + 303 delta + 4 time = 609）。

### 专业版

**来源链条**：`pairs_v2`（/root/rw/pairs_v2，1,631 replay / 3,230 视角 / 641,415 观测 / 1,121,265 动作）→ P5 `policy_prior.build_features` 从 rich observation 提取 100 维 schema 字段（4 组：unit_base 25 / combat_weapon 24 / economy_production 15 / space_map_fog 36；vision_info_deferred 与 build_logistics_deferred 各 0 字段）→ `train_p5_v2.py` 组装时序特征 → `mlp_p5_e11_acts_delta_feat.pt`（625→256→128→13，194,829 参数）。

**维度构成（`metrics_p5_e11_acts_delta_feat.json` / `log_e11_acts_delta_feat.txt`）**

| 块 | 维数 | 构造（代码） | 说明 |
|---|---:|---|---|
| Base 有效数值 | 84 | `prepare_features(feat, mask, log1p=True)`：剔常量列、train 集标准化（clip ±5）、缺失位置 0 | 100 字段中 16 列在 train 上零方差被剔 |
| Base 有效标记 | 76 | `mask` 列只在 train 上 1e-4 < 比例 < 1−1e-4 时保留，再标准化 | 编码"这一项当前是否有数据"（fog/queue 等稀疏字段） |
| Delta lag-1 | 178 | `build_delta(feat, mask, lag=1)`：同 game×segment 内 `x[t]−x[t−1]`，无前帧记 0；`prepare_features` 后 89 数值 + 89 标记 | 按 segment 隔离，防跨段串帧（pairs_v2 修正段） |
| Act 计数 | 26 | `p5_acts.npz` 40 列候选（own/enemy 各 act 状态 + 攻击/修理目标计数等），剔常量留 26 列，`log1p` | 见 `acts_info.names` |
| Act 计数 delta | 66 | `build_delta(A, lag=1)` 后 26 数值 + 40 标记（`acts_delta_norm.json`：active 26 / mask 40） | 动作计数的一阶差分 |
| 15 步动作历史 | 195 | `build_history(label_counts, history_k=15, n_labels=13)`，15×13 one-hot | 过去 15 个观测帧的 13 类动作 0/1；按 segment 重置 |
| **合计** | **625** | | |

**训练与标签**：标签为 13 类动作（attack / attack_move / build / guard / load_into / load_up / move / patrol / produce / reclaim / repair / unknown / upgrade）；按 replay 分组 80/10/10（1,304/163/164 replay，499,933/63,529/77,953 观测）；class weight invsqrt，best epoch 13；test macro-F1 **0.4094**（bc_p3 10 类口径 **0.4440**），acc 0.7468，10 个非 move 类 recall 均 ≥ bc_p3。

**防泄漏约束**：所有特征严格因果（第 t 帧只用 ≤t 帧）；差分与历史按 `game_id×segment` 隔离；按 replay 切分，同局 pid0/pid1 不跨集；未见测试集调参。

**为什么不是别的组合**（消融轨迹，test 12/13 类 macro-F1）：
e1 纯 P5 160 维 0.171 → e3 +15 步历史 0.264 → e4 +delta 0.299 → e5 +类型直方图+时间 0.297（无增益，弃）→ e8 多 lag delta 0.298（无增益，弃）→ e9 +act 计数 0.369 → e11 +act 差分 **0.409** → e12 +types+time 0.398（无增益，故 e11 定为最佳）。

**与线上 609 维的关系**：线上 `mlp_probe_sdk_v2.pt` 的 `feature_version = sdk-v2-temporal-609d/1` = 302 base（该 302 为 SDK `/v1/observe` 361 官方字段筛有效位：全局/资源 172 + 己方类型 49 + 敌方类型 49 + 己方统计 27 + 敌方统计 5） + 303 delta（302 个 lag-1 差分 + 1 维 `delta_has_prev`） + 4 time（`time_tick_scaled / time_logtick / time_logdt / time_dt_scaled`）。与 e11 625 维**不是同一套特征**：625 维里的 act/act-delta/history 依赖回放侧动作历史，线上 SDK 不提供，无法实时复现；609 维是"可实时复现"约束下的 625 维研究结论迁移版（参数量 190,733；test macro-F1 0.3921 / bc_p3 10 类 0.4173，acc 0.7239）。

**出处（可复核）**
- 特征 schema：`D:/rwrts_recovery/work_mlp/server_p5/feature_schema.json`（100 字段，4 组）
- 625 维构造代码：`D:/rwrts_recovery/work_mlp/train_p5_v2.py`（`prepare_features` / `build_delta` / `build_history`）
- 训练日志与指标：`work_mlp/log_e11_acts_delta_feat.txt`、`work_mlp/metrics_p5_e11_acts_delta_feat.json`、`work_mlp/acts_delta_norm.json`
- 625 维通俗对照表：`work_mlp/feature-625-table.html` / `.xlsx`（100 字段逐项中文直译 + 465 项额外维度说明）
- 实验总表与消融记录：`work_mlp/README.md`（P5/pairs_v2 离线实验一节）
- 线上 609 维规格：`work_b11_mlp/policy_prior_weights/adapter_spec.json`、`metrics_probe_sdk_v2.json`
- 设计背景：`work_mlp/server_p5/HANDOFF-20261217-FEATURE-TEMPORAL.md`（特征表达缺口与推荐设计）

**一句话口径提醒**：对外说"625 维"时务必注明它是**离线 e11 研究模型**；线上实际加载的是 **609 维 sdk-v2**，两者不要混用。

---

## Q2. 什么是"早期基于 P5 的模型"？

### 人话版（30 秒）

**P5 不是算法名，是我们项目里的"研究包编号"**。项目把工作分成 P1~P6 一串包：

- **P4** = 单位静态机制表（132 个单位的射程、对空对地、造价、视野等）
- **P5** = 策略先验特征提取器（`policy_prior`）：把"当前这一帧局面"翻译成 **100 个数字字段**（分四组：单位基础 25、战斗武器 24、经济生产 15、地图视野 36）。规矩是：只读当前帧 + 静态机制表，**缺的字段用 mask 标记，绝不填假值**，未知单位类型也只计数不瞎猜；上线时默认 shadow、零决策影响。

所以 **"P5 特征"就是那 100 个字段**。而 **"早期基于 P5 的模型"** 指的是**拿这套特征做的第一代 MLP**（实验编号 e1，模型名 `mlp_p5_e1_p5`）：

- 输入：只有当前帧的 P5 字段 → 训练时展开成 **160 维**（84 个有效数值 + 76 个"这项有没有数据"的标记）
- 网络：160→256→13，**75,789 参数**；**没有**帧间差分、**没有**15 步历史、**没有**单位动作计数
- 数据：`pairs_v2` 1,631 局，按局切分
- 成绩：test macro-F1 **0.1712**（bc_p3 10 类口径 0.1780）、acc 0.7588

**它的问题**：只看"此刻"，不知道"上一刻变了什么、刚才我自己刚做了什么"，所以 attack / build / produce 这类需要上下文和节奏的动作预测得很差（attackMove recall 仅 0.173 级别）。这就是后来一路加特征（帧间差分 → 15 步历史 → 动作计数 → 动作差分）直到 e11 的 625 维（0.4094）的原因。

**现在还用吗**：**不用了**。e1 只作为消融基线留档（`work_mlp/log_e1_p5.txt`、`metrics_p5_e1_p5.json`）。当前两个有效模型是：离线最佳 **e11 = 625 维**（0.4094，未上线）、线上实际加载 **609 维 sdk-v2**（0.3921）。顺带一提，名字里带 `p5` 的实验不止 e1 一串（e2~e12 都带），因为它们的特征底座都出自 P5 特征工程。

### 专业版

**术语归属**：`P4/P5` = 项目研究包编号（见 `work_mlp/server_p5/HANDOFF-20261217-FEATURE-TEMPORAL.md` §1.4）。P4 冻结产物 `code/b11_agent/skills/_shared/mechanics_table.json`（schema `mechanics-table/1`，132 单位 / 63 别名）；P5 冻结产物 `b11_hybrid_dify/policy_prior/`（`feature_schema.json` schema `policy-prior-feature-schema/1`、feature_version 1.1.0、`policy_prior.py`、`validate_features.py`、`run_m2.py`），提供 C1–C4 共 100 维特征、shadow 默认 off、**无真实 MLP 权重**（P5 落地时还没有权重）、C5/C6 deferred。

**"早期基于 P5 的模型" = 消融实验第 1 步 e1_p5**：
- 模型标识 `mlp_p5_e1_p5`（`metrics_p5_e1_p5.json` / `log_e1_p5.txt`）
- 输入 160 维：`raw_features=84`（100 字段中 train 集零方差的 16 列被 `prepare_features` 剔除）+ `mask_features=76`；`delta=False`、`history_k=0`、`acts_info=None`、`add_time=None`、`types_info=None`
- 结构 160→256→13，hidden 256，**params 75,789**，invsqrt 类权重，best epoch 14
- 数据：pairs_v2 1,631 replay / 641,415 obs / 1,121,265 actions，按 replay 分组 1,304/163/164
- 成绩：test macro-F1 **0.1712**、bc_p3 10 类 **0.1780**、acc **0.7588**、val macro 0.1743

**短板证据**：e1 只描述当前帧状态，无帧间差分、无动作历史、非 move 类 recall 极低（attackMove 0.015 量级）；这直接催生 e2/e3（+15 步历史）、e4（+delta）、e9（+act 计数）、e11（+act 差分）这条演进链，最终 e11 = 625 维 / 194,829 参数 / macro-F1 0.4094。

**与线上 609 维的关系**：两者不是同一条线上的前后版本。609 维（`feature_version = sdk-v2-temporal-609d/1`）不是 P5 特征集，而是**按线上 SDK `/v1/observe` 可得字段重做**的版本（302 base + 303 delta + 4 time，190,733 参数，test macro-F1 0.3921 / bc_p3 10 类 0.4173）。P5 的 100 字段里有一部分静态机制量（price/tech/shield/dps/射程限制等）在 SDK 侧缺失或 100% mask，因此 e11 的 act/act-delta/history 三块也无法实时复现——这是"625 维无法直接上线"的技术根因。

**出处**
- e1 日志/指标：`D:/rwrts_recovery/work_mlp/log_e1_p5.txt`、`work_mlp/metrics_p5_e1_p5.json`
- P5 设计与冻结说明：`work_mlp/server_p5/HANDOFF-20261217-FEATURE-TEMPORAL.md`；P5 代码副本：`work_mlp/server_p5/policy_prior.py`、`server_p5/feature_schema.json`
- 全实验消融表：`work_mlp/README.md`
- 线上 609 维：`work_b11_mlp/policy_prior_weights/adapter_spec.json`、`metrics_probe_sdk_v2.json`


---

## Q3. 现在用 1,600 多局训练的模型 vs 之前 400 多局训练的模型，有什么差别？

### 人话版（30 秒）

**差别很大，但不是因为"数据多了 4 倍"，而是因为"脑子换了一套"。**

两代底账：
- **老一代（pairs_full，412 局）**：6.8 万条观测 / 10.7 万条动作，模型是"逐个单位编码 + 15 步动作残差"，21.3 万参数 → 测试 macro-F1 **0.330**（当时的权威基线 `bc_p3_histA_20ep`）。
- **新一代（pairs_v2，1,631 局）**：64.1 万条观测 / 112.1 万条动作（动作数是老的 10 倍），但模型换成了"160→625 维局面+时序特征"，→ 测试 macro-F1 **0.409**（13 类口径）/ **0.444**（与老基线同口径 10 类）。

**三个关键点**：
1. **同样是 1,631 局，弱特征只能拿 0.112~0.171**（`bc_v2_slim` 0.112、`e1_p5` 0.171），**比 412 局的好模型 0.330 还低**。所以"多 4 倍数据"本身不涨分。
2. **反过来，412 局 + 好特征（0.330）能压过 1,631 局 + 弱特征（0.171）**——差的 0.16 分全来自特征与时序，不是数据量。
3. **新一代全面高于老基线**：同口径 macro-F1 0.444 vs 0.330（+0.114）；attack 召回 0.256→0.482、produce 0.405→0.474、build 0.507→0.525，另外 attack_move/repair/patrol/reclaim/guard/upgrade 这些老基线基本做不好的类，现在在 0.32~0.58 区间。

**一个反直觉现象**：总体准确率反而略降（type_acc 0.755 → acc 0.747）。因为 76% 的动作是 move，准确率被 move 主导；所以我们只看 macro-F1 和逐类召回。

**诚实缺口**：我们**没有**做"同架构同特征、只换数据量"的受控消融，所以现在能确定的是"新一代整体更强"，**不能精确说数据量贡献了几分**。

### 专业版

**数据规模**

| 数据集 | 局数（replay 分组） | 观测 | 动作 | 切分 |
|---|---:|---:|---:|---|
| pairs_full（旧） | 412 | 68,291 | 106,993 | group split 动作 86,264 / 20,729 |
| pairs_v1（中间代） | 692 | 113,599 | 179,611 | 329 / 41 / 42 replay |
| pairs_v2（现用） | 1,631（3,230 视角） | 641,415 | 1,121,265 | 1,304 / 163 / 164 replay；动作 879,158 / 109,489 / 132,618 |

倍数：局数 3.96×，观测 9.39×，动作 10.48×。

**模型对比（test 集）**

| 模型 | 数据 | 特征/结构 | 参数量 | macro-F1 | 同口径 10 类 | acc / type_acc |
|---|---|---|---:|---:|---:|---:|
| bc_m1 | pairs_full 412 | ModelA 基础版 | 106,042 | 0.168 | — | type_acc 0.771（move 常数预测） |
| bc_m1_bal | pairs_full 412 | +类别权重+类型目录 | 106,554 | 0.168 | — | — |
| bc_p1d_coord_fixed_weights | pairs_full 412 | +时序条件/坐标 | 136,076 | 0.302 | — | — |
| **bc_p3_histA_20ep（旧权威基线）** | pairs_full 412 | ModelA + 15 步动作残差 + 修版权重 | 212,732 | **0.330** | 0.330 | type_acc 0.755 |
| mlp_v0_flat295 | pairs_v1 692 | 295 维平铺 | 95,509 | 0.2414 | — | acc 0.7639 |
| mlp_v1_units_perside | pairs_v1 692 | 逐单位 encoder + 池化 + 15 步历史 | — | 0.2568 | — | acc 0.7658 |
| bc_v2_slim / bc_v2 | pairs_v2 1,637 | 旧 slim 特征 | ~10 万级 | 0.1123 | — | val acc 0.7658 / Top-1 0.7675 |
| e1_p5 | pairs_v2 1,631 | P5 当前帧 160 维 | 75,789 | 0.1712 | 0.1780 | acc 0.7588 |
| **e11_acts_delta_feat（现离线最佳）** | pairs_v2 1,631 | 625 维（160+178+26+66+195） | 194,829 | **0.4094** | **0.4440** | acc 0.7468 |
| mlp_probe_sdk_v2（现线上） | pairs_v2 导出 | 609 维 sdk-v2-temporal | 190,733 | 0.3921 | 0.4173 | acc 0.7239 |

**逐类 recall（旧基线 bc_p3 → 新 e11）**：attack 0.256→0.482、produce 0.405→0.474、build 0.507→0.525；e11 新增可用类别：attack_move 0.475、repair 0.487、reclaim 0.526、patrol 0.577、guard 0.451、upgrade 0.319、unknown 0.361、move 0.828。e11 是**首个 10 个非 move 类 recall 全部 ≥ bc_p3** 的模型。

**结论**
1. **数据量不是瓶颈**（与 handoff 结论 1 一致：pairs_v2 比 pairs_full 大约 10 倍，val acc 只涨 0.55 个百分点）。1,631 局 + 弱特征（0.171）＜ 412 局 + 强特征（0.330）。
2. **特征/时序是主要增益来源**：+15 步历史（e3 0.264）、+帧间差分（e4 0.299）、+动作计数（e9 0.369）、+动作差分（e11 0.409）逐段抬升。
3. **新一代相对旧基线**：同口径 macro-F1 +0.114（0.330 → 0.444），但 accuracy 略降（move 主导），故以 macro-F1 为准。
4. **未完成的受控消融（建议做）**：从 pairs_v2 按 replay 随机抽 412 局子集，用与 e11 完全相同的 625 维特征与训练脚本重训 → 得到"同特征 + 小数据"，与全量 e11 之差即纯数据量增益；顺带可按 §0.3 人类基线做按分钟加权采样的对照。

**可比性注意**：bc_p3 与 e11 的数据集、单位类型词表（33 vs 76）、标签集合（10 类 vs 13 类）都不同，属"端到端系统对比"而非严格同任务消融；跨模型引用时须注明口径。

**出处**：`work_mlp/README.md`（实验总表）、`work_mlp/server_p5/HANDOFF-20261217-FEATURE-TEMPORAL.md` §1.1/§1.3（旧模型与数据事实）、`work_mlp/metrics_p5_e11_acts_delta_feat.json`（逐类）、`work_mlp/metrics_p5_e1_p5.json`、服务器 `/root/rw/handoff_20261130/models/bc_p3_histA_20ep/`。


---

## Q4. 我们目前的整体架构是怎样的？

### 人话版（30 秒）

官方 RW 1.15 headless 逐帧跑 replay，checksum 保真采集，严格门过滤后训 BC 行为克隆 DNN 管机制与操作，LLM 用 11 个技能库管运营博弈，规则层做候选路由。

### 专业版

**采集链路**：官方 Rusted Warfare 1.15 Headless + agent SDK，逐帧加载 `.replay`，HTTP/NDJSON 采集单位 / 建筑 / 迷雾快照与玩家动作流，按逻辑 tick 对齐，逐帧 checksum 校验保真；只有**严格门**（`quality.ok ∧ checksum.passed`，永不放宽）通过的视角才进入训练集；按 replay 分组切分导出 JSONL / NPZ。

**三层互补（Rule × DNN × LLM）**

| 层 | 现状（as-built） | 要点 |
|---|---|---|
| Rule Layer | 规则路由（Rule-Based / Utility）：`strategy.py` 的 `rule_router` / `route_candidates` 读各技能 `route.md` 的 `trigger` / `score_rules` / `reason` 求值排序，滞回 `SKILL_HOLD_CYCLES=3` | 六维中承担 L4/L6 的调度与 actor 分配；**不是 FSM**（FSM 只是规则谱系之一） |
| DNN Layer | ① 在线策略先验 MLP：609 维 → `609→256→128→13`（`policy_prior_weights/mlp_probe_sdk_v2.pt`，默认 `off`，可 `shadow`/`drive`）；② 行为克隆 DNNPolicy v1：实体自注意力 Transformer + 地图 CNN + 全局 MLP + 历史 GRU 四路融合 320 维 `h_t`，输出 8 类动作、actor/target 指针、坐标/type_param 与弱意图头 | 主责 L1 机制、L2 操作；缺 value/胜率/威胁头（L6 待建） |
| LLM Layer | DeepSeek API tool-calling；经济/军事双部长线程错峰交替调用（决策周期约 1–2s）；11 个七段式 `SKILL.md` + `route.md` 组成技能库；闭环：`rule_router` 路由候选 → LLM `select_skill` → 技能作用域内动作 → `validate_skill_scope`（**软作用域 + 审计**，仅结构性不支持的 `FORBIDDEN_TOOLS` 被拒）→ `translate` → IntentEnvelope → `/v1/commands` → 回执账本 → 下一周期消费；零候选走 `99_fallback` 显式降级 | 主责 L3 运营、L5 博弈；SDK 无 chat 通道，外交受边界约束 |

**六维主责速查**：L1 机制 / L2 操作 → DNN；L3 运营 / L5 博弈 → LLM；L4 多线 / L6 意识 → LLM 定意图、DNN 打分、Rules 调度。

**出处**：`AGENTS.md` §2（三层架构与六维能力阶梯）、`ARCHITECTURE.md`、`docs/architecture/ARCH-20261221-001-RTS-CAPABILITY-LADDER.md`。

---

## Q5. 为什么早期不上完整的 LSTM（常驻记忆）？

### 人话版（30 秒）

结论：不是觉得常驻记忆没用，而是早期（DNN v1）的定位是"轻量、纯看回放模仿人类、CPU 上 10Hz 实时跑"，常驻 LSTM 状态跟这套训练/评测方式对不上，所以先用"固定看最近 32 秒内 8 个时间点"顶上。

原因四条：

1. **训练样本是独立抽的，带不了状态**：每个样本自带"当前帧 + 前 7 个时间点（0.5/1/2/4/8/16/32 秒前）的摘要"，然后打乱按 batch 训。常驻 LSTM 要求按时间顺序整局/整段地喂、还要反向传播穿过时间，数据不是这个格式，硬塞只会学歪。
2. **算力和延迟预算卡得很死**：设计目标写死 CPU 上 10Hz 闭环推理、p95 < 10ms、参数 150–250 万；常驻状态每一步都要把上一步隐状态接着传，整局几百上千步不中断，出错还会一路累积；文档专门限制历史帧只用一个 1 层 GRU，就是避免 CPU 推理超时。
3. **上线要处理一堆麻烦事**：新开局重置状态、断线重连/读档怎么办、快照时间间隔不均匀（采集数据里快照空洞可达几百 tick）、离线特征和在线特征必须一致。v1 先把"每帧独立预测"跑通更稳。
4. **纯模仿学习吃不到长记忆的红利**：长线信用分配（比如"3 分钟前看到对面没防空，所以现在转空军"）属于强化学习/自对弈的活儿；v1 明确把价值头 V(s)、RL、自对弈放到 v2。

澄清一句：不是没有循环层——历史编码器里就有一层 GRU（128 维），只是它每次样本都会重置，只在 8 帧历史里跑一遍，不会跨样本一直记着。

对比参照：AlphaStar 用深度 LSTM core（公开问答口径：3 层、每层 384 个单元，每做一个动作更新一次记忆）；TStarBot-X 论文写明沿用 AlphaStar 的"central LSTM for memorization"，并把建造顺序编码的 transformer 换成单层 LSTM。它们都没有"前 N 帧"固定窗口，而是"当前帧观测 + 循环隐状态"。

什么时候该上：v2 做序列训练 + 价值头/RL 时；更便宜的中间方案是先加"长记忆特征"（敌方某兵种首次出现时间、见过的敌方科技/建筑清单、稀疏历史拉到 60–120 秒），只改特征工程、不改训练范式。

### 专业版

**现状口径 [CT]**：`dnn_v1/schema.py` 定义 `HISTORY_FRAMES=8`、`HISTORY_OFFSET_TICKS=(0,30,60,120,240,480,960,1920)`（60 tick/s → 0/0.5/1/2/4/8/16/32 秒）、`HISTORY_MAX_AGE_TICKS=180`、`HISTORY_SUMMARY_DIM=128`；`dnn_v1/model.py` 的 `HistoryEncoder`：8 帧摘要 + age 3 特征 → `Linear(131,128)` → 1 层 `GRU(128,128)`，仅对 `history_valid==1` 的帧步进。历史编码器参数 115,968；模型总参数 1,685,035（旧 1051 词表口径，见离线报告）。

**数据形态 [CT]**：已导出数据集 `dnn_v1.m1.20261220`：922,515 样本 / 2,453 唯一 replay / 2,422 shards；训练按 shard 流式读取并打乱样本（`dnn_v1/data.py`、`dnn_v1/train.py`），分片内没有整局有序序列；每个样本自带 8 帧稀疏历史（缺失帧用 mask 标记），可独立 i.i.d. 训练。

**设计约束 [CT]**：`docs/superpowers/specs/2026-12-20-dnn-v1-implementation-design.md` §1/§2/§4：v1 目标为轻量 TStarBot-X 风格、纯人类回放 BC 起步、约 150–250 万参数、CPU 10Hz 闭环推理 p95 < 10ms；明确写"历史帧不需要做全量 self-attention，避免 CPU 推理超时；当前帧才做实体 self-attention"；价值头 V(s)、RL/自对弈/league 明确列为 v2 非目标。

**为何不用常驻 LSTM [IN]**：常驻状态要求按局连续序列训练（整局或截断 BPTT），当前数据导出、训练采样与离线单样本评测都需重构；在线需处理状态重置（新开局）、断线重连/读档、快照空洞（采集 gap 可达数百 tick）、离线在线一致性；纯 BC 下长线信用分配收益有限。

**对比参照 [CT]**：AlphaStar（Nature 2019）用 deep LSTM core（DeepMind 公开问答口径：3 层 × 384 单元，每做出一次动作记忆更新一次）；TStarBot-X（arXiv:2011.13729）原文："a central LSTM for memorization ... follow what are used in AlphaStar"，并把 build order embedding 的 transformer 换成单层 LSTM；两者都是"当前帧观测 + 循环隐状态"，没有固定"前 N 帧"窗口。

**演进路径 [IN]**：v2 序列训练 + 价值头/RL 时再上常驻状态；低成本过渡：增加长记忆特征（敌方兵种首次出现时间、敌方科技/建筑历史清单、稀疏历史扩到 60–120 秒），只改特征工程、不改训练范式。

**出处**：`dnn_v1/schema.py`、`dnn_v1/model.py`、`dnn_v1/data.py`、`docs/superpowers/specs/2026-12-20-dnn-v1-implementation-design.md`、`reports/dnn_v1/m1_data_export_report.json`、`reports/dnn_v1/m1_offline_report.md`；AlphaStar / TStarBot-X 论文与公开问答。

---

## Q6. 过了开局 if-else 行为树不够用，传统 AI 架构有办法吗？

### 人话版（30 秒）

有。传统游戏 AI 里有一套成熟组合，不是靠一棵大 if-else 硬扛：

- **效用 AI（Utility AI）**：不给每个动作写死条件，而是给每个可选动作算一个分数（钱越多扩张分越高、兵越少防守分越高……），谁分高选谁，也可以同时让几个高分动作一起做。
- **黑板（Blackboard）**：一块公共白板，侦察模块往上写"看到对面没防空"，经济模块写"矿够了"，军事模块写"兵够了"，各模块自己看白板提建议，仲裁器按分数/优先级合并——经济、军事、侦察、防守就能并行跑。
- **GOAP / HTN 规划**：不写死"先造厂再升级再出兵"，只写每个动作需要什么条件、做完有什么效果，程序自己搜出一条动作串；局面变了就重新搜。
- **影响图 / 势场（Influence Maps）**：在整张地图上算"我方影响力、敌方威胁、资源价值"的强弱分布，决定打哪、守哪、塔放哪。
- **案例推理（CBR）**：拿当前局面去历史库找最像的几局，看当时胜方怎么打，照做或微调——最贴合"胜方怎么打就怎么学"。
- **动态权重（Dynamic Scripting）**：规则还是那些规则，但每条规则的分量根据胜负/对手表现自动调。

实际做法是**分层组合**：

- **战略层**（该扩张还是进攻、走什么兵种）：效用打分，或者 GOAP/HTN 规划，或者案例检索；
- **战术层**（兵往哪走、打谁、守哪）：影响图、小队行为；
- **执行层**（具体怎么开矿、怎么偷矿、残血怎么撤）：行为树、状态机，也就是那种 if-else，这一层它很合适；
- **中间靠黑板**把各层、各线程的数据串起来。

局限也得说清：打分曲线、动作条件、案例库都得有人写或整理（知识获取瓶颈），状态怎么抽象、动作有哪些效果要人定义；长线经济取舍和战争迷雾下判断对手意图，传统架构仍然容易"机械"，换对手就失灵。这也是为什么 AlphaStar、TStarBot-X 后来转向"看人类回放模仿 + 自己打强化学习"；但它们的执行层/评估层仍保留分层与规则化结构，传统架构没被淘汰。

对咱们：开局保留手写决策树；中期战略层用效用打分，但权重不用人拍脑袋写，而是从胜方回放数据里学出来；加黑板做并行、影响图做空间判断、行为树降级为执行层。

### 专业版

**经典架构口径 [CT]**：

- **Utility AI**：对每个候选动作按多个 consideration 用响应曲线打分，取最高分或 top-k；代表《The Sims》系列。
- **Blackboard**：源于经典 AI 系统 Hearsay-II，游戏 AI 中作为共享工作记忆；各知识源/模块独立读写，仲裁器（优先级/效用）合并冲突，适合并行线程（经济/军事/侦察/防守）。
- **GOAP**：目标 + 动作（precondition / effect / cost），用 A* 规划动作序列，环境变化重规划；代表 F.E.A.R.（Jeff Orkin，GDC 2006）。
- **HTN**：层次任务网络，复合任务分解为原子任务，方法带前提；代表 Killzone 2/3（Guerrilla Games）。
- **Influence Maps / Potential Fields**：在地图网格上叠加影响力、威胁、资源价值；用于 RTS 选址、推进、防守与塔位评估。
- **Case-Based Reasoning（CBR）**：检索相似历史局面→复用/修正；RTS 学术界有从回放建案例库、学概率行为模型的工作（如 Dereszynski et al. 2007 从 StarCraft 轨迹学概率行为模型；Ontañón 等的 case-based planning）。
- **Dynamic Scripting**：规则权重按对局胜负在线调整（Spronck et al.）。

**分层口径 [IN]**：战略层（效用/规划/CBR）→ 战术层（影响图/小队行为）→ 执行层（BT/FSM）→ 黑板共享状态；行为树定位为执行层而非战略选择层。

**传统架构边界 [CT]/[IN]**：知识获取瓶颈（打分曲线/动作效果/案例库需人工整理）；状态抽象与动作效果需人定义；部分可观测（战争迷雾）+ 长线经济取舍仍难，换对手/策略易失效；现代 RTS AI（AlphaStar、TStarBot-X）转向模仿学习 + 强化学习，但仍保留分层结构与规则化执行/评估组件。

**咱们的落法 [IN]**：开局保留手写决策树（当前 drawio 开局树：地图类型×经济倍数×模式×起始配置→侦察/开矿/偷矿→机甲厂/陆军厂/空军厂→T2→出兵）；中期战略层用效用打分，权重/概率从胜方回放数据拟合；黑板承载状态汇总并行；影响图做空间判断；偷矿/扩张等多步目标用 GOAP/HTN 式小规划或案例检索；行为树降级为执行层。

**出处**：`rule_agent/models_v2/`（单棵决策树指标：意图约 44%～45%、选兵约 65%、选建筑约 60%、攻击目标约 74%，建塔/防御/升级几乎 0 召回）、`reports/dnn_v1/m1_data_export_report.json`（标签歧义率 0.4624）；F.E.A.R. GOAP（GDC 2006）、Killzone HTN（GDC）、The Sims Utility AI、Dereszynski et al. 2007（AIIDE）、Spronck et al. Dynamic Scripting。

---

## Q7. 什么是进化算法，什么是遗传算法，对我们有什么用？

### 人话版（30 秒）

进化算法是一大类"先造一批候选方案 → 拿成绩打分 → 留好的、汰差的 → 让好的混搭/小改 → 再来一轮"的优化方法，模仿生物进化。**遗传算法（GA）** 是其中最经典的一种：把方案编码成"基因"，用交叉（两个好方案混搭）和变异（随机小改）产生下一代，再用适应度函数打分选优；其他常见成员还有进化策略（ES / CMA-ES，更适合调连续参数）、遗传编程（GP，基因是程序/表达式树）。

对我们来说，**不能指望"两棵决策树互相打"就自己变强**：同策略镜像对局会打成 600 秒平局，没有胜负就没有选择压力。真正能用的方式是：把规则层/意识层那几十个可调参数（意图切换阈值、造兵节奏、反制开关、资源去向权重等）当成"基因"，先用神鹿离线样本的贴合度做快速筛选，再用少量真机对局验证。前提是先把第四十轮定调的**机制事实库**和**显式战略意图层**搭好，并补上两件事——**平局破分**（军力/经济/击杀比等）和**只喂可见信息的盲测**（确认离线贴合度没有全图/对手信息泄露），否则进化只会奖励作弊、跑出畸形打法。

一句话：进化算法适合当"意识层的自动调参器"，不是"意识的替代品"。

### 专业版

**术语口径（通用定义）**
- **进化算法（Evolutionary Algorithm, EA）**：一类基于种群、随机变异与适应度选择的黑盒优化方法统称，主要分支包括遗传算法（GA）、进化策略（Evolution Strategies, ES，含 CMA-ES）、进化规划（EP）、遗传编程（GP）、交叉熵方法（CEM）、差分进化（DE）等。适用：梯度不可得、目标函数昂贵、参数空间低维/中等维的场景。
- **遗传算法（Genetic Algorithm, GA）**：EA 的经典分支，典型环节：编码（二进制/实数/排列）→ 初始化种群 → 适应度评估 → 选择（轮盘赌/锦标赛/精英保留）→ 交叉（crossover）→ 变异（mutation）→ 迭代至预算耗尽。偏离散/组合搜索；**连续参数调优通常 CMA-ES / CEM 更稳**。
- **遗传编程（Genetic Programming, GP）**：基因是程序或表达式树，可自动"长出"规则/决策树结构；搜索空间极大、评估极贵，**不适合当前项目阶段**。

**我们当前的可进化对象（`[CC]`，来自服务器交接第三十九–四十轮）**
- 规则层决策树路线（`rule_agent`）的可调项均为低维可解释参数：矿点距离（当前 1200px，曾试 1600px）、建筑/升级上限（机甲厂 ≤6、空军厂 ≤2、T2 机甲厂 ≤1、T3 矿 ≤3、火焰塔 ≤3、builder ≤3、scout ≤1）、造兵节奏（`RULE_PRODUCE_GAP` 默认 8.0s）、选兵 112 维 kNN 抽样、建筑/升级/进攻 96 维 kNN 抽样权重、残血后撤/集火/接敌阈值、`RULE_MOVE_MODEL` 开关等。
- 第四十轮（2026-12-22）人类定调：重点是**意识（L6/战略）与机制（L1）**，微操不是重点；要建机制事实库、显式战略意图层（FSM/BT）、对手 belief 与时机判断。

**为什么"同策略互打"不等于进化（`[CC]`）**
- 镜像自对弈（双方同策略）历史结果 600 秒平局（smoke51、smoke30）；同节奏对通用旧模型 8 胜 3 平，默认配置 2 胜 2 平；单局约 400–600 秒。
- 同代同策略互打没有胜负梯度，且易共进化循环/遗忘；必须有平局破分 + 对手池（不同参数种子、通用旧模型、神鹿回放锚点）才有选择压力。
- 过去约 40 轮实为人工试错进化，多条改动已被对局/离线证据证伪并回退（gap=12、攒钱等待、兵种数量上限、空军厂权重 3.0、attack 权重、矿上限 5、矿点 1600px、move 模型等）。

**离线证据与风险（`[CC]` / `[需核对]`）**
- 神鹿（Volcano g8–g17）10 局胜方样本：离线贴合度 96 维 kNN 选兵 92.9%、建筑 85.5%、升级 96.9%、进攻 97.0%；防守/受损窗口 94.1% / 87.5% / 95.5% / 97.3%。
- 上述贴合度**尚未做"只喂可见信息"的盲测**（交接标注 `[需核对]`：是否含全图/对手信息泄露）。若直接当适应度，进化会学会利用泄露信息 → 分数虚高、实战退化。
- 对神鹿真人尚无实战数据（`run_rule_vs_human.py --tag g18` 待跑）。
- 资源：采集任务在运行，公司服 cpuset 0-1 保留给站点，磁盘余量约 23G；纯在线大规模自对弈不可行。

**对我们的用途（`[IN]`）**

| 用法 | 适配 | 说明 |
|---|---|---|
| 离线代理适应度筛选参数 | 适合，优先 | 毫秒–秒级/个体；须先完成盲测确认无泄露 |
| 意识层小参数黑盒调优（CMA-ES / CEM / (μ,λ)-ES） | 适合，第二阶段 | 维度控制几十个以内；离线筛 + top-k 进实战 |
| 小规模联赛/锦标赛（含通用旧模型、参数种子、神鹿锚点） | 适合，小规模 | 需平局破分与随机化出生点/种子 |
| 从零进化整棵决策树或网络权重（GP/神经进化） | 不适合当前 | 评估成本高、可解释性丧失、易 reward hacking |
| 线上多局自对弈直接进化 | 不适合 | 违背第四十轮优先级、与采集抢资源 |

**落地前提（`[IN]`）**
1. 参数化：把规则/意识层全部可调参数抽为带类型与范围的配置文件（"基因"），策略代码只读配置；
2. 适应度函数 = 胜率 + 神鹿金标贴合度（盲测）+ 机制正确性硬约束（前置/不重复升级/产能配比），防漂移与作弊；
3. 顺序：先按第四十轮建机制事实库与显式战略意图层（FSM/BT + 对手 belief/时机），再让进化只调这些结构内的少量参数；
4. 流程：走 `ai-team-workflow` 立任务卡过门禁 A/B，先做最小探针验证"离线适应度能预测实战"；改前备份（`D:\rwrts` 非 git）。

**出处**：`AGENTS.md` §2（六维能力阶梯）、`AGENTS.md` §4（红线）、`HANDOFF-20261221-DAILY.md`（数据集/评测口径）、服务器 `/root/rw/HANDOFF.md` 第三十八–四十轮增补（规则层战绩、已否决/已撤回清单、2026-12-22 定调）。

---

## Q8. 规则层的决策树是怎么用回放数据训出来的？它又是怎么"进化"的？

### 人话版（30 秒）

规则 AI 的"脑子"是一组 if-else 问答树，老师是人类回放录像。做法分两步：

1. **把回放变成答题卡**：采集任务把人类 `.replay` 快进回放，每 5 秒存一张战场快照；窗口开头那一瞬间的战况算成 104 个数字特征（双方兵力、建筑、钱、比值等），这 5 秒里玩家做的第一条正经命令就是"标准答案"。只取胜方的操作当老师，同一局不会既当练习题又当考题。
2. **按题型各训一棵树**：该干什么（意图 7 类）、造什么兵（46 类）、建什么（24 类）、升什么（25 类）、打谁（7 类），外加开局第一座厂和第一个兵两棵小树。每棵树最多问 8 层、每片叶子至少攒够 25 个样本才下结论，产出机器用的 `tree.json` 和人能读的 `rules.txt`。

**它怎么"进化"**：服务器每小时跑一轮"扫新回放 → 抽新样本 → 老数据+新数据一起把 7 棵树从头重训 → 跟上一版比考试分记进档案 → 切成新版"。截至 2026-12-22 19:59 已滚 26 版、累计 12,209 个视角。注意这不是遗传算法/强化学习/自我对弈，也没有"打分淘汰"——新版不管比旧版好还是差都会直接上线；Volcano 神鹿专用的那套 kNN 模型是手工用十局样本做的，不参加这个自动循环。

### 专业版

**数据流（`[CC]`）**

1. **回放采集**：`batch_capture_reply.sh` + `capture_exact_speed_reply.py` 批量快进回放人类 replay，产出每 5 秒一帧的快照（`snapshots.ndjson`）与命令（`out_reply_1/2/3`、`out5x*` 等目录）；不使用原始 replay 索引。
2. **窗口抽样本**（`rule_agent/build_state_samples_v2.py`）：
   - 5 秒时间窗；窗首状态 → 104 维特征；标签 = 窗内第一条非 `move` 的战略动作（窗口只有 move 则丢弃）；只保留胜方行（`is_winner_team` 且 `winner_team` 非空）。
   - 意图 7 类（进攻 / 生产 / 建造 / 巡逻守卫 / 维修回收 / 运输 / 升级）；另有 choice_produce（46 类）、choice_build（24 类）、choice_upgrade（25 类）、attack_target（7 类）、opening_factory（5 类）、opening_unit（26 类）。
   - 分组切分：按 replay 的 MD5 哈希分 5 折（`is_test_replay`, seed=42, mod=5），同一局不会同时进训练和测试。
3. **训练**（`rule_agent/train_trees_v2.py`，MultiCART）：`--max-depth 8 --min-leaf 25`（开局两树 min_leaf=20）、`--coarse-build`；蓄水池限流 120k 训练 / 30k 测试；输出 `tree.json` / `rules.txt` / `metrics.json`。
4. **线上消费**（`rule_agent/player/rule_agent.py`）：每 ~1s 拉状态 → 转 104 维特征 → intent 树给意图概率排序 → 对应任务树选具体项；`cp<0.05` 的候选不硬凑。Volcano 专用分支（`models_volcano_uniq10`）改用 kNN：`knn.json`（96 维）用于 build / upgrade / attack_target，`knn_produce_112.json`（112 维）用于选兵，按邻居概率抽样而非死取 top1；`knn_move.json` 走位模型默认关闭。

**在线重训（`rule_agent/online_update.py`）**

- 常驻循环 `python3 online_update.py --loop --interval 3600`（每小时一轮；`--once` 可手动）：
  1. 扫采集目录，按 `data/state_v2/processed_views.txt` 记账，只抽没处理过的新视角 → `state_actions_inc_<ts>.jsonl.gz` + `views_index_inc_<ts>.jsonl`；
  2. 初始分片 + 全部增量分片一起重训 7 棵树 → `models_v2/v<ts>/`（实测单轮增量 18–21s、训练 278–291s）；
  3. 与上一版比较各树 `test_acc` 写入 `models_v2/history.json`（`delta_vs_prev`）；
  4. `models_v2/latest.txt` 指向新版本，线上直接用新版。
- 当前状态（`[CC]`，`history.json` 2026-12-22 19:59）：已 26 版，最新 `v20261222_195933`，累计 12,209 视角。该版 test_acc：intent 0.450、choice_produce 0.658、choice_build 0.576、choice_upgrade 0.560、attack_target 0.742、opening_factory 0.640、opening_unit 0.773。
- 性质与局限（`[IN]`）：这是数据驱动的周期重训，不是 Q7 的遗传算法/强化学习/自对弈，没有适应度筛选与自动回退（新版无论好坏都直接切 latest）；新样本主要来自正在采集的人类回放；神鹿 Volcano 专用模型 `models_volcano_uniq10` 为手工用 g8–g17 十局样本过采样（权重 40）导出，不在自动循环内。

**出处**：`rule_agent/build_state_samples_v2.py`、`rule_agent/train_trees_v2.py`、`rule_agent/online_update.py`、`rule_agent/player/rule_agent.py`、`rule_agent/models_v2/history.json`、`HANDOFF.md` 第三十九–四十一轮增补。


---

## Q9. 规则 AI 现在有用到 KNN 吗？它和决策树是怎么配合的？

### 人话版（30 秒）

在用，而且线上常驻那套 AI 就在用——火山图专项模型 `models_volcano_uniq10_raid` 里就带着 kNN 样本库。

分工是这样的：**判断"现在该干嘛"（意图）和开局出什么，用决策树；具体"选哪个兵、造哪个建筑、升什么、打谁"，换成 kNN**——就是翻神鹿那 10 局（g8–g17）的旧账，找最像当前局面的几条记录，按比例抽一个当年神鹿的选择。

kNN 库里有三份文件：`knn.json`（96 维，生产 268 条、建造 117 条、升级 64 条、进攻目标 131 条）、`knn_produce_112.json`（112 维，选兵专用 268 条）、`knn_move.json`（走位 1037 条，默认关着没启用）。

通用模型 `models_v2` 和新训的 `models_v3b_docs_v1` 都没带 kNN，是纯决策树。不管树还是 kNN，用的都是同一套 96/112 维特征和同一套标签口径——特征里没有地图坐标/位置这类空间信息，kNN 再"像"也是照着这套粗口径抄。

### 专业版

**加载与分工（`[CC]`，`rule_agent/player/rule_agent.py`）**

- `load_specialist_volcano()`：火山图专项目录（默认 `models_volcano_uniq10`，常驻服务用 `models_volcano_uniq10_raid`）里有 `intent_tree.tree.json` 就加载 7 棵树；随后按文件覆盖：
  - `knn.json` → 把 `choice_produce_tree / choice_build_tree / choice_upgrade_tree / attack_target_tree` 替换为 `KnnTree`（96 维）；
  - `knn_produce_112.json` → 再把 `choice_produce_tree` 替换为 `KnnTree`（112 维，带 T2 厂/高级兵种特征）；
  - `knn_move.json` → 生成 `move_tree`，但仅在 `RULE_MOVE_MODEL=1` 时启用（默认关闭）。
- 进火山图（地图名含 `volcano`）且专项模型存在时，`self.trees = self.volcano_trees`；其余地图用 `models_v2` 最新版（纯树，无 kNN 文件）。
- kNN 预测不是取最近 1 条，而是按任务权重（`KNN_WEIGHTS`）算距离，取邻近样本按概率抽样（`predict_probs`），保留神鹿的随机性。

**kNN 样本库规模（`[CC]`，`models_volcano_uniq10_raid/`）**

| 文件 | 维度 | 任务/条数 |
|---|---|---|
| `knn.json` | 96 | produce 268、build 117、upgrade 64、attack_target 131（神鹿 Volcano g8–g17 10 局胜方样本） |
| `knn_produce_112.json` | 112 | produce（选兵）268 |
| `knn_move.json` | 112 | move 1037（默认关闭） |

**与决策树/新标签模型的关系（`[CC]` + `[IN]`）**

- 火山主力现状 = 「决策树（intent / opening）+ kNN（produce / build / upgrade / attack_target）」混合；通用 `models_v2` 与 2026-12-22 新训的 `models_v3b_docs_v1` 均为纯树，未带 kNN 文件。
- 树与 kNN 共用同一特征空间（96/112 维），特征只含资源/单位计数/建筑计数/地形占比等汇总统计，不含敌我位置、矿点坐标等空间信息（`[IN]`：因此新功能如"去哪偷矿"要靠规则层补，模型自己学不到）。

**出处**：`rule_agent/player/rule_agent.py`、`rule_agent/models_volcano_uniq10_raid/knn*.json`、`rule_agent/models_v2/`、`rule_agent/models_v3b_docs_v1/`、`HANDOFF` 增补（`_addendum*.txt`）


---

## Q10. 规则 AI 现在还只是"几棵决策树"吗？GBDT、胜率头、弃权、战略状态机分别是什么？

### 人话版（30 秒）

不止树了，现在线上规则 AI 是**四件套叠在一起**：

1. **树换成梯度提升（GBDT）**：以前每类任务一棵 if-else 树（CART，深 8 层、叶子≥25 样本），表达力有限、概率没校准；现在换成 LightGBM 150 轮、63 叶、学习率 0.05 的多分类 GBDT，离线五个任务一致涨 1.6~9.8 个百分点，最难的长尾「升级什么」涨得最多（0.4887→0.5865）。导出的还是纯 Python 可遍历树，运行时**不依赖 lightgbm**，加载 0.12 秒、单次意图推理 1.21 毫秒。
2. **败方和平局样本也用了**：以前只取胜方操作当老师，现在败方（权重 0.4~0.5）和平局（权重 0.25）也进池子——既是"不要做什么"的反例，也让样本池大了、类别全了。
3. **弃权门控**：模型对自己没把握（意图最大概率 < 0.30）就不硬猜，退回保守默认动作；实测"肯答的题准确率"从 0.406 升到 0.465。
4. **显式战略状态机 v2 + 胜率头**：把"现在处在哪个战略意图"写成有优先级、有时限、有进入/退出条件的七个状态（开局、防守、转兵种、残局、收缩、进攻、扩张）；再配一个"这局现在赢面多大"的胜率头当闸门，赢面低就禁止贸然进攻。

**注**：胜率头离线 AUC 0.6726 看着能用，但线上才积了 10 局、1,031 行，留一局交叉验证均值只有 0.478（等于瞎猜），所以加了"验证 AUC ≥ 0.55 且验证样本 ≥ 300 且验证局数 ≥ 3"三重门，**目前实际不启用**，闸门退回旧行为。这是刻意保守，不是失败。

### 专业版

**离线对照（`[CC]`，`rule_agent/data/league/offline_ml_exp_20261223.json`，数据集 `state_v5` s0–s3 共 1,076,180 行，按 replay 分组切分，测试集只取胜方样本）**

| 任务 | n_test | CART(d7,ml30) | GBDT(150 轮) | GBDT+败方 w0.4 | GBDT ECE（CART ECE） |
|---|---|---|---|---|---|
| intent | 3,610 | 0.3690 | 0.4058 | 0.4116 | 0.0161（0.0487） |
| produce | 3,472 | 0.5939 | 0.6273 | 0.6434 | 0.0422（0.0284） |
| build | 3,427 | 0.5416 | 0.5821 | 0.5921 | 0.0258（0.0412） |
| upgrade | 133 | 0.4887 | 0.5564 | 0.5865 | 0.0616（0.1138） |
| attack_target | 3,573 | 0.7156 | 0.7392 | 0.7517 | 0.0182（0.0258） |

**实现（`[CT]`，已部署，均留备份）**

- `rule_agent/league_ml.py`（新增）：LightGBM 原生 API 多分类（`num_leaves=63, max_depth=7, lr=0.05, 150 轮, 4 线程`）+ 二分类 value 头；按 `group`(局 tag) 分组切分防同局泄漏；样本权重 胜 1.0 / 败 `--loser-weight`（默认 0.5）/ 平 `--draw-weight`（默认 0.25）；长尾类重加权 `TASK_CLASS_POWER`（upgrade 0.35）；验证集温度校准 `fit_temperature_multi/bin`（网格 0.4–4.0 最小化 NLL）；导出格式 `gbdt_v1` / `gbdt_bin_v1`（含 `temperature`、`val_auc`、`val_n`、`val_groups`、`n_games`）。
- `rule_agent/league_train.py`：`pool_main` 收败方/平局样本；新增 `pool_value.jsonl`（每局双方各抽样 ≤250 状态：胜方 y=1、败方 y=0，平局/镜像不标注）；`--engine gbdt|cart`、`--value-head 0|1`，整体异常自动回退旧 CART；开局两棵树仍用人类先验。
- `rule_agent/player/rule_agent.py`：`Tree` 支持 `gbdt_v1`（`softmax(raw/T)`，`calibrated=True`）；`_feat_val` 缺省统一 -1.0（与训练一致）；新增 `ValueHead`（`gbdt_bin_v1`），启用三重门 `val_auc ≥ RULE_VALUE_HEAD_MIN_AUC(0.55)` 且 `val_n ≥ 300` 且 `val_groups ≥ 3`，旧格式无 `val_n/val_groups` 一律不加载；意图弃权 `RULE_ABSTAIN`(默认 1) / `RULE_ABSTAIN_P`(0.30) / margin；选择器弃权 `RULE_CHOICE_ABSTAIN_P`(0.20)；决策记录新增 `p_win` / `ttl_left` / `abstain`。**仅对 calibrated 的 gbdt 生效，旧 CART 零影响。**
- `rule_agent/player/strategy.py` 重写为 v2：`STRATEGY_SPECS` 声明式七状态，优先级 `OPENING100 > DEFEND90 > TECHSWITCH70 > ENDGAME60 > CONSERVE50 > ATTACK40 > EXPAND10`；每状态含 `enter/describe/priority/ttl/urgent/confirm/min_dwell`；`transitions` 记 `(t,from,to,reason)`；value gate `VALUE_ATTACK_MIN=0.35`（army<10 且 p_win<阈值时禁止 EXPAND→ATTACK，army≥10 豁免，p_win 缺失退回旧行为）。
- 校验：导出树与 LightGBM 原始预测 max_abs_diff 多分类 **9.54e-10** / 二分类 **5.25e-10**；沙盒 `train_model` 10,135 行 8 类共 **8.7s**；`tests/test_layers.py` 7 项全 PASS（含 `test_strategy_v2_gates`、`test_gbdt_runtime_and_abstain`）。

**线上现状（`[CC]`，2026-12-23 10:56 快照）**：三轮 GBDT 挑战者 `candmain_12231023 / 12231037 / 12231041` 梯子均 **0 胜 6 负**未晋升，main 仍 `12230918`；`pool_main.jsonl` 11,242 行、`pool_value.jsonl` 1,213 行（10 局）。归因口径：**不能直接归因 GBDT 或弃权门控**——旧池几乎全是旧 main 镜像胜方样本（produce 仅 3 类）、部署前 CART 挑战者 `12231001` 也是 1-5、且 10:21–10:39 基准战记录跨新旧 `player` 代码混合，需 `RULE_ABSTAIN=0` / `--engine cart` 受控对照才能拆开。

**开关与回滚**：`RULE_ABSTAIN=0` 关弃权；`RULE_VALUE_HEAD=0` 关值头；`RULE_STRATEGY/BELIEF/MECHANISM=0` 关对应层；训练侧 `--engine cart --loser-weight 0` 回旧 CART+仅胜方；备份 `/root/rw/rule_agent/backup_20261223_ml_live/`（5 文件）。

**出处**：`HANDOFF.md` 第五十五轮（L2643）与第五十五轮补充（L2754）、`rule_agent/league_ml.py`、`rule_agent/player/strategy.py`、`rule_agent/tests/test_layers.py`、`data/league/offline_ml_exp_20261223.json`。

---

## Q11. 规则 AI 现在打得过人了吗？g18–g22 几局真人实战结果如何？

### 人话版（30 秒）

**还没打赢过。** 自 2026-12-22 晚起，规则 AI 常驻服务器 `189.24.93.63:5327`，神鹿一进房就自动开打、赛后自动归档。到 12-23 上午共打了 5 局：**4 局判负、1 局中途断线（g21）**，0 胜。

- **g18**（12-22 20:46→20:54，8 分 32 秒）：规则 AI 第一战，**败**。决策 476 次、提交命令 335 条、HTTP 调用 11,430 次、错 6 次。
- **g19**：**败**（决策 311、提交 204）。这局暴露"明明寡不敌众还冲上去打"（79 条 attack/guard 里 76 条是我方兵力 ≤ 敌方），随后加了**实力比闸门**：打不过就避让去打对方的矿。
- **g20**：**败**（461 / 260 / 错 8）。带实力比闸门的第一局。
- **g21**：**中断未分胜负**（`NATIVE_PEER_CONNECTION_LOST`，694 / 332），当时模型 `models_v4d_docs_v1`。
- **g22**：**败**（306 / 132）。

所以论文里要如实写：**规则 AI 目前对真人 0 胜 4 负 1 中断，主要差距在意识（兵力对比、进攻时机）而不在操作**；每局都在转成下一轮的修改（g19→实力比闸门、g20→偷矿意图、g21/g22→换新特征模型 v3c/v4d）。

### 专业版

**逐局档案（`[CC]`，`/root/rw/b11_live/archive/g*/match_summary.json`）**

| 局 | 结果 | decisions | submitted | httpCalls | httpErrors | 备注 |
|---|---|---|---|---|---|---|
| g18 | `LOCAL_NATIVE_DEFEAT` | 476 | 335 | 11,430 | 6 | 首战，模型 `models_volcano_uniq10_raid`；时长 8 分 32 秒 |
| g19 | `LOCAL_NATIVE_DEFEAT` | 311 | 204 | — | — | 暴露寡不敌众仍进攻，随后上线实力比闸门 |
| g20 | `LOCAL_NATIVE_DEFEAT` | 461 | 260 | — | 8 | 实力比闸门后首局 |
| g21 | `ONGOING`（`NATIVE_PEER_CONNECTION_LOST`） | 694 | 332 | — | 2 | 00:30:48，模型 `models_v4d_docs_v1` |
| g22 | `LOCAL_NATIVE_DEFEAT` | 306 | 132 | — | 2 | 01:08:58 |

- 编排：`run_rule_vs_human.py --tag gN`；host=规则 AI（P0）、人类=P1；`host.naturalResult=LOCAL_NATIVE_DEFEAT` 表示规则 AI 败。
- 常驻入口：`rw-rule-arena.service` 监听 `5327/tcp+udp`（ufw 已放行持久化），每局自动取下一个 tag（`archive/g*` 最大 +1）。
- 模型切换轨迹：`models_volcano_uniq10_raid` →（00:17）`models_v3c_docs_v1` →（00:57）`models_v4d_docs_v1`，旧 unit 均备份为 `rw-rule-arena.service.bak_*`。
- 已固化的改进：实力比闸门（`try_avoid_raid`，weak 时改打敌矿）；`g19` 影子回放 12 个"寡不敌众还打兵"时间点全部变为 `attack_move` 打敌矿。
- 局限 `[IN]`：`p_win` 胜率头目前因三重门未启用，实力比仍是阈值启发式（0.8）；偷矿小分队走位/避敌、打完矿后的行为仍简化。

**出处**：`/root/rw/b11_live/archive/g18..g22/match_summary.json`、`HANDOFF.md` L2282（g18）、L2346（g20）、L2472–L2511（g21/g22）、`systemctl status rw-rule-arena`。

---

## Q12. 我们到底有多少数据？几个口径的数字怎么对得上？

### 人话版（30 秒）

别被一堆数字绕晕，只要记住**口径**：

- **原始回放**：采集目录 `out_reply_1/2/3` + `out5x*` + old 共 **12,646 个视角**、对应 **5,747 个不重复回放**；其中判定"能用于训练"的可用视角 **12,040 / 13,982（86%）**。
- **按局去重后**：`out` 目录 4,693 局。
- **`pairs_v2` 数据集**（旧 DNN 协议）：1,631 局 / 3,230 视角 / 641,415 条观测 / 1,121,265 个动作。
- **DNN v1 干净分组切分数据集**（`dnn_v1.m1.20261224_gsplit`）：**1,210 局 / 2,075 视角 / 758,000 样本**，其中 train/val/test = 971/118/121 局（606,104 / 76,023 / 75,873 样本），跨切分泄漏 0、重复视角 0。

**一句话**：会议室里说"我们有几千局"指的是按局去重后的回放数（4,693 / 5,747）；说"十万级样本"指的是状态-动作切片；说"干净数据"只能指 gsplit 那 1,210 局 758,000 条——**三个数不冲突，是不同粒度。**

### 专业版

**`[CC]` 口径层级**

| 层级 | 数字 | 来源 |
|---|---|---|
| 采集视角（原始） | 12,646 视角 / 5,747 不重复回放 | `data/state_v2` 索引（out_reply 4,116 + out5x 270 + old 1,632） |
| 可用视角 | 12,040 / 13,982（86%） | 可用性过滤后 |
| 按局去重 | 4,693 局 | `out` 目录去重 |
| `pairs_v2` | 1,631 局 / 3,230 视角 / 641,415 观测 / 1,121,265 动作 | `/root/rw/train_data/pairs_v2/` |
| 重训累计 | 26 版、累计 12,209 视角（至 2026-12-22 19:59） | `rule_agent/models_v2/history.json` |
| gsplit（DNN v1） | 1,210 局 / 2,075 视角 / 758,000 样本（含 noop 325,610、real 432,390） | `dataset_manifest.json`（`split_manifest_hash=dfcdd5f0…`） |

- gsplit 去重：`entries_kept=2,075`、`dropped_dup=408`（`dropped_samples=171,400`），`groups=1,210`，`shards=2,046`；`groups_crossing_split=0`、`duplicate_view_ids=0`。
- **切分纪律**：必须按 replay 分组（同一局的所有视角只能在同一折），**绝对不能 random split**；这是 2026-12-22 独立审计（`AUDIT-20261222-001`）查出的硬伤（旧切分 31% 跨切分、408 重复视角 18.9%），也是 v1.4 重切的原因。

**出处**：`AUDIT-20261222-001-DNN-V1-DATA-SPLIT-VOCAB.md`（v1.2）、`IMP-20261223-001` §1、`rule_agent/models_v2/history.json`、`HANDOFF.md` 第四十六轮。

---

## Q13. DNN v1 的 v1.4 是什么？"15 项门槛 4 过 11 不过"到底意味着什么？

### 人话版（30 秒）

DNN v1 是"**看整张战场地图直接挑动作**"的神经网络（实体自注意力 + 地图 CNN + 全局 MLP + GRU 历史四路融合，输出 8 类动作 + 选谁当 actor + 打谁 + 坐标 + 参数）。v1.4 做了两件事：

1. **重切干净数据**：把 1,210 局按局重新分 80/10/10，同一局绝不跨训练/验证/测试（之前有 31% 泄漏、408 个重复视角）。
2. **加条件化头**：让"已经选出动作"再反过来指导 actor / 目标 / 坐标 / 参数四个头（`action_cond` + `actor_ctx`），参数量 2.07M。

结果是**训练跑满 15 轮（1 小时 51 分），但 15 项验收门槛只过 4 项、11 项没过**：动作 top1 0.711927（门槛 0.80）、动作 macro-F1 0.346888（比 MLP 基线高 0.020177，但门槛要 0.03）、actor 精确率 0.332619、目标 top1 0.406100、坐标网格 top1 0.045198、端到端主指标 0.022886（门槛 0.35）、目标切换 F1 0.027137（门槛 0.45）。

**最值钱的一条教训**：v1.2 旧切分上 `goal` 指标 0.875 好看，干净切分后 goal macro-F1 掉到 0.0752、action top1 掉到 0.6193——**旧高分主要来自泄漏/金标捷径**。所以现在一律以干净切分为准，旧数字作废。

### 专业版

**`[CT]` v1.4 训练**：dataset `dnn_v1.m1.20261224_gsplit`；`h_t=384, entity_d=160, attn_layers=2, attn_heads=4, head_hidden=96`，`action_cond=true, actor_ctx=true, coord_spatial=true`，`batch=128, warmup 3 + joint 12, lr 3e-4, wd 0.01, amp`，`prev_goal_dropout=1.0`（state-only 协议）；参数量 **2,073,139**（关新 flag 为 1,820,179）；warmup 3/3 + joint 12/12 跑满，1h51m49s，`best_joint.pt` = joint ep8（val_macro_f1 0.338242，val_loss 9.077950），sha256 `b3b0dd00…`。

**`[CT]` test 15 项（75,873 样本，state-only，gsplit）**

| 指标 | 值 | 门槛 | 判定 |
|---|---|---|---|
| action_top1 | 0.711927 | ≥0.8 | FAIL |
| action_macro_f1_delta_vs_mlp | 0.020177 | ≥0.03 | FAIL |
| actor_exact | 0.332619 | ≥0.6 | FAIL |
| actor_f1 | 0.523946 | ≥0.7 | FAIL |
| target_top1 | 0.406100 | ≥0.55 | FAIL |
| coord_grid_top1 | 0.045198 | ≥0.5 | FAIL |
| coord_median_err | 0.105341 | ≤0.04 | FAIL |
| type_param_top1 | 0.663570 | ≥0.7 | FAIL |
| e2e_main_rate | 0.022886 | ≥0.35 | FAIL |
| goal_macro_f1 | 0.298194 | ≥0.4 | FAIL |
| goal_macro_f1_delta_vs_majority | 0.220188 | ≥0.05 | PASS |
| branch_switch_f1 | 0.027137 | ≥0.45 | FAIL |
| invalid_decode_rate | 0.000395 | <0.005 | PASS |
| params_min / params_max | 2,073,139 | 1.5M–3.0M | PASS / PASS |

**同协议对照（gsplit test）**：MLP 新基线 top1 **0.691603** / macro-F1 **0.326711**（best_epoch 26/30）；v1.3 top1 0.726886 / macro-F1 0.349320；v1.4 相对 v1.3 actor exact +5.6pt、goal macro-F1 +3.8pt，但 action top1 −1.5pt、target −3.2pt、type_param −3.6pt；v1.2 在干净切分上崩塌（action top1 0.6193、goal macro-F1 0.0752、e2e 0.00059）→ 旧报告 goal TF 0.875 为泄漏假象。

**假设结论 `[IN]`**：H3（动作条件化头改善参数头）未被支持（actor 变好、target/coord/type_param 回退）；H4（goal 类权重）部分支持；H5（容量 1.5M→2.07M 净收益）未支持（joint ep8 后 val_loss 回升）；H6（干净切分更保守）部分确认；H7（跑满 12 joint）已验证。

**出处**：`IMP-20261223-001-DNN-V1-V14-AWARE-TRAIN-EVAL.md`、`ARCH-20261223-001-DNN-V1-V14-AWARE.md`、`TASK-CARD T-20261223-001`、`DIAG-20261222-001`、`AUDIT-20261222-001`。

---

## Q14. 跑完一整轮训练 / 一局对战 / 一次 LLM 决策，花多少时间和钱？

### 人话版（30 秒）

- **训练**：DNN v1.4 在**一张 12GB 显存的消费级显卡**上训练 15 轮，**1 小时 51 分 49 秒**（warmup 3 + joint 12）。不需要 A100，一台带独显的笔记本/台式机就够——这是"经济可行性"最硬的一条。
- **对战提速**：240 秒的局，2 倍速 131 秒跑完、4 倍速 63–72 秒、8 倍速 31 秒、16 倍速 15.6 秒；跑 8 倍速时平均约 1.2 个核、16 倍速平均 1.9 核（峰值 3.3 核）、内存 868MB。8 核 16GB 的服务器能同时跑好几路。
- **推理**：DNN 在 CPU 上单次前向 **8.2 毫秒**（p95 9.5 毫秒）；规则层 GBDT 运行时加载 0.12 秒、单次推理 0.15–1.21 毫秒。
- **LLM 分支（DeepSeek API）**：一次 100 次调用的对局片段烧 393 万 token（其中 330 万走缓存），**折算花费 0.094 美元**（约 7 毛钱）；若走 open 分支、每次 40k 字符 prompt，缓存命中 89.8%。**LLM 是"单价便宜、但每局都要花"的活；规则/DNN 是一次训练、线上零边际成本。**
- **服务器**：8 核 16GB、**无 GPU**、根盘 99G 已用 82G（87%，剩 13G）——所以重训练在本机、服务器只跑常驻对战/联赛/Web。

### 专业版

| 项 | 实测值 | 来源 |
|---|---|---|
| DNN v1.4 训练 | 1h51m49s，15 epoch（warmup 3 + joint 12），本机 12GB 显存 GPU，`amp=true, cuda_prefetch=true` | `IMP-20261223-001` §1.2 |
| DNN CPU 推理（eager） | p50 8.204ms / p95 9.476ms | 本轮实测 |
| GBDT 运行时 | 加载 5 树+值头 0.12s；intent 1.21ms、produce 0.26、build 0.46、upgrade 0.46、attack 0.43、value 0.15ms | 第五十五轮 |
| 回放 2x | 240s 局 ≈131s 墙钟 | 第四十五轮前实测 |
| 回放 4x | ≈63–72s（均 0.8 核 / 峰 1.3 核 / 1.0GB） | 同上 |
| 回放 8x | runWall 31.3s（均 1.16 核） | 第五十四轮 |
| 回放 16x | runWall 15.6s（均 1.86 核 / 峰 3.26 核 / 868MB / load 8.0–8.8） | 第五十四轮 |
| 在线重训单轮 | 增量 18–21s + 训练 278–291s（`online_update.py --once`；`--loop` 已停） | 第四十六轮 |
| LLM G15 | 100 次调用（A45/B55）、3,930,187 tokens（cached 3,295,744）、重复意图 5/91=5.5%、花费 **$0.094164** | G15 报告 |
| LLM G12 | 195 次调用、7,982,841 tokens（cached 89.8%）、平均 prompt/ call 40,533 字符（system A 62,299 / B 57,899 字符） | G12 报告 |
| 模型 API | `https://api.deepseek.com/v1`，默认模型 `deepseek-flash`，按量付费 | `b11_agent/config.py` |
| 服务器 | 8C/16G，无 GPU，`/` 99G 用 82G 剩 13G（87%），load 9.8（8 核） | `df -h` / `uptime` |

**成本结论 `[IN]`**：本项目全部使用**免费/开源训练栈**（PyTorch、LightGBM、SQLite/JSONL）+ 一台消费级独显机 + 一台 8 核服务器 + 按量 DeepSeek（单局亚美元级），**无任何云 GPU 租赁支出**；数据采集是自建 headless 回放，无标注外包。主要不是钱的问题，是**服务器磁盘（剩 13G）与时间**。

**出处**：`IMP-20261223-001`、`HANDOFF.md` L2566（第五十四轮提速）、L2394 起（重训）、G12/G15 报告、`df -h`。

---

## Q15. 法律与合规上，哪些红线不能碰？

### 人话版（30 秒）

五条：

1. **只用正版、只做单机研究**：不修改、不反编译、不分发游戏本体；论文里明确写"单机研究、不进入多人联机、不含游戏本体与反编译产物"。
2. **自研 Host 源码包是战队私有的**：`RW_PC115_TEAM_Standalone_Host_Source_20261029/` 的 README 写明"仅供可信战队成员私下共同开发"，须自备正版 `game-lib.jar`/`assets/`、冻结 SHA256 校验、未核实许可前**不要公开发布**。
3. **不要把令牌/内部比赛证据发给云模型**：README 明确"不要将 `B05_TOKEN` 或内部比赛证据发送给云模型"——所以 LLM 分支只用公开的 DeepSeek API，且 prompt 里不放 token、不放过往真人局原始日志。
4. **玩家 ID 匿名化**：论文/FAQ 里出现的"神鹿"是真人 ID，正式稿要换成"某高分段玩家/人类陪练玩家"；"放水打法"这类定性措辞也要去掉，改为"低强度陪练"。
5. **第三方代码只借方法不拷代码**：AlphaStar / dsntnn / google-research 是 Apache-2.0 可参考；其余没有 LICENSE 的仓库默认保留所有权利，只参考论文与方法，不复制源码；自己的代码上传 GitHub 前确认没有夹带他人代码与内部 token。

### 专业版

- **游戏本体与引擎**：使用官方 Rusted Warfare 1.15 headless + 官方 agent SDK 采集；回放来自公开/自有对局，仅作单机研究用途；论文声明"单机研究、不进入多人联机、不含游戏本体与反编译产物"。
- **Standalone Host 源码包**（`RW_PC115_TEAM_Standalone_Host_Source_20261029/README_FIRST.md`）：私有战队包；须自备正版 `game-lib.jar`、`assets/`；对冻结 JAR 做 SHA256 校验；未核实许可前不得公开发布；**`B05_TOKEN` 与内部比赛证据不得发送给云模型**。
- **数据与隐私**：真人实战归档在 `/root/rw/b11_live/archive/g*/`，含玩家 ID；公开展示、论文引用须匿名化；`archive/` 不进入公开仓库。
- **第三方开源**：调研归档纪律——无 LICENSE 默认保留所有权利，只参考方法不拷贝代码；Apache-2.0 仓库（AlphaStar、dsntnn、google-research）可参考并须保留版权声明；2025–26 预印本（PLAP、STRATA 等）许可未逐一核查，仅作方法引用。
- **API 与数据出境**：DeepSeek API 按量付费，调用内容为游戏状态摘要与技能文本，**不含**玩家 ID、token、内部比赛证据。
- **论文层面**：参考文献按引用顺序编号、图/表有编号与出处、数据与证据分级标注 `[CC]/[CT]/[IN]/[UN]`；致谢与指导教师信息经本人确认后填写。

**出处**：`RW_PC115_TEAM_Standalone_Host_Source_20261029/README_FIRST.md`、`RESEARCH-20261223-002/003`、`/root/rw/b11_live/archive/`、论文 §5.5 与附录。


---

## Q16. DNN 现在能进真局打了吗？打出来什么结果？

### 人话版（30 秒）

**能进真局了，但还打不过规则 AI。** 2026-12-23 上午把 DNN v1.4 接进了真实对战（`dnn_live/live_player.py`），按联赛同规格（240 秒、8 倍速、每 2 游戏秒决策一次）和规则层的树玩家打了 6 场，**0 胜 6 负**。

问题不在"不会算"，而在**"几乎不动"**：643 次决策里 **606 次是 noop（94.2%）**，只提交了 9 条命令，6 场结束时 DNN 只剩 2～4 个单位、规则 AI 还有 15～19 个。根因查出来两条：

1. **训练数据里 97.6% 是海图（sea），线上打的 Volcano 是陆图（land）**——模型见过的和它现在看到的不是一个分布；
2. 即使回到干净的离线测试集，开局早期（tick<600、只有 2 个单位时）top1 也只有 0.4766，模型自己就倾向于输出 noop。

已经把"观测轮询和决策节拍解耦（0.5s 一次缓冲快照）"修了，DNN 从"93/93 全 noop"变成能偶发造兵/造建筑；但要真打，先得补陆图/熔岩图数据。

### 专业版（`[CT]`，`IMP-20261223-002`）

- **对局规格**：联赛同规格 `gameMs=240000`、`rate=8`、`wall=300`、决策间隔 0.25s 墙钟（=2.0 游戏秒）；对手为规则树玩家 `rule_agent.py`；地图 `[p8]Volcano (8p)`。
- **6 场结果**：`naturalResult` 全部 `ONGOING`（240s 预算耗尽、DNN 基地未被摧毁），按联赛 fallback（存活单位数）判负：DNN 2–4 vs 规则 15–19。
  - vs `models_league_candmain_12230918`（联赛 main）：3 vs 19（loss）、2 vs 18（loss）
  - vs `models_league_candmain_12230414`（胜率最高，对 main 5-0-2）：2 vs 19、2 vs 19
  - vs `models_v4d_docs_v1`：4 vs 16、2 vs 15
- **行为指标**：6 场合计 643 次决策 → `noop` **606（94.2%）**、`train` 10、`build` 27；实际提交 9 条（`dedupe` 2、`skip` 26：`build_action_not_in_menu` 24 + `train_action_not_in_menu` 2）；CPU 推理均值 16.2–123.3ms、单次最大 1323.9ms。
- **在线映射修复**：`decisions.jsonl` numpy 真值崩溃；`build_progress` 对齐训练捕获约定；`hp_ratio` 补 `hp/max_hp`；`has_queue/queue` 改用 `commandCenter`/role=factory；`ingest()` 以 `DNN_POLL_INTERVAL=0.5/rate` 高频缓冲快照（≈30 game tick，训练快照中位 45 tick）。
- **数据覆盖缺口**：数据集 2,075 个 replay 中 `map_type` = sea **2,026（97.6%）**、unknown 17、land **23（1.1%）**、lava 9（0.4%）；test 前 60 shard 23,636 样本 100% 为 sea。在线 Volcano 解析为 land；消融显示恢复 sea/全局向量可把离线早期样本 noop 概率 0.595→0.305。
- **离线底子**：干净 test 集 top1 0.7119、noop_p 0.3265；开局早期（tick<600、own=2，n=642）top1 0.4766，pred build 339/train 153/noop 146/move 4。
- **下一步**：采集 Volcano/land/lava 地图数据（首要）；修提交回执记账（`submitted_ok=0` 因 `Client(timeout=3.0)` 高负载返回 unknown）；模型侧 decode 对 build/train/upgrade 的 `type_param` 加可建造/可生产集合合法性掩码（单独评审）+ noop 去偏 / 分阶段评价。

**出处**：`IMP-20261223-002-DNN-V14-LIVE-VS-RULE.md`、`ARCH-20261223-001`、`/root/rw/dnn_live/`、`HANDOFF.md` 2026-12-23 11:15 段。
