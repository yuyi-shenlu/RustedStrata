# route.md — 路由声明数据（引擎逐行解析 KEY: value；零执行代码）
# 批准链路：T-20261209-003 + ARCH-20261211-001 v1.1.0 §2（C21b：9+1 skill 均有 route.md）
# 99_fallback 永不由 route.md 产出候选：无 trigger 行；仅作为 LLM 可选的显式降级建议。
# 99_fallback 不进入路由候选；零候选时可作为显式建议。LLM 仍可直接选择任一已知 Skill。
skill_id: 99_fallback
always_available: false
