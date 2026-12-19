# LLMBRIDGE spool 文件协议（IMPL-20261211-004）

DeepSeek 欠费（402）不充值，改由 **pilot（team-lead 的子 agent）** 通过本文件协议
直接接管 b11_agent 的 LLM 决策。桥接服务 `bridge_server.py`（纯 stdlib）监听
`127.0.0.1:33188`，在 agent daemon 与 pilot 之间落盘中转。

```
agent daemon (llm_client.py, OpenAI 兼容)
   │  POST http://127.0.0.1:33188/v1/chat/completions
   ▼
bridge_server.py ──落盘──► spool/pending/<id>.json
   ▲                            │ pilot 轮询读取（完整 prompt）
   │ 原样返回 OpenAI 响应        ▼
   └◄──spool/replies/<id>.json（pilot 写入决策）
```

## 目录布局（服务器）

```
/root/rw/b09_probe/sdk/tmp/b09/llm_bridge_spool/
├── pending/   待决策请求（pilot 工作队列）
├── replies/   pilot 写入的回复（bridge 领取后归档）
├── stale/     被更新请求取代的旧 pending / 超时请求 / 无效回复
└── done/      已完成配对归档（<id>.request.json + <id>.reply.json）
```

## 请求文件 `pending/<id>.json`

`<id>` = `YYYYMMDDHHMMSS-<8hex>`。内容为 agent daemon 发出的 OpenAI
chat/completions 请求体**逐字节原样**：

```json
{
  "model": "…",
  "messages": [
    {"role": "system", "content": "<SKILL_SYSTEM_PROMPT>"},
    {"role": "user", "content": "<路由候选 + 经济板 + 出口事实行 + 战场上下文>"}
  ],
  "tools": [ {"type":"function","function":{"name":"select_skill",…}}, … ],
  "tool_choice": "auto",
  "thinking": {"type": "disabled"},
  "user_id": "rw-agent-daemon-A"
}
```

要点：
- `messages[1].content` 含完整世界状态 + skills 上下文（路由候选 skill 列表、
  经济状态板、建议行）。**pilot 必须读完整 prompt 再决策**。
- `tools` 是本轮允许的 function schema：首工具恒为 `select_skill`，其后是该
  skill 作用域工具。Pilot 输出的 tool_calls 必须遵守同一作用域（越界会被
  agent 侧 `validate_skill_scope` 拒绝）。
- 文件为原子写（tmp + rename），出现即可完整读取。

## 合并策略（游戏实时性优先）

- 新请求到达时，bridge 把 `pending/` 中**其它**请求全部移入 `stale/`
  ——任意时刻 pending/ 至多一个最新请求。pilot 只需回答 pending/ 里最新那个；
  stale/ 里的请求对应的 daemon 已超时/重发，**不答也不影响安全**。
- pilot 若回答了 stale 请求，对应 bridge 线程仍会领取并返回（写给已超时的
  socket，无害）；但优先级永远是 pending/。

## 回复文件 `replies/<id>.json`（与请求同名）

标准 OpenAI chat.completions 响应，bridge 校验含 `choices` 后**原样**返回给
daemon。tool_calls 用 agent 的 function schema（arguments 为 JSON 字符串）：

```json
{
  "id": "chatcmpl-<id>",
  "object": "chat.completion",
  "created": 1765430000,
  "model": "<照抄请求里的 model>",
  "choices": [
    {
      "index": 0,
      "message": {
        "role": "assistant",
        "content": null,
        "tool_calls": [
          {"id": "call_<id>_1", "type": "function",
           "function": {"name": "select_skill",
                        "arguments": "{\"skill_id\":\"10_opening_economy\",\"step_intent\":\"open economy\"}"}},
          {"id": "call_<id>_2", "type": "function",
           "function": {"name": "build",
                        "arguments": "{\"action\":\"b_extractor\",\"builder\":\"10\",\"x\":123,\"y\":456}"}}
        ]
      },
      "finish_reason": "tool_calls"
    }
  ],
  "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
}
```

硬性要求（agent 消费口径，llm_client._extract_tool_calls）：
1. 必须有非空 `choices` 列表；缺 `choices` bridge 视为无效回复移入 `stale/` 继续
   等（daemon 最终超时 503）。
2. 决策必须经 `select_skill` 边界（skill 层开启时）：第一个 tool_call 的 name
   为 `select_skill`，`skill_id` 取路由候选之一（context 中列出；候选为空时用
   `99_fallback`——这是设计内降级目标）。漏 select_skill 的动作会被整批拒绝。
3. `arguments` 必须是**合法 JSON 字符串**（非法 JSON 该 tool_call args 变 `{}`）。
4. 逐步原子写：先写 `replies/<id>.json.tmp`，再 rename 成 `<id>.json`。

## 时序参数（daemon 视角）

| 参数 | 值 | 说明 |
|---|---|---|
| bridge 等回复窗口 | 60s（LLMBRIDGE_WAIT_SEC） | 超时返回 503 |
| daemon 每次调用超时 | `B11_LLM_TIMEOUT`（建议 35s） | 超时→daemon 退避重发，安全 |
| fallback 兜底判据 | 45s 无任一 daemon 成功（`B11_LLM_ALIVE_WALL_SEC`，且过开局宽限、builder 非施工中） | 桥接/pilot 整体挂掉时 agent 仍发最低保障 STOP，不死 |

**pilot 延迟预算：单次决策 ≤35s**（>35s daemon 已放弃该请求；>45s 连续无成功
会触发 fallback 最低保障）。回复写到 replies/ 即刻被领取，503/超时均可安全重试。

## 安全纪律

- bridge 不校验、不打印 Authorization/api key；pilot 用 SSH 传输（模板脚本见
  `tools/llm_bridge/pilot_poll_template.py`），凭据只进进程内存。
- 桥接/pilot 全链路失效 → 503/超时 → daemon 退避 → 45s 后 .py 最低保障兜底，
  agent 进程不死，恢复后自动回归 LLM 决策。
