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
