# 动作硬边界（唯一出处 — 所有 Skill 不得突破；规则 §5）
# skills_data_revision: d3-20261216（ARCH-20261216-LLM-SKILL-IMPROVEMENT v1.2.0 §4.2 b）
# 边界证据：SDK 0.2.0 PROTOCOL.md 行 26/40/80；tools.py FORBIDDEN_TOOLS；strategy.py translate_tool_call。

## 原生可用（7 种 native kind + actions 路由 2 类）
- commands 路由 7 种 kind: move / attack_move / attack / stop / set_attack_mode / build / repair
- actions 路由 2 类语义: produce（queueUnit 菜单项）/ upgrade（displayType=upgrade 或含 upgrade 的菜单 actionId）
- build 仅消费 placeBuilding/buildType/commandRoute=build 菜单项；train/upgrade 仅消费对应菜单 actions=[...]（supported=true）
- upgrade/produce 的协议参数与校验见 strategy.py；不新增 kind、不伪造原生命令。

## 结构性不可达（永远不要尝试，无工具，SDK 0.2.0 无对应 kind）
- reclaim（回收）— 需要腾产能时改派 builder 建新目标或放弃该单位
- load_into / load_up（运输装载/卸载）— 不要尝试运输调度；SDK 0.2.0 无 loadInto/loadUp kind
- rally（集结点）— 工具已移除，setRally 通道实测必被拒绝；进攻节奏用 attack_move/move 时机控制
- 以上四项在 tools.py FORBIDDEN_TOOLS 中，工具集不暴露；任何 Skill 不得尝试绕过。

## 不可调用（无工具 / 无翻译 / 无 kind，不要尝试）
- follow — 无工具、无翻译器、SDK 0.2.0 无 follow kind
- setPassiveTarget — 无工具、无翻译器、SDK 0.2.0 无 setPassiveTarget kind
- touchTarget — 无工具、无翻译器、SDK 0.2.0 无 touchTarget kind
- 自定义 [action_NAME] 的 displayType=action — 菜单原样进入 observe，但无通用执行工具；
  不假设 /v1/actions 支持，禁止臆造 actionId 调用
- 自定义 [action_NAME] 的 displayType=building — 仅 placeBuilding 经 build 工具支持；
  非 placeBuilding 的 building action 不可调用
- 自定义 [action_NAME] 的 displayType=infoOnly / infoOnlyNoBox — 仅信息展示，无执行工具
- displayType=rally — 同 rally，结构性不可达/禁止

## 近似动作（知道局限再用；非原生、消耗命令、语义不等价）
- patrol → 两段 attack_move（去程 replace + 回程 append，loops 1-3）；非原生 patrol 路径点；
  路上自动交战，适合侦察拉扯，不适合隐匿行军
- guard → attack_move 到点(append) + set_attack_mode defensive（原生 guardArea）；非原生 guard 路径点；
  消耗两次命令，语义部分等价；适合防守路口/护-builder

## 触发器 / 路径点子字段 / 逻辑表达式（mod INI 引擎侧能力，非 SDK 运行时接口）
- autoTriggerOnEvent / autoTrigger / whenBuilding_triggerAction / addWaypoint_triggerActionIfFailed /
  addWaypoint_triggerActionIfMatched / alsoTriggerAction / alsoQueueAction / onShoot_triggerActions /
  takeResources_triggerActionIfAnyCollected / takeResources_triggerActionIfNoneCollected：
  均为 mod INI 引擎侧触发器，Agent 不能注册或直接触发；只能观察结果。
- addWaypoint_* 子字段（addWaypoint_unitType / addWaypoint_prepend / addWaypoint_maxTime /
  addWaypoint_target_nearestUnit_* / addWaypoint_position_offsetFromSelf / randomOffsetFromSelf /
  addWaypoint_target_randomUnit_* 等）：LLM 工具仅支持 point / subjects / targetId / queuePolicy，
  无法表达这些过滤/偏移/超时字段；不要臆造参数。
- 逻辑表达式 self.hasActiveWaypoint(type=...) / eventSource / thisActionTarget / activeWaypointTarget /
  lastDamagedBy 等：mod INI 逻辑查询，运行时不可脚本化；observe 只回传 tasks/waypoints 结果。

## [ai] 参数（禁止复用）
- [ai] 节（useAsBuilder / useAsTransport / useAsAttacker / useAsHarvester / disableUse /
  ai_upgradePriority / buildPriority / noneInBaseExtraPriority / recommendedInEachBaseNum /
  recommendedInEachBasePriorityIfUnmet / upgradedFrom / maxGlobal / maxEachBase /
  notPassivelyTargetedByOtherUnits / lowPriorityTargetForOtherUnits 等）是内置 AI 的单位元数据，
  不是玩家/Agent 运行时命令；禁止作为策略老师或复用其决策逻辑（BRANCH.md §7、RULE_LAYER_REFERENCE §3）。

## 同轮指令执行语义（LLM 决策必须考虑）
- 普通 commands 使用 queuePolicy=replace；同一个单位同一轮若收到多个 move/attack/stop/build/repair 等互斥命令，Agent 会逐条提交，后提交的 replace 会替换先前命令。每个单位本轮只发一个最终命令；如需改令，直接发最终目标，不要先发临时命令再覆盖。
- 不同单位是独立 actor，可以在同一轮并行发出各自命令；无全局动作数量上限。subjects 列表只合并执行同一种命令、同一目的地/目标的一组单位。
- 已在执行 build/repair/移动的单位，先看本轮 tasks/waypoints 与回执。只有明确需要中断（新威胁、更高优先级目标、已确认 no_effect）时，才给该单位发替换命令；否则不要每轮改派。
- train/upgrade 通过 actions actorId 提交，按对应 Skill 与实时菜单判断队列状态；同轮可对不同工厂并行，不要让同一工厂的冲突操作互相取消。

## 协议规则
- build: actionId 必须来自该 builder 菜单 buildable=[...]，必须给 x,y（离其他建筑>40px、离边界>32px、Extractor 距矿点<30px）
- train/upgrade: actionId 必须来自对应菜单 actions=[...]（supported=true）；unavailable 禁止选
- repair: target_id 必须是真实受损（hp<0.9×max）的我方目标；repair 目标域由 skills/_shared/unit_classes.md 的
  _REPAIRABLE_TYPES（legacy 默认）与可选 _REPAIRABLE_TYPES_EXTENDED（默认不启用）数据决定
- set_attack_mode stance: aggressive=追击 / defensive=驻守(guardArea) / hold=停火(holdFire)
- subjects 必须是 ownedUnits 真实存在的 id；坐标整数或两位小数
- b_* 建造命令走 commands/build 路由（由代理翻译，LLM 只发 build 工具）
