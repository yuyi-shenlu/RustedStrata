# T-20261210-002 任务卡：OP2 生产重试修复（esports skill 规则并入 strategy 层）

| 字段 | 内容 |
|---|---|
| task_id | T-20261210-002-OP2-PRODUCTION-RETRY |
| title | 解决 OP2 三连 FAIL 根因：produce intent 被 dedup 吞掉 + 无进展同参数重试 |
| created_at | 2026-12-10 |
| owner | PM → 架构师 → 审查 → 人类批准 → 工程师 → 验证（一局） |
| current_state | COMPLETED（2026-12-10 终审 REV-20261210-002-IMPL-01：OP-A1/A3/A4/A5 PASS，机制验收达标；OP-A2 硬门 FAIL（真实终局 credits ≈198,136、主判据 97.3%，工程师申报的 -50% 系截断数据误读已更正）。人类裁决 (a)：机制收口，OP2 遗留转入经济层任务 T-20261210-003） |
| retry_count | 1/2（第一局 op2r gate fail-closed 实证返工 → v1.2.2 → op2r2 终验） |
| priority | P0（Skill 化主线唯一开放硬门） |

## objective

让 LLM 的生产意图在"工厂空闲/无进展"时能真正进入执行队列并落地，消除"囤 credits + 工厂空转 10 万帧"，
使 OP2 硬门可通过；同时不破坏 dedup 原本防重复建造/请求风暴的职责。跑一局（duel，6.25 节流）验证。

## background

- W8''（w8q-skill-20261209）终验：机制层全 PASS，OP2 硬门三局连续 FAIL（W7 100%→W8' 98%→W8'' 100%，
  终局 credits 227,872）。根因：272 条 produce intent 中 268 条被 dedup 防抖吞掉（279 入队→268 去重→11 落地），
  工厂产物间隔 14331→15311→120900→200100 帧；LLM 连续 3 周期选 u_builder 生产退化。
- 人类裁决（2026-12-10）：选项 (a)，解法方向采用 rusted-warfare-esports skill（服务器
  /root/rw/handoff_20261210_session_9c438c90/skill/，本地 C:\Users\admin\.workbuddy\skills\rusted-warfare-esports\）：
  - 仲裁规则 4："连续 3 步无进展 → 让位重算，不要同参数重试"
  - P1："credits>5000（duel）强制消费：工厂生产或扩张"
  - 回执核验：3000 帧无状态变化 → no_effect → 换备选
- 配套观测：web 实况页 /battle?token=bw2026live 可全程观看验证局；F-REV-3（SSE wall p90≤2s）顺带收口。

## baseline_diagnosis_refs（门禁 A，非空）

1. W8Q 报告三局演进表与根因分析（rebuild/…/W8Q-SKILL-COVERAGE-REPORT-20261209.md §三硬伤对照）
2. rusted-warfare-esports SKILL.md 仲裁规则 4 / P1 强制消费 / 回执核验协议（本任务解法蓝本）
3. 服务器 agent.py 真实 dedup 逻辑（architect 必须读代码确认 dedup key/条件，不得凭 W8Q 计数推断）
4. analysis/w7_operation_logic.py 与 op_recheck_w7.py（OP 判定口径）

## core_hypotheses（门禁 B）

- H1「dedup 按意图参数去重，工厂 idle 时同参数 produce 也被吞」——unverified_minimal_probe：
  读 agent.py/strategy.py 的 deposit→dedup→consume 链路代码 + 本地 run_selfcheck.py 扩展用例复现
  （279→268 现场）。判定：找到 dedup 的 key 构成与豁免条件。
- H2「工厂 idle 时允许 no-progress 重试（同参数重新入队，限频）可提升落地率且不引发重复入队风暴」——
  unverified_minimal_probe：设计须带边界（连续 K 周期 no-progress 才豁免一次 / 每工厂限频），
  先过自检用例，再一局验证。判定：produce 落地数显著上升、无重复建造/请求风暴回潮。
- H3「40_production 切片补充 factory 队列/回执信息后，LLM 不再连续 3× u_builder」——unverified，
  一局验证。

## scope_in

- agent.py / strategy.py / prompt.py 内的 dedup 豁免（no-progress 重试限频）、40_production 切片补充
  工厂队列与回执字段、强制消费规则落点
- 自检用例扩展（复用 work_skill_impl/run_selfcheck.py 框架，56 断言基础上加）
- 一局验证：OP2/OP1 复测 + H2 fallback 不回退 + F-REV-3 收口

## scope_out

- 不改 llm_client.py / client.py / agent-sdk / game-lib.jar / BO6
- 不重构 9 个 Skill 的切片结构（255 条编目并入是另一任务，见任务卡尾注）
- 不动 server skills/ 目录（只读资源）

## constraints

- API key 不打印不落盘；一次只跑一局；不碰 cpuset；不 kill 采集进程
- 架构文档需审查 + 人类批准后才实现；验证局判定以游戏内状态变化为准（OP1-OP6 口径）

## acceptance（操作逻辑）

- OP-A1：一局内工厂 idle 最长段显著缩短（对照 W8'' 的 120900/200100 帧），produce 落地数 ≥ 显著提升（如 ≥10）
- OP-A2：OP2 判据（储蓄窗口占比 ≤15%）PASS 或显著改善并由审查判定是否达标
- OP-A3：无副作用回潮：无重复建造、无请求风暴（pendingIntentsDepth 0、无 404 风暴）、H2 fallback 仍 ≤5%
- OP-A4：AC3/AC5/AC7/AC9 保持 PASS（SHA 四角闭合新版本）
- OP-A5：F-REV-3 收口：battlefield SSE wall 间隔 p90 ≤2s（同一局实测）

## 尾注

- rusted-warfare-esports 的 255 条编目全文并入现有 9 个 Skill 切片属内容层扩展，本任务只取其
  生产/重试/强制消费三条规则落进代码，其余留后续任务。
