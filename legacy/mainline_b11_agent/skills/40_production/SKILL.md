# 40_production — 军备生产（囤钱解药 + E2 贵价流水）
version: 1.5.0 | owner: skill-library | mode_params: profiles/*.md 可覆盖
（1.1.0 变更依据：ARCH-20261210-005 v1.0.0 §5-②；新增步骤 2a 贵价流水出口 E2）
（1.4.0 变更依据：B11-M0″ 败因归因 L3——删除"先补安全空矿、空矿用尽才建第 2 工厂"的自锁句；
  新增"工厂空闲且 credits 充足 → 每周期必须产兵"硬规则；L3 反证局 0 兵 → f=31200 全歼）
（1.5.0 变更依据：B11-M0‴/‴⁵ 败因归因 L3——新增步骤 3b builder 存量下限、步骤 3c 塔存量下限、
  §2 让位纪律；L3 证据：run9 f=45000 builder 全灭 → f=47700 CC 丢失 → f=48000 全灭
  （对手 builder 21 个 vs 我方全程 2 个）；run10 开局后 8 次 build 只活 1 座矿机、
  塔存量全程 0、credits 峰值 17239 却只产兵 5 次、终局 combat=0）

## 信息时效规则（每次决策必读）
所有 subjects、builder/factory/actor、target_id 和 actionId 都必须取自本轮最新战况摘要与菜单；
不得复用前一轮或历史对局中的单位 ID、目标 ID、菜单 actionId。若目标本轮已消失，基于当前战况
选择仍有效的替代目标；没有有效目标时等待下一轮。发出命令后读取下一轮的当前任务/队列/单位状态，
确认是否产生效果，再决定继续、改目标或重试；HTTP 已接收不等于游戏内效果已确认。

## 1. 触发条件
factory idle（busy=0）且 credits > PRODUCE_MIN(300)
credits > FORCE_SPEND_LIMIT 时 score 加权（§7.2 P6；与 20_expansion 加权并行）
切片"出口事实[贵价]"在场时，按步骤 2a 判定（数据在场即判，无 .py 渲染门）
（PRODUCE_MIN=300 / FORCE_SPEND_LIMIT 证据等级: L3 回放取证 + W7 病例标定，可调参数）

## 2. 注入指令（分步）
步骤 1: 从数据切片 idle_factories[] 选一个已建成且空闲的工厂。只有当本轮 train 工具 schema 与该 CC 菜单明确允许将 CC 作为 factory 时，才可对 CC 下达 train；否则此路径不可执行，不要尝试或把 CC ID 填入 factory 猜测。
步骤 2: train(action ∈ 该工厂本轮菜单 actions=[...]，factory=该工厂 ID)。参数名必须是 factory；不得把 actor、builder 或历史 ID 当作替代字段。train 工具 schema 要求 action 与 factory，不能照搬 upgrade(actor=...) 的参数形状。
步骤 2a（**贵价流水 E2**，T2 厂）: 出口事实[贵价]行显示菜单最贵为贵价族（单价≥800，见
unit_tables.md 贵价族价表）时，优先 train 该最贵战斗单位。**T2 先行门**：T2 未升级
（菜单无贵价族条目，T1 期最贵=c_artillery(900) 档）时不买贵价族、按 unit_tables 既有权重产常规兵；
T2 解锁（菜单出现贵价族）后 affordable 即买（有钱就买从不等囤：人类 mammoth 购买 funds
p50=3832≈单价3900、p25=520 欠着买[n=895,L3]，duel 第一大购买流=c_mammothTank 88% 构成）。
**少量精流护栏（L3 胜负分层）**：我方贵价战斗单位存量按 unit_tables 贵价族（≥800 档）口径计数
（T1 期 c_artillery(900) 属贵价族，计入），存量 ≥5 台 → 转向其他出口（E8 完成/E4/E3），
仅在敌方持续消耗产生战损时补充；禁止 20+ 台无脑堆（1-5 台胜率 56%/T2 路径 62%，20+ 台 33%=败者
画像；非 T2 路径购买 31-43%=负信号）。护栏是文本引导非拦截，最终决定权在指挥官。
步骤 3: 每个空闲工厂最多提交一条 train 并等待回执；同一工厂已有非空队列时不重复排队。
当余额显著高于 FORCE_SPEND_LIMIT 且收入为正、扩张/关键升级已安排或暂不可执行时，
可在同一周期对所有菜单可用的空闲工厂各提交一条 train，按 unit_tables 与战况选兵；
不能只启动一厂而让其他空闲工厂长期闲置。不同工厂属于不同 actor，可并行生产。
步骤 3a（**硬规则**，1.4.0，L3）：**只要存在 idle factory 且 credits ≥ 该工厂本轮菜单中可产
战斗单位的单价，本周期就必须至少提交一条 train**（每个可用空闲工厂各一条），不得以"先扩张/
先升级/先攒钱"为由跳过或空转。攒钱只在"本轮无可产菜单"或"credits 买不起任何可产单位"时成立。
理由（L3）：本项目 B1-M0″ 局 86 次提交仅 8 次 train、终局战斗单位 0，f=31200 基地被全歼
——有工厂、有钱、有空闲却不产兵＝必败。
步骤 3b（**硬规则**，1.5.0，L3 败因归因）：**builder 存量下限 = 3**。先从战况摘要
  `owned_count=… by_type=[builder:N]` 读我方 builder 存量 N（N 是本轮真实在场数，不是历史记忆）：
  - N < 3 → **本周期必须提交一条 train(u_builder) 补员**。优先用 commandCenter 菜单里的
    u_builder（CC idle 时直接 train(CC)）；CC 菜单无 u_builder 时才用 landFactory 的 u_builder。
    补员与产兵属不同 factory，可同周期并行提交。
  - N ≥ 3 → 本周期不排 u_builder，把产能让给战斗单位（不无限囤 builder）。
  - 禁：builder 存量 <3 时把唯一工厂队列排满战斗兵；禁：只补战斗兵不补 builder。
  理由（L3）：run9 逐帧归因——f=42000 我方战斗单位峰值 9（其中 builder×2，builder 被带到前线），
  f=45000 builder 全灭 → f=47700 commandCenter 丢失 → f=48000 全灭；同局对手 P1 有 21 个
  builder，我方全程只有 2 个。builder 归零 = 同时失去建造能力与补兵能力 = 必败。
步骤 3c（**硬规则**，1.5.0，L3 败因归因）：**塔存量下限 = 1**。若我方 turret 类计数 = 0
  且 credits ≥ 炮塔菜单价 且存在 idle builder → **本周期不要只产兵**：先给 60_defense 建
  1 座塔（见 60_defense/SKILL.md 矿机护塔条款），并同时产兵。
  理由（L3）：run10 建了 8 次建筑却只活下 1 座矿机，敌方塔存量 0、我方塔存量全程 0，
  矿机被反复摧毁 → 反复补矿机 → 始终不产兵防守 → 经济崩盘（终局 commandCenter×1 +
  extractorT1×1、combat=0）。人类 duel 塔中位 2 座（L3），塔不是可选项。
READ: unit_tables.md（产兵菜单语义与模式权重，L0/L1 参考，非硬策略）
READ: produce_retry.md（produce 拒绝重试/冷却/只用建成工厂规则，
      D-USER-20261211-SKILLUNBLOCK）

本周期主任务声明：credits > FORCE_SPEND_LIMIT 且净收入为正时，必须在积累、投资与消费之间
做明确选择，不能把“工厂空闲”直接等同于“继续买低价兵”。FORCE_SPEND_LIMIT 按 profile 取值
（duel 默认 5000、melee 默认 3500），以本局路由候选理由为准。
- 若路由候选含 20_expansion，且工厂<2、空闲 builder 可用：选择 20_expansion——但本 Skill 的
  目标是**建第 2 座 landFactory**（矿机底座已起步时），不是继续补安全空矿。矿机底座未起步
  （extractor 存量<2）时才先补矿机。工厂≥2 后 20_expansion 的候选分降到本 Skill 之下，
  必须回到本 Skill 连续产兵（人类 L3：duel 工厂收敛 2-3 座后立即转向产兵/引火塔/矿机升级；
  本项目 L3 反证局：15 矿机/1 工厂/0 兵 → f=31200 基地被全歼）。
- 若扩张不具备可执行条件、且候选含可负担的 30_tech_upgrade：优先选择 30_tech_upgrade，
  把余额转为可持续的生产/经济能力。
- 扩张与关键升级已安排或暂不可执行时，选择本 Skill 连续生产；高余额时按步骤3填充每个空闲工厂。
  不要为了维持低价兵数量而放弃已有的可执行投资机会。
- **让位纪律（1.5.0，L3）**：本 Skill 被选中后，**不得连续两个周期把产能全部让给经济类
  Skill**（20_expansion 建矿机/工厂、80_logistics 修建筑）。工厂 idle 且 credits ≥ 产兵单价时，
  本周期至少提交一条 train（步骤 3a），除非命中步骤 3b（builder<3 → 改排 u_builder）
  或步骤 3c（塔=0 → 改排建塔）。run10 证据（L3）：f=17486 起 3 座工厂 idle、credits
  8522→17239，期间 0 次产兵，8 次 build 中 7 座建筑被摧毁。
- 收入差分为负、资金紧张、受敌方压制时，按战况调整；不能机械追求“把余额花光”。

## 3. 数据切片
required: ownedUnits{id,type,busy,tasks}, menus{queueUnit 类,含(价N)标注}, credits
derived: idle_factories[]、出口事实行（出口事实[贵价]，纯数据：菜单最贵战斗单位+价+credits）

## 4. 常用工具建议
preferred_tools: [train, note, query]
param_constraints: train.action ∈ factory 菜单 queueUnit 类且 supported=true

## 5. 完成退出条件
无 idle factory，或 credits < PRODUCE_MIN

## 6. 失败反馈
- train 400/422（如 missing_factory、菜单不可用）→ 先逐字段对照本轮工具 schema；missing_factory 优先检查是否误用了 actor 而不是必填 factory；改正参数后只使用本轮真实工厂 ID 与菜单 actionId。若本轮无合法 factory/action，则停止该调用，转做可执行的扩张/升级或等待战况更新。
- native_condition 等 retryable 拒绝 → 按 produce_retry.md 冷却重试（≥30s 墙钟或
  队列再次为空），不得因一次拒绝放弃该工厂生产
- train 优先用建成（complete=1.0）工厂；烂尾工厂先按 20_expansion/build_commitment.md 续建。CC 顶替只在本轮 CC 菜单含 queueUnit 且 train schema 接受该 ID 时使用。
- 200 受理但工厂长期 busy（队列满）→ 让位，不重复排队

## 7. 模式参数
duel: 产兵权重按 unit_tables.md 默认；E2 贵价流水=c_mammothTank 流（T2 先行门+少量精流护栏，
见步骤 2a）| melee: 同默认（无等权产兵规则 — 规则 §3 合规）；melee 贵价档更高更晚
（experimentalCarrier 30k/≥70% 长局，L1/L2 定标弱于 duel 须明示，ARCH §4.5 登记项）
