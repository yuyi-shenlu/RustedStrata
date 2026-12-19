# 20_expansion — 扩张建厂
version: 1.3.0 | owner: skill-library | mode_params: profiles/*.md 可覆盖
（1.2.0 变更依据：B11-M0″ 败因归因 L3——工厂底座门；人类 L3：duel 工厂收敛 2-3 座后转
E2 产兵/E3 引火塔/E4 矿机升级，"agent 停手"才是胜负差异；本项目 L3 反证局
15 矿机/1 工厂/0 兵 → f=31200 基地被全歼）
（1.3.0 变更依据：B11-M0‴⁵ 败因归因 L3——上限门加矿机存量条件（矿机被摧毁必须补）；
  新增步骤 3a builder 让位纪律、步骤 3b 防守优先；L3 证据：run10 建 8 座建筑只活
  commandCenter×1 + extractorT1×1、combat=0；run9 f=45000 builder 全灭 → f=48000 全灭）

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
        **排除门（1.2.0，L3）**：带 [BL] 标注的落点**本周期不得再次选中**（先按
        80_logistics/no_effect_feedback.md 四步诊断；诊断为"建造者忙/在途"时等待回执或改派
        备用点，不要对同一坐标重复下发 build——B1-M0″ 局 29 次 build 里 9 个坐标各重复一次）。
        **上限门（1.3.0 修订，L3）**：我方工厂数 ≥2 **且矿机存量 ≥2** 时**不再新建 extractor**
        （人类 L3：duel 工厂收敛 2-3 座后转向 E2 产兵/E3 引火塔/E4 矿机升级，"agent 停手"才是
        胜负差异；矿机升级 E4 才是底座建成后的经济出口，不是继续铺矿）。工厂≥2 且矿机底座已成立
        时，本 Skill 应走步骤 3 让位 40_production 连续产兵。
        **例外（1.3.0，L3 败因归因）**：工厂≥2 但**矿机存量 <2**（矿机被敌方摧毁）时，补矿机
        是紧急经济动作，**本 Skill 必须补矿机**（route.md 62 档）。run10 证据（L3）：开了 8 次
        建筑，终局只剩 commandCenter×1 + extractorT1×1；矿机被反复摧毁，而旧门「工厂≥2 不再
        铺矿」让它永远补不上 → 收入腰斩 → 无兵可产 → 全灭。
步骤 2: 若 credits>FORCE_SPEND_LIMIT、factory<2 且 idle_builder≥1：
        - **矿机底座已起步（我方 extractor 存量≥2）→ 优先建第 2 座 landFactory**，不是继续补
          extractor。落点取基地旁 60~120px 的安全空地、远敌侧（用可验证安全的空地，不虚构金属矿
          坐标）。理由（L3）：人类 duel 开局模板是 builder→extractor→builder→extractor→
          landFactory→产兵，且工厂数收敛 2-3 座；工厂数=产能上限，1 座工厂 ⇒ 产兵速率=1。
        - 矿机底座未起步（extractor 存量<2，开局）→ 先补 extractor。
        - 第二工厂不要求存在空矿；不要因 free_spots=0 退出本 Skill。
        - 同一周期只下发一座工厂的建造指令（等回执后再决定是否建下一座）。
步骤 3: 若 factory<2 且扩张暂不可执行（无 idle builder/资金不足/敌情风险），明确让位给
        30_tech_upgrade 或 40_production，不要在本 Skill 里反复重提同一失败建造。
步骤 3a（1.3.0，L3 让位纪律）：**builder 存量 <3 时，本 Skill 的建造让位 40_production 补员**
        （补员优先于再开一座矿机或工厂）。builder 存量口径 = 战况摘要
        `owned_count=… by_type=[builder:N]` 的 N。理由（L3）：builder 是建造与补兵的共同前提，
        run9 局 f=45000 builder 全灭后同时失去建造与补兵能力，f=48000 全灭。
步骤 3b（1.3.0，L3 防守优先）：**敌方活动范围逼近己方矿机时，先让位 60_defense 建塔护住
        现有矿机，再回来补矿机**。理由（L3）：run10 矿机被反复摧毁（建 8 座只活 1 座），
        在无塔、无战斗单位守卫的情况下补矿机 = 继续送死。
步骤 4: 停止等待回执。同一 builder 的 build 未回执前不要下发第二条指令。
READ: site_selection.md
READ: building_priority.md
READ: build_commitment.md（建造承诺/烂尾续建规则，D-USER-20261211-SKILLUNBLOCK）

禁止：把 builder 派往敌方 400px 内建造；对 busy builder 重复 build。

### 应对规则（M-13/M-14/M-15 迁入；板只报事实行，"怎么做"在本节）
- 扩张三态应对（credits>强制消费上限时）：
  - 可行动空矿 ≥1 且 idle_builder ≥1 → **矿机底座（我方 extractor 存量）<2 时** build extractor；
    底座已起步（extractor 存量≥2）且工厂<2 → build 第 2 工厂(landFactory)（工厂数=产能上限）；
    工厂≥2 **且 extractor 存量≥2** → 本 Skill 本周期**不产出建造指令**，让位 40_production 连续产兵；
    **工厂≥2 但 extractor 存量<2（矿机被摧毁）→ 仍要 build extractor 补底座**（1.3.0 修订，L3）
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
安全可行动 free_spots 为空且 factory≥2 **且矿机存量≥2**，或无 idle builder，或 credits < EXPAND_MIN。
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
