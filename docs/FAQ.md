# 项目 FAQ

> **文档版本**：v1.0 | 2026-12-18 建立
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
