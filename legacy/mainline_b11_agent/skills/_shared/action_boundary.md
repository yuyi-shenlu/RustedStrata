# 动作硬边界（唯一出处 — 所有 Skill 不得突破；规则 §5）

## 结构性不可达（永远不要尝试，无工具，SDK 不支持）
- reclaim（回收）— 需要腾产能时改派 builder 建新目标或放弃该单位
- load_into / load_up（运输装载/卸载）— 不要尝试运输调度
- rally（集结点）— 工具已移除，setRally 通道实测必被拒绝；进攻节奏用 attack_move/move 时机控制

## 近似动作（知道局限再用）
- patrol → 两段 attack_move（去程 replace + 回程 append）；路上自动交战，适合侦察拉扯，不适合隐匿行军
- guard → attack_move 到点(append) + set_attack_mode defensive（原生 guardArea）；适合防守路口/护-builder

## 同轮指令执行语义（LLM 决策必须考虑）
- 普通 commands 使用 queuePolicy=replace；同一个单位同一轮若收到多个 move/attack/stop/build/repair 等互斥命令，Agent 会逐条提交，后提交的 replace 会替换先前命令。每个单位本轮只发一个最终命令；如需改令，直接发最终目标，不要先发临时命令再覆盖。
- 不同单位是独立 actor，可以在同一轮并行发出各自命令；无全局动作数量上限。subjects 列表只合并执行同一种命令、同一目的地/目标的一组单位。
- 已在执行 build/repair/移动的单位，先看本轮 tasks/waypoints 与回执。只有明确需要中断（新威胁、更高优先级目标、已确认 no_effect）时，才给该单位发替换命令；否则不要每轮改派。
- train/upgrade 通过 actions actorId 提交，按对应 Skill 与实时菜单判断队列状态；同轮可对不同工厂并行，不要让同一工厂的冲突操作互相取消。

## 原生可用（7 种 native kind）
move / attack_move / attack / stop / set_attack_mode / build / repair（+ actions 路由 produce/upgrade）

## 协议规则
- build: actionId 必须来自该 builder 菜单 buildable=[...]，必须给 x,y（离其他建筑>40px、离边界>32px、Extractor 距矿点<30px）
- buildable=[...] 里的建筑项是合法建造目标：菜单把建筑项标成 supported=false 只表示它不走
  actions 提交路径，建筑仍走 build 工具（commands/build + buildType）下发
- unsupported=[...] 只标注 actions 路由未验证的动作（括号内是 supportReason）；它不禁止选择，
  引擎会返回具体回执，按回执调整即可
- train/upgrade: actionId 必须来自对应菜单 actions=[...]（supported=true）；unavailable 禁止选
- repair: target_id 必须是真实受损（hp<0.9×max）的我方目标
- set_attack_mode stance: aggressive=追击 / defensive=驻守(guardArea) / hold=停火(holdFire)
- subjects 必须是 ownedUnits 真实存在的 id；坐标整数或两位小数
- b_* 建造命令走 commands/build 路由（由代理翻译，LLM 只发 build 工具）
