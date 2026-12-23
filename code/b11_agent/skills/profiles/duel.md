# 模式参数 Profile — duel (1v1/2p)
# loader 解析 `KEY: value` 行；未列出的参数用 strategy.py 默认值。
# 证据等级标注（§15-5）：全部参数 = L3（人类 duel/melee 回放取证 + W7 病例标定），非原版 AI 逆向；均为可调参数。
# ARCH-20261210-005 v1.0.0 §5-⑧ 出口排序登记（注释行，无新 KEY；决策规则在对应 SKILL.md）：
#   duel 出口序 = E8 工厂T2升级(110费2000/109费1500) → 默认便宜量产/T2 mechMinigun；E2 重器为条件性次要出口(不挤掉minigun/不掏空应急金/存量≥5转其他)
#   → E4 矿机T2(仅可行动空矿=0,affordable即升) → E3 引火塔(对拼期条件性,塔存量护栏<5)。
#   证据：mammoth 294/294 先110(L3) / landFactory T2率45-55%(L3) / extractorT2 funds p50=1432≈1400(L3×L2)
#   / 塔海≥11座44%<基线48%=败者画像(L3)。详见 30_tech/40_production/60_defense SKILL.md 1.1.0。

ENGAGE_RANGE: 700
# L3 — duel 胜者 attack 频次 +25~42%、首攻更早（duel 回放研究 §4）
FIRST_ATTACK_DEADLINE_PROGRESS: 0.08
# L3 — duel 首攻中位 1.1-2.2min（进度≈8%）；路由器对 70 的提醒阈值
RECON_GAP_FRAMES: 7500
# L3 — duel 双方开局互见，侦察需求宽松（≈20s 无敌视野即触发 50）
FORCE_SPEND_LIMIT: 5000
# L3 — credits 强制消费上限（囤钱解药加权），duel 多线风险低故上限更高
BUILD_PRIORITY: landFactory
# L3 — duel 建筑优先：landFactory 优先（melee 才防空四件套优先）
DEFENSE_RADIUS: 300
REPAIR_HP_RATIO: 0.9
RETREAT_HP_RATIO: 0.15
CIRCLE_RADIUS: 70
# L3 — OP5 空转判据半径（W7 病例 tank#57 打转段质心半径 61px 标定）
EFFECT_WINDOW_FRAMES: 3000
REPAIR_COOLDOWN_FRAMES: 11250
# L3 — 30s@374.9fps；repair 404 目标冷却
