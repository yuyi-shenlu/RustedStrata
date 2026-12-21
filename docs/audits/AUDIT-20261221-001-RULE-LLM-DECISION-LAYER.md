# AUDIT-20261221-001 — Rule/LLM 决策层审计（game-ai 分层视角）

| 字段 | 值 |
|------|-----|
| **document_id** | `AUDIT-20261221-001` |
| **version** | `v1.0` |
| **status** | `ACTIVE`（人类 2026-12-21 批准按 P0/P1 顺序实现） |
| **updated_at** | `2026-12-21`（Asia/Shanghai） |
| **owner** | 执行审查（Reviewer） |
| **task_id** | `T-20261221-AUDIT-RULE-LLM` |
| **审计对象** | `/root/rw/RustedStrata/code/b11_agent/`（本地只读副本 `D:\rwrts_audit_b11\`） |
| **审计标准** | `game-ai` skill（分层：perceive → decide → path → steer；选型表；FSM/感知/转向/寻路 gotchas；可运行验证） |

---

## 1. 审计范围与方法

- **只读**：未修改服务器或工作区任何代码；仅下载副本到 `D:\rwrts_audit_b11\` 与 `%TEMP%`。
- **对象**：`strategy.py`(3408)、`agent.py`(2632)、`awareness.py`(679)、`prompt.py`(1399)、`tools.py`、`config.py`、`llm_client.py`、`opening_plan.py`、`skills/**`（11 技能 route.md/SKILL.md、INDEX、_shared、profiles）；服务器侧只读查看 `run_selfcheck.py`(4915)、`test_*.py`、`analysis_llmskill/eval_*.py`、`reports/*.json`、`/root/rw/b11_live/run/agent_out/`。
- **判定口径**：每条发现给出 文件:行号 证据与严重级别（CRITICAL/HIGH/MEDIUM/LOW/INFO）；推断内容标 `[IN]`。

### game-ai 检查清单（本次逐条核对）

| # | 检查项 | 判定 |
|---|--------|------|
| G1 | 分层：perceive 写 Blackboard，decide 只读事实，不自己扫描 | **不通过**（见 H1、M1、M3） |
| G2 | 决策模型选型匹配复杂度（FSM / HFSM / BT / Utility / GOAP） | **基本匹配，缺顶层模态层**（见 §3 模型判定） |
| G3 | 滞回：进入/退出双阈值 + 最小驻留 0.3–0.5s | **不通过**（见 H2） |
| G4 | FSM 三坑：初始 enter()、enter/exit 内改状态重入、阈值抖动 | **不适用/部分**（无显式 FSM；阈值抖动成立，见 H2） |
| G5 | 感知公平性：不读迷雾外实时信息，丢失视野追最后已知位置 | **基本通过，敌单位无 last-known 记忆**（见 M2、§5） |
| G6 | 决策产物携带来源帧/陈旧校验 | **不通过**（见 H4） |
| G7 | 可运行验证：状态抖动统计、卡死门、寻路可采纳性 | **抖动缺失 / 卡死仅软逻辑 / 寻路不适用**（见 H5、M4） |
| G8 | 分层隔离：无"一函数既感知又决策又翻译" | **不通过**（见 M8） |

---

## 2. 结论摘要

1. `[CC]` 当前决策模型 = **Rule-Based System 候选路由（Utility 风格打分）+ LLM `select_skill` 最终选择**；没有 FSM/BT/GOAP。按 game-ai 选型表属于 "Graded trade-offs → Utility scoring"，与 11 技能 + 双部长复杂度基本匹配；缺的是**显式顶层模态层**（Idle/Combat/Emergency 共享出口），目前用 `score>=80` 抢占代替，逻辑分散在多个分数阈值上。
2. `[CC]` 最严重的三个问题：**感知事实三处各算一遍且已出现口径分歧**（H1）；**滞回是"单阈值 +5 偏置 + 计数到 3 归零"的锯齿，且被 `>=80` 抢占清零**（H2）；**双 daemon 共享同一 ledger**（H3）。此外意图不带来源帧（H4）、可运行验证缺抖动门（H5）。
3. `[CC]` 未发现 omniscient 泄漏：LLM 只见 `visibleEnemies` + 带 age 的敌建筑记忆（180s 过期 / 60s stale），无全图敌人/对手经济字段；但该结论依赖上游 SDK 对 `visibleEnemies` 做了迷雾过滤（`[UN]` 未核实）。
4. `[CT]` 审计期间未运行任何代码；`run_selfcheck.py` 的 FAIL 集合与退出码来自只读代码分析（`[IN]`）。

---

## 3. 决策模型判定（game-ai 选型表）

| 现状元素 | game-ai 归类 | 判定 |
|----------|--------------|------|
| `route_candidates` 对 11 技能 trigger/score_rule 求值排序 | Utility scoring | 匹配 |
| `route_router` 读 `current_skill` 做保持 | 弱滞回（非双阈值） | 不足（H2） |
| `score>=80` 抢占当前技能 | 无最小驻留的抢占 | 风险（H2） |
| LLM 经济/军事双部长错峰调用 | 两个并行决策者共享同一 ledger | 缺陷（H3） |
| 无顶层 Idle/Combat/Dead 模态 | 缺 FSM 顶层 | 建议补（见 §4 P1） |

> game-ai 原话："Common shipping mix: an FSM for the top mode (Idle, Combat, Dead) with a BT inside Combat. Start with the FSM; promote a state to a BT when its transitions stop fitting on one screen."

---

## 4. 发现清单

### HIGH

| # | 级别 | 证据 | 问题与影响 | 修复建议 |
|---|------|------|-----------|----------|
| H1 | HIGH | `awareness.py:412-561`；`prompt.py:700-710`；`strategy.py:2926-2937` | **决策层重复做感知**：三处各自从原始 observe 重算单位分类。已产生分歧：`prompt.py:706-710` 战斗过滤漏 `refinery`/`repairBay`（另两处视为建筑），炼油厂/维修厂混入 70 交战矩阵；`complete` 缺字段语义相反（`awareness.py:85-91` 缺=已建成 vs `prompt.py:781-785` 需≥1）。违反 game-ai "Write perception once… decisions read those facts" | awareness 产出结构化事实对象（own/econ/enemy/nearest/known + source_frame），prompt/strategy 只读它，禁止各自 filter |
| H2 | HIGH | `strategy.py:3294-3310`（`hold<3` 时 +5 或回填，`else` 置 0）；`strategy.py:3321-3328`；`config.py:214`；`skills/60_defense/route.md:19-24`（`DEFENSE_RADIUS=300` 单阈值）；`skills/70_combat_attack/route.md`（`ENGAGE_RANGE=700` 单阈值） | **滞回不满足 game-ai 双阈值+最小驻留**：①计数器满 3 后清零，形成"3 周期保护、1 周期裸奔"锯齿（自检把 `[True,True,True,False]` 钉为期望，`run_selfcheck.py:3060`）；②只有 4 个 `always_available`（10/15/20/40）会回填，60/90/99 无保护；③`score>=80` 抢占直接清零 hold，而 60_defense=90、70_combat=80 恒≥80，滞回对它们失效；④分差 >5 时 +5 偏置无效；⑤敌在 300px/700px 边界往返时候选集每周期翻转 → 抖动风险 `[IN]` | 阈值成对（300 进 / 380 出；700 进 / 820 出）；滞回改为 latch：记录 `entered_at_wall`，最小驻留 ≥3s 或分数差 >10 才允许换；抢占也带最小驻留（≥2 周期）；计数不再到 3 归零 |
| H3 | HIGH | `agent.py:1674`（单 `new_ledger()`）；`agent.py:328-344`、`:529/539/549/559`、`:684-691`；`agent.py:352-354`；`config.py:235`（`ROLE_SPLIT` 默认 `"0"`） | **双 daemon 共享同一 ledger**：`current_skill`/`skill_hold_cycles`/`step_no`/`_shadow_cycle`/`_shadow_llm` 被两线程交替覆盖；空候选/超时周期也消耗 hold；`ROLE_SPLIT=1` 时 `_cur` 未按角色过滤追加进 `skill_tool_ids`（跨角色工具泄漏）、`router_no_match` 在角色过滤前计算、滞回回填的是对方技能。默认 `ROLE_SPLIT=0` 时两 daemon 技能与工具集完全相同，仅差 `user_id` 与 1.25s 错峰 | ledger 的 `current_skill/step_no/skill_hold_cycles/_shadow_*` 按 `daemon_id/role` 分桶；`_cur` 追加前按角色白名单过滤；`router_no_match` 在角色过滤后重算；失败/超时不计入驻留周期 |
| H4 | HIGH | `agent.py:802-806`（envelope 字段）、`:825`、`:2158-2174`；`config.py:169` | **意图无来源帧/陈旧校验**：LLM 基于 frame F 决策，经 1–2s 往返 + 队列提交，消费侧只有 30s 去重 TTL，不校验快照是否过期、actor/target 是否仍在 | envelope 增 `source_frame`；消费时 `frame-source_frame` 超阈值或 actor/target 消失则丢弃并 audit |
| H5 | HIGH | `run_selfcheck.py:4897-4906, 4910-4915`（13 项 FAIL 钉为基线且 `sys.exit(1)`）；全树无 switch-rate 断言；`strategy.py:54-65`（`route_audit_events` ring 无时间戳、cap-64） | **可运行验证缺口**：①无"每秒技能切换次数 >2 即失败"检查；②selfcheck 永不全绿（13 项 FAIL 被钉基线），不能当验收门；③全部 158 个 check 用合成 `mk_observe`，无真实对局日志回归 | 新增只读脚本：按 `game_id` 分组读 `evidence.jsonl`（`gameTimeMs/skill`）或 `decision_shadow.jsonl`（`ts_ms/skill_selected`），相邻切换 Δt 换算切换率 >2/s 即 fail，接入 selfcheck fixture；把基线 FAIL 改为"已知失败白名单"输出 |

### MEDIUM

| # | 级别 | 证据 | 问题与影响 | 修复建议 |
|---|------|------|-----------|----------|
| M1 | MEDIUM | `agent.py:1930-1995, 2351, 303`；`awareness.py:564` | **黑板无 staleness 语义**：主循环 0.1s 覆盖 `_shared_observe`；observe 失败直接 `continue`，daemon 只判 `is None` 继续用旧快照；prompt 只给 `frame` 不给"距上次刷新"；`menus` 另有 2s 缓存与 observe 不同帧且无标注 | 发布附 `(frame, wall_ts)`；daemon stale>1.5s 跳过本轮并 audit；面板显示 `observe_age_ms`/`menus_age_ms` |
| M2 | MEDIUM | `awareness.py:14-15, 329-369, 548, 558-561` | **敌"单位"无 last-known 记忆**：仅敌建筑进记忆（180s 过期/60s stale），敌非建筑单位出视野即消失，无法"追到最后已知位置再搜索"；记忆无负证据（看到原地已空也不失效）；`最近已知敌建筑距我` 嵌套在 `if enemies and owned` 内 | 敌单位保留 `last_known_pos + age`；当前视野内原址已无该建筑则标"疑已毁" |
| M3 | MEDIUM | `awareness.py:31-35, 414-415, 539-542`；`prompt.py:216, 220, 891`；`strategy.py:2927-2928` | **契约靠 `.get` 默认值兜底**：`_num` 缺省 0，缺 x/y 敌人在 (0,0) 参与最近距离；键名兜底三套（只认 `visibleEnemies` vs 回退 `"enemies"`）；截断前 30 敌人不排序、不标 total | 入口做一次 schema 归一（缺坐标丢弃或标 unknown）；统一键名；截断带 total 与排序键 |
| M4 | MEDIUM | `strategy.py:2018-2030, 1875-1952, 2552`；`agent.py:2157-2170`；`config.py:158,169,175` | **卡死检测只有软逻辑无失败门**：烂尾 3000 帧登记 `stalled_builds`、效果窗 3000 帧判 `no_effect`、`build_wait_age>6000` 仅打板、pending 30s TTL、receipt 90s 仅显示过滤 | 运行门：`pendingIntentsDepth` 连续 N 周期不降、`daemonsLastActivityAgeSec>90`、`routerZeroCandidateStreak≥8` 任一满足即失败 |
| M5 | MEDIUM | `agent.py:333-350, 351-356`；`strategy.py:3318, 3365-3370` | **角色过滤后空候选分支静默**：`router_no_match` 在过滤前算；`99_fallback` 不在 `always` 白名单 → 候选间歇出现时在 fallback 与正常技能间抖动 | 过滤后重算 `router_no_match` 并纳入 streak/audit；`99_fallback` 给最小驻留（2 周期） |
| M6 | MEDIUM | `config.py:67-71, 76-82`；`agent.py:198-230, 232-245` | **自适应唤醒漏判位置**：`ADAPTIVE_SLEEP`（默认关）重规划上限 30s，wake 判据只看 enemy id/type 集合与己方 hp，敌方位置变化不触发 → 敌人移入 DEFENSE_RADIUS 最多延迟 30s | wake 快照加入"最近敌距我方建筑距离"量化变化 |
| M7 | MEDIUM | `analysis_llmskill/reports/route_v2_report.json` `dataset.agent_dir`；`mech_route_report.json`；`config.py:109`；`agent.py:1252-1300` | **评估工件陈旧**：两份 eval report 基于旧分支 `b11_hybrid_dify`；`DECISION_SHADOW_ENABLED` 默认 `"0"`，唯一样本 3 行合成（`synthetic-d3`） | 在当前分支重跑两次评估并记录 commit/sha；live 开启 shadow 或用 `evidence.jsonl` 做统计 |
| M8 | MEDIUM | `agent.py:275-940`（`daemon_loop` 单函数贯穿取样→路由→LLM→scope 校验→翻译→deposit→sleep）；`strategy.py:2907-3235`（`_route_atoms` 内写 `lid["known_spots"]` 等）；`strategy.py:101+`（translate 侧写 ledger） | **分层不清**：决策函数内做感知并写 ledger（副作用），且被两线程无锁并发调用（lost update）；翻译层写决策状态。违反 game-ai "每层只传一个小值" | `_route_atoms` 拆成纯 facts 构建 + 纯打分；ledger 写回集中到单调度点；`rule_router` 调用加锁或改单调度线程 |

### LOW / INFO

| # | 级别 | 证据 | 问题与影响 | 修复建议 |
|---|------|------|-----------|----------|
| L1 | LOW | `awareness.py:20-28, 527-533`；`prompt.py:1238` | 渲染函数改全局状态且跨局残留：`_RECENT/_LAST_FRAME/_SKILL_STATE` 键为 `player_id:role` 不按 worldEpoch 隔离；`reset_memory()` 无调用者 | 状态迁入按 epoch 的 Blackboard；`consec` 由决策周期写 |
| L2 | LOW | `strategy.py:3310` | `+5` 滞回可能与静态顺序打平（`SKILL_ROUTE_ORDER`），平分时由静态顺序决定，滞回方向可能反 | 平分时显式优先当前技能 `key=(-score, 0 if cur else 1)` |
| L3 | LOW | `strategy.py:54-65, 2151-2155`；`agent.py:682-683` | `route_audit_events()` 是 cap-64 ring、无时间戳、每周期 fold 到 `econ_events`(cap16) 并被排空，不能用于切换频率统计 | 改用 `evidence.jsonl` / `decision_shadow.jsonl` |
| L4 | LOW | `strategy.py:3271-3311`；`agent.py:671-678`；`config.py:103` | `select_skill` 缺失时归属回退到 `current_skill`/`candidates[0]`，污染"路由分歧率"统计；`99_fallback` 非自主降级 | 归属回退打独立 audit 标签；评估是否需真正本地降级动作 |
| I1 | INFO | `awareness.py:535, 558-561`；`opening_plan.py` | 未发现全图经济/未侦察单位泄漏；面板明示"未见敌（≠无敌/需侦察）" | — |

---

## 5. 覆盖矩阵（game-ai 可运行验证）

| game-ai 检查项 | 判定 | 证据 | 最低成本补齐 |
|----------------|------|------|--------------|
| 状态抖动（单 agent 每秒 >2 次切换即失败） | **缺失** | 全树 grep 无 switch-rate 断言；`run_selfcheck.py:1197` 仅测 hold 计分 | ~100 行只读脚本读 `evidence.jsonl` 按 `gameTimeMs` 分桶，>2/s 即 fail；6 行合成 fixture 接入 selfcheck |
| 卡死（2s 内推进不足阈值即失败） | **部分** | `strategy.py:1875-1952,2018-2050,2552`；`defaults.md:37/39/46/52`；`run_selfcheck.py:1320,1500,1522` | 对 `telemetry.jsonl` 断言 `pendingIntentsDepth` 不连续增长、`daemonsLastActivityAgeSec≤90`、`routerZeroCandidateStreak<8` |
| A* 可采纳性（A* 成本 == Dijkstra） | **不适用** | 寻路归 RW 引擎，决策层只下发命令 | 替代指标：命令受理率/拒绝率 |

> 现有可运行数据已齐备：`/root/rw/b11_live/run/agent_out/{evidence,telemetry,summary}.jsonl|json`（`evidence.jsonl` 含 `frame/gameTimeMs/skill/kind/result/httpStatus/target_id`；`telemetry.jsonl` 含 `activeSkillCounts/pendingIntentsDepth/daemonsLastActivityAgeSec/routerZeroCandidateStreak/ownedCount`）。可直接做一次离线基线统计。

---

## 6. 建议的最小补齐顺序（未获审批，仅建议）

1. **P0（低成本、高收益）**：状态抖动离线统计脚本 + 合成 fixture 接入 selfcheck；把 selfcheck 的 13 项基线 FAIL 改为"已知失败白名单"。
2. **P0**：滞回改造——双阈值（300/380、700/820）+ latch 最小驻留（≥3s 或分差 >10）+ 抢占最小驻留；计数不再到 3 归零。
3. **P1**：ledger 按 `daemon_id/role` 分桶（H3）；`_cur` 角色过滤；`router_no_match` 过滤后重算。
4. **P1**：感知单一事实源（H1）——awareness 产出结构化事实对象，prompt/strategy 只读。
5. **P2**：意图 `source_frame` + 陈旧校验（H4）；敌单位 last-known 记忆（M2）；黑板 staleness 语义（M1）；`ADAPTIVE_SLEEP` wake 判据补位置变化（M6）。

---

## 7. 未核实项

1. `[UN]` `visibleEnemies` 是否在 SDK/采集端做了迷雾过滤（不在本次审计包内）；若为全量敌人列表，I1 升级为 CRITICAL。
2. `[UN]` 发现 H2/M5 的抖动后果为静态推断，未做运行复现；需写脚本化时间线（敌人在 300px 边界 ±30px 往返 20 周期、两 daemon 交错调用 `rule_router`）量化切换次数/秒。
3. `[UN]` 未实际运行 `run_selfcheck.py` 与 `test_*.py`（只读约束）；FAIL 集合与通过率来自代码分析 `[IN]`。
4. `[UN]` 未核对两份 eval report 的生成时间与当前分支 commit 是否对齐（仅依据 `agent_dir` 字段判 stale）。
5. `[UN]` 未比对 `/root/rw/b11_live/agent_deepseek/b11_agent/agent.py`（summary `sourceSHA256`）与 `RustedStrata/code/b11_agent/agent.py` 是否同源，live 数据能否代表当前分支行为为 `[IN]`。

---

## 8. 变更记录

- 2026-12-21：新建 v1.0（DRAFT）。基于 game-ai skill 清单对 `code/b11_agent/` 做只读审计，产出 H1–H5 / M1–M8 / L1–L4 / I1 与覆盖矩阵、最小补齐顺序。
