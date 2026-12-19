# ARCH-20261210-001 架构文档：战斗实况 Web 实时渲染（TMX 底图 + 单位实况叠加）

## 1. 文档元信息

| 字段 | 内容 |
|---|---|
| arch_id | ARCH-20261210-001-BATTLE-LIVE-WEB |
| task_id | T-20261210-001 |
| version | 1.0.0（初版，含门禁 B 探针结果） |
| date | 2026-12-10 |
| author | architect-b11-live |
| workflow | ai-team-workflow（REV-20261210-001-ARCH-01 = PASS，**已获人类批准 2026-12-10，冻结为实施基线**） |
| baseline_version | 新增（无既有前端渲染基线；dashboard_server.py SSE 链路为既有数据基线） |
| 探针产物 | work_battleweb/probe_h2.py、work_battleweb/probe_h2_result.json、work_battleweb/TMX-Web-Edit/（浅克隆 @ 2026-12-10） |

## 2. 需求摘要

浏览器中实时观看 B11 对局战场：以对局地图 TMX 地形为底图，将 `/v1/observe` 流式数据中的单位（位置/HP/队伍）、资源（credits）、帧号叠加渲染；无在线对局时可用 W8Q 证据 public.jsonl 离线回放同一前端。不做地图编辑、不做 Lobby Join、不做多局大厅/录像后端/鉴权（scope_out）。

## 3. 基线诊断依据（门禁 A，非空）

沿用任务卡 4 条 refs，并补充本次探针新证据：

1. **TMX-Web-Edit 技术调研**（任务卡 ref，2026-12-10 WebFetch README）——本次探针升级为**整仓浅克隆实测**（见 §8 H3）：Vue 3.5 + TS + Vite + Canvas 纯前端；`src/tmx/parse.ts` 按 TiledMap.java/TileSet.java 语义解析（base64+gzip/zlib/无压缩/csv、GID flip 位、embedded_png 内嵌、外部 .tsx 目录回退、动态列数）；**License = Apache-2.0**（LICENSE 201 行，全文核对）；`public/tilesets/bitmaps/` 实测 152 张官方位图；`src/game/builtin-tilesets.json`（44KB）为官方地块清单。
2. **dashboard_server.py 代码勘查**（任务卡 ref，服务器实测，本地无副本）：SSE 全局 state {daemons, battlefield(最新 observe), world_map, sequence}，FastAPI 默认 8765 / 0.0.0.0，FileResponse dashboard.html；前端仅一个 dashboard.html，无 TMX 渲染。**约束**：本架构基于 PM 转述的字段集设计，实施第一步需对照服务器文件实测校准字段名（见 §6 标注）。
3. **W8Q 对局数据实测**（任务卡 ref + 本次 H2 探针）：public.jsonl 每行一条 JSON 记录（HTTP 类：method/path/status/response/wallSeconds；note 类：daemon 工具调用流水）。host 端 21452 条 HTTP + 1438 条 note，其中 `/v1/observe` 5331 条、`/v1/map` 仅 **1 条**（开局一次性）、`/v1/world` 5332 条；observe 响应含 frame/gameTimeMs/resources.credits/ownedUnits/visibleEnemies/visibleAllies/visibleNeutral。文件按 32MiB 截断（末行可能不完整，解析需容错）。
4. **服务器地图资产实测**（任务卡 ref）：runtime/b08/*/assets/maps/{skirmish,survival}/*.tmx 齐全（含 Small Island），含 assets/tilesets。本次补充：W8Q `/v1/world` 响应中 `map: "maps/skirmish/[p2]Small_Island (2p).tmx"` 与 world_map `width/height=2200x2200`、metalSpots 4 点，可与服务器 tmx 文件一一对应。

## 4. 架构总览

```
┌─ 在线链路 ────────────────────────────────────────────────┐
│ daemon/public.jsonl ─→ dashboard_server.py（既有 tail+SSE）│
│   ├─ SSE /api/stream: world_map(快照) + battlefield + …   │
│   ├─ GET /api/map_tmx?name=…（新增，白名单只读 .tmx）      │
│   └─ Static /battle → b11_agent/battleweb/（新增前端产物） │
└──────────────────────────────┬───────────────────────────┘
                               │ 同一 SSE 事件 schema
┌─ 回放链路 ───────────────────┴───────────────────────────┐
│ 本地 replay_server.py（新增，不上服务器）                  │
│   读 W8Q public.jsonl → 按 gameTimeMs 节流 → 同 schema SSE │
└──────────────────────────────┬───────────────────────────┘
                               ▼
┌─ 前端 battleweb/（新增，Vite+TS，无框架依赖）─────────────┐
│ feed.ts(SSE 适配/重连) → viewer.ts(TMX 底图, 抽取自        │
│ TMX-Web-Edit src/tmx/*) → overlay.ts(单位/HP/credits/frame)│
└──────────────────────────────────────────────────────────┘
```

核心原则：**前端唯一数据契约 = SSE 事件流**；在线与回放是同一契约的两个生产者，前端零分支。

## 5. 模块职责

### 5.1 前端（新增，本地开发后构建产物部署到服务器）

| 模块 | 来源 | 职责 |
|---|---|---|
| `src/tmx/`（parse/types/base64/images） | **抽取自 TMX-Web-Edit**（Apache-2.0） | TMX 解析为 TmxMap；tileset 位图加载（embedded_png / 内置清单）；tileSourceRect |
| `src/game/builtin.ts` + `builtin-tilesets.json` | 抽取 | 官方地块清单、.tsx 目录回退解析（`builtinImageUrl` 改为可配置 BASE_URL，去除 Vite `import.meta.env` 耦合） |
| `src/render/viewer.ts` | **参考 MapCanvas.vue 绘制逻辑自研**（去 Pinia 化） | 底图渲染：按图层序绘制 Ground/Items tile 层（含 FLIP_H/V/D）+ objectgroup 装饰单位；底图一次性预渲染到 offscreen canvas |
| `src/render/overlay.ts` | 新写 | 实况层：单位图标（按 type 匹配官方图集，参考 unitPreview.ts 纯函数部分）、血条、队伍色描边（我方=蓝/敌方=红）、credits/frame HUD、"等待对局"态 |
| `src/feed.ts` | 新写 | EventSource 适配：world_map 快照缓存、battlefield 更新、sequence 去重、断线自动重连与状态提示 |
| `src/main.ts` + `index.html` | 新写 | 装配；底图层与实况层双 canvas 叠放，视口平移/缩放 |
| 单位图集数据 | 抽取 `game/units.ts`、`unitPreview.ts` 纯函数 | type→图块匹配（unit/type/team 归一化，turret 变体别名） |

### 5.2 数据链路

| 组件 | 改动 |
|---|---|
| `dashboard_server.py`（服务器，既有） | ① SSE 建连时先推一次 `world_map` 快照再进入增量流（当前 /v1/map 整局仅请求一次，后连客户端拿不到地图尺寸——H2 探针实测证据）；② 新增 `GET /api/map_tmx?name=` 只读端点：按 `/v1/world` 的 map 字段名从 runtime maps 目录取 .tmx，**路径白名单校验**（仅允许该目录树内 .tmx，拒绝 `..`/绝对路径，防路径穿越）；③ 新增 `/battle` → battleweb 静态目录路由。均不新增服务器 .py 文件 |
| `dashboard.html`（服务器，既有） | **保留不动**（LLM/daemon 面板为既有验收链路）；仅在页头加一行跳转 `/battle` 的链接（可选） |
| `replay_server.py`（本地新增，不部署） | stdlib-only：读 public.jsonl → 提取 `/v1/map` 首响应当 world_map 快照 → observe 记录按相邻 gameTimeMs 差值节流推送同 schema SSE；跳过坏行（32MiB 截断容错）；支持 `--speed`（默认 1x 实时） |

## 6. 接口与数据契约

> ⚠️ 以下 schema 已于实施步骤 4 前以服务器 dashboard_server.py 实测源码校准（F-1 闭环，2026-12-10，本地副本 work_battleweb/server/dashboard_server.py.orig）。**与 v1.0.0 转述版的关键差异**：SSE 事件名为 `update`（单事件聚合推送，无独立 world_map/battlefield/state 事件）；battlefield 敌方字段名为 `enemies`（非 visibleEnemies）且带 `team`；`sequence` 为服务器内部计数、**不在 payload 中**；"无对局" = `battlefield:null`（无 state 事件位）。前端 feed.ts 为唯一适配点。

### 6.1 SSE 事件（/api/stream，dashboard_server.py 实测 + replay_server.py 同构）

```ts
// event: update —— 唯一事件名；每次 state.sequence 变化后推送（tail 轮询 0.3s）
{ "type": "update",
  "battlefield": {                    // 无对局/尚无 observe 时为 null（前端"等待对局"态依据）
    "frame": 5067, "gameTimeMs": 81072,
    "credits": 5453, "playerId": "0", "worldEpoch": "…",
    "width": 2200, "height": 2200,    // world_map 缺失时按单位 max 推断取整
    "ownedUnits": [{"id":"3","type":"commandCenter","x":990.0,"y":1670.0,
                    "hp":4000,"maxHp":4000,"team":0}],   // team = playerId ?? 0
    "enemies":    [{"id":"6","type":"c_tank","x":1149.03,"y":635.84,
                    "hp":210,"maxHp":210,"team":1}],     // 敌方无 tech/complete（safe_result_projection），overlay 须容忍缺省；受 FOW 限制，UI 标注"视野内敌人"
    "metalSpots": [{"x":1010,"y":270},…],
    "_t": 1765340000.0 },
  "daemons": { "A": {"llm_inputs":[…],"tool_calls":[…],"deposited":[…]},
               "B": {…} },          // battleweb 不消费，保留
  "world_map": {                    // /v1/map 整局仅一次；实施新增：建连快照 + mapName 字段（来自 /v1/world 的 map 字段，增量不破坏既有消费者）
    "width":2200, "height":2200,
    "metalSpots":[{"x":1010,"y":270},{"x":1590,"y":1050},{"x":470,"y":1070},{"x":1070,"y":1790}],
    "mapName":"maps/skirmish/[p2]Small_Island (2p).tmx" },
  "timestamp": 1765340000.0 }
// REST 快照（既有，辅助）：GET /api/state → {battlefield, daemons, world_map}；GET /health → frame/credits/sequence
```

### 6.2 REST

- `GET /api/map_tmx?name=maps/skirmish/….tmx` → `text/xml`（.tmx 原文）。白名单：仅 runtime maps 目录树内 `.tmx`；403 拒绝其余。
- 前端拉取静态资产：`/battle/tilesets/bitmaps/<name>`（152 张官方位图，来自 TMX-Web-Edit 仓库 public/，与游戏资产同源）。

### 6.3 坐标契约（H1 待验证，先按此假设实现）

observe 单位 x/y 为世界像素（0..2200），TmxMap 渲染像素 = tile 坐标 × tilewidth（Small Island 预计 110×110 tiles × 20px = 2200×2200）。假设两坐标系同向（y 向下）可直接叠加；若实测存在 y 翻转/半 tile 偏移，在 viewer.ts 暴露 `transform: {scale, dx, dy, flipY}` 标定参数修正，不改数据契约。

## 7. 技术选型与理由

### 7.1 TMX-Web-Edit 复用方式：**抽取模块**（三选一，已定）

| 选项 | 结论 |
|---|---|
| A. 整仓 fork 裁剪 | **否**。仓库含 20+ Vue 组件、Pinia 编辑器 store、survival/triggers/validation/tutorial/antiReverse 等编辑器能力（scope_out 全部不做）、混淆构建链（obfuscate-dist/verify-dist）；裁剪量大且升级困难，引入 90% 死代码 |
| **B. 抽取模块（选定）** | 所需文件小且边界清晰：`src/tmx/parse.ts`(12.7KB)+`types.ts`(4.2KB)+`base64.ts`+`images.ts`(3.3KB)、`game/builtin.ts`+`builtin-tilesets.json`(44KB 清单)、`render/avgColor.ts`、`render/objectGeometry.ts`、`game/units.ts`+`unitPreview.ts`(纯函数部分)、units/misc 图集 tsx 定义（在清单内）；运行时依赖仅 pako。H3 探针证实 `src/tmx/parse.ts` 仅 import pako+本地 types，无 UI 耦合 |
| C. 参考自研最小渲染器 | **否**。需重新对齐 TiledMap.java/TileSet.java 语义：GID flip 三标志位、embedded_png base64 内嵌、外部 .tsx 目录回退（整路径→后2段→后1段）、按位图动态计算列数——TMX-Web-Edit 已完成且带 tests，重写零收益高风险 |

MapCanvas.vue 本身不复用（import Pinia store，与编辑器工具状态强耦合），其绘制序列作为 viewer.ts 的实现参考；unitPreview.ts 中 `getUnitPreview/unitPreviewRotation/unitTileMatches` 为纯函数可直接抽取，仅 `useUnitPreviewImages` 组合函数丢弃（feed 驱动的图片缓存自写）。

**License 合规（约束项已闭环）**：Apache-2.0 允许商用/修改/再分发；要求在被抽取模块目录保留 LICENSE 副本并在文件头 NOTICE 注明 "Derived from RELAY-CN/TMX-Web-Edit (Apache-2.0)"。

### 7.2 数据链路：**复用 dashboard_server.py SSE，做三点演进**（不换 WebSocket）

理由：SSE 已跑通（ref#2）、单向推送足够（无客户端上行需求）、EventSource 原生自动重连满足 OP-W4；observe p50 间隔 0.62s（H2），SSE 带宽与延迟均无压力。演进点即 §5.2 三项（建连快照/map_tmx 端点/静态路由）。

### 7.3 前端与 dashboard.html 关系：**共存**

dashboard.html 保留（既有 LLM 观测与验收链路依赖）；battleweb 为独立入口 `/battle`，互不阻塞。不做单页整合，避免回归既有功能。

### 7.4 前端技术栈：Vite + TypeScript + 原生 Canvas 2D，**不引入 Vue/Pinia**

抽取模块去掉 Vue 依赖后无框架必要；降低构建与部署复杂度（产物为纯静态文件，FastAPI StaticFiles 直挂）。

## 8. 核心假设与最小验证（门禁 B 探针结果）

| 假设 | 状态 | 探针与证据 |
|---|---|---|
| **H1** observe 单位坐标与 TMX 瓦片坐标系一致 | **verified（PASS，2026-12-10 实施探针）** | probe_h1_render.py / probe_h1_render.png / probe_h1_crop_*.png（work_battleweb/）：① world_map 2200×2200 == tmx 110×110×20px=2200×2200；② frame=5067 extractorT1 (1070,1790) 与 metalSpot (1070,1790) 像素级重合且恰落在地图 res_pool 矿点贴图上；③ commandCenter (990,1670) 落在底部基地平台（与官方 minimap `[p2]Small_Island (2p)_map.png` 绿色 1 号出生位一致）；④ c_tank (1149,636) 落在顶部平台东侧可通行灰地；⑤ 4 个 metalSpots 全部落在矿区贴图。判定：坐标系同向（y 向下）、零偏移、无缩放，**transform=identity 无需标定**；图中深色平台区块经官方 minimap 比对确认为地图本身内容 |
| **H2** observe 采样率足以支撑"实时"观感 | **verified（PASS）** | probe_h2.py 实测（work_battleweb/probe_h2_result.json）：host 端 5331 条 observe，游戏时钟跨度 3508.5s（58.5 分钟局），相邻间隔（游戏时钟）**p50=0.624s / p90=0.752s / p95=0.768s / max=1.024s**，>2s 空洞 **0 个**；join 端 1742 条，p50=0.704s / max=1.216s，同样 0 空洞。判定标准（p50/p90≤2s）满足 → SSE 直推即可，无需插值 |
| **H3** TMX-Web-Edit 解析/渲染代码可抽取复用 | **verified（PASS，有边界条件）** | 整仓浅克隆实测：① License **Apache-2.0**（LICENSE 全文 201 行核对），合规；② 解析模块 `src/tmx/parse.ts` 纯净（仅依赖 pako + 本地 types，浏览器 DOMParser），`src/tmx/images.ts` 负责位图加载与 tileSourceRect，`src/game/builtin.ts`+`builtin-tilesets.json` 为官方清单/tsx 回退——半天内可抽出；③ **渲染器不是独立模块**：绘制逻辑在 `MapCanvas.vue` 内且 import Pinia `useEditorStore`，强耦合编辑器状态 → 底图渲染按其逻辑自研 viewer.ts（去 store 化），这仍在"半天抽出纯渲染 demo"成本内，故判 PASS 而非 FAIL。另实测 `public/tilesets/bitmaps` 共 152 张，单位图集匹配逻辑（unitPreview.ts）为可抽取纯函数 |

### H1 探针计划（实施步骤第一步，成本 <15 分钟 + 资产拉取）

1. 从服务器拉取 `maps/skirmish/[p2]Small_Island (2p).tmx`（对应 W8Q worldEpoch 的 map 字段）至本地 work_battleweb/assets/，并比对 world_map width/height 与 TMX width×tilewidth。
2. viewer 静态渲染该 tmx（OP-W1 单帧）。
3. 叠加 W8Q 实测锚点帧（frame=5067：commandCenter (990,1670) hp4000 / c_tank (1149.03,635.84)；开局帧 frame=0：commandCenter (990,1670)、builder (990,1730)）画十字标记；另叠加 4 个 metalSpots。
4. **判定标准**：成功 = 基地/坦克图标落在合理地形（基地在主基地平台、坦克在可通行地面）、metalSpots 落在矿区贴图；失败 = 出现系统性偏移（y 翻转：镜像对称错位；半 tile：统一偏移 ~10-20px）→ 在 viewer.ts transform 标定参数中记录公式，回退零。失败且无法用线性变换标定时（非线性错位）→ 上报 PM 重新评估。

## 9. 影响文件范围

### 新增（本地）
| 路径 | 说明 |
|---|---|
| `work_battleweb/probe_h2.py` / `probe_h2_result.json` | H2 探针（已存在） |
| `work_battleweb/TMX-Web-Edit/` | H3 探针克隆（已存在，仅探针用途） |
| `work_battleweb/battleweb/` | 前端工程（实施阶段）：src/{tmx,game,render,feed,main}、public/tilesets/bitmaps/*（152 张）、index.html、vite.config.ts、tests/ |
| `work_battleweb/replay_server.py` | 本地回放 SSE 服务器（不上服务器） |

### 修改（服务器，b11_agent 目录内）
| 路径 | 说明 |
|---|---|
| `/root/rw/b09_probe/sdk/b11_agent/dashboard_server.py` | §5.2 三项演进：建连 world_map 快照、GET /api/map_tmx 白名单端点、/battle 静态路由 |
| `/root/rw/b09_probe/sdk/b11_agent/battleweb/`（新增目录） | 前端构建产物 + LICENSE/NOTICE + tilesets/bitmaps（152 张）+ 官方单位图集位图 |
| `/root/rw/b09_probe/sdk/b11_agent/dashboard.html` | 仅可选加一行 `/battle` 跳转链接（不改功能） |

### 明确不改
client.py / agent-sdk / game-lib.jar / BO6 基线 / 任务卡 objective / 整个游戏 assets 目录（不公开到静态路由）。

## 10. 实施步骤（建议顺序）

1. **H1 探针**（§8 计划）：拉 tmx+tilesets，单帧叠加判定坐标系 → 更新 H1 状态后才开始大改动。
2. **抽取与底图**：拷贝 src/tmx/*、builtin 清单（去 Vite BASE_URL 耦合）→ viewer.ts 渲染 OP-W1 单帧（本地 vite dev）。
3. **实况层 + 回放**：overlay.ts（图标/血条/队伍色/credits/frame HUD）+ replay_server.py 驱动同一前端跑通 OP-W2/W3/W5（离线先行，不依赖服务器）。
4. **SSE 在线链路**：feed.ts 接 dashboard_server.py（字段校准！§6 警示），断线重连 + 等待对局态（OP-W4）。
5. **服务器部署**：battleweb 产物 + LICENSE/NOTICE 上传 b11_agent/battleweb/；dashboard_server.py 加路由/端点；tmx 白名单与安全核查（OP-W6：grep 产物确认零 key/凭据；端口绑定维持 8765/0.0.0.0 不变，不碰 cpuset）。
6. **执行审查验收**：按 §12 OP-W1~W6 逐条取证。

## 11. 风险与回滚

| # | 风险 | 缓解 | 回滚 |
|---|---|---|---|
| 1 | H1 坐标系不一致（y 翻转/偏移/缩放） | 探针前置为实施第一步；viewer 留 transform 标定参数 | 无法线性标定则上报 PM 重估；不影响既有 dashboard.html |
| 2 | 敌方单位受视野限制（FOW）闪烁/缺失；敌方无 tech/complete 字段 | UI 明确标注"视野内敌人"；overlay 字段缺省容忍 | 纯 UI 表述问题，不阻塞验收（OP-W2 判据为"位置随帧更新"） |
| 3 | 服务器暴露面扩大（公网可见 .tmx/位图；路径穿越） | map_tmx 白名单+后缀校验；静态目录仅含 tilesets/前端产物，不含整个游戏 assets；绑定维持现状 | 摘除 /battle 路由即回滚到既有 dashboard 单页 |
| 4 | public.jsonl 32MiB 截断 → 超长局回放缺尾部（host 末帧 219282） | replay_server 跳过坏行；回放判据 OP-W5 只要求 60s 内容 | 无 |
| 5 | dashboard_server.py 修改回归既有 SSE 消费者 | 三项演进均为**新增**端点/事件，不改既有事件语义；改动前先备份原文件 | 还原备份文件 |
| 6 | 2200×2200 底图逐帧重绘卡顿 | 底图预渲染 offscreen canvas，实况层独立 canvas 只画单位 | 无 |

## 12. 测试策略与验收标准（对照 OP-W1~W6）

| 判据 | 验证方式 |
|---|---|
| OP-W1 底图 | H1 探针 + 本地 vite 打开 Small Island：Ground/Items 正确渲染（地形可辨、非空白/网格）；vitest 单测：parse 样本 tmx 断言 width/height/图层数/GID flip 解码/tsx 目录回退 |
| OP-W2 实况叠加 | 回放模式（replay_server 1x）观察单位随帧移动、frame 号跳动；抽查一帧单位像素坐标与 observe x/y 一致 |
| OP-W3 状态可见 | 受损单位血条长度<100%；我方/敌方颜色区分；credits 数值随帧变化（5453 等实测值比对） |
| OP-W4 链路 | 在线模式手动 kill/恢复 SSE 连接：EventSource 自动重连并恢复更新；无对局时显示"等待对局"态（state 事件）而非报错 |
| OP-W5 回放 | `python replay_server.py --file verification/w8q-skill-20261209/native/host/public/public.jsonl` 驱动前端 ≥60s（游戏时钟），期间 OP-W1/W2/W3 全部可复核 |
| OP-W6 安全合规 | grep battleweb 产物零 API key/凭据；map_tmx 白名单负例测试（`?name=../../etc/passwd` → 403）；端口/绑定声明（8765/0.0.0.0 维持）；不公开整个 assets |

测试分层：vitest 单测（tmx/feed 解析层）+ 手动验收（OP-W 全链路，回放优先，在线其次——一次只跑一局测试，遵守任务卡约束）。

## 13. 变更日志

| 版本 | 日期 | 变更 |
|---|---|---|
| 1.1.0 | 2026-12-10 | 人类批准进入实现；暴露面决策：**维持 0.0.0.0:8765，/api/map_tmx 与 tilesets 静态位图新增简单口令（服务器 env BATTLEWEB_TOKEN，前端以 query 参数携带，缺失/不符 → 403）**；并入审查 required_changes：F-1 实施步骤 4 前以服务器源码实测回填 §6.1 state schema；F-2 在线联调实测 battlefield wall 间隔 p90≤2s 否则降级"准实时"标注；F-3 viewer.ts 超 1 人日按 H3 失败分支上报；F-4 部署清单加 Apache-2.0 §4(b) 修改文件声明核查项 |
| 1.0.0 | 2026-12-10 | 初版：完成 H2/H3 探针（H2 PASS：p50 0.624s/p90 0.752s/max 1.024s；H3 PASS：Apache-2.0、tmx 模块可抽取、渲染器需去 Pinia 自研 viewer）；选型定为抽取模块 + SSE 演进 + 与 dashboard.html 共存；H1 保持 unverified 并给出探针计划 |
