# AGENTS.md — RustedStrata 协作与运行约束

| 字段 | 值 |
|------|-----|
| **document_id** | `AGENTS-20261221-001` |
| **version** | `v1.0` |
| **status** | `ACTIVE` |
| **updated_at** | `2026-12-21`（Asia/Shanghai） |
| **owner** | 协调者（PM 入口） |
| **适用仓库** | `/root/rw/RustedStrata`（GitHub `yuyi-shenlu/RustedStrata`） |

> 本文件是 PM / Architect / Engineer / Reviewer 进入本仓库的第一入口。发生冲突时优先级：
> **人类明确指令 > 已批准的需求/架构基线 > 本文件 > 其他历史文档/推断**。
> 历史已推翻的旧结论以 `/root/rw/HANDOFF.md` §0 为准，行动前必须核对。

---

## 1. 项目定位

- 用官方 **Rusted Warfare 1.15** 引擎加载 `.replay` 文件，采集单位 / 建筑 / 迷雾快照与玩家动作流，训练行为克隆（BC）DNN 模型。
- 回放播放必须与原对局**逐帧 checksum 完全匹配**，以保证采集数据保真；不匹配的视角不得进入训练集。
- 整体是 Rule Layer × DNN Layer × LLM Layer 三层互补 RTS Agent（SKILL 是技能库，不是打分系统）。
- 设施复用与采集链路以官方 1.15 Headless + agent SDK 为准，不替换为自研模拟器。

### 证据分级（严格执行）

| 级别 | 含义 | 使用规则 |
|------|------|----------|
| `[CC]` / `[CT]` | 可核验事实 / 可核验测试结果 | 可作为模型输入、验收依据 |
| `[IN]` | 推断 | 必须明确标注，不得冒充实测事实 |
| `[HY]` / `[UN]` | 假设 / 未核实 | **绝对不能**作为模型输入、标签或奖励依据 |

---

## 2. 三层架构与六维能力阶梯

权威 as-built 见 `ARCHITECTURE.md`、`README.md`；六维阶梯详见
`docs/architecture/ARCH-20261221-001-RTS-CAPABILITY-LADDER.md`。

### 2.1 六维能力与三层侧重（主责 ≠ 独占）

| 难度 | 能力 | 侧重层（主责） | 要点 |
|------|------|----------------|------|
| L1 | 机制（怎么打） | **DNN 主责**；Rules 留确定性事实；LLM 不背 | 什么单位有用、单位克制、地图特性、时间与帧不对齐；机制交给 DNN 是为了补 LLM 意识不足 |
| L2 | 操作（微操/技术） | **DNN** | 毫秒级执行；当前 DNN v1 为命令级 8 类动作，单位级微操未覆盖 |
| L3 | 运营（局部/战术） | **LLM** | 开局、扩张、生产配比、科技、攻防姿态；11 个 SKILL + 经济/军事双部长 |
| L4 | 多线 | **LLM/DNN/Rules** | LLM 定战线意图与取舍，DNN 做候选/紧迫度打分，Rules 做调度与 actor 分配 |
| L5 | 博弈（心理/外交） | **LLM** | 佯攻、诱骗、节奏欺诈；SDK 无 chat 通道，外交受能力边界约束 |
| L6 | 意识（宏观/战略） | **LLM/DNN/Rules** | LLM 负责长期规划；DNN 缺 value/胜率/威胁头（待建） |

### 2.2 代码口径（防止文档漂移）

- **Rule Layer**：技术谱系含 FSM / BT / HFSM / Utility AI / GOAP / Rule-Based System / HTN / MCTS；**当前实际落地是 Rule-Based System / Utility 规则路由**——`strategy.py` 的 `rule_router` / `route_candidates` 读取各技能 `route.md` 的 `trigger` / `score_rules` / `reason` 表达式求值排序，带滞回 `SKILL_HOLD_CYCLES=3`。**FSM 不能代称所有规则方法**。
- **DNN Layer**：
  - 在线策略先验 MLP：`policy_prior_weights/mlp_probe_sdk_v2.pt`，609 维 → `609→256→128→13`，离线 test macro-F1 0.3921（10 类 0.4173）；默认 `off`，可 `shadow` / `drive`。
  - 行为克隆决策网络 DNNPolicy（DNN v1）：实体自注意力 Transformer、地图 CNN、全局 MLP、历史 **GRU** 四路编码器融合 320 维 `h_t`，输出 8 类动作、actor/target 指针、坐标/type_param 与弱意图头（goal/region/commitment/focus/ttl/branch_switch）；后期可接 RL。
  - **LSTM** 属技术谱系与早期对比基线（曾塌缩到 macro-F1 0.087），当前在线/在建结构未采用。
- **LLM Layer**：DeepSeek API tool-calling；经济/军事双部长线程错峰交替调用，决策周期约 1–2s；SKILL 是 11 个七段式 `SKILL.md` + `route.md` 组成的技能库（不是打分系统）。闭环：`rule_router` 路由候选 → LLM `select_skill` → 技能作用域内动作 → `validate_skill_scope`（**当前为软作用域 + 审计**，仅结构性不支持的 `FORBIDDEN_TOOLS` 被拒；旧文档“越界拒绝”已过时）→ `translate` → IntentEnvelope → `/v1/commands` → 回执账本 → 下一周期消费；零候选走 `99_fallback` 显式降级。`awareness.py` 只读态势面板。
- **回放采集器**：RW 1.15 headless + agent SDK，逐帧加载 `.replay`，HTTP/NDJSON 采集单位/建筑/迷雾快照，解析 replay 指令流得玩家动作，按逻辑 tick 对齐，逐帧 checksum 校验保真，按 replay 分组切分导出 JSONL/NPZ。

---

## 3. 基础设施复用强制约束

以下底层解析能力必须调用既有 `rw_infra` 接口，**绝对禁止在业务脚本里重新实现**：

| 场景 | 必须使用的接口 |
|------|----------------|
| 读 replay | `rw_infra.replay.parse_replay` |
| 读实时快照 | `rw_infra.state.snapshot_to_game_state` |
| 单位 / 建筑 / 武器查询 | `rw_infra.knowledge.get_unit` |
| 地图分析 | `rw_infra.knowledge.analyze_map` |

- 接口不够用时，走架构变更流程补接口，而不是复制解析逻辑。
- 权威数据源与路径不变量见 `ARCHITECTURE.md` §4（权重、SDK 路径等）。

---

## 4. 红线规则（不可违反）

1. **流程入口**：非纯状态查询类任务，第一步必须先调用 `ai-team-workflow` Skill，遵循 PM 拆解 → Architect 设计 → 人类审批 → Engineer 实现 → Reviewer 验收。纯状态查询（采集进度、剩余资源、已完成 run 数等）可直接查询返回。
2. **数据集绝对不能删除**：详见工作区规则 `mlp-agent.md`，核心资产包括：
   - 本地 `c:\Users\admin\rw\models\bc_v2\observations.jsonl`（3,283 MB）、`actions.jsonl`（481 MB）、`pairs_v2_v2.tar.gz`（151 MB）；
   - 远程 `/root/rw/train_data/pairs_v2/`（权威数据源）、`/root/rw/replay_commands_519.jsonl`（147 MB）、`/root/rw/reply/replay/`（8,058 个原始 `.replay`）；
   - 禁止 `rm -rf` / 递归删除；`make_slim.sh` 只复制不删原始；无本地完整备份前禁止删除远程原始数据。
3. **公司服保护**：`189.24.93.63` 的 cpuset `0-1` 必须留给 `wantong.shop` 站点，采集实例禁止占用；**绝对不能 kill `wantong.shop` 进程**。
4. **个人服登录**：`45.192.111.67` 的 sshd 禁用 `PubkeyAuthentication`，只能用 paramiko 密码登录，不要浪费时间尝试公钥。
5. **原始数据只读**：禁止修改 `rw/`、`rw2/` 目录下的原始数据文件。
6. **变更审批**：禁止未经审批修改架构、直接部署生产环境；同一 PR 不允许夹带无关重构。
7. **证据要求**：所有交付结果必须有可验证的实际执行/测试证据，不能只靠口头结论。
8. **统计口径**：每台机器的 `checksum_summary` 独立写入；统计全局进度必须合并所有机器的汇总数据，不得拿单机文件当全局进度。
9. **训练约束**：远程训练 `num_workers=0`（IPC 开销 > 计算）；数据切分必须按 replay 分组的 group split，**绝对不能 random split**；`val_loss` 在 epoch 7 后开始上升即视为过拟合，提前停。

---

## 5. 采集现状与判定口径

### 5.1 三机配置

| 机器 | 地址 | 配置 | 采集实例 | 备注 |
|------|------|------|----------|------|
| 公司服 | `189.24.93.63` | 8C / 16G | 3 个 `batch_capture_reply.sh` | Xvfb `:99/:100/:101`，agent 端口 `41233/41243/41253`；守护 `reply_capture_guard.sh`；cpuset `0-1` 留给 `wantong.shop` |
| 个人服 | `45.192.111.67` | 2C / 2G | 1 个 | sshd 禁用 PubkeyAuthentication，仅 paramiko 密码登录；最近一次探测 TCP 22 超时不可达 `[CC]`（以新探测为准） |
| 家里机器 | WSL / Win | 3×2C | 3 个 | 带四层自愈架构；2026-12-21 快照时未运行采集 |

### 5.2 严格门判定（永不放宽）

判定实现：`evaluate_capture_gate`（本地 DNN v1 开发副本 `D:\rwrts\dnn_v1\extract_replay.py` 行 598–683，常量在 `D:\rwrts\dnn_v1\schema.py`）。

- `gate_pass = quality.ok is True and checksum.passed is True`（**永不放宽**）
- `accepted = gate_pass and hard_ok`
- 硬过滤项：
  - `duration_ok`：`MAX_DURATION_SECONDS = 3600`
  - `view_ok`：`MAX_FIRST_CORRECT_TICK = 150` 且 `MAX_WRONG_VIEW_PCT = 5.0`
  - `hole_ok`：`MAX_SNAPSHOT_GAP_TICKS = 300`
  - `regress_ok`：`tick_back == 0`
  - `idle_ok`：`MAX_IDLE_TAIL_SECONDS = 60`（需要 replay 指令流）
- `TICK_RATE = 60`

> 关键：`quality.ok` 与 `checksum.passed` 必须**同时**为 True 才是严格通过；只有 checksum 通过不算通过。

### 5.3 当前进度快照（`[CC]`，2026-12-21 只读统计 `out_reply_1/2/3`）

| 指标 | 数值 |
|------|------|
| 视角目录 | 5,120 |
| `checksum.json` | 5,087 |
| checksum passed | 4,113 |
| `quality.json` | 5,093 |
| `quality.ok` | 709 |
| **严格门通过（quality.ok ∧ checksum.passed）** | **452**（inst1 162 / inst2 142 / inst3 148） |
| 交叉分解 | q_only(no ck) 257；ck_only(no q) 3,661；neither 717 |

- 452 个严格门视角：duration / view / gap / regress 四项硬过滤 0 失败；`replay_done` 全为 True；平均时长 268.5s，最大 1256s；`gap_max` 最大 300；对应 347 个不同 replay；`idle_tail` 未评估。
- **口径警告**：`/root/rw/checksum_summary.jsonl` 当前 9,269 行、去重 8,538 对 (replay, pid)、passed=7,540，含跨旧采集与重试记录，**不能当作当前采集进度**；进度以 `out_reply_1/2/3` 内 `checksum.json` / `quality.json` 为准。
- 磁盘与守护：根盘 99G 已用 71G 剩 24G；`out_reply_1/2/3` 合计约 10.2G；守护阈值磁盘 <2.5G 自动停采集；快照时内存可用 1.4G、load 11.1 / 8 核、`wantong.shop` HTTP 200。
- 风险 `[IN]`：按约 2.0MB/视角估算，继续采集剩余视角（约 12,658 个）还需 20–25G，可能触发守护停采；建议评估分批导出/归档压缩释放空间。

---

## 6. 外部项目调研结论

报告全文：`docs/research/RESEARCH-20261221-001-RUSTEDWARFARE-BASE-ENGINE.md`。

调研对象 `RELAY-CN/RustedWarfare-Base-Engine`（C17，47 次提交，2026-12-01→12-19，无 LICENSE/tag）：

- `[CC]` 已实现数学/运动/碰撞/地形代价/寻路/编队/基础生命与生命周期/运输挂载；**未实现**武器/弹道、经济/建造/生产、规则/AI、网络锁步、原版 replay 与完整对局；作者自述不能运行完整对局。
- `[CC]` 自有 FNV-1a 64 位哈希不是原版 checksum；无 LICENSE 默认保留所有权利，不能直接拷贝源码入本项目。
- 结论：
  - 不能替代官方 1.15 Headless 做采集/保真验收（`[CC]`）；
  - 可作机制层离线确定性参考（运动/碰撞/地形代价/寻路/编队逐位对齐，`[IN]`）；
  - RL 模拟器当前不可用，待其武器/经济/随机状态分支完成后再评估（`[IN]`）；
  - “oracle 直调原版 + 原始位比较”的方法论可借鉴到 checksum 验收（`[IN]`）。

---

## 7. 文档索引与协作约定

| 用途 | 位置 |
|------|------|
| as-built 架构 | `ARCHITECTURE.md` |
| 项目总览 | `README.md` |
| 六维能力阶梯与三层侧重 | `docs/architecture/ARCH-20261221-001-RTS-CAPABILITY-LADDER.md` |
| 外部项目调研 | `docs/research/RESEARCH-20261221-001-RUSTEDWARFARE-BASE-ENGINE.md` |
| 历史交接 / 已推翻结论 §0 | `/root/rw/HANDOFF.md` |
| 工作流 / 模板 | `ai-team-workflow` Skill（PM → Architect → 审批 → Engineer → Reviewer） |
| 数据集保护细则 | 工作区规则 `C:\Users\admin\rw\.trae\rules\mlp-agent.md` |

### 交付四段式（每次行动必须包含）

1. 实际执行的命令和输出摘要
2. 本次操作使用了哪些基础设施接口
3. 明确区分 `[CC]`/`[CT]` 级事实与推断内容
4. 尚未验证的项与下一步行动建议

---

## 8. 变更记录

- 2026-12-21：新建 v1.0。汇总三层架构与六维能力阶梯、`rw_infra` 基础设施复用约束、红线规则、采集现状与严格门判定口径、外部项目 `RELAY-CN/RustedWarfare-Base-Engine` 调研结论。
