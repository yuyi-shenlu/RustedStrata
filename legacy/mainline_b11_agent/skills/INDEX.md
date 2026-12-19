# SKILL INDEX — 路由索引（T-20261209-003, ARCH-20261209-003 v1.0.1 §6.2；1.1.0 出口序同步 ARCH-20261210-005 §5-⑦）
# 格式: ID | 名称 | 职责一行 | 触发条件摘要
# 编号即路由优先级序号（低号优先）；本文件由 prompt.py loader 读取渲染候选行。
10 | opening_economy | 开局序列：builder→scout→双矿→首工厂的标准经济启动；builder<3 补员为常驻条款 | 进度<5% 或 factories<1（工厂已建成后降权让位 40_production；矿机<2 归 20_expansion）
20 | expansion | 扩张建厂：新 extractor/factory/outpost 选址与建造；矿机被打穿时补矿机优先 | 空闲 metalSpots≥1 且 credits>1500；或 credits>FSL、factory<2、idle builder≥1；或 factory≥2 且矿机<2（补矿机 62 档）
30 | tech_upgrade | 科技升级：工厂T2(110/109)→矿机T2(无空矿)→炮塔T2→T3 affordable 即升 | 菜单有 upgrade（含数字键 110/109）且 credits≥条目费（affordable 即升，REV-D1 已激活，base 55）
40 | production | 军备生产：工厂空闲时 queueUnit 补兵；builder<3 必补员；塔存量 0 必建塔；贵价流水出口 | factory idle 且 credits>300；出口事实[贵价]在场按步骤 2a；credits 高企时加权（囤钱解药）
50 | recon | 侦察：生产 scout/spyDrone、patrol 拉扯探图 | 战斗单位≥1 且无视野敌持续>RECON_GAP
60 | defense | 防御：敌近基地驻守/炮塔/姿态；引火塔（对拼期条件性）/生存塔（melee）/矿机护塔；含撤退子文档 | 敌距任一己方建筑<300；或己方战斗单位 hp<0.15×max→retreat；对拼期∧idle_builder∧塔存量<5→引火塔
70 | combat_attack | 军事进攻：接战/点名/压制推进；builder 永不参战、兵力<3 交回补兵 | 视野敌距己方 idle 战斗单位<ENGAGE_RANGE(700)
80 | logistics | 后勤维修：真实受损目标(builder/工厂)的修复 | 存在 hp<0.9×max 的 builder/工厂目标 且 idle builder（黑名单/冷却仅事实标注，回避与否按 no_effect_feedback.md 诊断规则）
90 | emergency | 应急：基地建筑被打、紧急补塔/拉兵回防 | 己方建筑 hp<50% 且敌距<400（P0 最高优先级）
99 | fallback | 显式降级：无匹配 Skill 时的最小动作集 | 路由器零候选；LLM 的非候选选择仅审计、不强制降级
