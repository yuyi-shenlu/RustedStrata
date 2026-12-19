# T-20261209-003 —— 决策层 Skill 化改造（三层输入 → Skill 体系）

| 字段 | 值 |
|---|---|
| task_id | T-20261209-003 |
| title | 决策层 Skill 化：SYSTEM_PROMPT / build_context / tools 三层重构为 Skill 体系 |
| current_state | PENDING → ANALYZING（架构设计阶段） |
| priority | P0 |
| owner | 产品经理（总控）→ 架构师 → 执行审查 → 人类审批 → 工程师 |
| retry_count | 0 |
| created_at | 2026-12-09 |
| updated_at | 2026-12-09 |
| baseline_diagnosis_refs | （门禁 A，非空）见 §5 |
| core_hypotheses | （门禁 B）见 §6 |

## 1. 用户拍板的需求（不要再问）

- **三层全部 Skill 化**：现有影响 LLM 决策的三层输入——① SYSTEM_PROMPT（固定玩法规则文本）、② build_context（每轮动态战场快照 + recent_rejections + tactical hints）、③ tools（14 工具清单）——重构为离散的 **Skill 体系**。
- **LLM 只根据 Skill 办事**：每个决策周期 LLM 先根据当前局面选择 Skill，然后**只按所选 Skill 的指令、数据与工具作用域**行动；不允许脱离 Skill 的自由发挥。
- 该决策同时吸收并取代悬而未决的 AC6 百分比判据争议（REV-FINAL-02 §5 的 A/B/C 选项不再单独执行，AC 随新架构重写为操作逻辑清单）。

### 1.1 Skill 设计准则（用户拍板补充，架构必须遵守）

- **多文件多文件夹**：Skill 库以文件系统组织，拆分为大量文件和文件夹；每个 Skill 一个目录（入口 SKILL.md + 细分子文档 + 数据/清单文件），禁止把所有知识塞进一个大 prompt。
- **渐进式读信息（progressive disclosure）**：路由阶段 LLM 只看到 Skill 目录索引（每 Skill 一行：名称+一句话职责+触发条件）；选中 Skill 后先读其 SKILL.md，再**按需**读取该目录下的子文档——任何周期的上下文都只是"索引 + 当前 Skill 已读部分"，不是全量。
- **渐进式操作**：Skill 的执行也是分步的——大目标拆为多周期的小步骤，每步一个小操作、读引擎回执后再决定下一步，不允许一个 Skill 一次性发一大串命令。
- **落地位置与规则修订**：Skill 文件树需要落在服务器 `/root/rw/b09_probe/sdk/b11_agent/skills/`（.md 等只读资源 + loader 代码在既有 .py 内）。项目规则 §6 现行"仅六个 .py 可改"需在架构审批时一并修订为"六个 .py + b11_agent/skills/ 只读资源目录"，由人类在审批门批准。

## 2. objective

把"每周期无状态反应（一个大 prompt + 全量快照 + 全部工具 + 手写 if 提示）"升级为"**Skill 路由 + Skill 范围执行**"的决策层架构，使 LLM 行为由明确、可测试、可迭代的 Skill 集合驱动，并在 Skill 层闭合 W7 操作逻辑三硬伤（囤钱 / 维修死循环 / 空转）。

## 3. background（三硬伤根因，已定位到层）

| 硬伤 | 现象 | 根因（层） |
|---|---|---|
| 囤钱 | 终局 30.7 万资金不扩军 | ① 层资金规则只有防穷半边；② 层无扩张压力信号 |
| 维修死循环 | 98 次调用 | ② 层 hints 常驻无冷却、200 无效果不回传（F-01）、去重静默 |
| 空转 | 10HP 坦克被打转 20+ 次 | ② 层不渲染 witness tasks、hints 不看距离、无计划延续 |

## 4. scope_in（本轮：只做架构设计）

1. **Skill 分类学**：面向 RW 单局对战的 Skill 集合划分（经济/扩张/军事进攻/防御/后勤维修/侦察/升级科技/应急…），每个 Skill 的职责边界与互斥/叠加关系。
2. **Skill 内部结构契约**：每个 Skill 必须包含——触发/适用条件（可由 observe 快照判定）、注入指令（取代该场景下的 prompt 段落）、数据切片（该 Skill 需要的 observe 字段，含新增字段如单位 tasks）、工具作用域（该 Skill 下可用的工具子集与参数约束）、完成/退出条件、失败反馈。
3. **路由机制**：每周期如何选 Skill（规则路由 or LLM 自选 or 混合）、多 Skill 冲突时的优先级、**无匹配 Skill 时的降级策略**（必须显式设计，不得静默）。
4. **反馈闭环**：Skill 执行结果如何回传到下一周期（含"已受理无效果"类反馈、意图历史摘要、hints 冷却/清除条件），闭合三硬伤。
5. **与 v1.0.2 基线的兼容**：IntentEnvelope 队列 / batch drain / deferred TTL / telemetry / evidence.jsonl / AC3-AC9 管线如何承载 Skill 层（Skill 选择是否入 evidence、telemetry 是否记 activeSkill）。
6. **验收标准重写**：AC6 百分比判据 → 操作逻辑清单（开局序列、经济转化、遇敌接战、目标时效、无空转循环），每条可由单局证据判定。
7. **影响文件范围与实施步骤**：落在 b11_agent 六个 .py 内的实现路径（prompt.py/strategy.py/tools.py 重构为 skill 注册表 + 路由器 + skill 模块；agent.py 路由调用点）。

## 5. baseline_diagnosis_refs（门禁 A）

| 依据 | 用途 |
|---|---|
| `verification/W5-COVERAGE-REPORT-20261209.md` | 无节流根因与意图层管线运行证据 |
| `verification/W6-COVERAGE-REPORT-20261209.md` | 9 类动作引擎侧证据；O-3/O-5 缺陷来源 |
| `verification/W7-COVERAGE-REPORT-20261209.md` | 终局验收：AC3/5/7/9 PASS、88 envelope 全记录 |
| `analysis/w7_operation_logic.py` 输出（W7 决策时间线还原） | 三硬伤的逐决策点证据（88 条上下文重建） |
| `rebuild/REV-20261209-002-FINAL-02.md` | AC6 判据问题定性与备份链/代码终态 |
| `rebuild/IMPL-20261209-002-PLAYER-INTENT-LAYER.md` | 当前 agent.py/prompt.py/strategy.py/tools.py 结构与行号基线 |
| 服务器归档 `/root/rw/b11_project/`（代码快照+全部报告） | 只读取用 |
| 项目规则 §5 动作边界 | Skill 工具作用域不得突破（reclaim/load/rally 不可达、b_* 走 commands） |

## 6. core_hypotheses（门禁 B）

| ID | 假设 | 状态 | 最小探针 |
|---|---|---|---|
| H1 | Skill 路由可由 observe 快照规则化判定（不需要 LLM 参与路由） | unverified_minimal_probe | 用 W7 的 88 个决策点离线标注"当时应属哪个 Skill"，验证规则路由覆盖率/一致性，≤15 分钟 |
| H2 | 严格"只按 Skill 办事"在边界情形（无匹配 Skill / 多 Skill 冲突）有可行降级策略 | unverified_high_risk | 架构文档必须给出显式降级设计并标注风险；实现后首局取证 |
| H3 | Skill 化后三硬伤在单局内可观察消失 | verified_in_literature→实现后单局取证 | 三硬伤根因已定位到层（本卡 §4），Skill 设计逐条对应；最终以操作逻辑清单单局判定 |

## 7. scope_out

- 不实现代码、不跑游戏（实现待人类审批后另派）。
- 不做 BC 训练 / pairs_v2 检索增强（另立任务，可与 Skill 体系衔接）。
- 不改动作边界、不改 SDK client / 宿主 Java / BO6 基线。
- 不动 W7 终态代码（Skill 化是下一版本，基线冻结在归档）。

## 8. acceptance_criteria

1. 架构文档覆盖 §4 全部 7 项，通过执行审查（门禁 A/B 复核）。
2. 三硬伤各有 Skill 层面对应设计 + 可测试判据。
3. H1 探针完成并有真实输出（路由覆盖率数据）。
4. AC 重写方案（操作逻辑清单）给出，每条可由单局证据判定。
5. 人类审批通过后冻结为基线，才允许实现。

## 9. constraints

- LLM 管决策层 / 框架管落地层的分工不变（v1.0.2 已批原则）。
- 动作边界（规则 §5）不可突破。
- 测试一次只跑一局；凭据不落盘；cpuset/宿主/BO6 红线不变。
- 返工上限 2 轮；超限升级人类。
