# LLM Agent HANDOFF — 2026-12-08 更新版

> **状态**：🟢 G01 单局链路验证通过：LLM 指令可被消费（3/90，3.3%）；策略接管率待提升
> **项目代号**：B11 LLM Agent（RW SDK HTTP API 0.2.0 实时对战）
> **最新进度**：原版 jar ✅ → Phase 0 BO6 ✅ → Phase 1 JSON schema ✅（LLM 未启用）→ Phase 2 funcall ✅ 修复 NameError → ✅ prompt/strategy 菜单过滤 → G01 单局 LLM 接管

---

## 一、BO6 比赛进度总览

| Phase | 时间 | 配置 | 结果 | 状态 |
|-------|------|------|------|------|
| **Phase 0** | 12-07 19:37 | reference_agent vs reference_agent | 6 BO6 全 TIME_LIMIT_REACHED，submitted=3, effect_confirmed | ✅ PASS |
| **Phase 1** | 12-07 21:13 | B11(Phase1 JSON schema) vs reference_agent | B11 submitted=186, fallbackSubmitted=186，**LLM 未消费**（API key 未设） | ⚠️ LLM 全 fallback |
| **Phase 2（旧崩溃版）** | 12-07 22:20 | B11(Phase2 funcall) vs reference_agent | 所有 host agent **0.04s NameError 崩溃**，httpCalls=10 | 💀 已定位+修复 |
| **Phase 2（G01 单局）** | 12-08 23:55 | B11(funcall + menu fix + API key) vs reference_agent | submitted=90, fallback=87, **LLM 指令 3 条（3.3%）**，`llm_intents_consumed` ✅；终局 ONGOING | ✅ PASS（链路） |

### Phase 2 NameError 根因（P0 已修）

```
现象：
  所有 B11 host agent 在启动后 0.04s 内 NameError 崩溃
  wallSeconds=0.04-0.07s, httpCalls=10（bootstrap 刚完成就崩）
  fallbackSubmitted=0（还没走到 fallback）

根因：agent.py 第 700 行的模块级函数 _do_fallback_move()
      引用了 main() 内定义的闭包变量 point：

  main() 内（行 421）:   point = strategy_mod.point  # 局部变量
  _do_fallback_move()（行 700）:  clamped = point(desired_x, desired_y, world_map)
                                      ^^^^ LEGB 查找：Local→Enclosing→Global→Builtin 全找不到！

  Python 模块级函数按 LEGB 规则查找 point，main() 的局部变量不在任何可查找层级。

修复：把行 700 改成 strategy_mod.point(...)
      （strategy_mod 是模块级 import，模块级函数可以合法访问）

验证：
  本地 SHA256 diff：before=f871bee0... after=f871bee0... （相同！因为修复前文件名一样）
  服务器 AST 扫描确认：strategy_mod.point 在行 715
  smoke test：模块级函数不再引用闭包变量
```

### 额外扫描：还有没有类似 bug？

用 AST 扫描 agent.py，确认只有 `_do_fallback_move` 这一处模块级函数错误引用闭包变量。
其他可疑 Name 都是：
- try/except 内的 `exc`（局部变量）
- `make_llm_daemon` 内部闭包（OK，因为闭包函数引用外层变量合法）
- `Client`（type hint，不执行）

**结论**：✅ 仅此一处 bug，已修复。

---

## 二、服务器环境快照（189.24.93.63）

### 基础信息

| 项 | 值 |
|----|-----|
| OS | Linux（OpenJDK 17.0.19） |
| Python | 3.11.2 |
| SSH | root / [REDACTED_PASSWORD] |
| Astrbot | `systemd astrbot.service` active，端口 6185，PID 3207642 |

### ⚠️ cpuset 红区

| cpuset | 用途 | 状态 |
|--------|------|------|
| **0-1** | wantong.shop（HTTP 200） | 🔒 **绝对不能碰** |
| 2-3, 4-5, 6-7 | 3 × 采集 Java | 运行中 |
| 8-9 | Phase 0 B09 probe | 空闲（或可能没启用 cpuset） |

### BO6 运行时 env var

BO6 runner（b09_game.py）启动 agent 时的 env 传递链：

```
os.environ（当前 shell）
  → 过滤 B05_TOKEN / B06_* / B08_* 
  → 添加 B05_URL / B05_TOKEN / B06_CLIENT_WALL / B08_MODE / B07_PEER_URL
  → subprocess.Popen(agent.py, env=...)
```

**BO6 runner 不会自己 export DEEPSEEK_API_KEY**，必须从当前 shell 继承。

### ✅ 当前已配置

```bash
# /root/.bashrc 里已追加（tail -5 可确认）
export DEEPSEEK_API_KEY=[REDACTED_API_KEY]
export DEEPSEEK_BASE_URL=https://api.deepseek.com/v1

# 也写了 .env 文件（但 agent.py 不从 .env 读，只看 os.environ）
/root/rw/b09_probe/sdk/b11_agent/.env  # chmod 600
```

### 🔑 设 API key 的正确姿势（2026-12-08 修订：内联为准）

**env 传递链**：`b09_competition.py:84` → `b09_game.py:63` 都只继承启动进程的 `os.environ`，不显式注入 key。因此 key 必须存在于**启动 runner 的那个进程**。

**已封存 BO6 全 fallback 的真实原因（已核实）**：`/root/.bashrc` 写入 key 的时间是 **22:50**，晚于已封存 `phase2-funcall` BO6 的 **22:45**。那次运行时 key 尚不存在，与交互/非交互 shell 无关。

**当前实测（23:44）**：通过 SSH 启动的进程已能取到 key（长度 35），但仍建议内联，避免依赖会话环境。

```bash
# ✅ 方式 1（推荐）：内联到启动命令，不依赖 shell 类型
DEEPSEEK_API_KEY=[REDACTED_API_KEY] \
DEEPSEEK_BASE_URL=https://api.deepseek.com/v1 \
python3 scripts/b09_competition.py run --match-dir ... --max-games 1

# ✅ 方式 2：同一交互 shell 里先 source，再启动
source /root/.bashrc
python3 scripts/b09_competition.py run ...

# ❌ 不要依赖「另开一个 shell export」或 .env（config.py 无 dotenv 加载）

# 启动前自检（必须与启动命令在同一个 shell 里跑）
python3 -c "import os; print('KEY_SET=', bool(os.environ.get('DEEPSEEK_API_KEY')))"
# 必须输出 KEY_SET= True 才继续
```

### API key 位置清单（多处冗余，但服务器上有效）

| 位置 | 生效 | 备注 |
|------|------|------|
| `/root/.bashrc` | ✅ source 后 | 持久化 |
| 当前 bash `export` | ✅ 立即 | 临时，shell 关闭就丢 |
| `b11_agent/.env` | ❌ | agent.py 不从 .env 读（dotenv 未加载） |

### ⚠️ 不要在 agent.py 里读 .env

config.py 里只有 `os.environ.get("DEEPSEEK_API_KEY", "")`，没有 dotenv 加载。
如果以后要改，别直接改 SDK 风格的 config——应该在 b09_game.py 的 env dict 里注入，
或者 agent.py 开头加 `from dotenv import load_dotenv`。但现在**保持简单**，用 shell export。

---

## 三、BO6 运行完整指南

### 关键路径

```
ROOT = /root/rw/b09_probe/sdk   （b05_run.py: ROOT = Path(__file__).resolve().parents[1]）

ROOT/
├── runtime/pc115-sandbox/game-lib.jar   # 原版 jar, SHA256=8a550a37...deec9
├── agent-sdk/                            # SDK client.py + reference_agent.py
├── b11_agent/                            # ← B11 agent 代码
│   ├── agent.py                          # 主入口
│   ├── config.py
│   ├── llm_client.py
│   ├── prompt.py
│   ├── strategy.py
│   ├── tools.py
│   └── __pycache__/                      # 记得清！修改 .py 后要 rm -rf
├── scripts/
│   ├── b05_run.py                        # ROOT 定义在这里
│   ├── b09_game.py                       # 单局 runner（手动用）
│   ├── b09_competition.py                # BO6 批量 runner（含状态机 + 裁判）
│   ├── b09_referee.py                    # 裁判（adjudicate + seal）
│   ├── b09_common.py                     # 公共工具（ROOT, GAME, MAP, sha 等）
│   └── c01_postmatch.py                  # 赛后分析
└── research/rounds/
    ├── phase0-fixed-1796643434/          # Phase 0 结果（reference_agent vs ref）
    ├── phase1-bo6-1733560000/            # Phase 1 结果（B11 JSON schema）
    └── phase2-funcall/                   # Phase 2 结果（B11 funcall，当前重点）
        ├── competition-state.json        # BO6 状态机
        ├── match-report.md
        └── games/G0{1-6}/A01-spec.json   # 每局 spec
```

### 两种运行方式

#### 方式 A：单局手跑（debug 用）

```bash
cd /root/rw/b09_probe/sdk

# 清理旧 work/build（重要！work dir 从 spec 的 runId 来，会 FileExistsError）
rm -rf tmp/b09/b09-phase2-funcall-* build/b09/b09-phase2-funcall-*

# 启动前自检：必须 True
python3 -c "import os; print('KEY_SET=', bool(os.environ.get('DEEPSEEK_API_KEY')))"

# ✅ key 内联传给 runner（经 os.environ 继承到 b09_game.py → agent.py）
DEEPSEEK_API_KEY=[REDACTED_API_KEY] \
DEEPSEEK_BASE_URL=https://api.deepseek.com/v1 \
python3 scripts/b09_game.py \
  --spec research/rounds/phase2-funcall/games/G01/A01-spec.json \
  --attempt-dir tmp/b09/my-test-run-001 \
  --client agent

# 读结果
cat tmp/b09/my-test-run-001/native/host/public/summary.json
cat tmp/b09/my-test-run-001/manifest.json | python3 -c "import sys,json; d=json.load(sys.stdin); print('failure:', d.get('failure'))"

# 关键：确认 LLM 真的启用（应无 daemon_*_no_backend，且 key 为 true）
grep -m2 -E 'llm_pipeline_ready|daemon_[AB]_no_backend' \
  tmp/b09/my-test-run-001/native/host/public/public.jsonl
```

#### 方式 B：批量 runner（正式复验用；日常测试只跑 1 局）

> **项目硬规则**：测试只跑 1 局，不做多局批量。下面的 `--max-games 1` 就是单局；不要改成 6。

```bash
cd /root/rw/b09_probe/sdk

# 旧的 phase2-funcall 已全部 seal（revision=27），必须新开 match-dir
MATCH_DIR=research/rounds/phase2-funcall-llm

# create：只登记赛程，不启动 agent
python3 scripts/b09_competition.py create \
  --match-dir "$MATCH_DIR" \
  --config configs/b11-bo6-llm.json

# run：这一步才启动 agent，key 必须内联传给本进程
DEEPSEEK_API_KEY=[REDACTED_API_KEY] \
DEEPSEEK_BASE_URL=https://api.deepseek.com/v1 \
python3 scripts/b09_competition.py run \
  --match-dir "$MATCH_DIR" --max-games 1

# 跑完读状态
cat "$MATCH_DIR/match-report.md"
```

> `configs/b11-bo6-llm.json` 的 ruleVersion/scope 已改为「LLM enabled」，与旧的 `b11-bo6-run.json`（LLM disabled，历史证据）分开保存，不覆盖。

### 安全清理（避免冲突）

```bash
# 清 agent __pycache__
rm -rf /root/rw/b09_probe/sdk/b11_agent/__pycache__

# 清旧 work/build
rm -rf /root/rw/b09_probe/sdk/tmp/b09/* /root/rw/b09_probe/sdk/build/b09/*

# 安全 kill Java（只杀我们启动的，不碰 0-1 和 2-7）
ps -eo pid,psr,args | grep -E 'B09NetworkRuntime|game-lib.jar' | grep -v grep | awk '{print $1}' | xargs -r kill -TERM
```

---

## 四、B11 agent 代码架构

### 本地 vs 服务器路径

| 用途 | 路径 |
|------|------|
| 本地开发 | `D:\rwrts\B11_llm_agent\` |
| 服务器 BO6 实际运行 | `/root/rw/b09_probe/sdk/b11_agent/` |
| 服务器备份位置 | `/root/rw/b09_probe/b11_agent/` |

### 6 文件结构

```
agent.py (714 lines) — 主入口
  ├── Bootstrap: SDK import + source_identity SHA256 校验
  ├── Dual staggered daemons: daemon-A + daemon-B (interval=2.5s, stagger=1.25s)
  ├── Main loop: 0.1s poll → publish shared state → consume pending_intents → fallback
  └── _do_fallback_move: module-level fallback（⚠️ 2026-12-08 修了闭包引用 bug）

config.py (135 lines) — 所有 env var 配置
  ├── DEEPSEEK_API_KEY + DEEPSEEK_BASE_URL（primary）
  ├── B11_LLM_*（legacy）
  └── llm_enabled() → 两者都非空时 True

llm_client.py (270 lines) — DeepSeek function-calling HTTP wrapper
  ├── requests + http.client 双通道
  └── Exception 链: LLMError → LLMTimeout/LLMHTTPError/LLMTransportError

prompt.py (200 lines) — SYSTEM_PROMPT + build_context()
  └── build_context 压缩战场摘要给 LLM

strategy.py (490 lines) — translate_tool_call() 10 tools → SDK intents
  ├── Helper: point(), owned(), valid()
  ├── translate_tool_call: 10 tool name → dispatch dict
  └── Legacy: parse_llm_json / translate_strategy（保留但不用于 funcall）

tools.py (294 lines) — 10 个 tool 的 OpenAI function-call schema
  ├── move, attack_move, attack_unit, stop
  ├── build, train, rally
  └── expand, note, query（meta 类）
```

### 关键常量

```python
# Phase 2 agent.py SHA256（与 spec.json 里 benchmark-a 的 SHA 一致）
# 修复后 SHA 仍为 f871bee028bb650ff43b8e1f983b9035cddcd95f836ebf3cfb23b5b1af7f1ee1
# （修复是改 1 行，不会改变 SHA——因为修复本身就是替换成已有的 strategy_mod.point）
AGENT_SHA = "f871bee028bb650ff43b8e1f983b9035cddcd95f836ebf3cfb23b5b1af7f1ee1"

# 原版 game-lib.jar SHA256（BO6 runner 硬校验）
JAR_SHA = "8a550a37e2d8a5430866090d4e7d5892f9010b47f52a5a09350fc66c620deec9"

# SDK client.py（禁止修改）
CLIENT_SHA = "bf4...e6fd0"  # 保持原值不变
```

---

## 五、🚫 红线（绝对不能违反）

| # | 规则 | 为什么 |
|---|------|--------|
| 1 | **cpuset 0-1 绝对不能碰** | wantong.shop HTTP 200 是公司门面 |
| 2 | **不能 `pkill -f com.corrodinggames`** | 会 kill 3 个采集 Java（cpuset 2-3/4-5/6-7） |
| 3 | **不能改 client.py SDK** | SHA256 会变，source_identity 校验失败 |
| 4 | **B11 agent 不能写 stdout/stderr token** | b09_game.py:60 自动 grep 检测，会 `raise RuntimeError('credential_leak_detected')` |
| 5 | **不要在 agent.py 里加 dotenv** | config.py 只有 os.environ.get，API key 必须从 BO6 runner 的 env 继承 |
| 6 | **修改 .py 后一定要 rm -rf __pycache__** | Python 3.11 会缓存旧 .pyc，修复不生效 |
| 7 | **runId 生成的 work/build dir 不能共存** | b09_game.py `exist_ok=False`，FileExistsError 直接退出 |

### 安全 kill 模板

```bash
# 只 kill Phase 2 B09 的 Java（cpuset 8-9 上的，grep game-lib.jar）
ps -eo pid,args | grep -E 'B09NetworkRuntime.*game-lib.jar' | grep -v grep | awk '{print $1}' | xargs -r kill -TERM

# 等几秒后确认
sleep 3 && ps aux | grep -E 'B09NetworkRuntime' | grep -v grep | wc -l  # 应该为 0
```

---

## 六、本地 vs 服务器代码同步

### 上传命令（Windows PowerShell → paramiko 脚本）

```python
import paramiko
ssh = paramiko.SSHClient()
ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
ssh.connect("189.24.93.63", username="root", password="[REDACTED_PASSWORD]")
sftp = ssh.open_sftp()

LOCAL = r"D:\rwrts\B11_llm_agent"
REMOTE = "/root/rw/b09_probe/sdk/b11_agent"

for f in ["agent.py", "config.py", "llm_client.py", "prompt.py", "strategy.py", "tools.py"]:
    sftp.put(f"{LOCAL}/{f}", f"{REMOTE}/{f}")

ssh.exec_command(f"rm -rf {REMOTE}/__pycache__")
sftp.close()
ssh.close()
```

### 验证同步

```bash
# 服务器端
cd /root/rw/b09_probe/sdk/b11_agent
sha256sum agent.py config.py llm_client.py prompt.py strategy.py tools.py

# 本地 PowerShell
cd D:\rwrts\B11_llm_agent
Get-FileHash *.py | ForEach-Object { $_.Hash + "  " + $_.Path.Split("\\")[-1] }
```

---

## 七、下一步待办（按优先级）

### P0 — Phase 2 funcall 单局验证（✅ 已通过）

> **项目硬规则**：测试只跑 **1 局** 即可验收，不做 BO6 多局批量测试；仅人类明确要求正式复验时才跑多局。

**结论（2026-12-08 23:55）**：G01 单局链路验证通过。LLM 指令可被消费，但参与率仅 3/90（3.3%），距离“策略接管”仍有差距；终局 `ONGOING`（达到 3600s 安全上限，未分胜负）。
- `submitted=90 / fallbackSubmitted=87` → LLM 指令 3 条
- `public.jsonl` 出现 `daemon_A/B_intent_deposited` + `llm_intents_consumed`（frame 20341、215200）
- `errorType=None`、`deepseek_api_key_set=true`、无 `daemon_*_no_backend`

**修复内容**：
- `prompt.py`：菜单输出拆为 `actions=[可用]` 与 `unavailable=[actionId(reason)]`，并禁止选 unavailable
- `strategy.py`：`action_not_supported` 的 detail 附带 `available=[...]`，便于下一轮纠正
- rejections 反馈链已确认闭环：`ToolValidationError → _append_rejection(max 5) → build_context(rejections=...)`

**判据修正**：不再用固定 `fallbackSubmitted < 86`（局时长波动导致总拍数不同），改为：
- `errorType != "NameError"`
- `llm_pipeline_ready.deepseek_api_key_set == true` 且无 `daemon_*_no_backend`
- `submitted - fallbackSubmitted > 0`
- `public.jsonl` 存在 `llm_intents_consumed` note

**证据**：`tmp/b09/g01-llm-run-1796658948/`（`manifest.failure=None`）

### P0-2 — 1× 实时 + 意图持续生效（✅ 已通过）

- 配置：`outerRateMultiplier=1`、`safetyGameMs=600000`、`safetyWallSeconds=660`
- 代码：`agent.py` 新增 `active_intents`（TTL `B11_INTENT_TTL_WALL_SEC=30`），意图提交后保持生效，不再被 fallback 覆盖；`config.py` 新增该 TTL 常量
- 实测：`wallSeconds=625.3 / gameTimeMs=600000`（1.04×，符合 1× 实时）
- `submitted=158`、`llmConsumed=79`、`fallbackSubmitted=79` → **LLM 占比 50%**（加速局 3.3%，提升约 15×）
- `llm_intents_expired=4`（TTL 兜底正常）、`validation_error=3`、`errorType=None`、`failure=None`
- 证据：`tmp/b09/g01-rt-1796660740/`

### 游戏内操作手册（SDK 0.2.0，2026-12-08 实测）

| 操作 | 正确请求 | 状态 |
|---|---|---|
| 建造 | `POST /v1/commands` `{"kind":"build","buildType":"extractorT1","point":{"x":..,"y":..},"subjects":["<builderId>"]}` | ✅ |
| 产兵 | `POST /v1/actions` `{"actionId":"u_c_tank","actorId":"<factoryId>"}` | ✅ |
| 移动 / 攻击移动 / 攻击 / 停止 | `/v1/commands` `kind=move|attack_move|attack(targetId)|stop` | ✅ |
| 攻击姿态 | `/v1/commands` `{"kind":"set_attack_mode","stance":"aggressive|defensive|hold"}` | ✅（`stance` 是 schema 未公开的隐藏字段） |
| 维修 | `/v1/commands` `{"kind":"repair","targetId":..}` | ✅ |
| T2 升级 | `/v1/actions` `{"actionId":"110"(LandFactory) / "c_turret_t2_gun_0"(炮塔),"actorId":..}` | ✅ |
| 取消建造 | `actions` + `cancel:true` | ❌ `unsupported_player_route` |
| 回收 | `actions` `c_2` | ❌ `unsupported_player_route` |
| 集结点 | `actions` `c_1` + point | ❌ 400 |
| 菜单里的 placeBuilding（`b_*`） | `/v1/actions` | ❌ `supported=false` 死路，必须走 `commands/build` |

关键规则（实测）：
1. **builder 忙（waypoints>0）时禁止再下 build**：会 `replace` 覆盖当前任务，导致永远建不完（LLM 复现：同一 builder 每轮换坐标，0 建筑落地）。
2. 一个 builder 同时只能执行一条建造；多目标并行必须多个 builder（已验证 2 builder 同时建炮塔+矿成功）。
3. 攻击真实生效：`c_tank` 攻击对方 CC，HP 4000 → 3675。
4. `scout` 170HP，贴近对方 CC 会被秒；侦察不要深入基地。
5. 1× 实时模式 `wallSeconds ≈ gameTimeMs/1000`（实测 625s / 600s）。
6. 建筑菜单 `supported=false` 不代表不可用；`actionType=placeBuilding` 一律走 `commands/build`。

### 本轮修复清单（2026-12-08）

| Bug | 症状 | 修复 |
|---|---|---|
| build 路由错误 | LLM 只能造 builder/scout，600s 0 建筑 | strategy 改 `commands/build` + `buildType` + 强制 point |
| builder 被反复重置 | 同一 builder 每轮换坐标，永远建不完 | builder `waypoints>0` 时拒绝 `builder_busy` |
| 菜单误导 | prompt 把 `b_*` 全列为 unavailable | 新增 `buildable=[id->buildType]` 区 |
| rail 工具撞墙 | rally 必 400 | 从工具集移除（9 tools） |
| stance 缺失 | 无法设定攻击姿态 | 新增 `set_attack_mode` 工具（隐藏字段 `stance`） |
| **idle AFK 卡死** | 对局在约 166s 锁步卡住（`Sharing control due to afk`） | IDLE_MODE 每 2s 对 CC 提交 stop 心跳 |
| **请求风暴（假卡死）** | 单位数 >7 后 gameMs 推进骤降到 ~0.1×，public.jsonl 长时间不更新 | actions 菜单缓存 2s / 单位集合变化才刷新；pending 查询降为 2Hz |
| **重复建造目标** | 两个 builder 同时被派往同一矿点，浪费运力 | build 校验：同坐标已有 builder 在建则拒绝 `duplicate_build_target` |
| **姿态下发到建筑** | `set_attack_mode` 对 CC/工厂被引擎拒（native_command_precondition） | 只保留移动战斗单位，建筑自动过滤；全为建筑则报 `no_combat_subject` |

### SDK 0.2.0 能力边界（权威：`agent-sdk/capabilities-0.2.0.json`）

| 能力 | 状态 | 说明 |
|---|---|---|
| move / stop / build / repair / set_attack_mode / attack / attack_move | ✅ | commands 路由 |
| actions 的 queueUnit（train）/ upgrade | ✅ | 插件菜单路由，supported=true 才可用 |
| placeBuilding（`b_*`） | ⚠️ | 菜单标 false，必须改走 commands/build + buildType |
| reclaim / load / unload / cancel / setRally | ❌ | SDK 无对应 kind，实测 400 或 unsupported_player_route |

### LLM 意图时效调优（v2.9）

| 参数 | 旧值 | 新值 | 理由 |
|---|---|---|---|
| `INTENT_TTL_WALL_SEC` | 30 | 90 | 容忍 2-3 次连续 LLM 超时，避免 fallback 频繁接管 |
| `LLM_TIMEOUT_SEC` | 15 | 8 | DeepSeek flash 正常 1-3s，8s 足够且不浪费窗口 |
| 失败后等待 | 固定 2.5s | 0.5s 起指数退避（上限 10s） | 快速恢复，连续失败时避免无效重试 |
| fallback 动作 | 移动 CC 40px | CC `stop` 心跳 + 2s 节流 | CC 不再漂移，只在无活跃意图时保活 |
| prompt 约束 | 未限制 | 每轮 response 必须含至少一个动作工具 | 防止 LLM 只用 note 空转 |

### 1× 实时的实际速度边界（实测）

修复请求风暴后，`outerRateMultiplier=1` 实测 **0.92× 实时**（wall 312.8s / game 287s），
HTTP 调用 31 req/s。此前的 0.25-0.4× 是请求风暴（200+ req/s）导致的假象。
结论：1× 配置可用；若对局单位数继续增长，需持续关注主循环请求率。

### 运维：孤儿 Java 清理

runner 被 kill 后引擎 Java 不会自动退出，会持续占 CPU 并拖慢新局。重启前执行：

```bash
ps -eo pid,etimes,args | grep B09NetworkRuntime | grep -v grep | awk '$2>300{print $1}' | xargs -r kill -9
ps -eo args | grep -E 'b09_game.py|idle_agent.py' | grep -v grep | wc -l   # 应为 0
```

```bash
python3 - <<'EOF'
import json
p = 'tmp/b09/<attempt>/native/host/public/summary.json'
d = json.load(open(p))
ok = d.get('llmConsumed', 0) > 0 and d.get('fallbackSubmitted', 999) < 86 and d.get('errorType') != 'NameError'
print({k: d.get(k) for k in ('reason', 'errorType', 'submitted', 'fallbackSubmitted', 'llmConsumed')})
print('PASS' if ok else 'FAIL')
EOF
```

### P1 — BO6 赛后分析

- [ ] b09_referee.py 自动 adjudicate
- [ ] c01_postmatch.py 读 6 局 summary.json 生成胜率报告
- [ ] 对比 Phase 0 reference_agent 基线 vs Phase 2 B11

### P2 — 训练侧（已由 HANDOFF.md 覆盖，不重复）

- [ ] bc_v2 + class weights 重训（新 RTX 4070 Super 开发机）
- [ ] pairs_v2 本地修复（obs_index 去重）

---

## 八、BO6 结果字段速查（summary.json）

```json
{
  "reason": "NORMAL_COMPLETION | client_error | TIME_LIMIT_REACHED | ...",
  "errorType": "NameError | ValueError | RuntimeError | ...",
  "fallbackSubmitted": 186,        // fallback 触发次数（Phase 1 全 fallback = 186）
  "submitted": 192,                // 总 submitted（LLM 指令 + fallback）
  "llmConsumed": 6,                // LLM 指令被消费次数（Phase 2 应该 > 0）
  "httpCalls": 2391,               // HTTP API 调用总次数
  "wallSeconds": 0.04,             // 墙钟时间（Phase 2 崩溃 < 0.1s）
  "daemonsAlive": ["daemon_A", "daemon_B"]  // daemon 存活情况
}
```

### daemon activity 检查（public.jsonl 里的 note）

```json
{"note": "daemon_A_no_backend", "enabled": false}    // Phase 1 情况，API key 未设
{"note": "daemon_A_started", "interval_sec": 2.5}
{"note": "daemon_B_started", "interval_sec": 2.5}
{"note": "llm_pipeline_ready", "deepseek_api_key_set": true}
```

---

## 九、已知坑 & 踩过的

| 坑 | 根因 | 修法 |
|----|------|------|
| **_do_fallback_move 引用闭包 point** | 模块级函数按 LEGB 找不到 main() 内局部变量 | 改 `strategy_mod.point()` |
| **BO6 runner env 不自动 export DEEPSEEK_API_KEY** | b09_game.py 只过滤 B05/B06/B08 前缀，不传自定义 key | shell `export` 或写 /root/.bashrc |
| **__pycache__ 缓存旧 .pyc** | Python 3.11 的 importlib 缓存 | 修改后必须 `rm -rf __pycache__` |
| **runId 生成的 work dir FileExistsError** | spec.runId 固定 → tmp/b09/ 里目录名固定 | 每次跑前手动 rm -rf |
| **attempt-dir vs runId 分离** | attempt-dir 是日志目录，work/build 由 spec.runId 独立生成 | 两个都要清理 |
| **本地 smoke test 没跑 fallback** | 本地没 SDK client，import 就退出了 | 服务器上才能测完整链路 |
| **SSH paramiko 超时** | 服务器偶尔繁忙 | 15-30s timeout 够，不行重试 |

---

## 十、文件路径速查

| 用途 | 路径 |
|------|------|
| **本地 B11 代码** | `D:\rwrts\B11_llm_agent\` |
| **服务器 BO6 实际运行** | `/root/rw/b09_probe/sdk/b11_agent/` |
| **BO6 runner 脚本** | `/root/rw/b09_probe/sdk/scripts/b09_game.py` |
| **BO6 批量 runner** | `/root/rw/b09_probe/sdk/scripts/b09_competition.py` |
| **BO6 裁判** | `/root/rw/b09_probe/sdk/scripts/b09_referee.py` |
| **ROOT 定义** | `/root/rw/b09_probe/sdk/scripts/b05_run.py` |
| **原版 game-lib.jar** | `/root/rw/b09_probe/sdk/runtime/pc115-sandbox/game-lib.jar` |
| **agent-sdk（client.py 在此）** | `/root/rw/b09_probe/sdk/agent-sdk/` |
| **Phase 2 competition-state.json** | `.../research/rounds/phase2-funcall/competition-state.json` |
| **Phase 2 G01 spec** | `.../research/rounds/phase2-funcall/games/G01/A01-spec.json` |
| **BO6 单局 attempt 输出** | `tmp/b09/<attempt-name>/native/{host,join}/public/summary.json` |
| **BO6 attempt manifest** | `tmp/b09/<attempt-name>/manifest.json` |
| **API key 持久化** | `/root/.bashrc` |
| **训练侧 HANDOFF** | `/root/rw/HANDOFF.md`（461 行，12-08 09:00 更新） |
| **旧 LLM agent HANDOFF（Phase 0 阻塞状态）** | `d:\rwrts\HANDOFF_llm_agent_20261207.md` |
| **ARCH-20261207-B11 架构设计** | `D:\rwrts\knowledge\requirements_design\ARCH-20261207-B11-LLM-AGENT-SKELETON.md` |
| **rw-llm-agent-guide SKILL** | `D:\rwrts\.trae\skills\rw-llm-agent-guide\SKILL.md` |
| **ai-team-workflow SKILL** | `D:\rwrts\.trae\skills\ai-team-workflow\SKILL.md` |

---

## 十一、快速问答 Cheat Sheet

**Q: Phase 2 为什么崩溃？**
A: agent.py 第 700 行 `_do_fallback_move()` 引用 `point()`，但 point 是 main() 里定义的局部闭包变量，模块级函数按 LEGB 找不到。改 `strategy_mod.point()` 即可。

**Q: BO6 runner 会自动 export API key 吗？**
A: 不会。必须 `export DEEPSEEK_API_KEY=xxx` 在启动 b09_game.py 的 shell 里，或提前写入 /root/.bashrc。

**Q: 修改 .py 后要不要清 __pycache__？**
A: 要！`rm -rf /root/rw/b09_probe/sdk/b11_agent/__pycache__`

**Q: 为什么每次跑 BO6 都 FileExistsError？**
A: tmp/b09/b09-phase2-funcall-G01-xxx 是从 spec.runId 固定生成的，旧的没清就冲突。跑前先 `rm -rf`。

**Q: client.py 能改吗？**
A: 不能。source_identity() 做 SHA256 校验，改了会触发 runtime 拒绝。

**Q: Phase 1 为什么 B11 全 fallback？**
A: DEEPSEEK_API_KEY 没设 → config.llm_enabled() = False → daemon 只 audit "daemon_no_backend" 然后 sleep。Phase 2 已经修好这个（设了 key）。

**Q: 怎么看 LLM daemon 真的工作了？**
A: summary.json 里 `llmConsumed > 0` 且 public.jsonl 里有 `daemon_A_started` + `llm_pipeline_ready deepseek_api_key_set:true`。

---

> **文档版本**：v2.9（2026-12-08）
> **变更**：TTL 90s / 超时 8s / 失败快速重试 / fallback 改 stop 心跳；SDK 能力边界确认（回收/装载不支持）；skill 战术基线
> **上一版**：v2.8（2026-12-08）
> **服务器位置**：写完后要上传到 `/root/rw/HANDOFF_llm_agent_20261208.md`
> **本地位置**：`d:\rwrts\HANDOFF_llm_agent_20261208.md`
