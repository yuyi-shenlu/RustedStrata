# produce 重试协议（40_production 子文档；D-USER-20261211-SKILLUNBLOCK）
# .py 层 produce 豁免 gate（三查 idle/限频/局级上限）已整体删除——重试与否、
# 冷却节奏全部由本文件规则决定。.py 只如实把拒绝事实放进 rejections/账本。
version: 1.0.0 | owner: skill-library | mode_params: 无

## 1. 拒绝事实口径（数据供给）
- train/produce 被引擎拒绝（400 native_condition 等）且 retryable →
  rejections 记录 + 账本回执（httpStatus/effect）如实可见；.py 不重试、不拉黑。

## 2. 重试规则
- retryable 拒绝（如 native_condition：工厂 busy/队列满/资源未就绪等瞬态）→
  **按冷却重试**，不得因一次拒绝放弃该工厂的生产：
  - 冷却 = 两次同参数重试间隔 ≥ INTENT_TTL(30s 墙钟) 或生产队列再次为空
    （板 idle_factories 事实行在场）先到者；
  - 重试前核对拒绝原因：credits 不足 → 等收入；队列满 → 常规不重复排队；但 T2 机甲厂/科技节点变化时不要被低阶队列拖住：先用 `cancel=true` 尝试取消旧订单或换空闲厂先产 `mechMinigun`；
    菜单不可用 → 改其他 available actionId。
- 非重试类拒绝（validation:factory_not_in_owned / action_not_in_factory_queue
  等参数错误）→ 不重试原参数，改用板事实行给出的 valid_factories /
  available_queue_units 重发。

## 3. 只用建成工厂
- train 的 factory 参数只用 built=1.0 的建成工厂（板"出口事实[贵价]"行的主体
  即建成工厂）；complete<1 的烂尾工厂菜单不可用（引擎 factory_not_in_owned/
  菜单校验会拒），**不得对其 train**——先按 20_expansion/build_commitment.md
  续建至建成，或用 CC train 顶替（板"生产可用建筑: CC#x(idle)"事实行）。
