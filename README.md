# RustedStrata

> **《铁锈战争》（Rusted Warfare 1.15）三层互补 RTS Agent** — Rule Layer × DNN Layer × LLM Layer（SKILL）
> GitHub：[yuyi-shenlu/RustedStrata](https://github.com/yuyi-shenlu/RustedStrata) ｜ 最近更新：2026-12-23 ｜ 状态：活跃开发（规则联赛在线迭代 · DNN v1.4 离线验收 + 真局影子 · LLM 技能层独立迭代）

RustedStrata 把三种决策能力放进同一个项目：**规则层**负责稳定、精确、可审计、可兜底的脚本/搜索/传统 ML；**DNN 层**负责从人类 replay 学来的局面理解、动作分布与单位级指针；**LLM 层**通过 SKILL 技能化流程负责战略理解、运营规划与多线取舍。
三层按各自擅长的领域**互补协作**，而不是按“谁独占哪一层”切分；同一决策允许多层共同参与、互相校验、按开关降级。

> **当前诚实结论（2026-12-23）**：项目尚未得到稳定战胜内置/真人对手的版本。规则层已在真人 A/B 与常驻联赛中迭代到第 56 轮；DNN v1.4 通过 15 项离线门槛中的 4 项，接入真实对局为 0 胜 6 负，仍不能上岗主导决策；LLM 技能层在独立实战会话中迭代。所有胜负只认游戏内状态变化（replay / observe 时间线），不以日志或提交计数为准。

---

## 1. 三层互补技术栈

| 层 | 技术谱系 | 擅长 | 当前落地形态 |
|---|---|---|---|
| **Rule Layer** | Rule-Based System、Utility 路由、FSM/BT/HFSM、kNN、CART、GBDT、Value Head、联赛选择 | 稳定、精确、高效、可解释、可回滚、永远有兜底动作 | `code/rule_agent/`：`strategy.py` 的 `rule_router`/`route_candidates` + `player/rule_agent.py` 树/GBDT/值头运行时 + 决策树联赛 `league_train.py` + 基准战循环 |
| **DNN Layer** | 实体自注意力 Transformer、地图 CNN、全局 MLP、历史 GRU、行为克隆（BC）；后期可接 RL | 快速推理、集合级单位指针、模式识别、毫秒级微操潜力 | 在线仅 609 维 MLP 先验（默认 `off`，可 `shadow`/`drive`）；DNNPolicy v1.x 在 Windows 训练区离线迭代，服务器 `dnn_live/` 为真局运行副本（**未入库**） |
| **LLM Layer** | DeepSeek API tool-calling、SKILL 技能库、经济/军事双部长、双线程错峰调用 | 战略理解、泛化、开局/运营/多线规划 | `code/b11_agent/`：11 个七段式 `SKILL.md` + `route.md` + `roles/` 双部长；决策周期约 1–2s |

**六维能力阶梯与主责（主责 ≠ 独占）**：

| 难度 | 能力 | 主责层 | 要点 |
|---|---|---|---|
| L1 | 机制（怎么打） | DNN 主责；Rules 留确定性事实；LLM 不背 | 单位克制、造价/科技、地图特性、tick/帧时序；规则负责合法性与可达性 |
| L2 | 操作（微操） | DNN | 毫秒级执行；当前 DNN v1 为命令级 8 类动作，单位级微操尚未完全覆盖 |
| L3 | 运营（局部/战术） | LLM + Rules | 开局、扩张、生产配比、科技、攻防姿态；SKILL 库 + 规则路由 |
| L4 | 多线 | LLM/DNN/Rules | LLM 定意图与取舍，DNN 打候选/紧迫度分，Rules 做调度与 actor 分配 |
| L5 | 博弈（心理/外交） | LLM | 佯攻、诱骗、节奏欺诈；SDK 无 chat 通道，外交受接口边界约束 |
| L6 | 意识（宏观/战略） | LLM/DNN/Rules | LLM 长期规划；DNN 缺成熟 value/胜率/威胁头，当前由规则层 GBDT 值头临时补位 |

> 口径纠偏：**SKILL 是技能库/决策协议包，不是打分系统**；打分由 `rule_router` 读 `route.md` 的 `trigger`/`score_rules` 表达式完成，带 `SKILL_HOLD_CYCLES=3` 滞回防抖。`validate_skill_scope` 当前是**软作用域 + 审计**（仅结构性不支持的工具被拒），旧文档“越界即拒绝”的说法已过时。规则层实际落地是 Rule-Based/Utility 路由，**不能用 FSM 代称全部规则方法**。

---

## 2. 仓库目录导览

```
RustedStrata/
├── README.md                     # 本文件（2026-12-23 大版本更新）
├── AGENTS.md                     # 协作红线、证据分级、采集/训练纪律、服务器资产口径
├── ARCHITECTURE.md               # As-built 架构与一次决策周期（含六维增补）
├── CONSOLIDATION-20261219.md     # 两分支整合记录（来源映射/哈希/排除项）
├── code/
│   ├── b11_agent/                # LLM/SKILL 运行时：agent.py / strategy.py / awareness.py
│   │                             #   prompt.py / tools.py / roles/ / skills/（11 技能 + profiles）
│   ├── rule_agent/               # 规则层在线运行时（自 /root/rw/rule_agent 同步）
│   │   ├── player/rule_agent.py  #   CART/GBDT/ValueHead 运行时 + 提交前 revalidate
│   │   ├── player/strategy.py     #   rule_router + 战略状态机 v2 + 弃权门控
│   │   ├── league_train.py       #   类 AlphaStar 决策树联赛（main/exploiter/PFSP/梯子）
│   │   ├── league_ml.py           #   LightGBM 训练/导出/一致性评估
│   │   ├── league_bench.py        #   跨模型双边基准战测量
│   │   ├── bench_loop.sh          #   基准战常驻循环（systemd transient unit）
│   │   ├── ctrl_v55.py / ctrl_v56.py / value_recheck.py  # 受控对照与值头复核
│   │   ├── tests/test_layers.py   #   规则层回归（机制/信念/战略/GBDT 运行时/压测）
│   │   └── models_v4d_docs_v1/    #   v4d 七棵 CART 树（规则文本 + tree.json + metrics）
│   ├── rts_panel/                # FAQ Web 管理面板与面板 worker（T-20261223-001）
│   │                             #   admin.env / panel.db / __pycache__ 不入库
│   ├── agent-sdk/                # Agent SDK 0.2.0 client + PROTOCOL.md
│   ├── llm_bridge/  verification/  analysis/  backups/   # 备查与验证材料
├── policy_prior_weights/         # 在线 MLP 权重 mlp_probe_sdk_v2.pt + SHA256SUMS
├── policy_prior/                  # P5 冻结特征包（默认 off）
├── docs/
│   ├── FAQ.md                    # 项目 FAQ v1.3（Q1–Q16，与线上 shenlu.help 同源）
│   ├── architecture/             # 六维能力阶梯 ARCH-20261221-001 等
│   ├── research/                 # RESEARCH-20261223-002 文献精读、-003 规则层 R0–R5 路线
│   │   └── papers/               # 论文 PDF 仅留服务器（123M，不入库；清单/MD5 见研究报告）
│   ├── handoffs/                 # 阶段性交接快照（live HANDOFF 在服务器 /root/rw，不入库）
│   ├── tasks/ implementation/ knowledge/ standards/ handover/ reference/
│   └── b11_project-README.md
├── harness/                      # 引擎侧 B09 协议/评测探针只读副本
├── dify/                         # Dify 影子画布 workflow/DSL（不接热路径）
├── verification/                 # MLP shadow/drive 探针与证据
└── legacy/                       # 整合前主线快照（只读归档）
```

**路径约定**：`code/b11_agent/config.py` 默认从 `code/b11_agent/../../policy_prior_weights` 读权重；SDK 由 `AGENT_SDK_PATH` 或 `code/agent-sdk/` 发现。规则层线上运行目录是服务器 `/root/rw/rule_agent/`（本仓 `code/rule_agent/` 是其提交快照，数据/模型池 `data/`、`models_v2/`、`__pycache__/`、`*.bak*` 不入库）。

**未入库的重要资产（在仓库外）**：

- DNN v1 训练主区：Windows `D:\rwrts\dnn_v1`（非 git 仓），数据 `E:\rwrts_dnn_v1_data\processed\dnn_v1.m1.20261223`；
- DNN 真局运行副本：服务器 `/root/rw/dnn_live/`（含 24M `best_joint.pt`）；
- 服务器运维流水交接：`/root/rw/HANDOFF.md`（持续追加，含路径/进程/取证细节）；
- 人类 replay 原始数据与采集输出：`/root/reply/`、`/root/rw/reply/`、`/root/rw/replays/`、`/root/rw/out_reply_1/2/3`（红线保护，禁止删除）。

---

## 3. 规则层联赛与在线服务（2026-12-22 → 12-23，第 44–56 轮）

### 3.1 赛制与组件

- **联赛循环**（`league_train.py`，8x 速度 / 240s 对局 / 600s 梯子）：新候选先打梯子（对 main 与历史对手），用双边对称计分（胜=1 / 平=0.5，P0/P1 双方各打），`pick_main_opponent` 按 PFSP 思路选对手；main 只有在胜 > 负且满足场次门槛时才被替换。
- **样本来源**：人类 replay 训练的 CART 先验 + 联赛 selfplay（约占训练池 60%，败方/平局样本按权重 0.5 进入）；`league_ml.py` 训练 LightGBM（150 棵树）并导出运行时可执行的扁平树。
- **值头与弃权**：Value Head 预测胜率，启用三重门（`val_n ≥ 30`、胜/非胜样本各 ≥ 10、AUC ≥ 0.55），不达标自动关闭；弃权门控在低置信/异常局面回退规则主干与 `99_fallback`。
- **基准战**：`league_bench.py` + `bench_loop.sh` 以 systemd transient unit `rw-rule-bench` 常驻，每轮解析当前 `@main`，对 `hist_knn / hist_v3c / v4d` 各打双边 3+3 局（8x、1200s），同一 main 已完成场次自动跳过。
- **常驻服务**：`rw-rule-arena.service`（端口 **5327**，进房即打）、`rw-rule-league.service`（联赛训练/梯子）、`rw-rule-bench`（基准战循环）。只读查询：

```bash
systemctl status rw-rule-arena rw-rule-league rw-rule-bench --no-pager
journalctl -u rw-rule-league -n 80 --no-pager
tail -f /root/rw/rule_agent/logs/league.log
```

### 3.2 2026-12-23 关键事故与修复（第 56 轮，必须知晓的口径）

- **Bug**：`league_ml.export_booster` 导出的分裂字段是**特征列号**（0..135），而运行时 `_eval_flat_tree` 直接拿列号当特征名字典 key 取值，永远取缺省值 → 所有局面走同一条叶子路径 → GBDT 对任意输入输出同一常数（如 intent 全为“建造”、produce 全为 `mechGun`）。
- **修复**：`player/rule_agent.py` 的 `_eval_flat_tree` 增加列号→特征名映射，`Tree.predict_probs`/`ValueHead.predict` 传入 `self.features`；`tests/test_layers.py` 新增“第 2 维分裂树”回归断言，全套测试通过。
- **作废范围**：**10:21–13:55 之间在带 bug 运行时下评估的全部 GBDT 候选与受控对照（含 `gbdt_abstain1/abstain0`）结论全部作废**，不能再用这些 0-6/0-4 战绩评价 GBDT 或弃权门控。
- **修复后证据（小样本）**：受控对局 `ctrl_v56`（14:01–14:09）2 胜 2 负；修复后首个联赛挑战者 `candmain_12231358` 3 胜 3 负（对手含 main、`12230538`、`hist_knn`），未达晋升线。修复前同候选为 0-4，此前 13 个挑战者清一色 0-6。

### 3.3 测量口径与当前结论

- 基准战已完成约 60 场：四任 main 对 `hist_knn` 为 **0 胜 6 负**；`v4d` 对 `hist_knn` 为 **3 胜 3 负**（不再一边倒）。
- 值头 30 局复核 AUC 约 **0.48–0.72** 大幅波动，50 局口径约 0.599，属弱信号；三重门未稳定满足时保持关闭。
- 中午受控对照结论：弃权门控不是“0 胜 main”的主因；同池 GBDT 与 CART 差异不显著；主要结构性问题是 selfplay 池占比约 60%、对手多样性不足，容易选育出专克当前池子的候选。
- 以上在线战绩均为 `[CT]` 小样本证据；模型真实水平需继续累积修复后梯子与基准战场次，禁止提前外推。

---

## 4. DNN 层现状

- **在线 MLP 先验**：609 → 256 → 128 → 13，离线 test macro-F1 **0.3921**（10 类 0.4173），默认 `off`，可 `shadow`（只记录不接管）/`drive`（小流量）。
- **DNNPolicy（DNN v1，约 207 万参数）**：实体自注意力 Transformer + 地图 CNN + 全局 MLP + 历史 GRU 四路编码融合为 320 维 `h_t`；输出 8 类动作、actor/target 指针、坐标/type_param 与弱意图头（goal/region/commitment/focus/ttl/branch_switch）。
- **v1.4 干净分组切分（2026-12-23）**：group split 覆盖 1,210 个 replay / 2,075 个视角 / 758,000 训练样本；15 项离线门槛 **4 PASS / 11 FAIL**，overall=FAIL；同协议对照 v1.2/v1.3/MLP，未达上线标准。
- **真局接入 `[CT]`**：DNN v1.4 与规则层最强决策树对战 **0 胜 6 负**；643 个决策中 606 个为 noop（94.2%），根因之一是训练数据 **97.6% 为 sea 地图**而实战为 land 火山图，存在严重地图覆盖偏差；另有观测 schema 维度错位（41 vs 112）等工程问题已在迭代中修复。
- **训练纪律**：必须按 replay 分组切分（group split），**禁止 random split**；远程训练 `num_workers=0`；`val_loss` 在 epoch 7 后回升视为过拟合；执行优化（同步消除/预取/AMP）与超参变更（batch/lr/结构/损失权重）必须分开立项审批。

---

## 5. 数据管线与资产口径

### 5.1 采集与严格门

- 官方 **RW 1.15 Headless + agent SDK** 加载 `.replay` 逐帧回放，采集单位/建筑/迷雾快照并解析 replay 指令流，按逻辑 tick 对齐（`TICK_RATE=60`），逐帧 checksum 校验保真。
- 严格门永不放宽：`gate_pass = quality.ok is True and checksum.passed is True`，另含时长（≤3600s）、首视角正确 tick（≤150）、错误视角占比（≤5%）、快照空洞（≤300 ticks）、tick 回退=0、挂机尾巴（≤60s）等硬过滤。
- 采集为三机多实例：公司服 `189.24.93.63` 三个实例（`out_reply_1/2/3`，Xvfb :99/:100/:101，端口 41233/41243/41253），守护与自愈脚本常驻；cpuset `0-1` 必须留给 `wantong.shop`，**禁止 kill 采集进程或 wantong.shop**。

### 5.2 规模口径（FAQ v1.3 Q12，2026-12-23）

- 累计采集约 **12,646 个视角 / 5,747 局**；可用视角约 12,040/13,982（约 86%，不同批次口径）；文件名去重约 4,693 局；`pairs_v2` 数据集约 1,631 局；DNN v1.4 group split 用 1,210 局 / 2,075 视角。
- 不同数字来自不同统计范围（视角 vs replay、全量 vs 严格门、文件名 vs 内容 hash），引用时必须带口径，不能混用。

### 5.3 2026-12-23 归档闭环（Gen1 519 + batch2）

- Gen1 519 批次：523/523 文件 MD5/大小验收 PASS（含 `replay_commands_519.jsonl` 519 行、`commands_all.ndjson` 1,118 行、`pairs_v2_v2.tar.gz` 3.95GB 载荷完整读取），随后删除 523 个常规文件 + 1,038 个 symlink，保留远端 manifest/delete log 审计。
- batch2 候选：2,705/2,705 文件主验收 PASS；两个尾部损坏 tar 经独立抢救恢复 3,851/3,851 文件（`PASS_RECOVERED_BYTES_ORIGINALS_HELD`），二次批准后清理 3,859 文件 + 1,668 个空目录；11 个顶层目标删后取证全部 ABSENT_OK。
- 对局身份口径：Gen1 命令并集 **1,637 个唯一 replay basename**（1,118 个“小岛”系列 + 519 个 `rw_small_*`），与本地 `pairs_v2_v2.tar.gz` 的 `replay_coverage` 集合完全相等；batch2 合并后的 1,568 个 basename **全部是该集合子集，新增 0**。
- 本地 replay 归档（`E:\rw_server_archive\2026-12-23\`）：519 个散文件（71.6MB）+ 3 个 replay tar（共 6,375 成员，basename 去重 3,559），文件名并集 **4,078**，覆盖全部 1,637 个数据集对局身份。注意这是**文件名级去重 `[CC]`**，二进制内容 hash 去重尚未做。
- 截至 12-23 下午，现役 `out_reply_1/2/3` 合计约 19.7G 且仍在写入，**未批准删除**；服务器根盘约 86% 使用，后续应走“只读取证 → manifest/MD5 → 归档 → 二次批准 → JSONL 删除日志 → 删后取证”的同一流程。

---

## 6. 快速开始与自检

### 6.1 LLM/SKILL 层只读自检（不启动游戏、不调用 LLM）

```bash
cd code/b11_agent
PYTHONDONTWRITEBYTECODE=1 python3 -B test_role_split.py
PYTHONDONTWRITEBYTECODE=1 python3 -B test_schedule_args.py
PYTHONDONTWRITEBYTECODE=1 python3 -B test_receipt_v2.py
PYTHONDONTWRITEBYTECODE=1 python3 -B test_mlp_shadow_v2.py
PYTHONDONTWRITEBYTECODE=1 python3 -B test_mlp_drive.py
PYTHONDONTWRITEBYTECODE=1 python3 -B run_selfcheck.py
```

环境变量（按需）：`AGENT_SDK_PATH`、`B11_SKILLS_DIR`、`B11_POLICY_PRIOR_WEIGHTS_DIR`、`B11_DECISION_SHADOW`、`B11_POLICY_PRIOR_MODE`（`off`/`shadow`/`tiebreak`/`drive`，默认 `off`）、`B11_ROLE_SPLIT`、`B11_LLM_ADAPTIVE_SLEEP`。

### 6.2 规则层回归

```bash
cd code/rule_agent
PYTHONPATH=player:. python3 tests/test_layers.py        # 期望末尾输出 ALL TESTS PASSED
PYTHONPATH=player:. python3 tests/test_model_compat.py  # 模型导出/运行时兼容性
```

> 联赛/基准战会启动 8x 游戏进程并与现役采集共用机器，**不要在未经批准时手动并发拉起**；公司服 cpuset 0-1 保留给 `wantong.shop`。

### 6.3 FAQ 与管理面板

- 线上 FAQ：<https://shenlu.help>（`/q/q1`…`/q/q16`）；
- 面板代码：`code/rts_panel/`（FAQ 管理后台 + `/opt/rts_panel/worker.py`），部署样例在服务器 `/opt/rts_faq_web/`；`admin.env`（会话密钥/管理员口令）与 `panel.db` **禁止入库**。

---

## 7. 文档索引

| 用途 | 位置 |
|---|---|
| 协作红线/证据分级/服务器资产 | [`AGENTS.md`](./AGENTS.md) |
| As-built 架构与决策周期 | [`ARCHITECTURE.md`](./ARCHITECTURE.md) |
| 项目 FAQ（Q1–Q16，人话版+专业版） | [`docs/FAQ.md`](./docs/FAQ.md) |
| 六维能力阶梯 | `docs/architecture/ARCH-20261221-001-RTS-CAPABILITY-LADDER.md` |
| RTS AI 经典五篇 + 前沿 18 篇精读 | `docs/research/RESEARCH-20261223-002-RTS-AI-LITERATURE.md` |
| 规则层优化 R0–R5 路线（含 CMA-ES/TPE 调参） | `docs/research/RESEARCH-20261223-003-RULES-LAYER-OPTIMIZATION.md` |
| 外部引擎调研（RELAY-CN Base Engine） | `docs/research/RESEARCH-20261221-001-RUSTEDWARFARE-BASE-ENGINE.md` |
| 分支整合来源与哈希 | [`CONSOLIDATION-20261219.md`](./CONSOLIDATION-20261219.md) |
| 阶段交接快照 | `docs/handoffs/`（live 运维流水在服务器 `/root/rw/HANDOFF.md`） |

---

## 8. 证据分级与开发纪律

- 证据等级：`[CC]` 可核验事实 / `[CT]` 可核验测试结果 / `[IN]` 推断（必须标注）/ `[HY]`/`[UN]` 假设未核实（**不能**作为模型输入、标签或奖励依据）。
- 数据集红线：本地 `models/bc_v2/observations.jsonl`（3.28GB）、`actions.jsonl`（481MB）、`pairs_v2_v2.tar.gz`（151MB）；服务器 `/root/rw/train_data/pairs_v2/`、`/root/rw/replay_commands_519.jsonl`、`/root/reply/replay/`（8,058 个原始 replay）等禁止删除；任何清理必须先归档、MD5 验收、二次批准并保留 JSONL 删除日志。
- 训练切分必须按 replay 分组；禁止把联赛 selfplay 弱标签无审查灌入 BC 训练集；在线战绩与离线拟合指标是两张表，不能合并为单一“适应度”。
- 规则层产物必须是人类可读、可 diff、可回滚的文本（`route.md`/规则树 JSON/metrics），不接受不可解释的黑盒结构直接接管线上。
- 重大架构变更、生产部署、删除/停止进程与数据、force push 必须经人类明确批准；提交不得包含密钥（`admin.env`）、数据库、数据集、模型池与大体积论文 PDF。
- 协作流程遵循 `ai-team-workflow`：PM 拆解 → Architect 设计（附基线诊断）→ 人类审批 → Engineer 实现 → Reviewer 独立验收。

---

## 9. 已知问题与下一步

1. **规则联赛**：修复后有效样本仅 10 场，需继续累积 `candmain_12231411+` 梯子与 `rw-rule-bench` 循环基准战；降低 selfplay 池占比、增加 held-out 对手池，避免“特化克主”候选。
2. **规则调参**：按 R0 只读基线（技能触发率、`99_fallback` 率、路由-人类一致率）→ R1 CMA-ES/TPE 调少量权重阈值 → 离线低保真筛选 + 真局小样本验收推进，不直接上经典 GA 进化网络/规则结构。
3. **DNN v1**：补足 land 地图覆盖与金标验收，修 noop 坍缩与 coord/actor 指针头；15 门全 PASS 前保持 shadow；值头/威胁头成熟前由规则层门控兜底。
4. **数据与磁盘**：现役 `out_reply_1/2/3`（约 19.7G）需按归档流程分批导出验收；E 盘归档建议增加第二块盘/离线副本；剩余 `/root/rw/reply`、`/root/reply`、`rw2_probe`（约 1.25 万个其他 replay）尚未做全量内容映射与 hash 去重。
5. **工程同步**：DNN 训练区（`D:\rwrts\dnn_v1`）与服务器 `dnn_live/` 目前不在 git 仓，后续可另立仓库或在本仓 `code/dnn/` 只同步代码（权重走 Release/LFS）。

*本 README 由 2026-12-23 服务器交接文档第 44–56 轮、FAQ v1.3、AGENTS.md v1.1 与当日只读取证整理；其中战绩、样本量、容量数字均带时间窗口，后续以服务器最新 HANDOFF 与 `git log` 为准。*
