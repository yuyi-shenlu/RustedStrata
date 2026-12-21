# 调研报告 RESEARCH-20261221-001：外部项目 RELAY-CN/RustedWarfare-Base-Engine

## 元信息

- **report_id**: `RESEARCH-20261221-001`
- **document_id**: `RESEARCH-20261221-001`
- **version**: `v1.0`
- **status**: `COMPLETED`（调研完成；含未实测项与开放问题，见 §5）
- **task_id**: 无（用户直接发起的调研任务，非门禁 A/B 架构任务）
- **owner**: 协调者（PM 入口）
- **researched_at**: `2026-12-21`（Asia/Shanghai）
- **调研对象**: `https://github.com/RELAY-CN/RustedWarfare-Base-Engine`
- **objective**: 评估该外部项目与 RustedStrata 三层决策架构（Rule / DNN / LLM）及 RW 1.15 Headless 回放采集链路的关系，判断能否替代、借鉴或集成。
- **纪律声明**: 本报告不修改任何代码、不触碰 `rw/`、`rw2/` 原始数据、不连接采集机器执行命令；结论按 `[CC]`/`[CT]`/`[IN]`/`[HY]`/`[UN]` 分级，外部项目自述的验证数字标为 `[CC]`（可在其仓库文档核对），未在本机复现的标为 `[UN]`。

---

## 1. 调研范围与方法

- **信息源类型**：① GitHub 仓库主页与 README；② `docs/architecture.md`、`docs/validation.md`、`docs/compatibility.md`；③ 浅克隆 + `git fetch --unshallow` 后的完整提交历史；④ 公开头文件 `include/*.h`；⑤ 本地 `agent-operation/` 检索 `RELAY-CN` 关键字以排除命名混淆。
- **操作记录**：
  - `WebFetch https://github.com/RELAY-CN/RustedWarfare-Base-Engine`
  - `WebFetch https://api.github.com/repos/RELAY-CN/RustedWarfare-Base-Engine`（返回 API rate limit，未取得 JSON 元数据）
  - `WebFetch` 读取 `docs/architecture.md`、`docs/validation.md`
  - `git clone --depth 1` 到 `C:\Users\admin\AppData\Local\Temp\rwbe`，随后 `git fetch --unshallow` 取得完整历史
  - 统计 `RW_API` 声明数、检查 LICENSE 文件、读取 `AGENTS.md`/`docs/compatibility.md`/`include/rw_world.h`
  - `Grep "RustedWarfare-Base-Engine|RELAY-CN"` 本地 `c:\Users\admin\rw` 与 `D:\rwrts`
- **未做**：未编译/运行该 C 库，未跑其 `tools/build.py --test`；其差分测试数字仅采信仓库 `docs/validation.md` 自述。

---

## 2. 来源清单（sources）

| 索引 | 来源 | 类型 | 访问日期 | 可信度 |
|------|------|------|---------|--------|
| S1 | GitHub 仓库主页 / README | 官方仓库 | 2026-12-21 | 高 |
| S2 | `docs/architecture.md` | 官方仓库 | 2026-12-21 | 高 |
| S3 | `docs/validation.md` | 官方仓库 | 2026-12-21 | 高（作者自述实测记录） |
| S4 | `docs/compatibility.md` | 官方仓库 | 2026-12-21 | 高 |
| S5 | `include/*.h`（`rw_engine.h` 27、`rw_lifecycle.h` 55、`rw_terrain.h` 29、`rw_combat.h` 14、`rw_world.h` 15、`rw_tmx.h` 1） | 源码 | 2026-12-21 | 高 |
| S6 | `git log`（47 commits，2026-12-01 → 2026-12-19） | 仓库历史 | 2026-12-21 | 高 |
| S7 | 本地 `agent-operation/` 中 `RELAY-CN` 命中 | 本地文档 | 2026-12-21 | 高（确认为无关中继标签） |

---

## 3. 可核验事实（facts，`[CC]`）

### 3.1 仓库元信息

- 仓库 `RELAY-CN/RustedWarfare-Base-Engine`，作者 `deng-rui`，组织 `RELAY-CN`。
- 单分支 `main`，**47 次提交**，首提交 2026-12-01（`feat(engine): 实现严格浮点运动碰撞内核与跨语言示例`），最新提交 2026-12-19（`feat(lifecycle): 接入中立载具换队与队伍传播`）。
- **无 tag、无 release、无 LICENSE 文件**（无许可证即默认保留所有权利，不能直接拷贝源码入本项目）。
- 语言 **C17**，通过同一 C ABI 提供 Rust、Java(FFM)、Python(ctypes) 绑定；无第三方运行时依赖；示例覆盖 15 个场景。
- 参考对象为 RW 1.15：桌面版 `game-lib.jar`、HPS 私有服务器包内 `game-lib.jar`（两者 SHA-256 相同）、`RustedWarfare-1.15.apk`（dex2jar 转译）；私有 JAR/APK 不入库，只在本机 `.local/` 做差分。
- 公开 `RW_API` 声明 **141 个**（`rw_engine.h` 27、`rw_lifecycle.h` 55、`rw_terrain.h` 29、`rw_combat.h` 14、`rw_world.h` 15、`rw_tmx.h` 1）。

### 3.2 已实现能力

- 数学语义：原版查表 sin/cos（8192 项）、atan2（1025 项）、`java_int` 截断饱和、`-0.0` 保留、线段相交等；编译约束 `-fno-fast-math -ffp-contract=off -fexcess-precision=standard`，MSVC `/fp:strict /utf-8`。
- 运动/转向：直接速度与惯性模式、漂移衰减、侧移、碰撞偏移消费、角速度/角加速度、转向锁、倒车切换。
- 碰撞：层过滤、排除单位、质量分配、编队权重、静态目标、接触记录、最多 10 个邻近候选、32×32 空间桶、候选刷新时间、两遍碰撞、整帧错误回滚。
- 地图/地形：`RW_WITH_TMX=ON` 读取原版 TMX/TSX 静态地形，为 8 种移动类型生成代价层；跨格阻挡、贴边滑动、建筑格脱困；建筑足迹与占位动态刷新；直线受阻格查询。
- 寻路：按移动类型生成静态连通区，同步逐格求解，支持目标半径、不可达替代、朝向、倒车、净空偏好。
- 命令与编队：批量替换/追加普通移动目标、近目标队尾合并、领队与槽位分配、跟随、取消领队重编队、错误整批回滚。
- 生命与生命周期：受击、修复、护盾、致死、残骸、队伍计数、挂载槽位、运输货舱装载资格、中立载具换队、事件队列。
- 自有离线回放：`tools/replay_world.py` 录制/重放 v3 JSON（含库 SHA-256、命令/快照摘要、每帧状态哈希；世界哈希版本 3，FNV-1a 64 位）。

### 3.3 明确未实现（README 与 `docs/architecture.md` 原文承认）

- 武器、弹道、炮塔索敌与开火、完整伤害策略；
- 建造生产、资源经济、队伍经济缓存；
- 规则/脚本/AI/触发器、单位特殊能力、类型自动创建、完整目标资格、完整随机状态；
- 网络锁步、重连、完整存档、原版回放；
- 完整对局逐 tick 差分验收。
- 原文结论：**「还不能运行完整对局，也不能宣称整个引擎与原版完全一致。」**

### 3.4 验证方法与自述结果（`docs/validation.md`）

- 差分方式：用 Java 反射/ASM 直接调用原版方法作 oracle，比较 **binary32 原始位模式，无 epsilon、不合并 ±0**；任意位差异即非零退出。
- 数值内核：MSVC / Clang -O2 / Clang -O0 三组，每组 **911,493 条比较、0 差异**（曾真实发现并修复 MSVC 将 `abs(-0)` 清符号位的 bug）。
- 世界快照：Clang 36×600，桌面/HPS/APK 各 21,758 / 21,758 / 21,636 个快照 0 差异；MSVC 24×300 为 7,346 / 7,346 / 7,224 个 0 差异。
- 地形移动：Clang 48×600 每端 28,800 个快照 0 差异。
- 地图代价层：84 张原版 TMX，三端各 83,683,200 字节 0 差异；真实 HPS 1v1 地图 423,200 字节 0 差异。
- 动态占位：区域 ID 26,151,000 字节 0 差异；真实 HPS 1v1 开局 210 单位快照 1,534,100 字节 0 差异。
- 寻路：每端 14,400 条完整路径逐格一致；真实 HPS 宿主内 256 条查询 17,058 格点一致。
- 命令：12,026 个快照 0 差异；真实 HPS 6 单位命令流 960 帧 316,466 状态字一致。
- 局限（作者自述）：仅 Windows x64 + 特定编译器/JDK 实测；APK 移动只覆盖无订单非倒车；Android ART 未跑；参考夹具不替代完整对局调度验证。

---

## 4. 推断（inferences，`[IN]`）

| 维度 | 推断 | 依据 |
|------|------|------|
| 能否替代官方 1.15 Headless 做 replay 采集/保真 | **不能**：无武器/经济/建造/生产/迷雾/AI/网络，不能跑完整对局；自有 FNV-1a 哈希不是原版 checksum，不满足「逐帧 checksum 完全匹配」 | §3.3、§3.4 |
| 能否用于 DNN 机制层 | **可作为确定性参考**：运动、转向、碰撞、编队、地形代价、寻路已逐位对齐原版，C ABI + Python 绑定、无 JVM，适合离线生成/校验机制特征与规则层确定性事实（代价层、可达性） | §3.2、§3.4 |
| 能否用于后期 RL / 自对弈批量 rollout | **潜在候选，当前不可用**：缺战斗/经济/生产/胜负，需等其路线图第 2、3 阶段（对局状态 → 规则与 AI）完成后再评估 | §3.3 |
| 方法论价值 | 其「oracle 直调原版方法 + 原始位比较 + 报告状态防旧结果冒充」做法可借鉴到本项目采集 checksum 与回放保真验收 | §3.4 |
| 合规风险 | **无 LICENSE**，默认保留所有权利，不能拷贝其源码入项目，需联系作者确认授权 | §3.1 |
| 命名混淆 | 作者组织名 `RELAY-CN` 与本地 `agent-operation/` 文档中的公共中继标签 `RELAY-CN` 无关，勿混淆 | S7 |

---

## 5. 未核实 / 开放问题（unverified，`[UN]`）

1. 未在本机实际编译/运行该 C 库，其宣称的 0 差异仅采信 `docs/validation.md` 自述。
2. 未核实作者是否计划添加开源许可证。
3. 未核实其武器/经济/随机状态分支的实际进展与时间表。
4. 跨平台（Linux/macOS/Android ART）与完整对局逐 tick 差分未验证（作者亦自述未做）。
5. 未评估其 Python 绑定在本项目 DNN v1 数据管线中的实际集成成本与性能。

---

## 6. 冲突信息（conflicts）

- 无技术结论冲突。
- 仅存在命名冲突风险：`RELAY-CN` 在本地文档中曾指公共中继标签，与本仓库组织名无关，已核实（S7）。

---

## 7. 与本项目的关系判断

| 项 | 判断 | 分级 |
|----|------|------|
| 替代官方 1.15 Headless 采集 | 不可行 | `[CC]` |
| 机制层离线参考（运动/碰撞/地形/寻路/编队） | 可作为候选 | `[IN]` |
| RL 模拟器 | 当前不可用，后续跟踪 | `[IN]` |
| 方法论借鉴（oracle 直调 + 原始位比较） | 建议借鉴 | `[IN]` |
| 源码复用 | 受许可证阻塞 | `[CC]` |

---

## 8. 对架构/后续工作的直接影响

1. **不引入主链路**：RustedStrata 采集与保真验收继续使用官方 1.15 Headless 引擎 + agent SDK。
2. **优先候选用途**：借其 TMX 代价层 / 寻路 / 运动语义做机制特征的离线校验（对应六维能力「机制」层 DNN 主责）。
3. **许可证前置**：如需复用任何源码，先联系作者确认授权。
4. **跟踪观察**：关注其第 2 阶段（武器/经济/随机）进展，再评估 RL 模拟器价值。
5. **方法论借鉴**：可将其「oracle 直调原版 + 原始位比较 + 报告状态」写入采集 checksum 验收规范参考。

---

## 9. 变更记录

| 版本 | 日期 | 变更摘要 | 责任 Agent |
|------|------|---------|-----------|
| v1.0 | 2026-12-21 | 首次归档外部项目调研（RESEARCH-20261221-001） | 协调者（PM 入口） |
