# IMPL-20261210-002 实现报告：OP2 生产重试修复（esports skill 规则并入 strategy 层）

```yaml
impl_report_id: IMPL-20261210-002-OP2-PRODUCTION-RETRY
task_id: T-20261210-002-OP2-PRODUCTION-RETRY
implementer: engineer-b11-op2
architecture: rebuild/ARCH-20261210-002-OP2-PRODUCTION-RETRY.md（v1.2.2，approved；v1.2.2 = 一局实证返工，见 §5/§6）
review_basis: rebuild/REV-20261210-002-ARCH-01.md（F-REV-1/2 必改 + F-REV-3~6 已随实现落实）
date: 2026-12-10
verdict: PASS（自检 71/71 + 一局验证数据见 §6；OP 终判归执行审查）
correction: |
  【2026-12-10 终审更正（F-EX-1，见 REV-20261210-002-IMPL-01 §5）】本报告 OP-A2 数据有误：
  "终局 credits 112,893 / -50%"取自被 32MiB 截断（帧 130,909）的 observe 序列尾值，非终局值。
  审查员以完整 witness state-samples（751 采样）重算：真实终局 credits ≈198,136（-13%），
  OP2 主判据（帧>56,250 且 credits>50k 占比）= 548/563 = 97.3% → OP-A2 终判 FAIL。
  闭环对账公式 366−182−84=100 本身成立。OP-A1/A3/A4/A5 终判 PASS。
  人类裁决：本任务按 (a) 口径收口（机制验收 PASS、OP2 硬门未达标），经济层另立 T-20261210-003。
```

---

## 1. 文档修订落点（步骤 0，F-REV-1~6 全落实，ARCH v1.2.0 → v1.2.1 approved）

| F-REV | 落点 |
|---|---|
| F-REV-1（必改） | §4.3 gate 判定 2 改帧基准：`frame − last_progress_frame >= PRODUCE_RETRY_IDLE_FRAMES(=1400)`，fold 只维护 last_progress_frame（三查非空→刷新，全空→保持，缺字段→保守按有进展）；§4.1 常量更名 `PRODUCE_RETRY_IDLE_FRAMES=1400`（废止 IDLE_CYCLES=3）；§3 图/§5 参数表/R2 同步；C13a/b/c/f 断言按帧基准复算 |
| F-REV-2（必改） | §4.2 补 submit 后入桶规则（常规提交含 produce 首提无条件入桶 / 仅豁免提交跳过）+ C13c 显式断言（豁免后 5s 内同参数→仍 skip 且桶时间戳刷新） |
| F-REV-3 | §2.2 漂移表补第 5 处（agent.py:267-270 anchor_x/anchor_y，inert，处置=保留随 .preop2fix 覆盖）；V7 行号更正 :299-306 |
| F-REV-4 | §4.3 idle 双查扩三查（productionQueue+waypoints+tasks），写明保守取舍；C13d 补 tasks 非空形态 |
| F-REV-5 | §4.6-③(b) enrich_owned_units 调用点圈进 B11_ROLE_SPLIT=1（=0 不执行），原 except Exception 静默兜底删除 |
| F-REV-6 | §2.1 telemetry 措辞更正（15s 节流，agent.py:1138-1153） |

status → approved（v1.2.1），变更日志 v1.2.1 行已记。实施注：§4.2 判定抽为 agent.py 模块级纯函数 `_consume_dedup_gate`/`_consume_record_submit`（架构 §4.2 实施注批准），供 C13 对真实 consume 路径离线断言。

## 2. changed_files + SHA

| 文件 | 改造后 SHA256（前 8） | 说明 |
|---|---|---|
| agent.py | f880d89d | 快通道1 删除→带门控豁免（_consume_dedup_gate/_consume_record_submit）；角色档 _apply_role_split 开关短路（=0 恒等，candidates 显式判空，NameError 兜底删除）；enrich 调用点 ROLE_SPLIT=1 门控；V7 audit 截断（system_prompt_len + context_preview ≤1500）；scope_bypass_active 事件落 audit；telemetry 加 dedupSkipped/dedupExemptProduce |
| strategy.py | **e886f99c（终版，v1.2.2）**；v1.2.1 中间版 b8914cd5 | new_ledger +produce_watch；ledger_observe 尾部 produce_watch fold（帧基准三查）；+produce_retry_allowed（fail-closed；**v1.2.2：tasks 缺失=空**，productionQueue/waypoints 缺失仍 fail-closed）；+enrich_owned_units（~20 行纯内存）；validate_skill_scope V5 旁路 → B11_SCOPE_BYPASS 门控（=1 保留漂移行为 + scope_bypass_active 事件；=0 回填 :1286 起原实现，死代码删除法） |
| prompt.py | d3ae92b9 | 40_production 切片工厂视图（id|type|queue|wp|tasks|状态|last_train，≤6 行）；角色函数重复定义删成一份（保留生效版） |
| config.py | 1d66700b | +7 常量：B11_SCOPE_BYPASS/B11_ROLE_SPLIT（默认 "0"）、B11_PRODUCE_RETRY_IDLE_FRAMES=1400/MIN_GAP_WALL_SEC=5.0/MIN_GAP_FRAMES=1500/MAX_PER_GAME=120、B11_AUDIT_CONTEXT_PREVIEW_CHARS=1500 |
| tools.py | 11ba3064（不变） | 零改动（承诺兑现） |
| llm_client.py | e0ef9eea（不变） | 零改动 |
| run_selfcheck.py | 本地 work_skill_impl | +16 断言（C13 组 10 含 C13a-pre/C13i + C14 组 6 含 C14a2） |

漂移态备份（服务器 /root/rw/b09_probe/sdk/b11_agent/）：
- agent.py.preop2fix = 0f1ac1d7…、strategy.py.preop2fix = 688c7f48…、prompt.py.preop2fix = 7d467a9c…（cp -p，SHA 取证复核一致）
- 改造前五文件 SHA：agent=0f1ac1d7 / strategy=688c7f48 / prompt=7d467a9c / tools=11ba3064 / config=982faa04 —— tools/config 与 W8'' 终态逐字节一致，零改动承诺成立。

## 3. tests_executed（真实执行）

### 3.1 本地（work_skill_impl，Windows，零网络）
- py_compile 改造四文件：PASS
- run_selfcheck.py 全量：**72/72 PASS, 0 FAIL**（原 56 全回归 + C13a-pre/C13a-h/C13i/C14a/C14a2/C14b/C14c/C14d/C14e 16 新增）
- C13/C14 均对真实代码路径执行：_consume_dedup_gate/_consume_record_submit（真 consume 分支）、produce_retry_allowed（真 gate）、ledger_observe fold（真 fold）、validate_skill_scope 开关矩阵（真裁决）、C14e 复用 C11 stub 驱动真实 daemon_loop 的 audit 行
- 过程缺陷 2 起：① C14d 首版 build 负例只调一次（新桶首提必放行）→ 修正为两次调用断言第二次 skip；② C13i 首版用 actorId="17" 的 env 配 actor="3" 查询（gate 按 env.intent.actorId 查 watch）→ 修正为 CC env

### 3.2 服务器（/root/rw/b09_probe/sdk/tmp/skill_selfcheck，python3，零网络）
- harness/b11_agent 为指向 SDK 正本的符号链接 → 服务器自检即验证部署正本
- v1.2.1 部署后：71/71 PASS；v1.2.2 部署后重跑：**72/72 PASS, 0 FAIL**（EXIT=0）
- py_compile 六文件：COMPILE_OK

## 4. 部署记录

- 上传四文件 → /root/rw/b09_probe/sdk/b11_agent/；__pycache__ 两处清理；SHA 留档见 §2
- dashboard 重启：旧 PID 391815（TERM 无效 → SIGKILL，属步骤授权的 dashboard 自身重启）→ 新 PID 412264，tail op2r-attempt-001 public.jsonl，`/battle?token=bw2026live` HTTP 200；采集进程与游戏进程未触碰

## 5. 跑局（op2r → 返工 → op2r2，两局先后串行）

- 第 1 局 spec：research/rounds/op2r-skill-20261210/A01-spec-op2r.json（w8q 模板复制；runId 更名；SHA256_changed_files=改造后新 SHA 四角；changed_files_note 记录开关钉值口径）
- 返工局 spec：research/rounds/op2r2-skill-20261210/A01-spec-op2r2.json（同模板，strategy SHA 更新为 e886f99c，note 追加 v1.2.2 返工说明）
- 开关机制：config.py 启动时读 os.environ（默认即 "0"）；两局启动命令均显式注入 `B11_SCOPE_BYPASS=0 B11_ROLE_SPLIT=0`（setsid env 前缀，agent 子进程 /proc/*/environ 实证两开关=0）→ R4 前置门满足
- 一次只跑一局：两局启动前均 ps 断言无其它 b09_game；duel，outerRateMultiplier=6.25，safetyWallSeconds=650
- 启动异常备注：paramiko exec_command 通道超时 3 次（setsid 后台命令不回传 echo），按预案"容忍超时后另行检查"，各次对局均实际成功启动

## 6. 一局验证数据（OP-A1~A5 初判，终判归执行审查）

跑了**两局**（duel，6.25 节流，一次只跑一局，先后串行）：

### 6.1 第 1 局 op2r-skill-20261210（v1.2.1 代码）——返工触发局，行为实证

- runId=op2r-skill-20261210，reason=world_closed，wall 600.2s，frame 224423
- **dedupExemptProduce=0**；produce 落地 3；agent 全程未建成工厂（ownedUnits 仅 commandCenter/extractorT1/builder）；LLM 185 次 CC idle 同参数 train(u_builder) 被 dedup 吞 182 次（audit deposits: produce×185 全 actor='3'）
- **根因取证**：真实引擎 observe schema **无 tasks 字段**（CC 5546/5546 样本缺 tasks；landFactory 同构）——v1.2.1 gate 把"tasks 缺失"按 fail-closed 处理 → gate 恒拒绝。即 ARCH v1.2.2 修订依据（审查 F-REV-4 选项二"写明 omit 依据"路线正式采纳）
- 附带发现：唯一一次 b_landFactory（frame 130062）提交 200 但终局无工厂；引擎回执终态缺失（latestRequestResults 全 unknown，既有行为）
- 该局无 uncaught_exception、两开关=0、envelope>0 → 有效局；OP-A1/A2 未测得工厂场景（不判）

### 6.2 第 2 局 op2r2-skill-20261210（v1.2.2 终版代码）——终验局

- runId=op2r2-skill-20261210，reason=world_closed，wall 600.2s，frame 224152
- 四角闭合（OP-A4）：spec / manifest / 磁盘 / summary.sourceSHA256 = agent f880d89d…、strategy e886f99c…、prompt d3ae92b9…、config 1d66700b…、tools 11ba3064（不变）✓
- 前置门：两开关=0（spec note + /proc/415201/environ 实证）✓；envelope=100>0 ✓；audit 无 uncaught_exception 行（注意：本局 public.jsonl 触及 32MiB cap 尾部丢行，见 §7）✓
- 闭环对账（counts 内存视角）：deposited 366 − dedupSkipped 182 − dedupExemptProduce 84 = submitted 100 ✓（audit 行尾部被 cap 截断，telemetry/summary 计数完整）
- **豁免机制在线**：dedupExemptProduce=84（audit 已写入部分 48 条：工厂 #19 ×46、CC ×2；豁免首帧 7455、末帧 131884）
- **OP-A1 初判 PASS**：landFactory #19 全程存在，queue0→>0 生产切换 46 次；工厂最长 idle 段 **6647 帧**（9505..16152，≈17.7s game；对照 W8'' 120900/200100 帧）；produce 落地 **92**（全 200；对照 W8'' 6、目标 ≥10）。CC 最长 idle 72755 帧（开局段；主生产转入工厂后节奏健康）
- **OP-A2 初判：显著改善、未达 PASS 线（归审查终判）**：终局 credits **112,893**（对照 W8'' 227,872，-50%）；最后 25% 时间窗口 credits min 84,091 / mean 98,691——仍高于"≤15% 峰值储蓄"线，储蓄窗口占比口径不满足 ≤15%
- **OP-A3 初判 PASS**：duplicate_build_target=2（=W8'' 基线 2，无回潮）；pendingIntentsDepth 全程 max=0；http 404=0；fallbackSubmitted=3/100 envelope = 3% ≤5%；outOfScope 可测——outOfScopeSkillCount=0 为真实测量（validate_skill_scope 原语义经 C3/C12d/C14a 断言 + 第 1 局同代码实测产生 12 次 tool_out_of_scope 证明测量通道在线，非 vacuous）
- **OP-A5 初判 PASS（F-REV-3 收口）**：局中实测 SSE 120s：347 events，wall 间隔 p50=0.346s / **p90=0.371s** / p95=0.378s / max=0.395s，>2s 空洞 0（≤2s 线大幅达标）
- **H2 初判 PASS 方向**：豁免落地显著提升（6→92）且无风暴（depth=0、404=0、dup=2）
- **H3 初判 PASS 方向**：40_production 被选中 89 周期（skill_submit_counts：opening 8/expansion 3/production 89），LLM 生产行为持续多样化（工厂 46 次生产切换），无 W8'' 式 272 意图 6 落地退化

## 7. known_issues / deviations / remaining_work

### known_issues
1. **op2r2 局 public.jsonl 触及 32MiB cap**（33554407/33554432，logTruncated=True）：尾部 audit 行被丢（audit 豁免事件 48 vs counts 84 的差异即此；W8'' 已知现象，大头是 GET /v1/observe 全量行而非审计——V7 截断后 system_prompt 不再全文落）。对账以 telemetry/summary 内存计数为准（完整）。
2. OP-A2：终局 credits 112,893，储蓄窗口口径初判未达 ≤15% 线（相对 W8'' 显著改善 -50%），归执行审查终判；如需继续压缩可后续调 PRODUCE_RETRY_MIN_GAP/IDLE 参数（本任务不改）。
3. CC 开局段 idle 72755 帧（豁免 2 次）：CC 生产在 LLM 决策中的优先级问题，属路由/行为层，本任务范围外。
4. 引擎回执终态缺失（latestRequestResults 全 unknown、b_landFactory 200 未落地）：既有引擎/回执链路行为，非本次改动引入。
5. B11_SCOPE_BYPASS=1 / B11_ROLE_SPLIT=1 两漂移保留档未经任何验证局（R5 已标注，验收局互斥钉 0）。

### deviations
- dashboard 旧进程（PID 391815）SIGTERM 被忽略 → SIGKILL（步骤 4 授权的 dashboard 自身重启场景）；采集进程/游戏进程未触碰。
- 两局启动命令均遇 paramiko 通道超时（setsid 后台不回传 echo），按预案"容忍超时后另行检查"，两局均实际成功启动（ps+environ 实证）。
- 架构文档 v1.2.1 → v1.2.2 返工（tasks 缺失语义），第 2 局为终验局；任务卡 retry 额度 1/2。
- 自检断言数 72（任务计划 69）：多出 C13a-pre/C14a2 两条衔接断言。

### remaining_work
- OP-A1~A5 终判归执行审查（本报告数据均为初判口径）。
- 255 条 esports 编目并入 9 Skill（任务卡尾注，后续任务）。
- public.jsonl 32MiB cap 的 observe 行体积治理（潜在后续任务，与本修复正交）。
- 漂移第 5 处（agent.py:267-270 anchor 注入）按 F-REV-3 处置保留（inert，随 .preop2fix 全文件备份覆盖）。
