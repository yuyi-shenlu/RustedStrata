# B11 LLM Agent Skeleton (Phase 1)

《铁锈战争》RTS 游戏的最小 LLM Agent 骨架。严格复用 reference_agent.py
的 while-budget 主循环 + epoch 守卫 + pending 重放 + audit 闭包，只替换
其中的硬编码策略部分为：后台 LLM 线程 (daemon) + queue.Queue 指令消费 +
fallback 最小动作。

## 目录结构

```
B11_llm_agent/
├── agent.py          主入口（复用 reference_agent 骨架 + LLM 集成）
├── config.py         所有可配置项，env var 可覆盖
├── llm_client.py     LLM 后端封装（external_api / local_ollama）
├── prompt.py         STRATEGY_SCHEMA v1 定义 + 战场摘要构造
├── strategy.py       LLM JSON 解析校验 + SDK 请求翻译
└── README.md
```

## SDK 路径要求（必须）

agent.py 通过 sys.path 动态查找 SDK 的 `client.py`，查找顺序：

1. `AGENT_SDK_PATH` 环境变量（最优先）
2. 默认路径 `../agent-sdk` （即 B11_llm_agent/ 的同级目录）
3. 当前工作目录
4. B11_llm_agent/ 的父目录
5. B11_llm_agent/ 自身

**部署时必须确保以上任一位置存在 `client.py`。** 推荐在启动前设置：

```bash
export AGENT_SDK_PATH=/absolute/path/to/agent-sdk
```

## B09 启动契约（与 reference_agent 100% 一致）

```bash
python agent.py --out <agent_output_dir> --ready <ready_marker_path>
```

三个运行时 env var（由 B09 管理器注入）：

| 变量 | 说明 | 来源 |
|---|---|---|
| `B05_URL` | 本机 loopback HTTP 地址（`http://127.0.0.1:port`） | B09 JVM 启动时生成 |
| `B05_TOKEN` | Bearer token（≥32 字符，不含空白） | B09 JVM 启动时生成 |
| `B06_CLIENT_WALL` | 墙钟预算（秒，默认 650） | b09_game.py 读取 |

Agent 输出目录包含：
- `public.jsonl` — 所有 HTTP 调用审计日志（自动走 client.redact 脱敏）
- `telemetry.jsonl` — 每 15s 一次的状态快照
- `summary.json` — 最终汇总（失败原因、墙钟秒数、submit 计数等）
- ready marker 文件（5 字段：publicReady / apiVersion / worldEpoch / playerId / clientPid）

## LLM 配置（Phase 1 可选）

当 `B11_LLM_BACKEND` 为空或 unset 时，Agent 退化为纯 fallback 模式（每帧
做一次指挥中心短距离 move）。设置后启用后台 LLM 线程。

### external_api 模式（推荐，无 GPU 依赖）

```bash
export B11_LLM_BACKEND=external_api
export B11_LLM_API_URL=https://api.openai.com/v1/chat/completions
export B11_LLM_API_KEY=sk-xxxxxxxxxxxxxx
export B11_LLM_MODEL=gpt-4o-mini
```

### local_ollama 模式（需要本地 Ollama）

```bash
export B11_LLM_BACKEND=local_ollama
export B11_OLLAMA_HOST=127.0.0.1
export B11_OLLAMA_PORT=11434
export B11_LLM_MODEL=qwen2.5:7b
```

### 其他可调参数

| 变量 | 默认 | 说明 |
|---|---|---|
| `B11_LLM_INTERVAL_SEC` | 30 | LLM 后台循环间隔（秒） |
| `B11_LLM_MIN_GAP_MS` | 30000 | 两次 LLM 触发的最小游戏时间间隔（ms） |
| `B11_LLM_TIMEOUT` | 15 | 单次 LLM 请求超时（秒） |
| `B11_STRATEGY_EXPIRE_TICKS` | 300 | 生成战略的有效期（游戏帧 ticks，~10s @ 30fps） |

## LLM 输出 JSON Schema（STRATEGY_SCHEMA v1）

```json
{
  "decision_type": "single_action",
  "target_actor": "commandCenter | anyBuilder | anyLandFactory | ...",
  "action_kind": "move | build | production",
  "params": {
    "target_position": {"x": 数字, "y": 数字},
    "build_type": "landFactory | turret | ...",
    "production_type": "tank | plane | ..."
  },
  "reasoning": "内部思考过程，Python 代理不执行"
}
```

解析失败或翻译失败不影响主循环——会自动 fallback 到最小动作。

## LLM token 用量与成本追踪（T-20261218-001）

每次 LLM 调用成功返回后，`llm_client.call()` 会在线程局部累计本次响应里的
`usage`，`agent.py` 读取后写入审计与单局汇总（字段均为新增可选字段，不影响旧
日志消费者；不记录 prompt 全文或密钥）。

### 逐次调用：`public.jsonl`

每次 LLM 调用写一条 `daemon_A_llm_usage` / `daemon_B_llm_usage` 审计事件
（`chat_completions` 路径一次 cycle 为 1 个 HTTP 请求；`responses` 路径一个
cycle 的多次续轮请求会在同一条事件里累计）：

| 字段 | 含义 |
|---|---|
| `frame` | 触发决策的游戏帧 |
| `model` | `config.DEEPSEEK_MODEL` |
| `requests` | 本次 `call()` 实际发出的 HTTP 响应数 |
| `prompt_tokens` / `completion_tokens` / `total_tokens` | 输入 / 输出 / 总 token（兼容 chat `prompt_tokens` 与 Responses `input_tokens`） |
| `cached_prompt_tokens` | 命中上下文缓存的输入 token（`prompt_cache_hit_tokens` 或 `prompt_tokens_details.cached_tokens`） |
| `reasoning_tokens` | 推理 token（`completion_tokens_details.reasoning_tokens`，已包含在 completion 内） |

失败（超时 / HTTP 4xx/5xx）没有成功响应的 usage，不计入；`decision_shadow.jsonl`
不写 usage，避免同一 cycle 多个 intent 记录重复计数——以 `daemon_X_llm_usage`
为唯一逐调用账本（可用 `frame` 与 shadow / 动作日志关联）。

### 单局汇总：`summary.json` → `llmUsage`

`summary.json` 新增 `llmUsage`：

```json
{
  "model": "deepseek-flash",
  "calls": 139,
  "requests": 139,
  "prompt_tokens": 0,
  "completion_tokens": 0,
  "total_tokens": 0,
  "cached_prompt_tokens": 0,
  "reasoning_tokens": 0
}
```

### 成本与效果口径

- 成本按服务商当期价格换算：`prompt_tokens`（区分 cache 命中/未命中价差）与
  `completion_tokens`（如需区分 reasoning 按服务商口径）分别乘单价；代码不硬编码价格。
- 效果指标与 token 同局对齐看：`llmSubmittedEnvelopes` / `llmSubmittedByKind` /
  `skillLedger` / replay 终局（拆 CC、建筑与单位存活）等，用“每千 token 产出”
  或“达成同一效果的总 token”比较不同模型/提示/技能配置，支撑“更少成本打出更高效果”。
- 优化方向示例：降低重复技能文档导致的 `prompt_tokens`、提升
  `cached_prompt_tokens / prompt_tokens` 缓存命中率、减少无效 cycle 的
  `requests` 与失败重试。

## 日志与安全

- **所有 token 不走 stdout/stderr**：B09 会 redirect 到 client.log
- **所有审计日志走 `client.redact()` 脱敏**：public.jsonl / summary.json 中
  的 B05_TOKEN 会被替换为 `[credential-redacted]`
- **不写任何临时文件**：只写 `--out` 目录内的 4 个产物
- **daemon 线程**：LLM 后台线程在主进程退出时自动终止，无显式 join

## 约束清单（来自任务卡）

| 约束 | 状态 |
|---|---|
| SDK client.py 不修改 | 只 import |
| 新代码放 B11_llm_agent/ | 是 |
| B09 启动契约与 reference_agent 一致 | 是（CLI + env var 全一致） |
| LLM 日志走 audit + redact | 是 |
| 服务器无 GPU | 默认 external_api，可选 Ollama |

## 回执 v2 与重复治理口径（ARCH-20261218-003 / T-20261218-003）

跨 daemon 的 user 尾回执（`-- recent actions` 块）升级为「语义化结果回执」：
只提供事实、不拦截/不丢弃任何 LLM 意图（`_consume_dedup_gate` 仍恒
`("submit", False)` 并记 `llm_intent_dedup_open_passthrough`）。

### 开关（config.py / 环境变量）

| 环境变量 | 默认 | 说明 |
|---|---|---|
| `B11_RECEIPT_MODE` | `semantic` | `semantic` 新渲染 / `legacy` 旧渲染（逐字节等价，回退用）/ `off` 不回执；非法值回退 `semantic`（直接调 `render_last_receipt(mode=...)` 的非法值同样回退 semantic；省略 mode 时默认 legacy 以兼容旧调用） |
| `B11_RECEIPT_MAX_CHARS` | `1600` | 回执块字符上限（`<=0` 不限）。超限时从末尾丢弃整条回执行（回执行不拆行）；预算连首条回执行也放不下时**仅保留标题行**；标题行本身超过上限则截断至 `max_chars` |
| `B11_RECEIPT_TTL_SEC` | `90` | 只渲染 `now - ts <= TTL` 的条目（`<=0` 不过滤；缺 `ts` 的旧条目保留） |
| `B11_CTX_RECEIPT_MAX` | `10` | 最多行数（`<=0` 时 semantic 返回空串） |

### 数据流

1. daemon deposit 意图时**先**写 `status="pending"` 回执（`_append_receipt_pending`，
   含 `sig/rid/http/actor/skill/frame/ts/daemon/kind/fp/detail`），再入队
   （避免消费循环先取走导致回执永远 pending）。
2. 队列溢出丢弃最旧条目时，把对应回执标为 `dropped: pending_overflow` /
   `deferred_overflow`。
3. consume 提交后 `main()` 调用 `_receipt_writeback(state, env, reply)` →
   `_update_receipt_result`，按 `intent_id` 回写真实 HTTP 结果：
   - `200 → ok`；非 200 → `rejected`；
   - `reason` 取 `reply.data.error` 或 `result`，**先清洗并截 48 字符**，若
     `retryable=true` 再追加 `(retryable)`（总长 ≤59）；渲染侧清洗上限 64 以保留后缀；
   - `dropped` 显式状态的 `reason` 同样清洗截断；
   - 只更新 `status=="pending"` 的条目（终态永不覆盖）；回写异常写
     audit `receipt_writeback_error`（不再静默 `pass`）。

### semantic 渲染格式

```
-- recent actions (global, newest first; facts only -- use these states when choosing the next action)
  1. build b_extractorT1 builder=7 @(470,1070) -> 400 rejected: action_unavailable(retryable) [daemon A+B, x2, f1614]
  2. attack_unit [60,63,65] -> target=9 -> 200 accepted [daemon A+B, x2, f1700]
  3. train u_c_tank factory=67 -> 200 accepted [daemon B, f1702]
```

- 行：`  {i}. {sig|label} -> {status_txt} [daemon {A|A+B|?}, xN, f{frame}]`
  （`xN` 仅组内计数 >1 时出现；`f{frame}` 取代表条目即组内最新条目，缺失省略）。
- 状态文本：`pending` / `{http} accepted`（无 http 旧条目 `200 accepted`）/
  `{http} rejected: {reason}`（无 http 旧条目 `rejected: {reason}`）/
  `dropped: {reason}`。
- 归并键：`sig` 优先，缺失回退 `fp`，再回退 `kind:detail`；`sig` 由
  `agent._receipt_sig(tool_name, args)` 规范化（单行、≤72 字符；缺失参数/非法坐标
  省略该项；`subjects` 去重后按数值序排序（非数值按字符串），>6 个取前 6 + `+N`）。
- 标题为正面事实陈述（`facts only -- use these states when choosing the next action`），
  不再使用 "avoid blind repeats" 否定式措辞；`legacy` 模式保留旧标题逐字节不变。

### 回滚

- 轻量：`B11_RECEIPT_MODE=legacy`（无需改代码立即回到旧回执输出）或 `off`。
- 完整：从 `code/backups/receipt_v2_20261218/` 恢复改前文件并清 `__pycache__`。

### 重复治理度量口径（`work_dup_audit/metrics_dup.py`，只读）

- 主指标（消费侧真冗余）：`dedup_open_passthrough / intent_deposited`。
- 窗口重复：相同 `sig` 在 W=300 帧内再次出现（按第二次起计）；
  `window_repeat_prev_other_daemon` 与 `window_repeat_prev_same_daemon` 两个
  分解**重叠、非互斥**，不得相加当分解。
- 旧整局签名口径（仅披露）：`action_calls − distinct_sigs`。
- 诊断：`post_receipt_repeat`（重复调用方 daemon 在上次出现与本次重复之间
  是否有过一次 `daemon_X_llm_input`，即是否可能已看到回执）。



## 双线程角色分工（经济部长 A / 军事部长 B，ARCH-20261218-005-ROLE-SPLIT v1.2.1 / T-20261218-005）

### 开关

- 沿用既有环境键 `B11_ROLE_SPLIT`：`"0"`（默认，行为与旧版逐字节一致）/ `"1"`（启用角色分工）；非法值归一为 `"0"`。
- 角色分工**仅在同时满足**下列条件时生效：`B11_ROLE_SPLIT=1` **且** `B11_CTX_MODE=history` **且** `B11_SKILL_LAYER_ENABLED=true` **且** 对应角色手册存在。
  任一条件不满足 → 该 daemon 走原路径（legacy / W7 回退 / 无角色降级），并在首次命中时写一条审计：
  `role_split_requires_history_ctx`（CTX_MODE 非 history）或 `role_split_fallback_missing_manual`（手册缺失）。

### 角色手册（新增目录 `code/b11_agent/roles/`）

- `roles/economy_commander.md` —— A·经济部长手册（10_opening_economy / 20_expansion / 30_tech_upgrade / 40_production + 99_fallback）。
- `roles/military_commander.md` —— B·军事部长手册（90_emergency / 60_defense / 70_combat_attack / 80_logistics / 50_recon + 99_fallback）。
- 手册是纯文本文档，**不入 `skills/` 树**（skills 树 44 文件与既有自检断言零改动），内容带证据等级（L0/L3/L4）标注。
- `note` 工具只进审计（meta-only），不进入共享回执；跨线程可见的事实只有共享战场切片与共享动作回执（带 `[daemon A]`/`[daemon B]` 标签）。

### 静态前缀与候选过滤

- `prompt.build_static_prefix(role=None)`：与旧版逐字节等价（48,534 字符，SHA `0f941c18…`）。
- `prompt.build_static_prefix("economy"|"military")`：各自独立前缀 = 角色协议 + 本角色手册 + **仅本角色 Skill 文档** + 共享 `action_boundary.md`，
  版本行 `CTX_PREFIX=static/ctx-v1-role-{role}`；两份前缀分别命中 DeepSeek 前缀缓存。
- 手册缺失时固定顺序为：先查手册可用性 → 不可用则直接返回无角色基线（不读也不写 role 缓存键）→ 可用才查/写 role 缓存。
- 候选过滤发生在上下文构建之前（提示层）：A 只保留经济类 Skill + `99_fallback`，B 只保留军事类 Skill + `99_fallback`。
- **不拦截/不丢弃任何 LLM 意图**（`_consume_dedup_gate` 恒 `("submit", False)`）；**不裁剪工具 schema**（两 daemon 仍 15 工具全量）。

### 审计

- `daemon_<id>_llm_input` 在角色生效时追加 4 个字段：`role`、`prefix_sha16`、`prefix_len`、`cand_ids`；角色未生效时该行与旧版逐字节一致。

### 测试

- `PYTHONDONTWRITEBYTECODE=1 python3 -B test_role_split.py`（T01–T13，独立用例）。
- `run_selfcheck.py` 新增 C29a–l（12 项，含运行时 stub daemon A/B 与回退路径）；期望 **155/168 PASS、13 FAIL**（13 项基线集合不变）。
- 回滚：`B11_ROLE_SPLIT=0`（默认即等价），或从 `code/backups/role_split_20261218/` 恢复改前文件并清 `__pycache__`。
