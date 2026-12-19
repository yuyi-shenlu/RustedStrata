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
        - 仍有安全可行动空矿 → 优先补 extractor，完成地图可用经济点覆盖；
        - 没有安全可行动空矿 → 选择基地旁 60~120px 的安全空地建第 2 landFactory。
        第二工厂不要求存在空矿；不要因 free_spots=0 退出本 Skill。
步骤 3: 若 factory<2 且扩张暂不可执行（无 idle builder/资金不足/敌情风险），明确让位给
        30_tech_upgrade 或 40_production，不要在本 Skill 里反复重提同一失败建造。
步骤 4: 停止等待回执。同一 builder 的 build 未回执前不要下发第二条指令。
READ: site_selection.md
READ: building_priority.md
READ: build_commitment.md（建造承诺/烂尾续建规则，D-USER-20261211-SKILLUNBLOCK）

禁止：把 builder 派往敌方 400px 内建造；对 busy builder 重复 build。

### 应对规则（M-13/M-14/M-15 迁入；板只报事实行，"怎么做"在本节）
- 扩张三态应对（credits>强制消费上限时）：
  - 可行动空矿 ≥1 且 idle_builder ≥1 → build extractor 或第 2 工厂(landFactory)——优先选可行动点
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
