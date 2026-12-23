# route.md — 路由声明数据（引擎逐行解析 KEY: value；零执行代码）
# patch17（2026-12-21）：新增独立偷矿 skill 75_raid（用户明确要求偷矿必须有单独 skill）。
# 候选条件：有可见敌情（非 no_enemy_visible）且进入中期（progress>=0.10）；always_available 仅作滞回回填白名单。
# 纯候选/文本建议，不拦截、不强制改选；LLM 仍可随时选择其他已知 Skill。
skill_id: 75_raid
always_available: true
trigger: NOT no_enemy_visible AND progress >= 0.10
score: 75
reason: 偷矿窗口(进度{opening_progress_pct})：敌矿/敌builder可偷时优先,1-2机动单位绕侧,不派主力
