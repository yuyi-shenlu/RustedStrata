# 10_opening_economy — 开局序列（兜底）
> 陆图开局高权重默认优先 `15_land_winner_opening`（神鹿陆图胜方意图流）；本 skill 仅在未选新 skill 或明确需要传统开局时作为兜底。陆图首厂默认 `b_mechFactory`（不是 landFactory），详见 15_land_winner_opening。
version: 1.0.0 | owner: skill-library | mode_params: profiles/*.md 可覆盖

## 信息时效规则（每次决策必读）
所有 subjects、builder/factory/actor、target_id 和 actionId 都必须取自本轮最新战况摘要与菜单；
不得复用前一轮或历史对局中的单位 ID、目标 ID、菜单 actionId。若目标本轮已消失，基于当前战况
选择仍有效的替代目标；没有有效目标时等待下一轮。发出命令后读取下一轮的当前任务/队列/单位状态，
确认是否产生效果，再决定继续、改目标或重试；HTTP 已接收不等于游戏内效果已确认。

## 1. 触发条件（observe 判定式，路由器可机械求值）
进度(frame/225000) < 0.05 或 extractors < 2 或 factories < 1
（且无 P0-P4 触发：90/60/70/80 优先）

## 2. 注入指令（分步，每周期一小步、读回执再走下一步）
步骤 1: 若 extractor < 2 且有 idle builder → build(b_extractorT1, 最近未占矿点, x,y)。
步骤 2: 若 factory < 1 且有 idle builder → 陆图默认 build(b_mechFactory, 基地旁 60~120px, x,y)（机甲厂，胜方主线；不要默认 b_landFactory）；并立刻准备连续产 mechGun。
步骤 3: 若 commandCenter idle 且 builder < 3 → train(u_builder)。
步骤 4: 停止。等待回执（ledger.last_receipts），上一步 build 未完成前不要对同一 builder 重复 build。
READ: build_order.md（开局序列模板，首局参考）
READ: exit_conditions.md

禁止：对 busy>0 的 builder 重复 build；跳步一口气发多建造（每周期 ≤1 主决策）。

## 3. 数据切片
required: ownedUnits{id,type,x,y,hp,maxHp,busy(tasks)}, metalSpots, credits, menus
derived: free_spots[], idle_builders[], extractors/factories 计数
字段语义见 _shared/observe_fields.md。

## 4. 常用工具建议
preferred_tools: [build, train, move, note, query]
param_constraints: build.action ∈ builder 菜单 buildable；build.x,y ∈ free_spots±30px（矿）或基地旁（工厂）

## 5. 完成退出条件
extractors ≥ 2 且 factories ≥ 1 且进度 > 5% → 让位给 20/40/80

## 6. 失败反馈
- build 400/409（资金不足/落点冲突）→ 换 free_spots 次优点或等下周期，不重试同参数
- train 404 → 菜单 unavailable，改 train 其他菜单内 actionId
- 连续 3 步无进展 → 本 Skill 让位，路由器重算

## 7. 模式参数
duel: 无差异 | melee: BUILD_PRIORITY=antiAirTurret（首建筑可为防空塔，见 building_priority.md）
