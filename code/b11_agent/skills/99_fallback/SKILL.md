# 99_fallback — 显式降级（H2 最小动作集；绝不静默）
version: 1.0.0 | owner: skill-library | mode_params: 无

## 信息时效规则（每次决策必读）
所有 subjects、builder/factory/actor、target_id 和 actionId 都必须取自本轮最新战况摘要与菜单；
不得复用前一轮或历史对局中的单位 ID、目标 ID、菜单 actionId。若目标本轮已消失，基于当前战况
选择仍有效的替代目标；没有有效目标时等待下一轮。发出命令后读取下一轮的当前任务/队列/单位状态，
确认是否产生效果，再决定继续、改目标或重试；HTTP 已接收不等于游戏内效果已确认。

## 1. 触发条件
路由器零候选（score 全 0）；LLM 选择非候选 Skill 只记审计，不强制切换到 fallback

## 2. 注入指令（最小动作集建议；当前战况仍由 LLM 判断）
- 优先考虑: note、query、move（move 仅限"向最近未探明 metalSpots 方向位移一步"）
- 不建议: build / train / upgrade / repair / attack / set_attack_mode / patrol / guard；若战况确有需要由指挥官自行决策

## 3. 数据切片
required: ownedUnits{id,type,x,y}, metalSpots, credits
derived: 最近未探明矿点方向
READ: stop_rules.md（STOP 使用规则：只用于明确需要停的场合，不得作为空转占位；
D-USER-20261211-SKILLUNBLOCK——.py 兜底 STOP 仅在后端死亡/不可用且不打断施工时发出）

## 4. 常用工具建议
preferred_tools: [note, query, move]

## 5. 完成退出条件
下一周期路由器出现非零候选 → 立即退出 fallback

## 6. 失败反馈（显式记录三处，绝不静默）
1. envelope skill="99_fallback"
2. evidence 行 routerNoMatch=true
3. telemetry routerNoMatchCount 累计
熔断: 连续 8 周期（≈10s 墙钟）零候选 → audit 记 router_starved，候选条件放宽一档
（ENGAGE_RANGE×1.5、EXPAND_MIN×0.5）重算一次；仍为空保持 fallback 但 telemetry 高亮。
归因审计: 漏发 select_skill 时由动作与候选推断 Skill 并继续执行；选择非候选 Skill 或
动作超出 preferred_tools 时记录审计，但不丢弃受支持的动作。

## 7. 模式参数
无（降级策略模式无关）。阈值参数: 无可调阈值——降级动作集来自 §7.3 设计 + §6.1 协议约束，
零候选出现率预期 ≤5% 为 H2 首局取证口径（非 L3 策略阈值）。
