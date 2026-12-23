# 30_tech_upgrade — 科技升级（E8 工厂T2 / E4 矿机T2 / 炮塔T2 / T3）
version: 1.1.0 | owner: skill-library | mode_params: profiles/*.md 可覆盖
（1.1.0 变更依据：ARCH-20261210-005 v1.0.0 §5-①；新增 E8/E4 出口规则与 affordable 即升语义）

## 信息时效规则（每次决策必读）
所有 subjects、builder/factory/actor、target_id 和 actionId 都必须取自本轮最新战况摘要与菜单；
不得复用前一轮、历史对局或本文示例中的单位 ID、目标 ID、菜单 actionId。发 upgrade 前，先在
该 actor 自己的当前菜单中逐字复制 actionId，并确认该行 submit=可用、locked=false、supported=true；
出口事实行或“110/T3”等示例不能代替 actor 菜单。若目标本轮已消失，按当前战况选有效替代目标；
没有有效目标时等待下一轮。发出命令后读取下一轮任务/队列/等级，确认效果后再决定继续、改目标或重试；
HTTP 已接收不等于游戏内效果已确认。

## 1. 触发条件
菜单中存在 upgrade 类条目（visible/locked=false/available 且 supported=true）且
credits ≥ 该条目 cost（**先判风险再升：安全且钱够才升；高风险的前线/中矿即便 affordable 也不升**，升级条目识别扩展：含数字键 actionId——
landFactory `110`=陆厂通用T2 费2000、airFactory `109`=空厂T2 费1500、extractor `extractorT2_0`
费1400；busy 采矿中的矿机条目全程在场，可边采矿边升级）
（定标：extractorT2 升级时人类 funds p50=1432≈菜单费1400[n=921,L3×L2]、mechFactoryT2 p50=4030≈4000——
升级资金中位与菜单费重合，affordable 即升零常量）
**路由门（REV-D1 已激活，ARCH-20261211-001 §6-1）**：trigger = 菜单有 upgrade 条目 且
credits ≥ 条目费（affordable 即升的忠实路由化，门值随菜单实时费，零常量）；base_score 55
（>生产/扩张基础分 45/50、<FSL 加权档 59/58、≪90/95/80 抢占线；滞回 55+5=60 不越 ≥80 线）。
（原 TECH_MIN(2000) 过渡注记 RC-1 随本修订终结；TECH_MIN 键保留 profiles/defaults.md 作回滚档值）
与 40 在同一 actor 互斥（upgrade 占用生产菜单）
（证据等级: L3 回放取证 + W7 病例标定，可调参数）

## 2. 注入指令（分步）
**工具形态反例教学（M-28/M-29，op2r5 last_rejections 取证）**：
- 工厂 T2 升级条目 `110`/`109` 是 **upgrade 类动作，必须用 upgrade(actor=厂id, action=110/109)**；
  用 train 会被引擎拒绝（action_not_in_factory_queue——op2r5 实证 ×2）。
- 矿机升级条目 `extractorT2_0` 在**矿机（extractor）菜单上，用 upgrade(actor=矿机id)**；
  builder 的 build 菜单里没有它，build extractorT2_0 → action_not_in_builder_menu（op2r5 实证）。
- 见 rejections 出现上述两类拒绝后，**改用 upgrade 工具对同一 actor 重发**（不要换工具重试）。
优先序（duel，§3.3 出口序）：① **工厂T2**（E8：`110` 陆厂/`109` 空厂，费 2000/1500）——
重单位流水的解锁前置，人类 45-55% 陆厂队升 T2（L3），升级与胜率弱正相关（1-2 次 54% vs 0 次 50%）；
② **矿机T2**（费1400）：高风险的前线/中矿不升；仅当无安全空矿可扩或目标为基地旁安全矿时才升级（有空矿先建新矿——B10"新矿>升矿、只在无空矿时
升级"，人类 duel 升级/矿仅 0.07-0.18 次[L3]，与知识文档一致）；affordable 即升（人类升级时
funds p50=1432≈费率，p25=586 欠费排队=早期投资行为，不攒到富余才升）；③ 炮塔T2（费1500，pedia L0，
菜单取证为准）；④ T3（该建筑已 T2 且 credits≥2×该条目 cost，duel T3/T2 事件比≈16% 少数派后期动作）。
步骤 1: 从该 actor 当前菜单里找 upgrade 类条目；将其 actionId 与该 actor id 原样配对。出口事实行只用于发现候选，不是 actionId 来源。
步骤 2: upgrade(action, actor)。例如 110/109 只有在该厂当前菜单确实出现时才可用；不得仅凭本文例子或历史回执发送。
步骤 3: 等待回执并检查下轮等级/菜单；升级中（busy>0）不得重复 upgrade。
T3 门槛按条目费的 2 倍计算：费 4000 时需 credits≥8000；仅略高于 4000 不满足本 Skill 的 T3 条件。
禁止：编造 actionId；同一 actor 同时 upgrade 与 train。

## 3. 数据切片
required: menus{upgrade 类,含数字键 110/109/extractorT2_0}, ownedUnits{id,type,busy}, credits
derived: 出口事实行（出口事实[工厂T2]/[升级]，纯数据：actor/actionId/费/busy/可行动空矿/credits）
READ: _shared/tech_article_extracts.md（教材塔流/单位素材，L0+PENDING-VERIFY 条目不得直接编入本节正式规则）

## 4. 常用工具建议
preferred_tools: [upgrade, note, query]
param_constraints: upgrade.action ∈ actor 菜单 upgrade 类（含 displayType=upgrade 数字键条目）且 supported=true

## 5. 完成退出条件
无可用 upgrade 菜单项，或全部可升级建筑已升级（工厂T2 完成→菜单转 queueUnit 贵价族，交 40_production），
或 credits 低于全部条目 cost 且无欠费排队意图

## 6. 失败反馈
- upgrade 400/409/422（菜单不可用、native_unavailable_predictive 或资金不足）→ 回到该 actor 最新菜单；仅当同一 actionId 再次显示 submit=可用时重试，否则改选当前可用条目或让位
- action_not_in_actor_menu → actionId 与 actor 不匹配或已过期；丢弃旧配对，只能从本轮该 actor 菜单重新复制，菜单没有升级项就不发 upgrade
- 见 rejections 中 action_not_in_factory_queue / action_not_in_builder_menu → 改用 upgrade 工具
  对同一 actor 重发（§2 反例教学；train/build 形态错误不是条目不可用）
- 200 受理但 EFFECT_WINDOW_FRAMES 内 actor 等级未变 → 记 no_effect，本 actor 本局不再 upgrade

## 7. 模式参数
duel/melee: TECH_MIN 同默认 2000（可调）；melee 升级强度显著更高（人类 81% 队升级、T1 一路升到
overclocked[L3]，duel 仅 0.07-0.18 次/矿）——melee 侧"affordable 即升"更积极、无空矿条件可放宽，
定标待 melee 任务（ARCH §4.5 登记项，本版不分化默认值）

## 矿机T2风险门（意图规则，非代码拦截）
- 禁止对以下矿机升 T2：距敌单位/炮塔 ≤700px；或距 CC >450px 的前压/中矿且己方战斗单位 <2；或敌方 scout/mechGun 已在附近。
- 厂 T2 也要看局势：敌方已逼近/自己无兵时先补兵/立塔，别为了贪科技把唯一工厂暴露。
- 每次 upgrade 前写清：触发→风险（敌情/己方兵力/地形）→目标→承诺→退出条件→证据；升级不是“affordable 就自动点”；由 LLM 按风险自主决定，客户端不拦截你的合法升级，但错误决策由你承担。

## 机甲厂T2升级前置（G3 复盘）
- 机甲厂 T2 不只是“贵价族解锁”：完成后应优先能产 `mechMinigun`（5000，T2 对地主力）。
- 升级前确认：至少 2 座 mechFactory（最好 3）、资金≥4000 且升级后留≥1000 应急、预计工厂安全≥35s、收入不为负；一次只升 1 座，不要两厂同时押 4000×2；正在升级的工厂不要排 T1 mechGun（留空队列等 T2）。
- G3 教训：#130 288.3s 下单→336.0s 才完成，14s 后就死；#187 290.6s 下单→384.0s 完成、9.6s 后死。升级时机太晚/安全窗口不够，即使解锁了也来不及产 T2，应先保厂和产线。

## G10 复盘修正（意识层 v1.2，纯规则无代码拦截）
- **唯一/前线工厂不做长升级**：只有 1 座投产 mechFactory，或该厂在前线（最近可见敌距<600px）/己方无兵可守时，先补第二厂/保兵/立塔，不把唯一产线拿去升 T2/T3（整段停摆少产 1–2 台兵）。
- **T2 完成后转产**：下一周期优先 T2 单位（`u_mechMinigun`，对地主战）；T1 队列是否 `cancel=true` 由 LLM 按现金/安全/回执决定，未知/被拒不循环重发。
- **T3 止损**：T3 只对高安全、满血、非前线矿升（有兵/塔掩护、最近可见敌远）；矿正在掉血或最近可见敌距<500px、或位于敌进攻路径 → 不升/立即停止继续投入，4000 转兵/塔；每次 4000 前先算能否换成 ≥1 台主战单位/第二厂。

## G11 复盘修正（意识层 v1.3，纯规则无代码拦截）

- **升级队列纪律**：升级前先读“工厂明细/炮塔明细/建筑队列”的 queue 与 progress%；厂房队列有 T1 时可用 `cancel=true` 清掉再升级（200 才生效，被拒/未知不循环）。
- **T2 厂不产 T1**：T2 机甲厂完工后不再排 T1 mechGun；优先 `u_mechMinigun`，例外只在贴脸且现金不足并写明。
- **T3 机会成本**：只剩 1 座厂或基地被接触时不做 T3；花 4000 前先写能换到的即时战力；发 T3 后下一周期必须读该矿队列进度并写进 [意识]，掉血/敌近立即止损，不失忆、不反向再升。
