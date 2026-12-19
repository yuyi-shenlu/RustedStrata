# 架构设计文档：玩家级决策层 + LLM 接管实操（v1.0.2 终轮返工）

```yaml
document_id: ARCH-20261208-002-PLAYER-INTENT-LAYER
version: 1.0.2
status: draft (v1.0.2, 终轮返工；待人类审批后冻结为 approved)
task_id: T-20261208-002
retry_count: 2 / 2
owner: architect
updated_at: 2026-12-09
rework_scope: 集成闭合 + AC6 同总体判据修正
previous_review: REV-20261208-002-ARCH-02.md (REJECT, NEW-H1/NEW-H2/NEW-H3)
architecture_baseline_version: ARCH-20261207-B11-LLM-AGENT-SKELETON
approved_scope: 仅服务器 /root/rw/b09_probe/sdk/b11_agent/ 下 6 个 .py；本轮不写服务器、不跑游戏
```

---

## 1. 文档元信息

| 字段 | 值 |
|---|---|
| 文档 ID | `ARCH-20261208-002-PLAYER-INTENT-LAYER` |
| 版本 | **1.0.2**（终轮返工，草案） |
| 任务 | `T-20261208-002` |
| 前置基线 | `T-20261208-001`（SDK 0.2.0 动作可达性，COMPLETED） |
| 上一版 | v1.0.1，SHA `dacf65f0d9c850e87365b128613223d48093bc8456dc61bf0ab65046a9fb0c82` |
| 当前服务器 `agent.py` | SHA `a07fc50a442d96a6828940baa0d776d2fd6e685cbbf3a0285e76eba2581424e3`，810 行，未修改 |
| 本轮目标 | 闭合 REV-02 的 3 个 HIGH：NEW-H1、NEW-H2、NEW-H3 |
| 自动返工上限 | 2 轮；本轮是第 2 轮，复审仍 REJECT 则升级人类决策 |
| 验收形态 | 单局覆盖验证；证据必须是游戏内状态变化，不只看 `submitted` |
| 硬门 | AC3 / AC5 / AC6 保持硬门，不授权降级 |
| 恢复目录 | `D:\rwrts_recovery`；G: 盘不再作为可信源或写入目标 |

### 1.1 本轮边界

本轮只做两件事：

1. **集成闭合**：把 v1.0.1 的意图队列设计落到 `agent.py` 的真实作用域、真实行号和真实消费链上。
2. **判据修正**：把 AC6 的分母改成 LLM 自身提交的意图集合，禁止用人类动作总量 336,741 作分母。

本轮不实现代码、不改服务器、不跑游戏。REV-02 的 MEDIUM / LOW 项不在本轮自动返工范围内，保留为审批时需人类确认的继承项。

---

## 2. 需求摘要

用户已拍板的需求：

- “13 个动作”以 BC 14 类中的 0–12 为准：
  `move / attack_move / attack / patrol / guard / build / repair / reclaim / load_into / load_up / produce / upgrade / unclassified`。
- SDK 无通道动作先做最小探针实测后裁决；原生下发不可达的动作不得硬塞 `/v1/actions`。
- “弄会”的判据是**游戏内状态变化证据**，不是 `submitted`。
- 目标形态是**单局覆盖验证**：LLM 自主决策一局，覆盖所有可达动作并逐个取证，不保证赢。
- 角色分工：**LLM 管决策层，框架管落地层**。
- 不可达动作由框架降级或显式标注 unavailable，不让 LLM 学假反馈。

---

## 3. 基线诊断依据（门禁 A）

| 依据 | 内容 | 证据 |
|---|---|---|
| `T-20261208-001.md` | SDK 0.2.0 动作可达性基线 | HTTP `kind` 硬白名单 7 个；原生可达 9；近似 2；结构性不可达 3；rally 必 400，裁决移除 |
| 原版 AI 逆向 | 原版 AI 从不下达 `patrol/guard/load_up` | 真本事在建造评分、资源门槛 1300、17s 集结、编组规模、兵种权重、难度倍率 |
| `SERVER_HANDOFF_llm_agent_20261208.md` | G01 单局链路验证 | `submitted=90`，`fallback=87`，LLM 意图 3 条（3.3%），`llm_intents_consumed` 存在 |
| `REV-20261208-002-ARCH-01.md` | 初审 REJECT | 6 HIGH / 14 MEDIUM |
| `REV-20261208-002-ARCH-02.md` | 复审 REJECT | 新增 3 HIGH：NEW-H1 / NEW-H2 / NEW-H3 |
| `agent.py` 本地快照 | 当前基线代码 | SHA `a07fc50a…`；无 BO6/Java 进程；`__pycache__` 仍存在，实施前必须清 |

### 3.1 当前 `agent.py` 关键行号（只读核验）

| 行号 | 当前结构 | 问题 |
|---|---|---|
| `:120-127` | `make_llm_daemon(...)` 定义 | 只接收 `pending_intents / lock / audit`，没有 deferred 与队列状态 |
| `:281-292` | daemon 投递：`pending_intents[actor_key] = sdk_intent` | 每 actor 覆盖写，多意图坍缩 |
| `:348` | `counts` 在 `main()` 内 | 不是模块级 |
| `:374-375` | `pending_intents_lock` / `pending_intents` 在 `main()` 内 | 不是模块级 |
| `:379` | `active_intents: dict[str, tuple[str, float]]` | 扁平结构，只支持每 actor 一个指纹 |
| `:514-516` / `:531-533` | 两个 daemon 线程把 `pending_intents` 传入闭包 | 作用域是 `main()` → `make_llm_daemon` → `daemon_loop` |
| `:638-640` | `to_consume = dict(pending_intents); pending_intents.clear()` | 快照消费，无法保留 FIFO seq |
| `:646-662` | 语义指纹去重并提交 | 新结构需改为每 actor 多指纹 TTL |
| `:664-670` | `audit({"count": len(to_consume)})` | v1.0.1 的 `batch` 命名会 NameError |
| `:673-678` | TTL 清理 `for k, (_, ts) in active_intents.items()` | 嵌套结构会 ValueError/TypeError |
| `:681-682` | `if active_intents:` 抑制 fallback | 嵌套结构需 `any(active_intents.values())` |
| `:717-735` | telemetry `:727` 写 `len(to_consume)` | 新循环若不保留 `to_consume` 会 NameError |

---

## 4. 架构总览

```text
LLM (function-calling)
   │  tool_call: 1 主决策 + ≤1 微操
   ▼
strategy.translate(...)  →  N 个 SDK intent
   │
   ▼
[NEW] IntentEnvelope: intent_id + seq + actor_key + route + intent + defer_until
   │
   ├── 立即意图 ──► pending_intents[actor] = deque[envelope]
   └── 延迟意图 ──► deferred_intents = [envelope]
                         │
                         │ (game_ms 到期放行)
                         ▼
main loop 按全局 seq 归并 drain → batch
   │
   ├─ 指纹去重：active_intents[actor][fp] = wall_ts（多指纹）
   ├─ submit()：每条 envelope 一个 request_id
   ├─ TTL 清理：按 actor → fp 两层清理
   ├─ telemetry：len(batch) + 队列深度，不再引用 to_consume
   └─ evidence.jsonl：按 A/B 型证据记录前后状态差异或 engine_submitted_only
```

### 4.1 分层原则

| 层 | 负责 | 不负责 |
|---|---|---|
| LLM 决策层 | 选动作、选目标、选建造/训练/攻击节奏 | HTTP 路由、队列顺序、SDK 白名单、游戏内验证 |
| 框架落地层 | envelope 编号、FIFO、延迟放行、降级、证据采集、TTL | 替 LLM 做战术决策 |
| 验收层 | 用游戏内状态变化证明动作生效 | 把 `submitted` 当成成功 |

---

## 5. 模块职责

| 文件 | 改动类型 | 职责 |
|---|---|---|
| `agent.py` | 改 | envelope 队列、deferred 队列、嵌套 TTL、telemetry、作用域传参 |
| `config.py` | 改 | 新增 `INTENT_TTL_WALL_SEC` 已是 30；保持；新增队列上限常量 |
| `tools.py` | 改 | 工具数 10 → 14；新增 `repair/upgrade/patrol/guard`；删 `rally` |
| `strategy.py` | 改 | tool_call 翻译为多 envelope；patrol/guard 拆成两条或多条意图 |
| `prompt.py` | 改 | 整体替换 `SYSTEM_PROMPT`；标注 unavailable 动作与降级语义 |
| `llm_client.py` | 不改 | 保持 sha `e0ef9eea…`，避免扩大范围 |

---

## 6. 接口与数据契约

### 6.1 IntentEnvelope（agent 内部，不进 SDK 请求）

```python
{
    "intent_id": "i-000001",              # 信封级唯一 id
    "seq": 1,                              # 全局单调递增 FIFO 序号
    "actor_key": "unit-123",               # actions=actorId；commands=subjects[0]
    "route": "actions" | "commands",
    "intent": {...},                        # 仍受 SDK 原 10 键白名单约束
    "defer_until_game_ms": 17000 | None,   # 集结延迟；None=立即
}
```

`intent_id` 与 `seq` 只在 agent 内部存在，**不得进入 `intent` 的 10 键白名单**。

### 6.2 `make_llm_daemon` 新签名

```python
def make_llm_daemon(
    daemon_id,
    user_id,
    agent_state,
    pending_intents,          # dict[str, deque[IntentEnvelope]]
    pending_intents_lock,
    deferred_intents,         # list[IntentEnvelope]
    deferred_lock,
    seq_counter,
    audit,
) -> callable:
```

所有状态由 `main()` 创建并传入；函数内部返回的 `daemon_loop` 只能操作传入对象。**不得新增 `agent._deposit_intent(...)` 模块级函数或模块级属性。**

### 6.3 主循环新消费契约

```python
# 1) 延迟放行
with deferred_lock:
    due = [e for e in deferred_intents if game_ms >= e["defer_until_game_ms"]]
    deferred_intents[:] = [e for e in deferred_intents if game_ms < e["defer_until_game_ms"]]
for e in due:
    with pending_intents_lock:
        pending_intents[e["actor_key"]].append(e)

# 2) 按 seq 全局 FIFO 归并
with pending_intents_lock:
    batch = []
    for actor in list(pending_intents):
        batch.extend(pending_intents.pop(actor))
    batch.sort(key=lambda e: e["seq"])

# 3) 消费
for env in batch:
    fp = semantic_fingerprint(env)
    actor = env["actor_key"]
    if fp in active_intents.get(actor, {}):
        active_intents[actor][fp] = now_wall
        continue
    submit(env["route"], env["intent"])
    active_intents.setdefault(actor, {})[fp] = now_wall
```

### 6.4 嵌套 TTL 契约

```python
for actor, fps in list(active_intents.items()):
    for fp, ts in list(fps.items()):
        if now_wall - ts > config.INTENT_TTL_WALL_SEC:
            del fps[fp]
    if not fps:
        del active_intents[actor]
```

fallback 抑制条件由 `if active_intents:` 改为 `if any(active_intents.values()):`。

### 6.5 telemetry 契约

```python
"consumedThisTick": len(batch),
"pendingIntentsDepth": pending_depth(),   # sum(len(q)) + len(deferred_intents)
"activeActors": len(active_intents),
```

禁止出现 `len(to_consume)`、`len(batch)` 之外的新命名漂移。

---

## 7. 技术选型与理由

| 选择 | 理由 |
|---|---|
| `deque` 而非覆盖写 dict | 保留同一 actor 的多条意图；patrol/guard 两段不会被顶掉 |
| 全局 `itertools.count` | 跨 actor 仍可证明 FIFO 顺序 |
| envelope 级 `intent_id` | 不污染 SDK `intent` 10 键白名单 |
| `deferred_intents` 显式列表 | 17s 集结由代码侧实现；LLM 无记忆，不能靠 prompt 计时 |
| 每 actor 多指纹 TTL | 同 actor 的不同动作不互相误判为重复 |
| 闭包传参而非模块级状态 | 与真实 `agent.py` 的 LEGB 作用域一致，避免断言不可执行 |
| A/B 证据分型 | 不可观测动作不伪造状态差异，但也不能让验收不可判定 |

---

## 8. 核心假设与最小验证（门禁 B）

| 假设 | 状态 | 验证方式 | 结果 |
|---|---|---|---|
| 嵌套队列可闭合 NEW-H1 | `verified` | `offline_selfcheck_v102.py` 纯 Python 模型 | PASS |
| 闭包传参可闭合 NEW-H2 | `verified` | 同上，模拟 `make_llm_daemon` 闭包；断言无模块级 `_deposit_intent` | PASS |
| AC6 同总体判据可闭合 NEW-H3 | `verified` | 同上，90 提交 / 60 move = 66.7%；336,741 分母仅作对照 | PASS |
| 游戏内状态变化可覆盖所有可达动作 | `unverified_high_risk` | 人类审批后单局实测；本轮不跑游戏 | 待实现/待验收 |
| 不可达动作降级可被游戏内证据接受 | `unverified_high_risk` | 单局中 patrol/guard 以两段 attack_move 位移取证 | 待实现/待验收 |

### 8.1 真实自检输出

脚本：`D:\rwrts_recovery\verification\offline_selfcheck_v102.py`
输出：`D:\rwrts_recovery\verification\offline_selfcheck_v102_output.txt`

```text
CHECK baseline_static_defects_confirmed: PASS
CHECK ordered_queue_multi_intent: PASS
CHECK old_overwrite_regression_guard: PASS
CHECK deferred_intents_declared_written_read: PASS
CHECK nested_active_intents_ttl: PASS
CHECK telemetry_batch_and_depth: PASS
CHECK closure_scope_no_module_level_deposit: PASS
CHECK ac6_same_population_pass_case: PASS
CHECK ac6_same_population_fail_case: PASS
CHECK ac6_baseline_not_denominator: PASS
ALL_CHECKS_PASS
```

该输出是本地离线运行结果；没有网络、没有游戏、没有服务器写入。

---

## 9. 影响文件范围

| 文件 | 允许改 | 本轮是否改 |
|---|---|---|
| `/root/rw/b09_probe/sdk/b11_agent/agent.py` | 是 | 否（架构阶段） |
| `/root/rw/b09_probe/sdk/b11_agent/config.py` | 是 | 否 |
| `/root/rw/b09_probe/sdk/b11_agent/tools.py` | 是 | 否 |
| `/root/rw/b09_probe/sdk/b11_agent/strategy.py` | 是 | 否 |
| `/root/rw/b09_probe/sdk/b11_agent/prompt.py` | 是 | 否 |
| `/root/rw/b09_probe/sdk/b11_agent/llm_client.py` | 是 | 否 |
| `client.py` / `agent-sdk/` / `game-lib.jar` / 宿主 Java / BO6 基线 | 否 | 否 |
| G: 盘 | 否 | 否 |

实施前必须：清 `b11_agent/__pycache__`；确保 runId 的 work/build 目录不共存；API key 内联进启动进程 env；不得写 stdout/stderr token；不得在 `agent.py` 加 dotenv。

---

## 10. 实施步骤（审批后才执行）

1. **W1 队列与作用域**
   - 在 `main()` 内声明 `pending_intents: dict[str, deque]`, `deferred_intents`, `deferred_lock`, `seq_counter`, `active_intents: dict[str, dict[str, float]]`。
   - 扩展 `make_llm_daemon` 参数并在 `:514-516` / `:531-533` 传参。
   - 把 `:281-292` 覆盖写改为 envelope append / deferred append。
   - 自检：`grep -n "_deferred_intents\|agent._deposit_intent" agent.py` 必须为空或仅命中本架构允许的新命名。

2. **W2 主循环闭合**
   - 把 `:638-640` 改为 deferred release + `batch` drain。
   - 把 `:646-662` 改为嵌套指纹去重和提交。
   - 把 `:664-670` 的 `len(to_consume)` 改为 `len(batch)`。
   - 把 `:673-678` 改为嵌套 TTL。
   - 把 `:681-682` 改为 `any(active_intents.values())`。
   - 把 `:727` 改为 `len(batch)` 与队列深度。

3. **W3 工具与降级**
   - `tools.py` 工具数 12 → 14；删 `rally`。
   - `strategy.py` 把 patrol 拆为两段 append；guard 拆为 attack_move append + set_attack_mode defensive replace。
   - `prompt.py` 整体替换静态段，标注 unavailable 与降级语义。

4. **W4 证据与 AC6**
   - `evidence.jsonl` 每行带 `intent_id` 与 `request_id`。
   - AC6 分母改为同总体已提交 envelope 数；336,741 只作为人类基线对照。
   - A/B 型证据分型；B 型显式 `engine_submitted_only`，不伪造状态差异。

5. **W5 单局验收**
   - 只跑 1 局；不碰 cpuset 0-1；不 `pkill -f com.corrodinggames`；不 kill astrbot/codebuddy。
   - 跑前清 `__pycache__` 和旧 work/build。
   - 跑后逐动作取证，不只看 `submitted`。

---

## 11. 风险与回滚方案

| 风险 | 影响 | 回滚 |
|---|---|---|
| 队列改造引入 NameError/TypeError | 主循环崩 | 保留 `agent.py` SHA `a07fc50a…` 快照；恢复后重跑离线自检 |
| deferred 队列未释放 | attack_move 永不执行 | telemetry 增加 depth；若 depth 长期非零则关闭延迟放行 |
| 多意图仍被 dedup | patrol/guard 零位移 | 回归断言要求 2 条 intent_id、2 个 request_id |
| TTL 误删活跃意图 | fallback 抢回控制 | TTL 从 30s 起；快照中保留 activeActors |
| AC6 仍跨总体 | 恒红 | 复审时检查分母是否等于已提交 envelope 数 |
| G: 盘继续写 | 数据再次损坏 | 所有产物写 D:；G: 只读且建议安全弹出 |

继承项：REV-02 的 MEDIUM / LOW 不在本轮自动返工范围内；若人类审批要求全部关闭，需重新开任务而不是继续自动返工。

---

## 12. 测试策略与验收标准

### 12.1 静态/离线测试

- `offline_selfcheck_v102.py` 全部 PASS。
- `agent.py` 基线行号断言仍成立，证明改动点定位未被漂移。
- 无模块级 `_deposit_intent`、`_deferred_intents` 未声明、无 `len(to_consume)` 残留。

### 12.2 单局游戏内验收

| 动作 | 证据 |
|---|---|
| move | 单位坐标变化 |
| attack_move | 坐标变化 + 目标附近交战状态 |
| attack | 整局 HP 弱信号 + engine_submitted；禁止请求级伤害归因 |
| patrol | 两段 attack_move 产生往返位移 |
| guard | attack_move 位移 + stance 变更 |
| build | 建筑 id/类型出现在 observe |
| repair | 目标 HP 回升 |
| produce | 新单位 id 出现 |
| upgrade | 升级状态/参数变化 |
| stop / set_attack_mode | 状态字段变化；B 型证据注明 `engine_submitted_only` |
| reclaim / load_into / load_up | 结构性不可达，标注 unavailable/降级，不强求原生证据 |

### 12.3 硬门

| 门 | 判据 |
|---|---|
| AC3 | 游戏内状态变化证据完整，不只看 submitted |
| AC5 | 所有可达动作逐项取证；不可达动作有裁决说明 |
| AC6 | 同总体：分母 = LLM 已提交 envelope 数；move ≥60%，attack ≤15%；336,741 仅对照 |

---

## 13. 变更日志

| 版本 | 日期 | 变更 |
|---|---|---|
| 1.0.0 | 2026-12-08 | 首版：玩家级决策层 + 13 动作落地架构 |
| 1.0.1 | 2026-12-08 | 第 1 轮返工：修 6 HIGH + 14 MEDIUM + 6 LOW + 6 INFO |
| 1.0.2 | 2026-12-09 | 终轮返工：闭合 NEW-H1/NEW-H2/NEW-H3；AC6 改同总体；加入可运行离线自检 |

---

## 附：与上一版的关系

v1.0.1 的原始逐字节终版因 G: 盘损坏未能从会话流水完全重放；但 REV-02 已完整记录 3 个 HIGH 的行号、触发条件与修正要求。v1.0.2 不依赖 v1.0.1 全文，直接以当前服务器 `agent.py` SHA `a07fc50a…` 为基线，给出可验证的最小集成清单。
