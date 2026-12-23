# 模式参数 Profile — melee/FFA (多人混战)
# loader 解析 `KEY: value` 行；未列出的参数用 strategy.py 默认值。
# 证据等级标注（§15-5）：全部参数 = L3（人类 melee 回放取证 + W7 病例标定），非原版 AI 逆向；均为可调参数。
# ARCH-20261210-005 v1.0.0 §5-⑧ 出口排序登记（注释行，无新 KEY；本档只登记不实现，§4.5）：
#   melee 出口序 = E1 工厂无限扩张(主出口,DF/race 幸存率随产能单调爬升) → E3 塔防生存(主出口强化,
#   幸存率随塔频率 51%→79% 单调,存量护栏远宽于 duel) → E2 重器为条件性次要出口(后期条件化,不挤掉minigun/不掏空应急金;定标证据弱于 duel)
#   → E4 升级链(81%队升级,affordable 即升,无空矿条件可放宽) → E5 实验级(≥70% 长局)。
#   参数化（E1_MELEE_FACTORY_CAP 等）待 melee 任务定标；本版默认值零改动。

ENGAGE_RANGE: 500
# L3 — melee 多方向威胁，接战圈收紧（melee 回放研究 §4/§5）
FIRST_ATTACK_DEADLINE_PROGRESS: 0.15
# L3 — melee 首攻 3.8min（进度≈15%）
RECON_GAP_FRAMES: 3750
# L3 — melee 侦察是标配（回放证据），无敌视野 ≈10s 即应触发 50
FORCE_SPEND_LIMIT: 3500
# L3 — melee 多线被收割风险更高，强制消费上限更低
BUILD_PRIORITY: antiAirTurret
# L3 — melee 防空塔第一建筑（19.6%），airFactory 四件套优先（建筑分布实测）
DEFENSE_RADIUS: 300
REPAIR_HP_RATIO: 0.9
RETREAT_HP_RATIO: 0.15
CIRCLE_RADIUS: 70
EFFECT_WINDOW_FRAMES: 3000
REPAIR_COOLDOWN_FRAMES: 11250
