# 40_production
> **禁止生产/使用 `u_c_artillery` / `c_artillery`（自行火炮，用户指定废物单位）和所有直升机类单位；即使菜单可选也不选。主力用 mechGun/c_tank/heavyTank/plasmaTank/猛犸/轰炸机/拦截机等。** — 军备生产（囤钱解药 + E2 贵价流水）
version: 1.3.0 | owner: skill-library | mode_params: profiles/*.md 可覆盖
（1.1.0 变更依据：ARCH-20261210-005 v1.0.0 §5-②；新增步骤 2a 贵价流水出口 E2）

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
步骤 2b（T2 机甲厂转产）: 若己方存在 `mechFactoryT2` 或菜单出现 `u_mechMinigun` / `u_mechMissile`：下一周期先检查队列；**G6 修正 minigun 规则**：若己方已有 `mechMinigun` 数量=0、T2 机甲厂预计安全≥35s，现金不足 6000 也允许用 `defer_sec` 欠费锁定/预约 1 台 `u_mechMinigun`（只限这 1 台，禁止连排）；**第 2 台起**必须现金≥6000（买后留≥1000 应急；或稳定正收入足以覆盖且买后仍留≥1000）且工厂安全≥35s，不满足就不排，先保厂/防守/经济。 `u_mechMinigun` 为 5000、约28–31s、DPS≈97、射程210、仅对地、可越崖；先保 T2 厂安全，不满足则先保厂/防守/用第二/第三厂，不锁死最后应急金。`u_mechMissile`（900，仅对空、DPS≈32、不能打地面）只在确认敌空军时排。旧低阶 `mechGun` 订单要让位：可尝试 `train(..., cancel=true)` 取消旧订单（cancel 字段已透传但引擎 playerCancel 未验证，以回执为准、被拒不循环重发）；取消不可用就换另一座空闲厂先产 T2，或当前一辆出完立刻切 T2；不要用“队列非空不重排”为理由继续只产低阶兵。
步骤 3: 每个空闲工厂最多提交一条 train 并等待回执；常规周期同一工厂已有非空队列时不重复排队——但科技/升级节点变化（尤其 `mechFactoryT2` 完工/解锁 T2 机甲单位）时必须先检查并重排转产 T2，绝不能以队列满为由跳过 T2 转产；cancel=true 未验证（G5 result unknown），未知/被拒不循环重发。
当余额显著高于 FORCE_SPEND_LIMIT 且收入为正、扩张/关键升级已安排或暂不可执行时，
可在同一周期对所有菜单可用的空闲工厂各提交一条 train，按 unit_tables 与战况选兵；
不能只启动一厂而让其他空闲工厂长期闲置。不同工厂属于不同 actor，可并行生产。
READ: unit_tables.md（产兵菜单语义与模式权重，L0/L1 参考，非硬策略）
READ: produce_retry.md（produce 拒绝重试/冷却/只用建成工厂规则，
      D-USER-20261211-SKILLUNBLOCK）

本周期主任务声明：credits > FORCE_SPEND_LIMIT 且净收入为正时，必须在积累、投资与消费之间
做明确选择，不能把“工厂空闲”直接等同于“继续买低价兵”。FORCE_SPEND_LIMIT 按 profile 取值
（duel 默认 5000、melee 默认 3500），以本局路由候选理由为准。
- 若路由候选含 20_expansion，且工厂<2、空闲 builder 可用：选择 20_expansion，先补安全空矿；
  安全空矿用尽后依该 Skill 建第 2 工厂。
- 若扩张不具备可执行条件、且候选含可负担的 30_tech_upgrade：优先选择 30_tech_upgrade，
  把余额转为可持续的生产/经济能力。
- 扩张与关键升级已安排或暂不可执行时，选择本 Skill 连续生产；高余额时按步骤3填充每个空闲工厂。
  不要为了维持低价兵数量而放弃已有的可执行投资机会。
- 收入差分为负、资金紧张、受敌方压制时，按战况调整；不能机械追求“把余额花光”。

## 3. 数据切片
required: ownedUnits{id,type,busy,tasks}, menus{queueUnit 类,含(价N)标注}, credits
derived: idle_factories[]、出口事实行（出口事实[贵价]，纯数据：菜单最贵战斗单位+价+credits）

## 4. 常用工具建议
preferred_tools: [train, note, query]
param_constraints: train 可选 cancel=true（取消该厂同 actionId 的旧订单；引擎按 playerCancel 判定，回执为准）
param_constraints: train.action ∈ factory 菜单 queueUnit 类且 supported=true

## 5. 完成退出条件
无 idle factory，或 credits < PRODUCE_MIN

## 6. 失败反馈
- train 400/422（如 missing_factory、菜单不可用）→ 先逐字段对照本轮工具 schema；missing_factory 优先检查是否误用了 actor 而不是必填 factory；改正参数后只使用本轮真实工厂 ID 与菜单 actionId。若本轮无合法 factory/action，则停止该调用，转做可执行的扩张/升级或等待战况更新。
- native_condition 等 retryable 拒绝 → 按 produce_retry.md 冷却重试（≥30s 墙钟或
  队列再次为空），不得因一次拒绝放弃该工厂生产
- train 优先用建成（complete=1.0）工厂；烂尾工厂先按 20_expansion/build_commitment.md 续建。CC 顶替只在本轮 CC 菜单含 queueUnit 且 train schema 接受该 ID 时使用。
- 200 受理但工厂长期 busy（队列满）→ 常规周期让位；若是 T2 机甲厂队列被低阶兵占满，优先尝试 cancel=true 取消旧订单或换第二厂产 T2，不要继续等低阶兵。

## 7. 模式参数
duel: 产兵权重按 unit_tables.md 默认；E2 贵价流水=c_mammothTank 流（T2 先行门+少量精流护栏，
见步骤 2a）| melee: 同默认（无等权产兵规则 — 规则 §3 合规）；melee 贵价档更高更晚
（experimentalCarrier 30k/≥70% 长局，L1/L2 定标弱于 duel 须明示，ARCH §4.5 登记项）

## 引擎机制要点（mechanics_table v1.0.1，mechanics-table/1）
- 对空能力字段 `can_attack_air` 覆盖 112/132，表内 true 示例：`c_antiAirTurret`、
  `scout`、`c_helicopter`、`heavyInterceptor`（仅 42 单位 true）。
- 敌方 AIR（`movement_type == "AIR"`，如 `c_helicopter`）出现且我方无
  `can_attack_air == true` 单位（同时己方机制覆盖率 ≥ `_MECH_MIN_OWN_COVERAGE` 0.5）时，
  考虑对空单位/防空塔（`c_antiAirTurret` 等）；与 60_defense 的
  `mech_defense_air_branch` 机制分支一致。
- pedia-only 单位（如 `heavyTank`、`builder`、`landFactory`、`commandCenter`）机制
  字段为 null，未知不做断言。
- 本段不改变既有生产/升级规则与步骤 1-3。

## G8 四漏洞修正（意识层 v1.1，纯规则无代码拦截）
1. **未知≠无**：未见敌方基地/矿/厂/兵 = 未知，不是 0/没有；禁止写“敌无矿/敌无厂/敌仅1矿”，除非面板/切片给出可见或最近 seen 坐标证据；无证据就写 `敌建筑=未知` 并先派 scout/attack_move 侦察。
2. **窗口强制重判**：`60_defense/90_emergency` 连续≥2周期，或最近可见敌距>600px 且己方建筑>50% → 本周期必须重判窗口；若仍写关/未知，必须写出具体阻塞事实与下一步侦察/出兵动作；禁止无依据连续写关/未知；窗口开时持兵线程必须选 70/50 并实际打敌生产/矿/builder。
3. **builder_total 口径与 B 限制**：builder_total 必须含在场完成+在场未完成+队列中，idle/busy 以意识面板/切片为准；`idle>0` 或 `total≥4` 禁止 train u_builder；B 默认不建任何建筑，紧急建塔仅在可见敌人已进入己方建筑 300px 内/建筑正被攻击且 HP<50%、面板有真正 idle 且不在 busy/共享回执 A 施工中的 builder 时才可建 1 座，必须实际发 build tool_call；B 永不选 A 施工/回执 pending 的 builder，不确定就不选、换人或等 A。
4. **侦察与收尾**：首个 scout 必须先到敌基地/工厂区，至少看到 1 个敌生产/科技建筑后才可转矿；打矿/建筑必须记录 HP，未摧毁且自身安全就继续打/留视野补刀；被迫撤离要在 step_intent 写明并安排补刀；禁止用 mechGun 等地面战斗单位追满血敌 scout；己方 scout hp<30% 或追 10–15s 无击杀停止/撤离。
