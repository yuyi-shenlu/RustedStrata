# LLM Agent HANDOFF — 2026-12-07

> **状态**：🧱 Phase 0 准备中（阻塞：原版 game-lib.jar 缺失）
> **项目代号**：RTSAI LLM Agent（RW SDK HTTP API 0.2.0 实时对战）
> **线路标识**：第二条独立线路 — 与旧 BC 训练管线完全分离

---

## 一、项目定位（必须首先读）

| 维度 | **旧项目**（BC 训练管线） | **本项目**（LLM Agent） |
|------|--------------------------|------------------------|
| 核心 | 离线行为克隆训练 | **在线实时对战 Agent** |
| 数据源 | pairs_v2（1.12M actions，服务器） | **RW SDK HTTP API 0.2.0** |
| 推理延迟 | 无（纯离线） | 慢速顾问 5–10s + Skill 帧级 batch |
| 产出 | LSTM 训练脚本 × 6 + baseline 模型 | LLM + Skill 双层 Agent + 对战评测 |
| 服务器占用 | cpuset 2-3/4-5/6-7（3 采集 Java） | 新增 cpuset 8-9 + Xvfb :102 |
| 相关 HANDOFF | 服务器 `/root/rw/HANDOFF.md`（108 行） | **本文档** |

### 架构决策（门禁 A 已过）

1. **沿用** rw2 ARCHITECTURE v2.0 §7 LLM 慢速战略顾问设计（异步 + expires_at_tick + 超时保护）
2. **不移植** AlphaStar LSTM 网络结构 — BC v1 基线两次塌缩（macro-F1 0.087），根因是 LSTM 移除了 Fusion + temporal_cond + neg-mean pooling
3. **协议选型**：rw-agent mod 协议 vs RW SDK HTTP API 0.2.0 → **选后者**（官方 + 前置条件检查 + request 验证 + reference_agent）

---

## 二、服务器现状（公司服 189.24.93.63）

### 环境快照

| 项 | 值 |
|----|-----|
| OS | Linux（OpenJDK 17.0.19） |
| Python | 3.11.2 |
| 磁盘 | **剩 22G (78%)** |
| 现有实例 | 3 × Java 采集 + 3 × Xvfb |

### CPU / Xvfb 分配表

| cpuset | Xvfb | 用途 | 状态 |
|--------|------|------|------|
| **0-1** | — | wantong.shop（HTTP 200 必须保持） | 🔒 **红区，绝对不能碰** |
| 2-3 | :99 | 采集 Java #1 | 运行中 |
| 4-5 | :100 | 采集 Java #2 | 运行中 |
| 6-7 | :101 | 采集 Java #3 | 运行中 |
| **8-9**（待确认空闲） | **:102（新建）** | **Phase 0 B09 探针** | 🆕 预留 |

### ⚠️ 关键阻塞

> **阻塞 1 — game-lib.jar SHA256 不匹配**
>
> 当前服务器 `game-lib.jar` SHA256 = `75a269a4...`（patch 过的，专供旧采集）
> RW SDK B09_competition.py:11 create 时硬校验原版 SHA256 = `8a550a37...deec9`
> **服务器和本地均无原版 jar + assets/ + libs/ 来源**
>
> - 绕过：❌ 不可能（多层硬校验，create 直接 reject）
> - 临时用 patch jar 跑：❌ 也不行（硬校验）
> - 必须从 RW SDK 官方渠道拿到原版 jar + 完整 runtime

> **阻塞 2 — assets/lib 包缺失**
>
> RW SDK 本地包 `RW_PC115_TEAM_Standalone_Host_Source_20261029/` 只有 agent-sdk、scripts、configs、data、schemas 目录，**没有 game-lib.jar / assets/ / libs/**。
> 服务器上同样没有。需要向赛事组委会索取完整 Host Runtime 包。

---

## 三、Phase 0 最小探针计划（~4h，阻塞解除后启动）

### 目标

reference_agent vs reference_agent 跑 1 局 skirmish，验证 RW SDK B09 端到端链路。

### 资源规划

| 项 | 值 |
|----|-----|
| cpuset | 8-9（先 `grep . /sys/devices/system/cpu/cpu*/cpuset/` 确认空闲） |
| Xvfb | `Xvfb :102 &` |
| 目录 | `/root/rw/b09_probe/`（新建，与旧采集隔离） |
| jar | **原版 game-lib.jar**（从阻塞 1 解除后复制） |

### 命令模板（RW SDK 自带）

```bash
# 1) 环境自检
python scripts/setup_check.py

# 2) 创建 B09 比赛实例（会校验 jarSHA256）
python scripts/b09_competition.py create --config configs/b09-competition.json

# 3) 运行 1 局
python scripts/b09_competition.py run --max-games 1
```

### 成功判据

- `b09_competition.py create` 不返回 jarSHA256 mismatch 错误
- `run --max-games 1` 产出 `.replay` 文件 + 胜负判定 JSON

---

## 四、🚫 红黑线（不可违反，违者全站雪崩）

| # | 规则 | 为什么 |
|---|------|--------|
| 1 | **cpuset 0-1 绝对不能碰** | wantong.shop 在上面，HTTP 200 是公司对外门面 |
| 2 | **不能 kill wantong.shop** | 同上，不是我们的进程 |
| 3 | **不能用 `pkill -f com.corrodinggames`** | 会同时 kill 3 个采集 Java（cpuset 2-3/4-5/6-7 的） |
| 4 | **不能绕过 RW SDK jarSHA256 校验** | b09_competition.py:11 create 时 reject，且 SDK 内部还有多层校验 |
| 5 | **patch 过的 game-lib.jar 不能用在 B09** | SHA256 不匹配，且缺少 SDK 注入的 NativeAgentHttpService hook |
| 6 | **新 Xvfb 用 :102，别占用 :99/:100/:101** | 三个采集实例各守一个 |
| 7 | **新项目目录放独立路径** `/root/rw/b09_probe/` | 不与旧 `/root/rw/handoff_20261130/` 混 |

### 安全 kill 方式（需要停 Phase 0 时）

```bash
# 只 kill Phase 0 的 Java（cpuset 8-9 上跑的）
ps -eo pid,psr,args | grep java | awk '$2==8||$2==9{print $1}' | xargs kill -TERM

# 只 kill Xvfb :102
kill $(pgrep -f "Xvfb :102")
```

---

## 五、文件路径速查表

| 用途 | 路径 | 本地/服务器 |
|------|------|-------------|
| **设计文档**（v0.3，权威） | `docs/superpowers/specs/2026-12-07-rw-agent-llm-design.md` | 本地 |
| **RW SDK 包**（无原版 jar） | `RW_PC115_TEAM_Standalone_Host_Source_20261029/` | 本地 |
| ├ agent-sdk 协议 + client | `…/agent-sdk/client.py` | 本地 |
| ├ reference_agent | `…/agent-sdk/reference_agent.py` | 本地 |
| ├ B09 比赛脚本 | `…/scripts/b09_competition.py` | 本地 |
| ├ B09 通用工具 | `…/scripts/b09_common.py` | 本地 |
| ├ B09 Game | `…/scripts/b09_game.py` | 本地 |
| ├ 官方协议 spec | `…/agent-sdk/PROTOCOL.md` | 本地 |
| └ API OpenAPI | `…/agent-sdk/agent-api-0.2.0.json` | 本地 |
| **旧 HANDOFF**（BC 采集，勿混淆） | `/root/rw/HANDOFF.md` | 服务器 |
| **旧 pairs_v2 数据** | `/root/rw/pairs_v2/` | 服务器 |
| **旧 rw2 训练目录** | `/root/rw/handoff_20261130/rw2/training/` | 服务器 |
| **ARCHITECTURE v2.0**（LLM §7 在此） | `ARCHITECTURE.md` | 本地 |
| **agent-operation 评测系统** | `agent-operation/` | 本地 |
| **旧 rw_cmd_client.py**（别用） | 服务器 `…/tools/rw_cmd_client.py` | 服务器 |

---

## 六、相关经验教训（门禁 A 已踩过的坑）

| 教训 | 证据 | 决策 |
|------|------|------|
| BC v1 LSTM 架构两次塌缩 | macro-F1 = 0.087，Fusion 组件被移除 | **不移植 AlphaStar 网络结构**，LLM 直接替代高层策略 |
| RW SDK 多层 SHA256 校验 | b09_competition.py:11 + NativeAgentDispatcher 内部 | **无绕过空间**，必须用原版 jar |
| 服务器 game-lib.jar 是 patch 版 | SHA256 = `75a269a4…` ≠ `8a550a37…` | **只用于旧采集**，B09 不能用 |
| rw-agent mod 协议无前置条件检查 | `/snapshot` + `/cmd` 无 `/actions` 预检 | **弃用旧协议**，走 RW SDK 0.2.0 |
| confidence ≠ 真实概率 | ARCHITECTURE §7.5 已记录 | LLM 输出必须后续 calibration |

---

## 七、下一步待办清单（优先级排序）

### P0 — 解除阻塞（必须先做）

- [ ] **从 RW SDK 官方渠道获取原版 Host Runtime 包**（含原版 game-lib.jar + assets/ + libs/）
  - 目标 SHA256：`8a550a37…deec9`
  - 同时确认 NativeAgentHttpService hook 已注入

### P1 — 服务器 Phase 0 探针

- [ ] 确认 cpuset 8-9 空闲（`cat /sys/devices/system/cpu/cpu{8,9}/cpuset`）
- [ ] 新建 Xvfb :102
- [ ] 上传原版 jar 到 `/root/rw/b09_probe/`
- [ ] `setup_check.py` → `b09_competition.py create` → `run --max-games 1`
- [ ] 验证产物：`.replay` + postmatch JSON

### P2 — 本地 Agent 骨架

- [ ] 读 reference_agent.py 理解 B09 Agent 生命周期
- [ ] 读 PROTOCOL.md + agent-api-0.2.0.json 理解 `/v1/*` 端点
- [ ] 搭双层骨架：LLM 慢速顾问（HTTP API 调用） + Skill 原子层（client.py 封装）
- [ ] 定义 LLM 输出 JSON 协议（参考 ARCHITECTURE §7.4 expires_at_tick）

### P3 — 评测基线

- [ ] reference_agent 作为 baseline #1
- [ ] BC agent（旧 pairs_v2 训练的 baseline）作为 baseline #2
- [ ] agent-operation 评测脚本适配 RW SDK 输出

---

## 八、联系方式 / 外部依赖

| 依赖 | 找谁 | 说明 |
|------|------|------|
| 原版 RW Host Runtime 包 | RW SDK 赛事组委会 | 这是阻塞 1 的唯一解法 |
| 服务器 SSH | dev 团队 | 189.24.93.63，root |
| 服务器 wantong.shop 负责人 | 业务侧 | 确认 0-1 cpuset 永不碰 |
| LLM API key | infra | 慢速顾问层需要 |

---

> **提醒**：阅读完本文档后，请先读 [设计文档](file:///c:/Users/admin/rw/docs/superpowers/specs/2026-12-07-rw-agent-llm-design.md) 再动手。旧 HANDOFF（`HANDOFF_home_20261204.md`）描述的是采集管线，**不要把两边的命令/路径/cpuset 搞混**。
