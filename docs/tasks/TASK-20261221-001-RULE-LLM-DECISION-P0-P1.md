# TASK-20261221-001 — Rule/LLM 决策层 P0/P1 整改（AUDIT-20261221-001 实施）

| 字段 | 值 |
|------|-----|
| **document_id** | `TASK-20261221-001` |
| **version** | `v1.0` |
| **status** | `IMPLEMENTED-VERIFIED`（P0-1 / P0-2 / P1-1 / P1-2）；P1-2 战略层 `strategy` 仍数据表驱动见 §5 遗留 |
| **updated_at** | `2026-12-21`（Asia/Shanghai） |
| **owner** | 协调者（PM 入口） |
| **上游依据** | `docs/audits/AUDIT-20261221-001-RULE-LLM-DECISION-LAYER.md`（ACTIVE） |
| **批准** | 人类 2026-12-21：「批准按 P0/P1 顺序进入实现，将报告转为 ACTIVE」 |
| **仓库** | `/root/rw/RustedStrata/code/b11_agent`（未提交 git、未部署 `/root/rw/b11_live`） |

---

## 1. 门禁 A（架构强制门禁 A — 变更合法性）

- 上游审计 `AUDIT-20261221-001` 已转 **ACTIVE**（服务器 + 本地镜像 SHA-256 `a1b5cda9…`）。
- 本轮四项全部落在审计 §4 的 P0-1 / P0-2 / P1-1 / P1-2 建议范围内，无超范围重构；未改 `skills/` 数据文件、未动 `rw/`、`rw2/`、未触采集/生产。
- 可回滚开关（env）：
  - `B11_DAEMON_LEDGER_BUCKETS`（默认 on）/ `config.DAEMON_LEDGER_BUCKETS`
  - `B11_SKILL_HOLD_CYCLES`、`SKILL_LATCH_MIN_HOLD_SEC=3.0`、`SKILL_LATCH_PREEMPT_MIN_CYCLES=2`、`SKILL_LATCH_SWITCH_MARGIN=10`
  - `ROUTE_DEFENSE_EXIT_RADIUS=380`（进入 300 / 退出 380）、`ROUTE_ENGAGE_EXIT_RANGE=820`（进入 700 / 退出 820）

## 2. 门禁 B（核心假设 + 最小探针）

| # | 核心假设 | 最小探针（已执行，[CT]） | 结论 |
|---|----------|--------------------------|------|
| 1 | 双 daemon 共享单 ledger 是串扰根因（H3） | `probe_p0p1.py`：`daemon_ledger(base,"A"/"B")` 互不可见，`base["current_skill"] is None`，`latest_daemon_skill` 兜底 | 成立，隔离生效 |
| 2 | 滞回计数器满 3 清零 + ≥80 立即抢占导致抖动（H2） | `probe_p0p1.py`：同一 ledger 连调 3 次 `rule_router`，`40_production` 分数 `63→63→58`、`skill_hold_cycles=1,2,3`（前 2 周期保持 +5，第 3 周期 cycles≥2 且分差>10 才抢占） | 成立 |
| 3 | 单阈值 300/700 在边界往返翻转（H2） | `probe_p0p1.py`：敌距 340px，冷启动 `enemy_near_building=False`，latch 热态 `True`；退出距离 410px（>380）→ `False` 且 latch 复位 | 成立 |
| 4 | 离线无法度量技能切换率（H5） | `check_state_jitter.py --self-test`：稳定流 `0/s` PASS；0.25s 锯齿 `4.0/s` FAIL；`(game,daemon)` 分桶 | 成立 |
| 5 | 感知三处重复分类口径分叉（H1） | `probe_p1_2.py`：`refinery/repairBay` `is_building=True` 且不在 `combat`；`complete` 缺失=建成（与 awareness 一致） | 成立 |

## 3. 改动清单（`code/b11_agent/`）

| 项 | 文件 | 改动 |
|----|------|------|
| P0-1 | `check_state_jitter.py`（新） | 离线切换率检查：`--evidence`（`gameTimeMs/frame`+`daemon_id`+`skill`，按 `(game, daemon)` 流）或 `--shadow`（`ts_ms/skill_selected`）；连续重复折叠；`rate = 切换数/时长 > --max-rate(2.0/s)` → exit 1；`--self-test` 三组合成 fixture |
| P0-1 | `selfcheck_baseline_fails.json`（新） | 改前实测基线 33 项 FAIL（`SELF-CHECK: 135/168 PASS, 33 FAIL`）白名单 |
| P0-1 | `run_selfcheck.py` | 新增 `C30a`（子进程跑 `check_state_jitter.py --self-test` 断言 `SELF-TEST: PASS`）；结尾改为基线白名单：FAIL 仍全量打印/计数并标 `KNOWN-BASELINE` / `NEW-REGRESSION`，仅白名单外新 FAIL 才 `exit 1` |
| P0-2 | `strategy.py` | `rule_router` 改 latch：`_skill_latch{skill,entered_wall,cycles}`、`_hold_cycles_limit()` 不变、抢占需 `cycles>=2` 且（驻留≥3s 或分差>10）；候选排序平分优先当前技能；`_route_atoms` 三处双阈值（`enemy_near_building` 300→380；`enemy_near_idle_combat`、`frontline_contact` 700→820）+ `_atom_latch`；新增 `_latch_min_hold_sec/_preempt_min_cycles/_switch_margin/_dual_exit_radius` |
| P0-2 | `config.py` | 新增 7 常量：`SKILL_LATCH_MIN_HOLD_SEC`、`SKILL_LATCH_PREEMPT_MIN_CYCLES`、`SKILL_LATCH_SWITCH_MARGIN`、`ROUTE_DEFENSE_EXIT_RADIUS`、`ROUTE_ENGAGE_EXIT_RANGE`、`DAEMON_LEDGER_BUCKETS`（及 env 读取） |
| P1-1 | `strategy.py` | `class DaemonLedger(dict)` + `daemon_ledger(base, daemon_id)` + `latest_daemon_skill(ledger)`；分桶键 `current_skill/skill_hold_cycles/step_no/updated_wall/_shadow_cycle/_shadow_llm/_skill_latch/_atom_latch/_fallback_cycles` |
| P1-1 | `agent.py` | `daemon_loop` 顶部 `nonlocal ledger; ledger = strategy_mod.daemon_ledger(ledger, daemon_id)`；候选块：`router_no_match` 在角色过滤后重算；`_cur` 追加前按角色白名单过滤；`99_fallback` 最小驻留 2 周期（无 ≥80 候选时第 1 周期兜底、第 2 周期维持 `99_fallback` 并置 `router_no_match=True`）；写 `updated_wall`；summary 增加 `daemon_skills`、`current_skill` 用 `latest_daemon_skill` 兜底 |
| P1-2 | `perception.py`（新） | 单一事实源：`BUILDING_MARKS`（含 `refinery/repairBay/antinuke/nuke/fabricator`）、`is_building/is_builder/progress/is_complete/split_own` |
| P1-2 | `awareness.py` | `_is_building` / `_is_built` 委托 `perception`（不再本地维护清单） |
| P1-2 | `prompt.py` | 内联单位分类改读 `perception.split_own`（修掉 `refinery/repairBay` 混入交战略矩阵）；`_factories_done/_factories_inprog` 改读 `perception.is_complete/progress`（修掉缺失 `complete` 语义相反） |

### 期望修订（有意改语义，已在代码注释标注）

- `run_selfcheck.py` **C21g**：旧期望钉死「≥80 抢占 0 驻留立即清零 hold（`45` / `cycles=0`）」；P0-2 后按审计 H2 建议改为「抢占最小驻留」：前 2 周期保持 +5（`50`），第 3 周期（`cycles=2` 且分差>10）抢占放行 `45`，`skill_hold_cycles=3`。

## 4. 验收证据（[CT]，2026-12-21 服务器实跑）

| 命令（`/root/rw/RustedStrata/code/b11_agent`） | 结果 |
|---|---|
| `python3 -m py_compile strategy.py config.py agent.py prompt.py awareness.py tools.py` | `COMPILE_OK` |
| `python3 check_state_jitter.py --self-test` | `SELF-TEST: PASS`（stable `0/s` / zigzag `4.0/s` / bounce `1.2/s`） |
| `python3 run_selfcheck.py` | **EXIT 0**；`SELF-CHECK: 137/169 PASS, 32 FAIL (32 baseline-known, 0 NEW)`；`C30a` PASS；相对改前基线 33 项，`C29l` 转 PASS（子集，无新增） |
| `python3 test_role_split.py` | `6/13 PASS`，7 项 FAIL 全为既有环境漂移（手册长度 12042/11763、skills 树 46≠44、golden 前缀、含 `15_land_winner_opening`），与本次改动无关 |
| `python3 test_schedule_args.py` | `SUMMARY: 0 failed`（exit 0） |
| `/tmp/probe_p0p1.py`（门禁 B 探针 1–4） | `PROBE: PASS`（ledger 隔离 / 共享基础字典无 `current_skill` / 原子双阈值冷 340=False、热 340=True、退出 410=False / router latch 分数 63,63,58 cycles 1,2,3） |
| `/tmp/probe_p1_2.py`（门禁 B 探针 5） | `PROBE-P1-2: PASS`（`refinery/repairBay` 建筑且不入 combat；`complete` 缺失=True、0.5=False、1=True） |

改动前基线留档：`SELF-CHECK: 135/168 PASS, 33 FAIL`（33 项 FAIL id 已固化到 `selfcheck_baseline_fails.json`）。

## 5. 未验证项 / 遗留（[IN] 标注）

1. **实时对局回归未做**：`check_state_jitter.py` 仅用合成 fixture + 本地 `live_evidence.jsonl`（A 72 行 17 切换 `0.045/s`，B 173 行 19 切换 `0.05/s`，`peak_switches_1s=1`，两流 OK）验证，尚未接入真实长局；切换率阈值 `2.0/s` 属审计给出的经验值，需真实对局观测定标。
2. **`strategy.py` 结构清单仍为数据表驱动**：`_load_unit_classes()` 读 `skills/_shared/unit_classes.md`（`_BUILDING_MARKS` 不含 `refinery/repairBay`，`_REPAIRABLE_TYPES_EXTENDED` 含），P1-2 只统一了 awareness/prompt；`strategy` 侧路由原子分类未迁移到 `perception`，避免动 `skills/` 数据（红线：未审批不改 skills 数据）。建议后续单独开卡：`unit_classes.md` + `perception` 对齐并加一致性 check。
3. **`decision_shadow.jsonl` 无 `daemon_id` 字段**：shadow 路径切换率只能按 game 聚合；建议后续在 shadow 写入 `daemon_id`。
4. **超时/失败周期仍计入 latch cycles**：`daemon_loop` 失败路径 `continue` 之前不会清零 cycles；H3 建议「失败/超时不计入驻留周期」尚未实现，列为下一 P1 小项。
5. **`_shadow_cycle/_shadow_llm` 单槽**：已分桶但仍是单槽状态，未做队列化（审计未列入 P0/P1）。
6. **H4 意图来源帧**、**M1 黑板 staleness**、**M2 敌单位记忆**、**M3 schema 归一**、**M4 运行失败门**未在本次 P0/P1 范围。
7. 未提交 git、未部署 `/root/rw/b11_live`；工作区仍有大量既有未提交 `M` 改动（`prompt.py/awareness.py` 等），本轮只保证所改文件的 SHA-256 与服务器一致。
