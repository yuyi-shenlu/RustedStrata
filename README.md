# RustedStrata

> **《铁锈战争》三层互补 RTS Agent** — Rule Layer × DNN Layer × LLM Layer（SKILL）
> GitHub repo: `rusted-strata` ・ 正式命名日期: 2026-12-19 ・ 状态: 整合仓（consolidated, from mainline + hybrid）

RustedStrata 把三种决策能力放进同一个项目：**规则层**负责稳定、精确、可解释的脚本/搜索；**DNN 层**负责毫秒级的数值预测、打分与策略先验；**LLM 层**通过 SKILL 技能化流程负责战略理解、泛化与规划。
三层按各自擅长的领域**互补协作**，而不是按“谁独占哪一层决策/游戏接口”来切分；同一决策允许由多层共同参与、互相校验、按开关降级。

## 1. 三层互补技术栈

| 层 | 技术 | 擅长 | 局限 |
|---|---|---|---|
| **Rule Layer**（规则/脚本/搜索） | FSM、BT、HFSM、Utility AI、GOAP、Rule-Based System、HTN、MCTS | 稳定、精确、高效、可解释 | 泛化能力有限 |
| **DNN Layer**（神经网络） | 结构: MLP、GRU、LSTM、Transformer；训练/学习: BC、RL、PPO、MAPPO、QMIX | 快速推理、数值预测、模式识别 | 缺乏复杂逻辑推理 |
| **LLM Layer**（技能化决策） | **SKILL**（技能库 / 工具调用）、规划与泛化 | 战略理解、泛化、规划 | 推理慢、输出不稳定 |

> 当前已在线落地的是其中的一个子集：脚本规则层（`strategy.py` 的 `rule_router`/`route_candidates`/`validate_skill_scope` + `skills/*/route.md` + `opening_plan.py`）、LLM 层（DeepSeek tool-calling + `skills/` 渐进披露 + `roles/` 双部长）、DNN 层（SDK-only 609 维时序 MLP：`mlp_probe_sdk_v2.0`，默认 `off`，可 `shadow`/`drive`）。

**证据与红线**：所有结论按 L0–L4 证据等级标注；对局胜负只认游戏内状态变化（replay / observe 时间线），不以日志或提交计数为准。

## 2. 目录导览

```
RustedStrata/
├── README.md                     # 本文件
├── ARCHITECTURE.md               # As-built 架构与一次决策周期
├── CONSOLIDATION-20261219.md     # 本次两分支整合记录（来源映射/哈希/排除项）
├── code/                         # 当前主线运行时（来自 hybrid 分支 /root/rw/b11_hybrid_dify/code）
│   ├── b11_agent/                # 运行时主包：agent.py / strategy.py / prompt.py / tools.py / llm_client.py / config.py
│   │   ├── skills/               # SKILL 渐进披露：10_opening_economy … 99_fallback（44 文件）+ _shared/mechanics_table.json
│   │   ├── roles/                # 角色手册：economy_commander.md / military_commander.md
│   │   ├── mlp_feature_adapter.py / mlp_scorer.py   # 609 维 SDK-only 特征 + PriorScorer
│   │   ├── opening_plan.py / dify_adapter.py        # 开局快路（备查）/ Dify 适配（不接热路径）
│   │   ├── run_selfcheck.py + test_*.py             # 自检与单测（只读，不启动游戏）
│   │   └── README.md
│   ├── agent-sdk/                # Agent SDK 0.2.0 client（client.py / PROTOCOL.md / capabilities-0.2.0.json）
│   ├── llm_bridge/               # LLM bridge server（备查）
│   ├── analysis/                 # 分析脚本与探针输出
│   ├── verification/             # W7/迁移期验证材料
│   ├── work_econ_impl/           # run_selfcheck 依赖的 baseline_w7 / stub
│   └── backups/                  # 分支历次改动前备份（13 组 + hashes）
├── policy_prior_weights/         # ★ 在线 MLP 权重：mlp_probe_sdk_v2.pt (190,733 参数) + adapter_spec.json + metrics + SHA256SUMS
├── policy_prior/                 # P5 冻结特征包（100 字段，默认 off）
├── dify/                         # Dify 影子画布 workflow zip / DSL / builder（不接热路径）
├── analysis_llmskill/            # llm-skill 评估脚本与报告
├── verification/                 # mlp_shadow_v2 探针与证据
├── harness/                      # 引擎侧 B09 协议/评测探针（来自 b09_probe/sdk/{scripts,schemas,llm_bridge}）
├── docs/
│   ├── handoffs/                 # 分支交接文档（HANDOFF-20261214…20261219、PRINCIPLES、BRANCH.md）
│   ├── architecture/ tasks/ implementation/ knowledge/ research/   # 合并自 hybrid/docs 与 b11_project/docs
│   ├── handover/ standards/ reference/ backups/
│   ├── FAQ.md                    # 项目 FAQ（来自 b11_project）
│   └── b11_project-README.md
└── legacy/
    ├── mainline_b11_agent/       # 主线（纯 llm-skill）12-15 状态快照（不含 venv/__pycache__/旧备份）
    └── README.md
```

**路径约定（重要）**：`code/b11_agent/config.py` 默认从 `code/b11_agent/../../policy_prior_weights` 读取权重 —— 在 `RustedStrata/` 中恰好解析到本仓根目录的 `policy_prior_weights/`，无需改代码。SDK 由 `AGENT_SDK_PATH` 或 `code/b11_agent/../agent-sdk`（即 `code/agent-sdk/`）发现。

## 3. 两个分支如何合成 RustedStrata

| 原服务器位置 | 现在位置 | 定位 |
|---|---|---|
| `/root/rw/b09_probe/sdk/b11_agent/` | `legacy/mainline_b11_agent/` | **主线**：纯 LLM-skill 决策；最后状态 12-15（run11 真局败局：builder 归零、工厂全灭） |
| `/root/rw/b11_hybrid_dify/` | `code/`、`policy_prior_weights/`、`policy_prior/`、`dify/`、`analysis_llmskill/`、`verification/`、`docs/handoffs/` | **混编分支（当前运行时）**：规则 + LLM + MLP prior（shadow/drive）、回执 v2、角色分工、排程/自适应；12-19 状态 |
| `/root/rw/b11_project/`（docs/standards/FAQ） | `docs/architecture/`、`docs/tasks/`、`docs/implementation/`、`docs/knowledge/`、`docs/handover/`、`docs/standards/` | 历史文档/任务/架构/知识（重型 `verification/` 证据 276MB 仍在原处，未复制） |
| `/root/rw/b09_probe/sdk/{scripts,schemas,llm_bridge}` | `harness/` | B09 评测与引擎协议探针的只读副本 |

- 合并原则：**只复制、不移动、不删除**。原 `/root/rw/b09_probe/sdk/b11_agent`（`dashboard_server.py:8765` 正在其中运行）和 `/root/rw/b11_hybrid_dify` 保持原样；3 个回放采集实例（`out_reply_1/2/3`、`batch_capture_reply.sh`）未触碰。
- 旧 G 盘 `G:\rw` 上的 `rw-rules-ai-live-loop` 纯脚本规则 AI 与 `.trae` 设计文档不在本仓内（该盘当前未挂载）；本仓 `rule_router`/`skills` 继承了 `§9.3/§9.4` 开局与经济规则、`HOPELESS_RATIO` 等先验。
- 详细来源/哈希/排除项见 `CONSOLIDATION-20261219.md`。

## 4. 快速自检（只读、不启动游戏、不调用 LLM）

```bash
cd /root/rw/RustedStrata/code/b11_agent
PYTHONDONTWRITEBYTECODE=1 python3 -B test_role_split.py
PYTHONDONTWRITEBYTECODE=1 python3 -B test_schedule_args.py
PYTHONDONTWRITEBYTECODE=1 python3 -B test_receipt_v2.py
PYTHONDONTWRITEBYTECODE=1 python3 -B test_mlp_shadow_v2.py
PYTHONDONTWRITEBYTECODE=1 python3 -B test_mlp_drive.py
PYTHONDONTWRITEBYTECODE=1 python3 -B run_selfcheck.py
```

环境变量（按需）：`AGENT_SDK_PATH`、`B11_SKILLS_DIR`、`B11_POLICY_PRIOR_WEIGHTS_DIR`、`B11_DECISION_SHADOW`、`B11_POLICY_PRIOR_MODE`（`off`/`shadow`/`tiebreak`/`drive`，默认 `off`）、`B11_ROLE_SPLIT`、`B11_LLM_ADAPTIVE_SLEEP`。

## 5. 当前状态（截至 2026-12-19）

- 三层运行时链路已接通并完成多次受控 L4 单局验证（300s 安全墙内，全部 UNSCORED）；
- **真局取胜尚未达成**（主线 run11 败局；分支真局均在 300s 安全墙超时）；
- MLP 目前仅 `shadow` 观测与 `drive` 探索，无 L3/L4 证据证明改善真局；
- 8,884 局回放采集被独立审查判为 `SNAPSHOT_DATA_UNUSABLE`（无玩家动作流 + 约 62% 校验失败），采集进程仍在跑（未停）。
