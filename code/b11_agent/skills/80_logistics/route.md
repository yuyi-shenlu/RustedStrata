# route.md — 路由声明数据（引擎逐行解析 KEY: value；零执行代码）
# 批准链路：T-20261209-003 + ARCH-20261211-001 v1.1.0 §2 M-04/§3-2/§3-3
skill_id: 80_logistics
always_available: false
trigger: damaged_present AND idle_builder_present
score: 70
reason: 受损{damaged_head_type}#{damaged_head} hp={damaged_head_hp} 且 idle_builder={idle_builder_head}
