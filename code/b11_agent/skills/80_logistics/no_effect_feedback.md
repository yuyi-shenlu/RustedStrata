# "已受理无效果"判定与处理协议（80_logistics 子文档；闭合 F-01）
# D-USER-20261211-SKILLUNBLOCK 修订：.py 层黑名单/冷却已降级为纯事实数据
# （板 [BL]/冷却标注 + ledger 计数），本文件持有全部处理规则——先诊断再决定，
# 不做整局无脑拉黑。
version: 1.1.0 | owner: skill-library | mode_params: 无

## 1. 判定（事实口径，.py 仍负责登记事实）
- repair 200 受理后，EFFECT_WINDOW_FRAMES(3000 帧) 内目标 hp 相比提交时点无回升
  （含下降）→ no_effect（账本 last_receipts 记 effect=no_effect）。
- build 200 受理后，EFFECT_WINDOW_FRAMES 内落点 40px 无建筑 built/complete 进展
  且无新 extractor → no_effect（板 [BL] 标注该坐标）。
- 目标 404（已死/不存在）→ 账本登记冷却（REPAIR_COOLDOWN_FRAMES=11250 帧事实戳）。

## 2. 处理规则（先诊断，再决定；禁止无脑拉黑）
no_effect / 404 事实出现后，按四步诊断决定动作：
1. **建造者忙？** 目标 builder tasks 非空 → 在忙别的：等待或按主任务优先级决定
   是否让位（不盲目重派）。
2. **被打断？** builder tasks 空但不在工地附近 → 检查是否被 move/attack 调离：
   按 20_expansion/build_commitment.md 恢复建造承诺（派回原地）。
3. **路径不可达？** builder 在工地附近徘徊/停滞而建筑无进展 → 判不可达：
   换备用点重试（矿点规划考虑备用点：从 free_spots[] 次优点选取）。
4. **目标已死/无效？** 目标单位消失（unit_dead 事实）或建筑被摧毁 → 放弃该目标，
   自然转下一目标。

## 3. 冷却与重试
- 同一目标的重复动作之间保持冷却：repair 404 后按 REPAIR_COOLDOWN_FRAMES
  （11250 帧 ≈30s）间隔重试；build 换点重试前先完成上述诊断。
- 板 [BL]/冷却标注只是**事实提示**（"此点曾无效果"），不是禁令：诊断确认可修复
  （如换 builder、先清路障）后允许原点重试。
- 本局事实集每局重置。

## 4. 路由
80_logistics 候选触发不受黑名单/冷却过滤（damaged[] 全量供给）；是否回避某目标、
何时重试，全部按本文件规则由指挥官决定。
