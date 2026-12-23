# 20_expansion — 扩张建厂
version: 1.1.0 | owner: skill-library | mode_params: profiles/*.md 可覆盖

## 信息时效规则（每次决策必读）
所有 subjects、builder/factory/actor、target_id 和 actionId 都必须取自本轮最新战况摘要与菜单；
不得复用前一轮或历史对局中的单位 ID、目标 ID、菜单 actionId。若目标本轮已消失，基于当前战况
选择仍有效的替代目标；没有有效目标时等待下一轮。发出命令后读取下一轮的当前任务/队列/单位状态，
确认是否产生效果，再决定继续、改目标或重试；HTTP 已接收不等于游戏内效果已确认。

## 1. 触发条件
- 可行动空矿点（actionable_free_spots）≥1 且 credits>EXPAND_MIN(1500)；或
- credits>FORCE_SPEND_LIMIT 且工厂<2、idle_builder≥1（即使 free_spots=0，也可建第2工厂）。
- FORCE_SPEND_LIMIT 按 profile：duel 默认 5000、melee 默认 3500，以本局路由候选理由为准。
- 高余额分支会提高本 Skill 候选优先级，但最终目标和动作仍由 LLM 结合本 Skill 与战况判断。

## 2. 注入指令（分步）
本 Skill 承担经济周期中的“投资/扩容”决策。先读 economy_board 的余额、收入差分、已建工厂并行度、
空矿和 idle builder；结合菜单可用项与威胁选择本周期主投资方向。高余额是需要投入的窗口，不是
继续积累的目标；没有可行动投资时再让位生产/科技/战斗 Skill。不同 builder/actor 上彼此兼容的投资
动作可在同一周期并行发出；同一 builder 仍须等本轮建造回执后再下新建造命令。

步骤 1: 若有可行动 free_spots 且 extractor 未覆盖全部可行动矿点，为每个空闲 builder 评估一个不同、
        可达且安全的点；按 site_selection.md 排序，并可为不同 builder 并行提交互不冲突的 build。
步骤 2: 若 credits>FORCE_SPEND_LIMIT、factory<2 且 idle_builder≥1：
        - **胜方主线**：只要工厂<2 且 credits>=2000 且 idle_builder≥1 → 优先建第 2 座 mechFactory（延续机甲厂主线；不要默认 landFactory）；只有 factory>=2 后才按安全/边缘矿扩张。
        - factory>=2 之后：才优先补 extractor；距己方最近建筑>1300px 或敌炮塔/基地 600px 内的矿点一律不建。
        第二工厂不要求存在空矿；不要因 free_spots=0 退出本 Skill。
步骤 3: 若 factory<2 且扩张暂不可执行（无 idle builder/资金不足/敌情风险），明确让位给
        30_tech_upgrade 或 40_production，不要在本 Skill 里反复重提同一失败建造。
步骤 4: 停止等待回执。同一 builder 的 build 未回执前不要下发第二条指令。
READ: site_selection.md
READ: building_priority.md
READ: build_commitment.md（建造承诺/烂尾续建规则，D-USER-20261211-SKILLUNBLOCK）

禁止：把 builder 派往敌方基地/炮塔 600px 内或远离己方、无法支援的矿点，或对 busy builder 重复 build；builder 场上+队列总数超过 4 时不再补。

### 应对规则（M-13/M-14/M-15 迁入；板只报事实行，"怎么做"在本节）
- 扩张三态应对（credits>强制消费上限时）：
  - **胜方主线**：factory<2 且 credits>=2000 且 idle_builder≥1 → 先建第 2 座 mechFactory；factory>=2 后才补 extractor（避开 [X]/[L]/[BL] 与无掩护中矿/远点）。
    （板标注 [X] 敌情圈 / [L] 折损 / [BL] 黑名单坐标为**事实提示非禁令**：避开与否由
    site_selection.md/no_effect_feedback.md 规则决定；B01-B04 档位 credits≤FSL 不催扩张）。
  - 可行动空矿 =0 且工厂 <2 且 idle_builder ≥1 且 credits>FORCE_SPEND_LIMIT → 建第 2 工厂，
    选基地旁 60~120px 远敌侧（用可验证安全的空地，不虚构金属矿坐标）；此分支由 route.md 单独触发，
    不因 free_spots=0 失去扩张候选。
  - builder 全忙 → 见 B15 条。
- B15 等待/改道（板事实行"build 无进展=N帧(>6000,超限)"为数据源）：build 无进展 ≤6000 帧 →
  等待回执，禁止再下 build(B15)；>6000 帧 → 不再傻等——考虑改道/重建（烂尾处置，A17）。
- 烂尾工厂续建（板事实行"烂尾工厂: id/complete/停滞N帧/续建M次/坐标"）：派 idle_builder 对同坐标
  续建（b_extractorT1 同理）；连续续建 ≥2 次无果引擎判死（见板"死建筑"行）。
- 死建筑处置（板事实行"死建筑: 工厂#id 续建无果"）：放弃该建筑，全力建第二工厂(landFactory，
  基地旁 60~120px 远敌侧)或交 40_production 用 CC train 顶替生产。

## 3. 数据切片
required: ownedUnits{id,type,x,y,hp,maxHp,busy,tasks}, metalSpots, credits, visibleEnemies{x,y}
derived: free_spots[], idle_builders[], enemy_proximity

## 4. 常用工具建议
preferred_tools: [build, move, note, query]
param_constraints: build.action ∈ builder 菜单 buildable；落点距其他建筑>40px、距边界>32px

## 5. 完成退出条件
安全可行动 free_spots 为空且 factory≥2，或无 idle builder，或 credits < EXPAND_MIN。
若 free_spots 为空但 factory<2 且余额高于 FORCE_SPEND_LIMIT，不满足退出条件：继续考虑建第 2 工厂。

## 6. 失败反馈
- build 409（落点冲突）→ free_spots 次优点重选，同参数禁止重试
- 200 受理但 EFFECT_WINDOW_FRAMES 内该点无新 extractor 产生 → no_effect 事实
  登记（板 [BL] 标注）：按 80_logistics/no_effect_feedback.md 四步诊断（建造者忙？
  被打断？路径不可达？）再决定续建/换点——**不做整局无脑拉黑**；换点时矿点规划
  考虑备用点（次优点），诊断确认可修复时允许原点重试
- 连续 3 步无进展 → 让位重算

## 7. 模式参数
duel: BUILD_PRIORITY=landFactory | melee: BUILD_PRIORITY=antiAirTurret/airFactory 四件套（L3）

## G6 选址坐标硬核验（600px 敌建筑禁建）
- 发 `build(extractor)` 前，必须在 step_intent 写出目标坐标与最近已知敌方建筑（敌方 extractor / mechFactory / turret / CC）的距离核验结果。
- 目标点 600px 内出现任何敌方建筑，或已探明敌方战斗单位聚集 → **拒绝选址/不派 builder**；不能把记忆里的坐标或敌方已占的矿点说成“安全矿”。
- G6 67.1s A 把 (2310,710)（P1 矿 #131）误称安全矿；builder #154 68.9s 出发，163.2s 到 (390,1290) 紧邻 P1 塔 #175/矿 #192，196.8s 前死亡。另有 (590,650)/(2630,1390) 反复撞 P1 已有矿/塔。
- 没有兵/塔掩护、距己方建筑过远、收入为负、刚损失 builder → 停止扩张；先护矿/补塔/发展主基地。

## T3 矿升级规则（G8）
- T3 矿升级只有**超频**这一种类型：普通 T3 走 `extractorT3_0`（Upgrade - T3，4000 → `extractorT3`）；继续升级只选超频 `extractorT3_overclocked_0`（Overclock → `extractorT3_overclocked`，约 14100）。
- 超频矿效果：**每秒产出更多，但血量减半**；高风险/前线/无塔无兵保护的矿区不升超频，保持普通 T3 或先补防御；安全矿区才升超频。
- 在 step_intent 写明选择的 actionId/producedType 与风险判断；高风险区不要为了多产而硬升。

## G10 复盘修正（意识层 v1.2，纯规则无代码拦截）
- **在建生产建筑优先完工**：面板“在建/未完工”的厂/矿优先续建；未完工厂不计入建成厂、不得当作已投产。敌已接触（最近可见敌距<600px 或视野内有敌战斗单位）时不得把在建厂/矿的施工 builder 抽去开新矿/建新塔；确需抽走须写明放弃成本与续建者。
- **builder 阵亡纪律**：连续 2 个 builder 阵亡或基地被打时停止 train u_builder，改为保兵/立塔/维修。
- **T3 止损**：T3 只对高安全、满血、非前线矿升；矿掉血或最近可见敌距<500px 立即停止投入（4000 转兵/塔）。

## G11 复盘修正（意识层 v1.3，纯规则无代码拦截）

- **施工唯一归属**：面板“施工builder=#id(kind…)”是事实；无明确施工builder 的在建矿/塔优先派 idle builder 续建，不重复派第二人做同一点“续建”。
- **不让在建烂尾**：在建矿/塔进度长期不动先查施工 builder 是否还在/是否被调走；补员前先核对面板 idle/busy。
- **扩张算产能**：把 builder 数与在建/已建厂矿一起算；只有 1 座 builder 且基地被接触时优先保现有生产。

## G15 复盘修正（意识层 v1.4，纯规则无代码拦截）

- **远点 builder 保命**：距己方最近建筑 >600px 的矿，敌情未知/stale（敌建筑=未知）或该方向无视野时禁止单独派 builder；必须先侦察确认安全，或 1 个 builder + ≥1 战斗单位护送/视野；唯一 builder 不派 >600px 远点（G15 4/4 builder 全灭于 739–968px）。
- **被打的远点矿不升级**：矿掉血/最近可见敌距<500px → 停止投入（G15 A 在“敌后方空虚但无坐标”下把 1400 花在被打的 #312 升 T2）。
- **远点矿先算回收**：>600px 矿需 2 次核验（侦察安全+有兵护航）才派 builder；否则优先基地旁 60–200px 矿。
