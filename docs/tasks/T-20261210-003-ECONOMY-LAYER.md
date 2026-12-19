# T-20261210-003 任务卡：经济层调参（OP2 最后一公里：收入≫投放、扩张停滞）

| 字段 | 内容 |
|---|---|
| task_id | T-20261210-003-ECONOMY-LAYER |
| title | 治"真实囤钱"结构：LLM 扩张/生产投放速率追上收入速率，OP2 主判据 97.3%→≤15% |
| created_at | 2026-12-10 |
| owner | PM → 架构师 → 审查 → 人类批准 → 工程师 → 验证（一局） |
| current_state | ANALYZING（任务卡即 PM 分析） |
| retry_count | 0（上限 2 轮） |
| priority | P0（Skill 化主线开放的最后一个硬门） |
| 前序 | T-20261210-002 已 COMPLETED（机制层：dedup 豁免门控全部达标） |

## objective

op2r2 局（四角 SHA agent=f880d89d/strategy=e886f99c/prompt=d3ae92b9/config=1d66700b）证明：
机制层修复后工厂不再空转（idle 6,647 帧、produce 落地 92、46 次生产切换），但**真实终局 credits
≈198,136（-13%）**、大额储蓄窗口占比 97.3%——LLM 只在单一工厂反复产兵，**不扩张**（不建第二
工厂/不补矿/不升 T2），投放速率 ≪ 收入速率。本任务让 LLM 学会"钱多就扩张"，把 OP2 主判据
压到 ≤15%（或由审查以新数据裁量达标线）。

## baseline_diagnosis_refs（门禁 A，非空）

1. REV-20261210-002-IMPL-01 §5 F-EX-1（witness 重算：终局 198,136、主判据 97.3%、囤钱结构未变）
2. op2r2 局 witness/telemetry 全量数据（服务器 tmp/b09/op2r2*，751 采样帧 0..225,000）
3. esports skill 强制消费条款：SKILL.md P1"credits>5000（duel）强制消费"+ references/situation-catalog.md
   B 组经济处境（扩厂/升 T2/双线生产的判据与证据等级）
4. W8Q 报告历史：W7 30.8 万→W8' 19.1 万→W8'' 22.8 万→op2r2 19.8 万（四局终局 credits 演进）
5. analysis/w7_operation_logic.py + op_recheck_w7.py（判定口径权威）

## core_hypotheses（门禁 B）

- H1「LLM 不扩张是 40_production/20_expansion 切片缺乏'单一工厂满载/credits 高位'的显式触发信息」——
  unverified_minimal_probe：从 op2r2 witness 重现 LLM 决策序列，统计 40_production 选中周期里
  切片渲染文本是否包含"你有 X credits、只有 1 工厂、矿点未满"类信号。判定：找到信息缺口。
- H2「rule_router 已有 FORCE_SPEND_LIMIT=5000 加权但权重不足以改变 LLM 行为 / 或切片可见但
  LLM 忽视」——unverified_minimal_probe：对照 op2r2 中 credits>5000 的周期数与 20_expansion/
  30_tech_upgrade 候选与选中次数。判定：区分"路由没给候选"vs"给了不选"。
- H3「提高扩张类 skill 权重 + 切片显式'剩余矿点/工厂并行度'提示 + 生产节流（单一工厂队列深
  ≥N 时停止 exempt）能把投放拉到收入量级」——unverified，一局验证。

## scope_in

- rule_router 权重/触发条件（40_production 与 20_expansion 的 credits 档联动）
- prompt.py 切片：40_production/20_expansion 增补"经济状态板"（credits 流速、工厂并行度、空矿数、
  扩张建议行）
- strategy 层生产节流：单工厂队列深 ≥N 时不豁免同参数 produce（防"只往一个工厂堆兵"）
- 一局验证（op2r3 或新 runId），OP2 主判据 + OP-A1/A3/A4/A5 回归

## scope_out

- 不改 dedup 豁免机制本体（T-20261210-002 交付物）
- 不改 llm_client.py / client.py / agent-sdk / game-lib.jar / skills 目录
- 不动 B11_SCOPE_BYPASS / B11_ROLE_SPLIT 语义（默认档不变）
- 255 条编目全文并入仍留后续

## constraints

- API key 不打印不落盘；一次只跑一局；不碰 cpuset；不 kill 采集/dashboard（dashboard 重启仅限
  tail 新局需要）
- 架构需审查 + 人类批准；判定以游戏内状态变化为准（OP 口径）

## acceptance

- OP-E1：OP2 主判据（帧>56,250 且 credits>50k 占比）≤15%，或较 97.3% 的量化改善由审查裁量达标
- OP-E2：扩张证据：局内第二工厂落地或 extractor ≥3 或 T2 升级发生（游戏内状态变化）
- OP-E3：无回潮：OP-A1（idle 最长段 <2 万帧量级）/OP-A3（fallback ≤5%、无 404 风暴、depth 0）保持
- OP-E4：四角 SHA 闭合新版本；有效局前置门（两开关=0、uncaught=0、envelope>0）
- OP-E5：终局 credits 显著低于 198,136（由审查量化裁量，如 ≤100k 或收入投放差收窄 ≥50%）

## 尾注

- 工程师申报数据误读教训（F-EX-1）已固化：验证数据一律以 witness/telemetry 全量为权威口径，
  public.jsonl 截断序列不得作为终值来源（写入架构文档测试策略）。
