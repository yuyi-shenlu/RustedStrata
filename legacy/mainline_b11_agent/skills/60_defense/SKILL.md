# 60_defense — 防御（含 E3 引火塔 duel 条件出口 / melee 生存塔）
version: 1.2.0 | owner: skill-library | mode_params: profiles/*.md 可覆盖
（1.1.0 变更依据：ARCH-20261210-005 v1.0.0 §5-④；duel 引火塔条件分支 + RC-2 多数量对拼限定）
（1.2.0 变更依据：B11-M0‴⁵ 败因归因 L3——新增步骤 3a 矿机护塔条款、3b 建塔触发口径放宽；
  L3 证据：run10 建 8 座建筑只活 1 座矿机、我方塔存量全程 0、终局 combat=0）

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
   **3a 矿机护塔条款（1.2.0 新增，L3 败因归因，优先级高于补经济）**：
   我方 extractor（矿机）存量 ≥1 且敌方单位/建筑出现在己方矿点 600px 内
   ∧ 塔存量 <5 ∧ credits ≥ 炮塔菜单价 ∧ 存在 idle builder → **本周期在受威胁矿机旁建塔**。
   理由（L3）：run10 建了 8 次建筑却只活下 1 座矿机，敌方全程 0 塔、我方塔存量全程 0；
   矿机被反复摧毁 → 反复补矿机 → 始终不产兵防守 → 终局 extractorT1×1 + combat=0。
   **矿机是被摧毁时，先护塔再补矿机**（补矿机归 20_expansion；护塔归本 Skill）。
   **3b 触发口径放宽（1.2.0，L3）**：下方 E3 引火塔分支的 `frontline_contact` 是 busy 口径量
   （本文件自承 idle 口径下对拼期几乎不可观测），因此**不要因为看不到 frontline_contact 就
   不建塔**：敌情可见（visibleEnemies 非空）且有 idle builder 且 credits ≥ 炮塔菜单价
   且塔存量 <5 → 在己方建筑/矿点旁建 1 座塔。人类 duel 塔中位 2 座（L3），塔存量 0 是反常态。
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
