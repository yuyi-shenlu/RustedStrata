# 注：本文件里的直升机模板已被用户禁用；空军改用拦截机/轰炸机/gunShip（按菜单）。
# 开局序列子文档（L3：人类 duel 回放模板取证）
version: 1.1.0（1.1.0 追加空军开局模板素材条目，ARCH-20261210-005 §5-⑩；既有序列语义零改动）

标准序列（W7 病例修复后的目标形态，OP1 判据）：
1. builder#1 → 最近矿点 build extractorT1
2. commandCenter → train builder（补到 2~3 个）
3. builder#2 → 次近矿点 build extractorT1
4. builder → 基地旁 build landFactory
5. factory → queueUnit 生产战斗单位（进入 40_production）

人类对局实测：开局 30s 内完成 builder→scout→双矿模板；duel 胜者首攻中位 1.1-2.2min。
证据等级: L3（duel/melee 回放时间线取证，非原版 AI 逆向）。

## 空军开局模板素材条目（L0 + 版本时效 + PENDING-VERIFY，引自 _shared/tech_article_extracts.md ③）
- 空军向开局 5000 经济分账模板：空军基地 1000 + 第二建造者 500 + 3 架 gunShip/拦截机 1800（禁止直升机） + 矿 700 +
  升矿 1200 + 2 拦截机（护航）；变体=禁止直升机；用拦截机/gunShip 替代（拦截位开局）
- **登记口径**：当前 build_order 仍为陆基开局（上方标准序列语义零改动）；空军开局是否编入正式
  流程待 10_opening 任务以回放开局类型分布验证后裁定（RESEARCH 无开局类型标注数据——纯 L0
  待验证项，本档只登记素材不改变既有 build order 语义）。
