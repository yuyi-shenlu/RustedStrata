# profiles/defaults.md — 全局决策参数默认层（ARCH-20261211-001 v1.1.0 §3-5，M-18/M-19/M-24）
# 载入链：defaults.md → profiles/<mode>.md 两层覆盖（duel/melee 分离机制不变）。
# 唯一权威出处（SKILL-ONLY v2）：改本文件即生效（C21e 断言）；.py 引导缺省按
# RC-m3③/R3 方案 A 分流——D-USER-20261211-SKILLUNBLOCK：原协议参数类（produce
# 豁免 5 参数）随 .py gate 删除一并移除；策略数值类（15 路由阈值 + 4 经济层参数）
# 无代码兜底（fail-visible：缺键 → 该 skill 本周期不出候选 + audit
# profile_load_failed 含缺键明细）。
# 证据等级标注随迁（M-18 审查 INFO）：全部 = L3（人类回放取证 + W7 病例标定），可调参数。

# ── 路由阈值 15 键（路由 atom 消费 11 键；fold 直读 2 键；探针/文本口径零代码消费 2 键）──
ENGAGE_RANGE: 700
# L3 — 接战圈（70_combat/70 切片/frontline_contact atom；duel 值，melee 500 覆盖）
FIRST_ATTACK_DEADLINE_PROGRESS: 0.08
# L3 — 首攻时点提醒阈值（探针/文本口径，零代码消费——M-18 审查 INFO 防误建读点）
DEFENSE_RADIUS: 300
# L3 — 60_defense 敌近基地判定
EXPAND_MIN: 1500
# L3 — 20_expansion 候选门
PRODUCE_MIN: 300
# L3 — 40_production 候选门
TECH_MIN: 2000
# L3 — 30_tech 等值阶段路由门（REV-D1 激活后 trigger 改 affordable 口径，本键保留作回滚档值）
FORCE_SPEND_LIMIT: 5000
# L3 — 强制消费上限（囤钱解药加权；duel 5000 / melee 3500 经 mode 覆盖）
RETREAT_HP_RATIO: 0.15
# L3 — 60_defense retreat 子条件
REPAIR_HP_RATIO: 0.9
# L3 — 80_logistics 可修目标判定（damaged[] 切片同源）
EMERGENCY_HP_RATIO: 0.5
# L3 — P0 受袭建筑 hp 门
EMERGENCY_ENEMY_DIST: 400
# L3 — P0 敌距门
RECON_GAP_FRAMES: 7500
# L3 — 50_recon 无视野敌时长（duel 7500 / melee 3750）
CIRCLE_RADIUS: 70
# L3 — OP5 空转判据半径（探针/文本口径，零代码消费——M-18 审查 INFO 防误建读点）
EFFECT_WINDOW_FRAMES: 3000
# L3 — 效果结算窗（fold 直读，读点已切 loaded params）
REPAIR_COOLDOWN_FRAMES: 11250
# L3 — repair 404 冷却（fold 直读，读点已切 loaded params）

# ── produce 豁免协议参数 5 键：D-USER-20261211-SKILLUNBLOCK 已删除（.py gate
#    撤除，重试节奏规则在 skills/40_production/produce_retry.md）──

# ── 经济层参数 4 键（M-24；fold/板读点已切 loaded params）──
UNFINISHED_STALL_FRAMES: 3000
# L0 — 烂尾判定（esports A17 迁移）
SPOT_ENEMY_EXCLUSION_PX: 250
# L0 — 空矿敌情剔除半径（op2r3 实测上限 202+余量）
SPOT_LOSS_EXCLUDE_FRAMES: 30000
# L0 — builder 折损矿点软排除 TTL（≈80s）
BUILD_WAIT_MAX_FRAMES: 6000
# L0 — B15 build 等待上限（板事实行超限标注切换阈值；与 EFFECT_WINDOW 3000 两窗独立 REQ-2）
