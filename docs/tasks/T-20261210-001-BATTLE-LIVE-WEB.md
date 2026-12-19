# T-20261210-001 任务卡：战斗实况 Web 实时渲染（TMX 底图 + 单位实况叠加）

| 字段 | 内容 |
|---|---|
| task_id | T-20261210-001 |
| title | 把 B11 对局战斗实况实时渲染到 Web 端（TMX 地图底图 + 单位实况覆盖层） |
| created_at | 2026-12-10 |
| owner | PM（总控）→ 架构师 → 工程师 → 执行审查 |
| current_state | COMPLETED（2026-12-10：架构 REV-ARCH-01 PASS+人类批准；实现返工 1 轮后 REV-IMPL-01 终裁 PASS；F-REV-3 留 remaining_work 于下次活跃对局收口） |
| retry_count | 0 |
| priority | P1 |

## objective

在浏览器中实时看到 B11 所在（或所回放）对局的战场画面：以对局地图的 TMX 地形为底图，
把 `/v1/observe` 流式数据中的单位（位置/HP/队伍）、资源（credits）、帧号叠加渲染，
做到"打开网页即可看战况"，不需要启动游戏客户端。

## background

- 项目主线：B11 LLM Agent（duel/melee 玩家级策略）。Skill 化决策层已通过机制层验证（W8''，
  见 verification/W8Q-SKILL-COVERAGE-REPORT-20261209.md）；12-10 凌晨 Lobby Join 新战线打通了
  relay 链路（HANDOVER_20261210.md），后续 B11 将进入真实多人房间 1v1——需要 Web 实况观测能力。
- 服务器 `/root/rw/b09_probe/sdk/b11_agent/dashboard_server.py`（12-09 22:31 项目自研）已实现：
  tail `public.jsonl` → 解析 daemon_{A,B}_llm_*（LLM 面板）、path=/v1/observe（战场实况）、
  world_map API 响应（width/height/metalSpots）→ FastAPI + SSE 推送（默认端口 8765，0.0.0.0）
  + FileResponse 提供 dashboard.html。
- 用户指定参考：https://github.com/RELAY-CN/TMX-Web-Edit（RELAY-CN 官方 RW 网页版 TMX 编辑器）。

## baseline_diagnosis_refs（门禁 A，非空）

1. **TMX-Web-Edit 技术调研**（2026-12-10 WebFetch README）：Vue 3 + TypeScript + Canvas 纯前端；
   按 TiledMap.java/TileSet.java 语义解析 .tmx（base64+zlib 图层，支持 gzip/zlib/无压缩）；
   官方 152 张地块图集（public/tilesets/bitmaps）；单位按 unit/type/team 匹配官方图集渲染；
   npm run dev / build；`npm run sync-assets` 从游戏资源生成内置地块清单。
2. **dashboard_server.py 代码勘查**（2026-12-10 服务器实测）：数据链路已通——SSE 全局 state
   {daemons, battlefield(最新 observe), world_map, sequence}；前端仅一个 dashboard.html
   （无 TMX 渲染、无单位图标）。
3. **W8'' 对局数据实测**（verification/w8q-skill-20261209/，本地）：public.jsonl 含完整
   /v1/observe 响应与 world_map 响应（238 行 telemetry 全程覆盖），可作为离线回放数据源。
4. **服务器地图资产实测**：runtime/b08/*/assets/maps/{skirmish,survival}/*.tmx 齐全
   （含 Small Island 等），含 assets/tilesets。

## scope_in

- Web 前端：TMX 地形底图渲染 + 单位实况覆盖层（位置/HP/队伍/credits/frame）。
- 数据链路：复用/扩展 dashboard_server.py 的 SSE（或演进为 WebSocket），断线重连。
- 离线回放模式：用 W8Q 证据 public.jsonl 驱动同一前端回放（无在线对局时即可演示与验证）。
- TMX-Web-Edit 的复用方式（整仓 fork / 抽取解析+渲染模块 / 参考 re-implement）由架构师定夺。

## scope_out

- 不做地图编辑功能（笔刷/触发器/生存波次等编辑器能力不在本任务）。
- 不做 Lobby Join 本身（那是 HANDOVER_20261210 的战线，本任务只做实况渲染）。
- 不修改 client.py / agent-sdk / game-lib.jar / BO6 基线。
- 不做多局观战大厅、录像存储后端、鉴权系统。

## constraints

- 服务器可改范围：b11_agent 目录内文件（dashboard_server.py 为项目既有扩展）+ 本地工作区
  D:\rwrts_recovery 自由写；新增服务器文件需在架构文档中列明。
- DEEPSEEK_API_KEY 及任何凭据不得进入前端代码/打印；交接文档明文密码问题顺带不在本任务扩散。
- 一次只跑一局测试；不碰 cpuset 0-1；不 pkill com.corrodinggames。
- 前端资产（官方 tilesets）来自服务器 runtime 游戏资产或 TMX-Web-Edit 仓库 public/ 目录，
  不得把整个游戏 assets 目录公开到公网（仅局域网/本机使用默认绑定）。
- TMX-Web-Edit license 需在架构阶段确认（引用方式合规）。

## core_hypotheses（门禁 B）

- H1「observe 单位坐标与 TMX 瓦片坐标系一致，可直接像素级叠加」——
  状态：unverified_minimal_probe。探针：取 W8Q public.jsonl 一帧 observe + 对局地图 tmx，
  前端静态叠加渲染 1 帧，肉眼看单位是否落在合理地形上（成本 <15 分钟）。
  判定：成功=单位图标落在地面/矿点等合理位置；失败=出现系统性偏移（需标定公式）。
- H2「public.jsonl 的 observe 采样率足以支撑'实时'观感」——
  状态：unverified_minimal_probe。探针：统计 W8Q public.jsonl 中 observe 行的时间间隔分布。
  判定：成功=典型间隔 ≤2s（SSE 直接推即可）；失败=需插值/降低"实时"预期为"准实时"。
- H3「TMX-Web-Edit 的解析/渲染代码可抽取复用」——
  状态：unverified_minimal_probe。探针：克隆仓库，定位 tmx parser 与 canvas 渲染模块边界，
  评估耦合度（是否绑定编辑器 UI）。判定：成功=可在半天内抽出纯渲染 demo；失败=改为
  fork 整仓裁剪或仅参考其 TileSet.java 语义自行实现最小渲染器。

## acceptance_criteria（操作逻辑判据，不用百分比）

- OP-W1 底图：打开页面能看到当前局地图的 TMX 地形（Ground/Items 正确渲染，非空白/网格占位）。
- OP-W2 实况叠加：我方与敌方单位按实时坐标显示图标，位置随帧更新，页面显示当前 frame 号。
- OP-W3 状态可见：受损单位可辨（HP 或血条/颜色），队伍归属可辨（我方/敌方），credits 实时显示。
- OP-W4 链路：SSE/WebSocket 实时推送，断开后自动重连；无对局时页面给出明确"等待对局"状态而非报错。
- OP-W5 回放：W8Q 证据 public.jsonl 可驱动同一前端回放至少 60s 对局内容（验证 OP-W1/W2/W3 的离线证据路径）。
- OP-W6 安全与合规：key/凭据零暴露；服务器绑定与端口在架构文档中声明并遵守不碰 cpuset 红区。

## relevant_files

- 服务器：/root/rw/b09_probe/sdk/b11_agent/dashboard_server.py（+ 可能新增前端静态目录）
- 本地：verification/w8q-skill-20261209/（回放数据）、rebuild/（任务/架构/审查文档）
- 参考：https://github.com/RELAY-CN/TMX-Web-Edit（fork 或抽取）

## knowledge_refs

- HANDOVER_20261210.md（服务器 /root/rw/b09_probe/sdk/）
- W8Q-SKILL-COVERAGE-REPORT-20261209.md
- .codebuddy/rules/project.mdc（§6 服务器安全边界）
