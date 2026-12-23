# RustedStrata — As-built 架构（2026-12-19）

## 1. 三层互补

```
┌──────────────────────────── LLM Layer（SKILL） ─────────────────────────────┐
│ DeepSeek tool-calling（deepseek-flash）+ daemon A/B 双线程（默认 2.5s 错峰）      │
│ 静态前缀（skills/ + roles/ 手册，缓存命中 ~84%）+ 动态上下文/回执 v2           │
│ ROLE_SPLIT=1：A=经济部长(10/20/30/40)，B=军事部长(50/60/70/80/90)               │
└──────────────────────────────┬──────────────────────────────────────────────┘
                               │ 意图/工具调用（最多 5 轮回合，单轮 ≤4 动作）
┌──────────────────────────────▼──────────────────────────────────────────────┐
│ 融合与执行：rule_router 合法技能候选 → scope/translate 校验 → 提交 → 回执写回    │
│ 规则层：strategy.py rule_router/route_candidates/validate_skill_scope、         │
│         skills/*/route.md、opening_plan.py（§9.3/§9.4 开局/经济）               │
│ DNN 层：mlp_scorer.py PriorScorer（609 维 → 13 类动作 softmax → 技能候选分）     │
│         模式 off（默认）/ shadow / tiebreak(未实现)/ drive(实验)                 │
└──────────────────────────────┬──────────────────────────────────────────────┘
                               │ HTTP /v1/observe（~10Hz）、/v1/commands、/v1/actions
┌──────────────────────────────▼──────────────────────────────────────────────┐
│ Rusted Warfare 1.15 headless JVM（rw-agent.jar + 可选 rw2-replay-agent）        │
│ 评测/编排：B09 harness + research/rounds/<round>/A0x-spec.json                  │
└─────────────────────────────────────────────────────────────────────────────┘
```

## 2. 一次决策周期
1. 主循环 observe（~10Hz）：维护经济板、战场态势、历史/回执状态；若 MLP 启用则每帧打分并缓存 13 类概率与候选分（受控局 p95 2.4ms）。
2. `rule_router` 产生合法技能候选（10_opening_economy … 99_fallback）。
3. LLM daemon 消费候选/经济板/回执，按 SKILL 工具集产出意图；角色分工时双部长并行。
4. scope / translate 校验 → 提交 `/v1/commands`（或 `/v1/actions`）→ 真实 HTTP 结果回写（回执 v2 semantic）→ 审计输出。

## 3. MLP policy_prior（DNN 层已落地子集）
- `policy_prior_weights/mlp_probe_sdk_v2.pt`：609 维（302 base + 302 lag-1 delta + 1 has_prev + 4 time）、hidden=256、190,733 参数、13 类动作 softmax；SHA 记录于 `SHA256SUMS`。
- 特征仅来自 SDK `observe` 官方字段；离线 test macro-F1 0.3921（10 类 0.4173）。
- 门控：`B11_DECISION_SHADOW=1 ∧ B11_POLICY_PRIOR_MODE=…`；`off` 默认、`shadow` 仅写 `decision_shadow.jsonl`、`drive` 为探索性（已暴露打分口径集合包含支配缺陷）。
- 训练/数据管线（离线）：pairs_v2（3.7G，1,631 局）→ obs-sdk-v1 对齐导出 → obs_sdk_v2_temporal.npz → 本地 GPU 训练 → 上传权重。

## 4. 目录与路径不变量
- 权重默认解析：`code/b11_agent/../../policy_prior_weights` → `RustedStrata/policy_prior_weights`。
- SDK：`code/agent-sdk/`（`AGENT_SDK_PATH` 可覆盖）。
- 历史主线路径 `/root/rw/b09_probe/sdk/b11_agent` 仍存在且未移动（运行中的 dashboard_server 依赖），`legacy/mainline_b11_agent/` 为其归档快照。

## 5. 六维能力与三层侧重（2026-12-21 增补）

详见 `docs/architecture/ARCH-20261221-001-RTS-CAPABILITY-LADDER.md`。

RTS 能力由易到难分为六维，三层按能力维度各有主责（主责 ≠ 独占）：

| 能力 | 侧重层 | 说明 |
|---|---|---|
| 机制（怎么打） | **DNN 主责**；Rules 留确定性事实；LLM 不背 | 什么单位有用、克制关系、地图特性、时间与帧不对齐；机制交给 DNN 是为了补充 LLM 意识不足/对铁锈不理解 |
| 操作（微操/技术） | **DNN** | 毫秒级执行；当前 DNN v1 为命令级 8 类动作，单位级微操尚未覆盖 |
| 运营（局部/战术） | **LLM** | 11 个 SKILL 技能 + 双部长；DNN 先验作为输入 |
| 多线 | **LLM/DNN/Rules** | LLM 定战线意图、DNN 逐帧打分、Rules 调度与 actor 分配 |
| 博弈（心理/外交） | **LLM** | 佯攻/诱骗/节奏；SDK 无 chat 通道，外交受限 |
| 意识（宏观/战略） | **LLM/DNN/Rules** | LLM 规划、Rules 先验、DNN 缺 value/胜率头（待建） |

代码口径补充：
- **Rule Layer**：技术谱系 FSM/BT/HFSM/Utility AI/GOAP/Rule-Based System/HTN/MCTS；实际落地为 Rule-Based System/Utility 规则路由（`rule_router` 读 `route.md` 表达式打分 + 滞回）。FSM 不能代称所有规则。
- **DNN Layer**：在线 609 维 MLP 动作先验（`609→256→128→13`）+ 行为克隆 DNNPolicy（Transformer 实体自注意力、地图 CNN、全局 MLP、历史 GRU 四路融合 320 维态势；输出 8 类动作、actor/target 指针、坐标/type_param 与弱意图头；LSTM 为早期对比基线，因塌缩未采用）；后期可 RL。
- **LLM Layer**：DeepSeek API tool-calling；经济/军事双线程双决策模块错峰交替调用（周期 1–2s）；SKILL 是 11 个七段式技能手册 + `route.md` 组成的技能库（不是打分系统），打分由 `rule_router` 完成；流程为路由候选 → `select_skill` → 技能作用域内动作 → `validate_skill_scope`（当前为软作用域 + 审计，结构性不支持工具拒绝）→ `translate` 提交 → 回执账本闭环；零候选走 `99_fallback` 显式降级；`awareness.py` 只读态势面板。
- **回放采集器**：RW 1.15 headless + agent SDK 加载 `.replay` 逐帧回放，采集单位/建筑/迷雾快照与玩家动作流，按 tick 对齐并校验 checksum 保真，导出按 replay 分组切分的 JSONL/NPZ 数据集；多机多实例调度与自愈。
