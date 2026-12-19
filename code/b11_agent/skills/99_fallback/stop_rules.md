# STOP 使用规则（99_fallback 子文档；D-USER-20261211-SKILLUNBLOCK）
version: 1.0.0 | owner: skill-library | mode_params: 无

## 1. 何时允许 STOP
STOP（commands kind=stop，queuePolicy=replace）只用于**明确需要停**的场合：
1. 清空某单位的错误指令队列（如误下 move 后需要立即原地待命）；
2. 停止无效动作（如对无目标单位继续攻击指令被拒后需要显式停火）；
3. 防御收拢：敌情解除后让拉扯单位归位驻守。

## 2. 何时禁止 STOP
- **禁止作为空转占位/保活默认动作**：没有明确"要停什么"时不发 STOP——
  .py 层已不再因"intent 空闲"自动发兜底 STOP（D-USER-20261211-SKILLUNBLOCK），
  兜底 STOP 仅在 LLM 后端死亡/不可用时由 .py 最低保障发出，且不打断施工中的
  建造者（witness units[].tasks 判据）。
- 禁止对施工中的 builder 发 STOP（建造承诺，见
  skills/20_expansion/build_commitment.md）。
- 禁止周期性对 commandCenter 无意义 stop（该保活由 .py 最低保障路径负责，
  不占用指挥官动作预算）。

## 3. 与降级路径的关系
- 路由零候选时按 99_fallback/SKILL.md 走最小动作集（move 一步探矿方向），
  不用 STOP 代替。
