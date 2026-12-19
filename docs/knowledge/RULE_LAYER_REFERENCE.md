# 规则层参考资产（来自主线纯规则脚本）

> 建立时间：2026-12-14
> 目的：混编路线 = **复用主线现成的确定性规则层** + Dify 侧 LLM 决策。
> 证据等级：资产清单为 L0（fork 代码与已批准架构文档事实）；映射建议为推断，待门禁 B 探针验证。
> 本文件只做参考盘点与映射建议，**未修改任何代码、未改 Dify workflow、未跑游戏**。

## 1. 可复用的纯规则资产（均已随 fork 进入 `code/b11_agent/`）

| 资产 | 位置 | 形态 | 作用 | 状态依赖 |
|---|---|---|---|---|
| `rule_router` | `strategy.py` §7.2 | 纯函数 | 优先级梯 → 候选集 `[{skill_id,score,reason}]`；含滞回(hysteresis)与零候选断路器 | 依赖 ledger + profile |
| `route_candidates` | `strategy.py` | 纯函数 | 逐 RouteDecl 求值 trigger/score_rule/reason；`99_fallback` 永不入候选 | 依赖 atoms/facts |
| `validate_skill_scope` | `strategy.py` | 纯函数 | 硬校验所选 skill ∈ 候选集；越界/无 select_skill 一律拒绝并计数 | 无（单次可判） |
| route.md 规则梯 | `skills/*/route.md`（10 份） | 数据（KEY: value，零执行代码） | 数据化规则梯，可离线验证（H1 探针）、可审计 | 由 loader 读文件 |
| 最小动作集 | `skills/90_emergency/`、`skills/99_fallback/stop_rules.md` | SKILL.md 明文 + 框架校验 | 降级时仅允许 note/query/move；禁止 build/train/upgrade/repair/attack/... | 无 |
| mode-aware 参数 | `skills/profiles/{defaults,duel,melee}.md` | 数据 | duel/melee 分档（DEFENSE_RADIUS、50_recon 权重等） | 由 load_profile 读 |
| 账本/证据 | `strategy.py::new_ledger` / `agent.py::_record_evidence` | 跨周期状态 | 滞回、断路器、冷却、黑名单、最近回执摘要 | **有状态** |

优先级梯原文（ARCH-20261209-003 §7.2，供 Dify 侧对齐口径）：

```
P0 90_emergency   建筑受损>50% 且敌距<400
P1 60_defense     敌距任一己方建筑 < DEFENSE_RADIUS；子条件 hp<0.15max → retreat
P2 70_combat      视野敌距 idle 战斗单位 < ENGAGE_RANGE
P3 80_logistics   前置条件全满足（hp<0.9max + idle builder + 无黑名单 + 冷却清零）
P4 10_opening     进度<5% 或 extractors<2 或 factories<1
P5 20_expansion   空矿点≥1 且 credits>EXPAND_MIN
P6 40_production  factory idle 且 credits>PRODUCE_MIN
P7 30_tech        菜单有 upgrade 且 credits>TECH_MIN
P8 50_recon       无视野敌持续>RECON_GAP 且侦察单位<目标数（melee 加权）
P9 → 候选集为空 → 99_fallback（显式，绝不静默自由发挥）
```

## 2. 映射到混编路线（Dify 侧能承载什么）

Dify Workflow 的 **Code 节点**：禁文件 IO、禁网络、无跨周期状态。据此划定：

- **适合进 Dify**：`validate_skill_scope` 这类无状态校验；把候选集/规则数据**作为输入变量**传入后在 Code 节点做集合判定。
- **必须留在 Python（调用方）**：`rule_router` 求值所需的 `route.md` 文件读取、`load_profile`、`ledger`（滞回/断路器/冷却/黑名单）、`translate_tool_call`、IntentEnvelope、提交与回执闭环——这些有状态或有 IO，Dify 单次调用不具备。
- **推荐契约**：Python 侧先跑纯规则层，把 `candidates` + `selected_skill` + `scope` 作为结构化字段喂进 Dify（经 DecisionRequest）；Dify 只做 LLM 决策与 scope 校验，回 `tool_calls`。这与现有三入参 MCP（`system_prompt`/`battlefield_context`/`tools_json`）兼容，不需推倒重来。

## 3. 明确禁止复用（项目规则 §3）

内置 AI 的规则/参数**不得**当策略老师：build score、1300 credit 阈值、17s staging、等权unit生产、固定决策节奏。它们只能作为"动作可达性/落地路径/可观测局限"的证据。本参考资产全部来自 B11 自己的 `strategy.py`/`skills/`，不来自内置 AI jar。

## 4. 后续（待人工批准）

本文件是参考盘点。是否把 `rule_router` 候选集正式接进 Dify 的 DecisionRequest、以及是否把 scope 校验落到 Code 节点，属架构变更，须在 Phase 0/1 探针通过后另行放行。当前不改任何实现。
