# route.md — 路由声明数据（引擎逐行解析 KEY: value；零执行代码）
# 批准链路：T-20261209-003 + ARCH-20261211-001 v1.1.0 §2 M-02/§3-2/§3-3 + §6-2（REV-D2）
# REV-D2（人类批准 2026-12-11，已激活）：增补第 4 分支 frontline_contact 62 档。
#   - 三源依据（§6-2）：回放塔事件 34-39% 压敌向半场 L3 / 新人指引"引火塔只能多数量
#     对拼用"L0 / 技术流教材"塔流适用于开局抢矿和防御狭窄地带"L0——前线接触锚。
#   - 分层声明（RC-m6）：本分支只决定候选性（不含 credits 项）；credits≥500 是
#     60_defense SKILL.md E3 执行门（LLM 拿到指令后自判 affordable，钱不够自然不下
#     build，失败走回执）。实现者不得把 credits≥500 搬进 route 分支。
#   - 分支排序：位于既有 90/95/89 之后——基地受压（near/retreat）优先于伴随经济动作；
#     62>59 使对拼期引火塔优先于扩张加权，<80 不抢 70 指挥位。
#   - turret_count_n = atom 表第 25 个（RC-M2；复用 P1/_OUTLET 出口事实行既有塔计数
#     口径）；C21i 正负例单测钉值。
# D4（ARCH-20261217-002 v1.0.1，默认 off）：trigger 追加 mech_defense_air_branch
#   （= mech_route_enabled AND enemy_air_unanswered；数据开关 _MECH_ROUTE_MODE 在
#   skills/_shared/unit_classes.md，默认 off → 恒 False，零行为变化；active 须人类另批）。
#   既有三分支与 score_rule/reason 不变；未知 atom 仍按 RC-m1 整条 RouteDecl 无效。
skill_id: 60_defense
always_available: false
trigger: enemy_near_building OR retreat_units_present OR frontline_contact OR mech_defense_air_branch
score_rule: enemy_near_building AND retreat_units_present -> 95
score_rule: enemy_near_building -> 90
score_rule: retreat_units_present -> 89
# TASK-20261221-006 B5 修订（2026-12-21）：air 分支显式保留 90 档，
# 与旧 base 90 等价（C26d 期望不变），避免降 base 影响防空分支。
score_rule: mech_defense_air_branch -> 90
score_rule: frontline_contact AND idle_builder_present AND turret_count_n<5 -> 62
# TASK-20261221-006 B5（2026-12-21 人类批准）：base 90 -> 60。trigger 含
# frontline_contact，旧 base 90 使仅前线接触（未命中分支 4）也压过 70 的 80；
# 真实基地威胁仍走 95/90/89 三分支，air 分支走上方显式 90。
score: 60
reason: 敌#{defense_enemy_head}距建筑{defense_dist}px<DEFENSE_RADIUS
reason_alt:1: 敌#{defense_enemy_head}距建筑{defense_dist}px<DEFENSE_RADIUS；含hp<0.15max战斗单位→retreat
reason_alt:3: 战斗单位#{retreat_unit_head} hp={retreat_unit_hp}<0.15max→retreat(撤向基地,停接战)
reason_alt:4: 前线对拼(敌距战斗单位{frontline_dist}px<ENGAGE_RANGE) 引火塔条件(turret存量={turret_count_n}<5,伴随经济动作)
