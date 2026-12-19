# route.md — 路由声明数据（引擎逐行解析 KEY: value；零执行代码）
# 批准链路：T-20261209-003 + ARCH-20261211-001 v1.1.0 §2 M-08/§3-2/§3-3 + §6-1（REV-D1）
# REV-D1（人类批准 2026-12-11，已激活）：trigger 改 affordable 口径 + base_score 55。
#   - 定标依据：ARCH-005 §0.2/§3.3 出口序 duel 第一优先 E8（人类 45-55% 陆厂队升 T2，
#     升级与胜率弱正相关 54% vs 50%，L3）+ op2r5 结构证据（40 分候选 118/124 周期在场
#     居首 0 中选 0——索引序位对 LLM 选择有结构性影响）。
#   - 梯内关系：55>45/50（生产/扩张基础分）、<59/58（FSL 加权档）、≪90/95/80（P0-P2 抢占
#     不变）、滞回 55+5=60 不越 ≥80 线；升级完成（无 upgrade 条目）后候选自然消失，无锁死。
#   - affordable 即升的忠实路由化：门值随菜单实时费（upgrade_min_cost = 全场 upgrade
#     条目最低费，菜单 cost.known=true 才计入；无已知费条目 → atom 为 +inf，affordable
#     比较恒假——如实登记；op2r5 取证 110 费 2000 cost.known=true）。
#   - TECH_MIN(2000) 过渡注记（RC-1）随 REV-D1 批准终结（§13 过渡注记行删除；
#     TECH_MIN 键保留于 profiles/defaults.md 作回滚档值）。
#   - C21c golden 等值快照（等值档 40/TECH_MIN 口径，357 点）存
#     verification/migration-20261211/c21c_pre.json|c21c_post.json；修订项单独验收
#     （G1-D / C21c 修订快照矩阵推演），不混入等值 golden。
skill_id: 30_tech_upgrade
always_available: false
trigger: menu_upgrade_present AND credits>=upgrade_min_cost
score: 55
reason: 存在可升级建筑#{upgrade_actor_head} credits={credits}>=费{upgrade_min_cost}(affordable 即升)

