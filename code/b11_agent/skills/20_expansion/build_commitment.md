# 建造承诺与烂尾续建规则（20_expansion 子文档；D-USER-20261211-SKILLUNBLOCK）
# 本文件是"建造者承诺/烂尾续建"判断规则的唯一出处（.py 层拦截已全部撤除）。
version: 1.0.0 | owner: skill-library | mode_params: 无

## 1. 建造承诺（施工中不得打断）
- builder 的 build 指令被引擎受理（200）后，即视为对该 builder 的一份**建造承诺**：
  - 施工中（数据切片 tasks 非空，或 waypoints 在途前往工地）**不得转岗**：
    不对该 builder 下 move/patrol/repair/第二条 build 等任何会打断施工的指令。
  - **不得对其发 stop**；STOP 使用规则见 skills/99_fallback/stop_rules.md。
  - 例外（仅两条）：① builder 阵亡/失联（ownedUnits 消失）；② 工地建筑已被
    摧毁（该建筑从 ownedUnits 消失）。出现例外才解除承诺、另行派工。

## 2. 烂尾工地续建（有烂尾工地时优先）
- 判定数据源（板事实行，纯数据）：own 建筑中 0<complete<1 且停滞
  （"烂尾工厂: id/complete/停滞N帧/续建M次/坐标"；"build 无进展=N帧"）。
- 规则：存在烂尾工地（built/complete<1 的己方建筑）且 credits 允许时，
  **优先续建**：
  1. 派**原建造者**（若其 idle）对同坐标续建；
  2. 原建造者不在/不空闲 → 派最近 idle builder 续建；
  3. 续建前先诊断（见 80_logistics/no_effect_feedback.md 四步诊断）：
     builder 忙？被打断？路径不可达？——诊断结论决定"等待/重派/换点"。
- 连续续建 ≥2 次无果（板"死建筑"行在场）→ 才允许放弃该建筑：全力建第二工厂
  （landFactory，基地旁 60~120px 远敌侧）或交 40_production 用 CC train 顶替生产。
  放弃是最后手段，不得跳过诊断直接放弃。

## 3. 禁止事项
- 禁止：施工中把 builder 调离（含 move/attack/patrol 抢占）；
- 禁止：对 busy builder 重复 build（等回执，B15）；
- 禁止：无诊断直接把烂尾点加入"永不考虑"名单——换点必须基于诊断结论
  （不可达/目标无效），并保留原点作为后续备用点。

## 4. A/B 协作与紧急中断（2026-12-20 复盘 1m24 事故）
- 1m24 事故复盘：A 约 68.5s 派 builder#134 建二厂，B 同一 builder 又被连续指派建塔（68.1s/81.4s/90.1s/96.6s 多个塔位），并在 ~84s 被视作空闲改派，最终二厂 #138 只到 60%，builder#134 被击杀后永久烂尾。
- **发 build 前先查共享切片/回执**：builder 有 tasks/waypoints/在建建筑时，视为 busy；A/B 都不许抢占或改派去建别的，除非基地/CC 正在被打到 <50% 的真正紧急。
- **紧急中断协议**：必须中断时在 `step_intent` 明写：① 中断哪个建筑/actor；② 为什么紧急；③ 威胁解除后由哪个 builder 续建；威胁一解除，下一周期优先续建，不许跳到新工地。
- **空闲优先**：B 需要建塔/维修时，优先挑真正空闲、没有 tasks 的 builder；没有空闲就等待或让战斗单位顶住，不能反复抢 A 的在建 builder。
- **一座建筑到底**：一个 builder 同一时间只做一个 build；不要在两座未完工建筑之间来回切，避免出现“20 条建塔命令 0 座完成、18 条建矿只有 3 座完成”。
