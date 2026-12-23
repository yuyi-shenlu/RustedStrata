# 60_defense — 防御（含 E3 引火塔 duel 条件出口 / melee 生存塔）
version: 1.1.0 | owner: skill-library | mode_params: profiles/*.md 可覆盖
（1.1.0 变更依据：ARCH-20261210-005 v1.0.0 §5-④；duel 引火塔条件分支 + RC-2 多数量对拼限定）

## 信息时效规则（每次决策必读）
所有 subjects、builder/factory/actor、target_id 和 actionId 都必须取自本轮最新战况摘要与菜单；
不得复用前一轮或历史对局中的单位 ID、目标 ID、菜单 actionId。若目标本轮已消失，基于当前战况
选择仍有效的替代目标；没有有效目标时等待下一轮。发出命令后读取下一轮的当前任务/队列/单位状态，
确认是否产生效果，再决定继续、改目标或重试；HTTP 已接收不等于游戏内效果已确认。

## 1. 触发条件
敌方单位距任一己方建筑 < DEFENSE_RADIUS(300)
子条件: 己方战斗单位 hp < 0.15×max → retreat 子文档接管（撤向基地、停接战）
与 70 互斥（同一 actor）；炮塔建造借 20 的 build 工具子集
对拼引火塔（E3 duel 条件出口；REV-D2 已激活 ARCH-20261211-001 §6-2）：前线接触
（frontline_contact：任一可见敌距任一己方战斗单位——含 busy attack_move 压进中——< ENGAGE_RANGE）
且 idle_builder≥1 且塔存量<5（route 层候选分支 62；credits ≥ b_c_turret_t1 价(500) 为执行门）——见步骤 3

## 2. 注入指令（分步）
步骤 1: 判定威胁: 敌距最近建筑的距离与敌类型。
步骤 2: idle 战斗单位 → guard(路口/受威胁建筑旁) 或 set_attack_mode(defensive) 驻守。
步骤 3: 敌持续压迫且 credits 允许 → build(炮塔) 于路口（见 turret_siting.md）。
   **E3 duel 引火塔分支（条件性，三源一致：回放胜负分层 L3 + 新人指引 L0 + 技术流教材 L0）**：
   与敌对拼期（frontline_contact：敌距任一己方战斗单位含 busy < ENGAGE_RANGE——人类 duel 接战
   主要由 busy 的 attack_move 压进发生，idle 口径下对拼期几乎不可观测[L3]）∧ idle builder≥1 ∧
   credits≥500 ∧ 塔存量<5 → 在前线己方
   小坦前方下 1-2 座引火塔抗伤害（"这个很重要必须学会"——玩家指引 L0；塔事件 34-39% 压敌向
   半场 L3；教材"适用于开局抢矿和防御狭窄地带，并非在家龟壳防守"L0）。**多数量对拼场景适用
   （RC-2 L0 限定：新人指导明文"引火塔只能多数量对拼用，少数量都是用集火"）——少数量对拼以
   集火为主，不依赖引火塔**。劣势期锁矿变体（撤至资源后方建塔覆盖争夺点）见 turret_siting.md。
   **禁塔海**：人类 duel 塔中位 2 座（p90=7）；≥11 座胜率 44%<基线 48%=龟缩败者画像[L3]；
   塔存量 ≥5 → 不再建新塔（转 E8/E2/E4）。存量护栏是文本引导非拦截。
   **melee 生存塔分支**：多方向威胁下持续建塔是生存投资（幸存率随塔频率 51%→79% 单调[L3]），
   antiAirTurret 优先（BUILD_PRIORITY 既有）；存量护栏远宽于 duel（定标待 melee 任务）。
步骤 4: 战斗单位 hp<0.15×max → 执行 retreat.md（move 撤向基地方向一步，停止接战指令）。
READ: retreat.md
READ: turret_siting.md
READ: _shared/tech_article_extracts.md（教材塔流素材，L0+PENDING-VERIFY 条目不得直接编入本节正式规则）

禁止：对 hp<0.15×max 的单位下发 attack/attack_move（先 retreat）；guard/patrol 的 subjects 不得含建筑/builder。

### PENDING-VERIFY 素材节（验证门：以下候选条目均为 L0 且版本可能过期，需 L3 回放/引擎菜单
验证后方可编入上方正式规则；未验证条目禁止作为决策依据，素材全文见 _shared/tech_article_extracts.md）
- 二级机枪塔卡射程（"二级机枪塔比一级塔范围远一点，是对线必须知道的知识"）→ 验证判据：引擎菜单
  机枪炮塔 T2 升级条目费用/范围差取证（部署局步骤 5 登记）
- 锁矿（劣势撤至资源后方建塔覆盖争夺资源点）→ 与选址 L0 假设族一致，OP-F3 落点取证覆盖
- 诱饵炮塔/火炮对轰拉扯 → 微操级纯 L0，首期只登记不编码
- 塔型克制（火焰塔群伤克坦克群但射程短、远炮塔后排/地理隔绝用）→ 引擎塔类型菜单价差取证后可编码

## 3. 数据切片
required: ownedUnits{id,type,x,y,hp,maxHp,busy,tasks}, visibleEnemies{id,type,x,y,hp}
derived: enemy_proximity（敌距建筑/战斗单位距离表）、damaged combat units、free_spots（炮塔选址）、
塔存量（owned turret 类计数）、idle_builders、出口事实行（出口事实[防御]：idle_builder/塔存量/credits，纯数据）

## 4. 常用工具建议
preferred_tools: [build, move, attack_move, stop, set_attack_mode, guard, note, query]
param_constraints: set_attack_mode.stance ∈ {defensive, aggressive, hold}；build.action ∈ 菜单 buildable

## 5. 完成退出条件
敌方离开 DEFENSE_RADIUS（敌消失即清除，无每轮重复文本），或 threat 全部接战/被处理

## 6. 失败反馈
- guard/move 404 → 单位入冷却 30s（11250 帧），改 set_attack_mode(defensive) 替代
- 同一 actor 连续 3 步位移 <CIRCLE_RADIUS(70px) 且 tasks 为空 → 停止重复指令，让位重算（OP5 防线）
- retreat 后 HP 恢复 >0.5×max → 退出 retreat，交回 70/60 常规

## 7. 模式参数
duel: ENGAGE 相关同默认；引火塔=条件性出口（对拼期 1-2 座/次，存量护栏 5）
| melee: 多方向威胁，DEFENSE_RADIUS 经 profile 复核（L3）；生存塔=主出口强化
（幸存率随塔频率单调 51→79%），存量护栏宽于 duel、待 melee 任务定标（ARCH §4.5）

## 引擎机制要点（mechanics_table v1.0.1，mechanics-table/1）
- 敌方空军识别：`movement_type == "AIR"`（表内示例 `c_helicopter`、`heavyInterceptor`）。
- 我方对空能力：单位 `can_attack_air == true`（表内示例 `scout`、`c_antiAirTurret`、
  `c_helicopter`、`heavyInterceptor`；该字段覆盖 112/132，仅 42 单位 true）。
- pedia-only 20 单位全字段 null（如 `heavyTank`、`builder`、`landFactory`、`commandCenter`）：
  属于未知，不得据此断言“无敌方 AA/无对空能力”。
- 路由机制分支 `mech_defense_air_branch` 仅在数据开关 `_MECH_ROUTE_MODE: active`、
  敌方 AIR 数 ≥ `_MECH_AA_MIN_ENEMY_AIR`(1)、我方无 `can_attack_air==true` 单位、
  且己方机制覆盖率 ≥ `_MECH_MIN_OWN_COVERAGE`(0.5) 时追加 60_defense 候选；默认 off。
- 本段仅为机制数据提示，不改变上方触发条件与执行步骤；未知单位按既有规则处理。

## 防御退出/交接（G3 复盘，意图规则）
- 清掉一波敌人，或敌人退出己方建筑 600px 且己方有 ≥4–6 个战斗单位 → 不要继续停在 60_defense；交回 70_combat_attack 做小规模推进/抓 builder/拆矿；若敌方兵力/科技明显占优，只做 1–3 台小股骚扰，不 all-in。
- 建塔默认由 A 负责；B 默认不 build，仅 90_emergency 基地/CC<50% 且存在完全空闲 builder（tasks/waypoints 空、共享回执无 A build pending）时应急建 1 座塔，不能抢 A 的在建 builder。
- 4 座关键对地塔在 G3 证明能续命（3 座活到终局、CC 撑到 374s），但不要超过 4 座或反复换塔位；防空塔只在确认敌空军后建。

## B 紧急建塔必须实际发 build（G5 复盘）
- A 负责常规 2–4 座关键对地塔/防空塔并必须实际发 build；B 默认不建矿/不建厂，仅 90_emergency 且敌距己方建筑<300px/基地建筑<50% 时，可用完全空闲 builder 应急建 1 座塔。
- B 必须在同一周期实际发出 `build` 工具调用（真实 actionId、builder、x、y）；**只写 step_intent 不叫建塔**。G5 231.9s B 文本说建塔但 tool_calls 无 build，首塔拖到 254.4s；没有完全空闲 builder 就用战斗单位顶住/等下一轮，不要假称已建。

## 防守兑现与防空按需（G7）
- 60/90 是止血手段不是默认姿态：连续≥2周期，或敌主力被清/退出600px且己方建筑>50% → 下一周期必须重新判“窗口”；无即时危险就转 `70_combat_attack/50_recon` 打敌生产端，不能长期纯守。
- 防空按需（口径统一）：无空军证据不提前造专用防空（防空塔只对空；mechMissile 只对空、不当作对地主战）；看到敌 airFactory/空军或新空军兵种 → 按面板/切片重估补对空；2座AA T2 + 4–6台mechMissile 只是历史参考线，不是必达也不是封顶；无新敌情不无限堆。
- 敌若单维空军且我方有 AA+一队地面进攻兵，防守顶住后必须立刻反打敌 airFactory/T2-T3矿/builder，把防守转成胜势。

## G8 四漏洞修正（意识层 v1.1，纯规则无代码拦截）
1. **未知≠无**：未见敌方基地/矿/厂/兵 = 未知，不是 0/没有；禁止写“敌无矿/敌无厂/敌仅1矿”，除非面板/切片给出可见或最近 seen 坐标证据；无证据就写 `敌建筑=未知` 并先派 scout/attack_move 侦察。
2. **窗口强制重判**：`60_defense/90_emergency` 连续≥2周期，或最近可见敌距>600px 且己方建筑>50% → 本周期必须重判窗口；若仍写关/未知，必须写出具体阻塞事实与下一步侦察/出兵动作；禁止无依据连续写关/未知；窗口开时持兵线程必须选 70/50 并实际打敌生产/矿/builder。
3. **builder_total 口径与 B 限制**：builder_total 必须含在场完成+在场未完成+队列中，idle/busy 以意识面板/切片为准；`idle>0` 或 `total≥4` 禁止 train u_builder；B 默认不建任何建筑，紧急建塔仅在可见敌人已进入己方建筑 300px 内/建筑正被攻击且 HP<50%、面板有真正 idle 且不在 busy/共享回执 A 施工中的 builder 时才可建 1 座，必须实际发 build tool_call；B 永不选 A 施工/回执 pending 的 builder，不确定就不选、换人或等 A。
4. **侦察与收尾**：首个 scout 必须先到敌基地/工厂区，至少看到 1 个敌生产/科技建筑后才可转矿；打矿/建筑必须记录 HP，未摧毁且自身安全就继续打/留视野补刀；被迫撤离要在 step_intent 写明并安排补刀；禁止用 mechGun 等地面战斗单位追满血敌 scout；己方 scout hp<30% 或追 10–15s 无击杀停止/撤离。

## G10 复盘修正（意识层 v1.2，纯规则无代码拦截）
- **炮塔只认事实**：面板“炮塔明细”显示 built%（complete）与开火（tasks attack）；在建塔不得当作已就位，已下发 build≠已建成。
- **敌主力压家时的目标**：不要把全部攻击只打在敌战斗单位上；可见敌人里优先打落单 builder/矿/落单建筑（或绕后逼其回防/断其经济）；单机 1vN 写清退出条件，不添油。
- **未完工生产建筑优先完工**：敌已接触时不得抽走在建厂/矿的施工 builder 去建新塔；确需中断写清放弃成本与续建者。
- **builder 阵亡纪律**：连续 2 个 builder 阵亡或基地被打时停止 train u_builder，改为保兵/立塔/维修。

## G11 复盘修正（意识层 v1.3，纯规则无代码拦截）

- **防守不抽施工 builder**：在建矿/厂/塔的施工 builder 不抽去建新塔；确需中断写明放弃成本与续建者；无明确施工builder 的在建塔优先用 idle builder 续建（不是重复下 build）。
- **builder 阵亡即停补**：连续 2 个 builder 阵亡或基地被打时停 train u_builder，改保兵/塔/维修。
- **塔升级也看队列**：炮塔明细含 built%/HP/queue progress%，在建塔不当作已开火；升级前先算是否会停火力。

## G15 复盘修正（意识层 v1.4，纯规则无代码拦截）

- **build 塔后下一周期必须核对落地**：看面板/切片是否出现该塔（建成或在建）；未出现且 builder 存活立即补发；builder 已死换存活 builder 或写明无法建（G15 唯一建塔命令 f=14170 builder#130 未落地，全程 0 塔）。
- **文本与 tool_calls 一致**：写“补塔”必须真的发 `build`（G15 B f=15749 文本“CC补塔”实际发 `train u_builder`）。
- **CC 危急（hp<20% 或敌距<300px）**：禁止 `train u_builder`；优先真实 `build` 塔/产兵/集火；若敌主力全压我家=敌后方空，同时派 1–2 机动单位或 scout 北向偷矿（纯文本，不强制）。
