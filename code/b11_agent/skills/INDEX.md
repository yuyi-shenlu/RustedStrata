# SKILL INDEX — 路由索引（T-20261209-003, ARCH-20261209-003 v1.0.1 §6.2；1.1.0 出口序同步 ARCH-20261210-005 §5-⑦）
# 格式: ID | 名称 | 职责一行 | 触发条件摘要
# 编号即路由优先级序号（低号优先）；本文件由 prompt.py loader 读取渲染候选行。
10 | opening_economy | 开局序列：builder→scout→双矿→首工厂的标准经济启动 | 进度<5% 或 extractors<2 或 factories<1
15 | land_winner_opening | 陆图胜方开局意图流（高权重默认～）：3 builder+早 scout+首厂 mechFactory+连续 mechGun→2/3 厂→抢敌 builder/矿→双空军 gunShip；禁火炮/直升机 | 陆图开局进度<25% 或 extractors<3；默认优先，生存紧急 90 或明确不适用除外
20 | expansion | 扩张建厂：新 extractor/factory/outpost 选址与建造 | 空闲 metalSpots≥1 且 credits>1500；或 credits>FSL、factory<2、idle builder≥1（含无空矿第2工厂）
30 | tech_upgrade | 科技升级：工厂T2(110/109)→矿机T2(无空矿)→炮塔T2→T3 affordable 即升 | 菜单有 upgrade（含数字键 110/109）且 credits≥条目费（affordable 即升，REV-D1 已激活，base 55）
40 | production | 军备生产：工厂空闲时 queueUnit 补兵；默认便宜量产+T2 优先 mechMinigun；E2 重器为条件性次要出口（不挤掉minigun/不掏空应急金/存量≥5转其他出口） | factory idle 且 credits>300；出口事实[贵价]在场按步骤 2a（条件性次要）；credits 高企时加权（囤钱解药）
50 | recon | 侦察：生产 scout/spyDrone、patrol 拉扯探图 | 战斗单位≥1 且无视野敌持续>RECON_GAP
60 | defense | 防御：敌近基地驻守/炮塔/姿态；引火塔（对拼期条件性）/生存塔（melee）；含撤退子文档 | 敌距任一己方建筑<300；或己方战斗单位 hp<0.15×max→retreat；对拼期∧idle_builder∧塔存量<5→引火塔
70 | combat_attack | 军事进攻：接战/点名/压制推进 | 视野敌距己方 idle 战斗单位<ENGAGE_RANGE(700)
75 | raid | 偷矿（独立 skill）：1–2 机动单位绕侧偷敌矿/敌 builder/产兵厂；每周期必答可偷=有/无/未知；不派主力、敌回防即撤 | 有可见/已知敌情且进度≥0.10（常驻候选 75 分）；可偷=有 且窗口开时优先
80 | logistics | 后勤维修：真实受损目标(builder/工厂)的修复 | 存在 hp<0.9×max 的 builder/工厂目标 且 idle builder（黑名单/冷却仅事实标注，回避与否按 no_effect_feedback.md 诊断规则）
90 | emergency | 应急：基地建筑被打、紧急补塔/拉兵回防 | 己方建筑 hp<50% 且敌距<400（P0 最高优先级）
99 | fallback | 显式降级：无匹配 Skill 时的最小动作集 | 路由器零候选；LLM 的非候选选择仅审计、不强制降级
