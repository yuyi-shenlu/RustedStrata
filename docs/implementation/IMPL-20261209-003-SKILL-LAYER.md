# IMPL-20261209-003 —— Skill 决策层实现报告（W0-W3）

```yaml
document_id: IMPL-20261209-003-SKILL-LAYER
task_id: T-20261209-003
baseline: ARCH-20261209-003-SKILL-DECISION-LAYER v1.0.1（approved 2026-12-09，REV-SKILL-02 PASS）
code_baseline: W7 终态六文件 SHA（REV-FINAL-02 §3.1 实测，.preskill 备份留证）
owner: engineer-b11-skill
date: 2026-12-09
scope: 实现 + 离线自检 + H1 探针；游戏运行由验证阶段（W8）执行，本阶段不跑游戏
```

## 1. W0 — H1 路由探针（先于一切代码，§14.1 暂停门）

- 脚本：`D:\rwrts_recovery\analysis\h1_route_probe.py`（复用 `op_recheck_w7.py` 快照重建口径）
- 输出：`D:\rwrts_recovery\analysis\h1_route_probe_output.txt`（同步副本 `verification\h1_route_probe_output.txt`）
- 输入：`verification/w7-coverage-20261209/host_evidence.jsonl`（88 条）+ `host_state_samples.jsonl`（751 条）

**三项指标真实输出：**

| 指标 | 结果 | 门 | 判定 |
|---|---|---|---|
| 路由覆盖率 | 88/88 = **100.0%** | ≥80% | PASS |
| 与真值一致率 | 79/81 = **97.5%**（81 = 真值可判定点；7 条中性动作点不计入分母） | ≥85% | PASS |
| 三硬伤病例改道率 | 囤钱段 17/17 → 40/20/30；repair 满血段 6/6 正确拒绝 80；tank#57 打转段 30/30 → 60_defense(retreat) = **100%** | 100% | PASS |
| **暂停门总体** | **PASS → 允许进入 W1 实现** | | |

- 一致率 2 个不一致点（清单已留档）：i-000026（attack_move，最近敌距战斗单位 1091px>700，路由器无 70 候选）与 i-000139（attack，敌 841px，st=200，指南标 70_combat 但 P2 距离门槛拒绝）——与 §14.1 指南"i-000145 命中"的预期口径一致，属已知可接受 miss。
- 探针期路由梯修订（§14.1 授权"不达标先修路由梯"，已留痕并同步进实现）：
  - **R-mod-1**：P1 60_defense 增加独立 retreat 触发（己方战斗单位 hp<0.15×max → 60_defense 候选）。依据 §8.3"60 的 retreat 子文档接管 hp<0.15max 单位"；否则 tank#57 打转段（敌距基地 573px>300）无候选，与 §14.1 真值指南矛盾。
  - **R-mod-2**：囤钱段加权按 §7.2 梯序（credits>强制消费上限时 20_expansion(59) ≥ 40_production(58)，P5 在 P6 之前）。
- 探针近似口径 A1-A7 见脚本头注（witness 无 menus/metalSpots/maxHp/busy 字段的替代实现，逐条记录）。

## 2. W1 — skills/ 文件树（27 个 .md，只读资源，无可执行代码）

落位 `/root/rw/b09_probe/sdk/b11_agent/skills/`，清单与 SHA256：

| 文件 | SHA256（前 8 位） |
|---|---|
| INDEX.md | 2a529129 |
| _shared/observe_fields.md（含 tasks kind 全集，REV-SKILL-02 R-1） | 8bbc2ee4 |
| _shared/action_boundary.md（硬边界唯一出处） | c22fd6c1 |
| _shared/tool_scopes.md（机器可读作用域表，tools.py 读取） | c28a4816 |
| profiles/duel.md / melee.md（参数表逐项 L3 标注） | a49fa5ba / 545b87b4 |
| 10_opening_economy/（SKILL+build_order+exit_conditions） | aa2e8787 / c47001d3 / 58a7bc92 |
| 20_expansion/（SKILL+site_selection+building_priority） | b12f704c / e79579b4 / 1cc6ed39 |
| 30_tech_upgrade/SKILL.md | 3c1294fb |
| 40_production/（SKILL+unit_tables） | dc57d58a / 73fa7503 |
| 50_recon/SKILL.md | b47417d1 |
| 60_defense/（SKILL+retreat+turret_siting） | 283c61eb / 412097ad / 96989c7a |
| 70_combat_attack/（SKILL+engage_rules+target_selection） | 0831bd59 / 11ce2317 / 8458e897 |
| 80_logistics/（SKILL+repair_rules+no_effect_feedback） | 092bcffe / ad7e2fbc / 6b79e77c |
| 90_emergency/SKILL.md | f959c5bd |
| 99_fallback/SKILL.md | 880eac8a |

- 10 个 SKILL.md × 七段契约（触发/注入指令/数据切片/工具作用域/退出条件/失败反馈/模式参数）齐全（自检 C8c）。
- 阈值默认值逐参数标注证据等级 L3（回放取证 + W7 病例标定，含 CIRCLE_RADIUS=70px；99_fallback 显式声明"阈值参数: 无"）。
- 渐进披露三级 token 预算按 §6.3（索引 ~300 / SKILL.md ~400 / 子文档 ~200 / 动态切片+账本 ~200-400）；READ: 标记由框架侧 loader 解析，不增加 LLM 调用次数。

## 3. W2 — 六个 .py 改造（llm_client.py 冻结不动）

changed_files 前后 SHA256：

| 文件 | W7 终态（.preskill 备份） | 本轮终态 | 改动量级 |
|---|---|---|---|
| agent.py | e8709f27… | **86d46f3a…** | 中（daemon 路由接线/scope 校验/envelope skill/evidence §9.1/telemetry/ledger 回写/回退门控） |
| prompt.py | b13c2721… | **174bb4af…** | 大（SKILL_SYSTEM_PROMPT、loader 三函数、render_skill_index、render_slices、build_skill_context；W7 SYSTEM_PROMPT/build_context 原样保留） |
| strategy.py | 9e9ff1d8… | **792ff626…** | 大（rule_router/validate_skill_scope/ledger 三件套/load_profile；tactical_hints 保留为回退路径专用并标注） |
| tools.py | 2126c222… | **11ba3064…** | 中（select_skill 工具 + SKILL_TOOL_SCOPES 自 skills/_shared/tool_scopes.md 读取 + tools_for_skills 候选并集 + FORBIDDEN_TOOLS） |
| config.py | de2df2ca… | **982faa04…** | 小（SKILL_LAYER_ENABLED/SKILLS_DIR/GAME_MODE/SKILL_ROUTE_DEFAULTS/EFFECT_WINDOW_FRAMES/REPAIR_COOLDOWN_FRAMES/FALLBACK_STRIKE_LIMIT/SKILL_HOLD_CYCLES/TOTAL_FRAMES；describe() 新键 gated） |
| llm_client.py | e0ef9eea… | e0ef9eea…（**未动**） | 无 |

- 上传前六文件已备份至 `/root/rw/b09_probe/sdk/b11_agent_backup_impl20261209/*.preskill`（SHA 与 W7 终态逐一核对一致）；上传后已 `rm -rf b11_agent/__pycache__`。
- 关键契约实现：
  - envelope 级 `skill`/`routerNoMatch` 字段（_make_envelope）：不入 intent 10 键白名单，不进 wire body（同 W7 kind 先例）；
  - evidence 行 §9.1 新字段 `skill`/`routerNoMatch`/`target_id`/`target_hp`/`target_hp_max`/`target_hp_missing`/`target_missing_reason`（占位语义：dead/not_in_witness 显式标注，不静默丢字段）；
  - telemetry 新增 `activeSkillCounts`/`routerNoMatchCount`/`ledgerRowsEmitted`/`noSelectSkillCount`/`outOfScopeSkillCount`/`routerZeroCandidateStreak`（保留原键）；
  - §7.3-4 边界路径：无 select_skill → 全部动作客户端拒绝 + rejections + 候选首位/99_fallback 名义归因 + noSelectSkillCount 计数 + 连续 3 次 audit 高亮；
  - fallback 熔断：连续 8 周期零候选 → audit `router_starved` + 放宽一档（ENGAGE_RANGE×1.5、EXPAND_MIN×0.5）重算一次；
  - §13 滞回：当前 Skill 保留 ≥3 周期除非 P0-P2(score≥80) 触发；
  - ledger：404 → 目标冷却 11250 帧（30s@374.9fps）；repair 200 后 EFFECT_WINDOW_FRAMES(3000) 内 HP 无回升 → no_effect 黑名单（本局）；路由器 P3 排除黑名单/冷却目标；
  - 回执闭环：引擎回执 + 效果观测写 last_receipts（cap3）→ 下周期 ledger 段（≤6 行）随切片渲染。

## 4. W3 — 离线自检（本地 45/45 + 服务器 45/45 全 PASS）

- py_compile：本地（py3.8 语法级）+ 服务器（python 3.11.2，运行环境）六文件全过。
- 自检脚本 `work_skill_impl/run_selfcheck.py`；输出 `work_skill_impl/selfcheck_output.txt`（本地）与 `work_skill_impl/selfcheck_output_server.txt`（服务器存档 `/root/rw/b09_probe/sdk/tmp/skill_selfcheck/selfcheck_output_server.txt`）。

| 检查组 | 内容 | 结果 |
|---|---|---|
| C1 | py_compile 六文件 | PASS |
| C2a-f | select_skill 工具 / 10 Skill 作用域 / 工具存在性 / 无 reclaim/load_into/load_up/rally / 候选并集 / tool_scopes.md 唯一出处 | 6/6 PASS |
| C3a-d | 合法选择+越界拒绝 / 无 select_skill 边界路径全拒+名义归因 / 候选外降级 99_fallback / 合法放行 | 4/4 PASS |
| C4a-c | envelope skill 字段不入 intent 体 / 关闭态 W7 布局等价 / select_skill 无 SDK 意图（TranslationError，绝不产生网络请求） | 3/3 PASS |
| C5a-e | §9.1 四字段：缓存 HP / dead / not_in_witness / 非 target null / 关闭态 evidence 行与 W7 schema 逐字段等价 | 5/5 PASS |
| C6a-e | 404 冷却 / 窗口内 pending / EFFECT_WINDOW 无回升→黑名单 / HP 回升→confirmed / 路由器排除黑名单+冷却目标 | 5/5 PASS |
| C7a-g | 回退等价：SYSTEM_PROMPT / TOOLS / build_context+hints / tactical_hints / 14 工具 translate 输出 / describe()（关闭态）/ 开关默认与 env 可关 | 7/7 PASS |
| C8a-h | 10 目录×七段 / INDEX↔目录一一对应 / profiles L3 / observe_fields tasks kind 全集（REV-SKILL-02 R-1）/ action_boundary 唯一出处 / L3 覆盖 10/10 / 99 无阈值声明 / CIRCLE_RADIUS=70px | 9/9 PASS |
| C9a-b | rule_router 对 88 个 W7 决策点与 H1 探针 top-1 完全一致（mismatch=0）；三硬伤改道 100% 保持 | 2/2 PASS |
| C10a-b | build_skill_context 冒烟（索引+SKILL.md+子文档+切片+ledger）/ 缺失文件回退 99_fallback（loader 纪律） | 2/2 PASS |

**合计 45/45 PASS，0 FAIL。**

## 5. known_issues / deviations / remaining_work

### deviations（实现期决策，均留痕）
1. **tactical_hints 保留为回退路径专用**（未物理删除）：§8.4 要求整体删除，但 §13 要求 `SKILL_LAYER_ENABLED=False` 时"回到 W7 终态行为路径（代码共存）"——两者冲突，按 §13 取代码共存，函数标注 "ROLLBACK PATH ONLY"，skill 路径零调用。
2. **R-mod-1/R-mod-2 路由梯修订随实现落库**（探针期修订，H1 通过后与探针逐点一致，自检 C9a mismatch=0）。
3. **rule_router progress 回退口径**：world_map 无 totalFrames 时回退 `config.TOTAL_FRAMES`（默认 225000，env `B11_TOTAL_FRAMES` 可覆盖）——W7 局地图元数据缺该字段，此修复经自检 C9 验证（修复前 74 个 mismatch 全部由此引起）。
4. **驻守豁免口径**：OP5 豁免(b)依赖 envelope `skill` 字段，已在 evidence 中落盘，验证脚本可直接消费。
5. **envelope/audit 新键全部 gated**：`SKILL_LAYER_ENABLED=False` 时 envelope/evidence/telemetry/audit/describe 输出与 W7 终态逐字节等价（C5e/C7 系列断言）。

### known_issues
1. 一致率 2 个已知 miss（i-000026/i-000139，敌距 >ENGAGE_RANGE 的 200 攻击点路由器不出 70 候选）——设计使然（距离门槛严出），与 §14.1 指南口径一致。
2. `EVIDENCE_B_KINDS` 常量在 agent.py main() 中残留（_evidence_row 内联同值元组），无行为影响，下轮清理。
3. 首周期（ledger.current_skill=None）上下文只含索引+切片，无 SKILL.md 全文——LLM 依索引 select_skill，其动作仍受作用域硬校验约束；属渐进披露设计内行为。
4. 服务器 python 3.11.2 与本地 3.8.6 差异：新增代码保持 3.8 兼容（模块级注解已降级），py_compile 双端通过。

### remaining_work（移交验证阶段 W8）
1. 单局覆盖验证局（验证阶段执行，本阶段未跑游戏）：按 §12.1 OP1-OP6 判定 + §12.3 硬门；H2 取证（fallback 触发率预期 ≤5%、零静默放行、noSelectSkillCount）；H3 三硬伤单局观察。
2. 跑前按红线清 `__pycache__` 与 work/build；只跑 1 局；不碰 cpuset 0-1 / 不 pkill / key 内联不回显。
3. 验证脚本消费 evidence 新字段：OP4（target_id/target_hp）、OP6（skill=80 前置 + no_effect 黑名单生效）、OP5 豁免(b)（skill=60_defense）。

## 6. 服务器终态

- 运行代码 `/root/rw/b09_probe/sdk/b11_agent/`：六 .py（上表 SHA）+ `skills/`（27 文件，只读资源，无执行代码）。
- 备份链：`/root/rw/b09_probe/sdk/b11_agent_backup_impl20261209/`（本轮 `.preskill` ×6，不动既有 .rework1/.rework2 备份）。
- 自检资产留档：`/root/rw/b09_probe/sdk/tmp/skill_selfcheck/`（含 baseline_w7 对照组、stub、服务器自检输出）。
- 红线复核：未碰 client.py/agent-sdk/game-lib.jar/宿主 Java/BO6；未跑游戏；未 kill 进程；未碰 cpuset 0-1；DEEPSEEK_API_KEY 未打印；上传文件不含密码（SSH 密码仅经环境变量传入临时 helper，未写入任何持久文件）。
