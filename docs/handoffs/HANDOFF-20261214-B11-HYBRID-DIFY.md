# 交接文档：B11 规则+LLM 混编分支（Dify 可视化编排）

> **更新提示（2026-12-17）**：最新状态见 `HANDOFF-20261217-B11-HYBRID-DIFY.md`。

- **doc_id**: `HANDOFF-20261214-B11-HYBRID-DIFY`
- **交接时间**: 2026-12-14 16:30 +08:00
- **项目**: B11 LLM Agent —— 让 Agent 学会打一局《铁锈战争》
- **本分支定位**: 规则 + LLM 混编；**Dify 只用于监督 / 人工微调 / 可视化编排，不接管游戏热路径**
- **服务器分支目录**: `/root/rw/b11_hybrid_dify/`
- **状态**: Phase 0/1 探针完成，Phase 2 影子画布可用，Phase 3+ 待放行；**未跑游戏、未提交任何 SDK 指令**

---

## 0. 先看这三条（30 秒上手）

1. **影子画布（可直接打开微调）**：
   `https://chaowei.shenlu.help:8081/app/89aba5a8-eaf4-4be8-b409-29347037e3b1/workflow`
   > ⚠️ 正确路径是 `/app/{id}/workflow`。历史文档里写的 `/console/app/{id}` 会 **404**，已实测（见 §8）。
2. **服务器分支**：`/root/rw/b11_hybrid_dify/`（主线在 `/root/rw/b09_probe/sdk/b11_agent/`，两边不得混用）。
3. **铁律**：答案唯一、能当场算出来的走脚本快路；需要权衡、要看过程、以后会改的才进 Dify 画布。**Dify 不做热路径决策**。

---

## 1. 这个分支是怎么来的

B11 主线是纯 `llm-skill` 决策（`rule_router` → `SKILL.md` 渐进披露 → function calling → scope 校验 → translate）。用户要求另起一条**规则 + LLM 混编**分支，用 Dify 做可视化编排。于是：

- 在服务器新建 `/root/rw/b11_hybrid_dify/`，fork 主线六个 `.py` + `skills/`（43 个 `.md`），不动主线一根手指；
- 修复并接通公司 Dify（1.21.0 自部署，COMMUNITY 版），装 MCP、换模型通道；
- 跑 Phase 0/1 探针，得出"延迟不适合热路径"的硬结论；
- 用户澄清真实诉求（**监督 + 微调 + 可视化**），Phase 2 改为搭影子 workflow；
- 陆续接入判图层、画布注释，形成当前可复核的 8 节点画布。

---

## 2. 三条线的边界（不得混用）

| 线 | 定位 | 目录 | 状态 |
|---|---|---|---|
| **主线** | 纯 llm-skill 决策（运行时） | `/root/rw/b09_probe/sdk/b11_agent/` | 六个 `.py` SHA 写前写后未动 |
| **本分支** | 规则 + LLM 混编（Dify 编排） | `/root/rw/b11_hybrid_dify/` | 当前工作区 |
| **归档** | 只读历史快照 | `/root/rw/b11_project/` | 不参与运行 |

**不可逾越的边界**：
- 本分支任何修改**不得写回主线** `b09_probe/sdk/b11_agent/`；
- 不改生产 workflow（app `7c9afff1…`）；
- 影子 app **不发布为工具**、不接游戏、不跑游戏；
- API Key 内联进启动进程 env，不进 stdout/stderr，不落日志；
- 成功必须由**游戏内状态变化**（replay/observe 时间线）证明，不以 `submitted`、日志或静态推理为准（证据等级 L0–L4）。

---

## 3. 混编的核心：快慢分流

这是整个分支的设计灵魂，判据一句话：

> **答案唯一且能当场算出来的 → 脚本快路；需要权衡、要看过程、以后可能改主意的 → Dify 画布。**

| 走脚本快路（毫秒、确定性） | 走 Dify 画布（可看、可改、可追溯） |
|---|---|
| 开局判图 → 陆图 / 海图 / 空图 | 候选梯 P0-P9 的排序与命中理由 |
| 坐标 clamp、菜单可用性、协议字段校验 | LLM 提示词 / 系统人设 |
| scope 硬校验、越界裁剪 | 阈值微调（如 `EXPAND_MIN` 1500→5000） |
| dedup / TTL / evidence / 回执闭环 | 多局面影子对照、回放验证 |

判图结论作为**真值 / 上下文**喂给画布；决策源头留在脚本，画布只展示与微调。

---

## 4. 已完成产物清单（实测于服务器分支）

### 4.1 脚本快路

| 产物 | 路径（服务器分支相对） | 说明 |
|---|---|---|
| 开局快路脚本 | `code/b11_agent/opening_plan.py` | 纯函数、无 IO、毫秒级；SHA `ef01fd3e…`；含 `classify_map` 判图层 + `opening_plan_from_map` 一步入口 |
| 数据桥（备查） | `code/b11_agent/dify_adapter.py` | `DecisionRequestBuilder` / `DecisionResponseAdapter` / 四态分类；**不接入热路径**；SHA `cd94b5f5…` |
| fork 快照 | `code/b11_agent/{agent,config,prompt,strategy,tools,llm_client}.py` + `run_selfcheck.py` + `skills/` | 主线 fork，当前为未改造起点 |
| 备份 | `code/backups/*.phase0_20261214` | Phase 0 冻结的 `llm_client.py` / `config.py` |

### 4.2 Dify 影子画布

- **App**：`B11-HYBRID-SHADOW-20261214`，app_id `89aba5a8-eaf4-4be8-b409-29347037e3b1`
- **DSL 版本**（均在 `dify/`）：
  - `shadow-workflow-dsl-20261214.zip`（初版 7 节点，SHA `53558f07…`）
  - `shadow-workflow-dsl-map-20261214.zip`（+判图旁路，8 节点）
  - `shadow-workflow-dsl-annotated-20261214.zip`（**最终版**，8 节点全注释，SHA `33e71991…`）
  - `workflow-dsl-20261214.zip`（生产 workflow 的只读备份）
- **构建/运行脚本**：`dify/shadow_graph_builder.py`、`shadow_samples.py`、`shadow_map_draft_builder.py`、`shadow_map_draft_payload.json`
- **结果**：`dify/shadow_run_result_20261214.json`、`shadow_map_run_result_20261214.json`
- **当前 draft**：8 节点 8 边，全部节点有中文注释（写在 `data.desc`），未发布。注释写回后的记录 hash 为 `d88263ca…`；2026-12-14 晚复核的 live draft hash 为 `feaf22e2…`——两者差异**仅来自 viewport（画布平移缩放）**，节点 `title/type/desc/code` 与全部边同归档 DSL 逐字段比对**零差异**。

### 4.3 文档

| 文档 | 位置（分支 `docs/`） | 内容 |
|---|---|---|
| `ARCH-20261214-001-DIFY-B11-ORCHESTRATION.md` | `architecture/` | 集成架构，`PENDING_APPROVAL`；定义 DecisionRequest/Response 与 Phase 0-5 |
| `research-report-T-20261214-001.md` | `research/` | 门禁 C 调研（38 事实 / 11 未核实 / 4 冲突） |
| `task-card-T-20261214-001.md` | `tasks/` | 任务卡，`WAITING_APPROVAL` |
| `IMP-20261214-001.md` | `implementation/` | Phase 0/1 探针报告 |
| `IMP-20261214-002.md` | `implementation/` | Phase 2 影子 workflow（7 节点） |
| `IMP-20261214-003.md` | `implementation/` | 判图旁路 + 画布注释 |
| `RULE_LAYER_REFERENCE.md` | `knowledge/` | 主线规则层资产盘点（复用，不重造） |
| `BRANCH.md` | 分支根目录 | 分流边界、fork SHA、各阶段摘要 |

---

## 5. 影子画布：8 个节点怎么读、怎么改

画布是给你人工复核的，每个节点的 `desc` 都写清了**作用 / 依据 / 证据等级 / 微调入口**。点开节点卡片即可看到。

```
start ─┬─→ params → rule_view → decision → scope → response ─┐
       │                                                      ├─→ end
       └─→ map_classify (判图/告警旁路) ─────────────────────┘
```

| 节点 | 做什么 | 微调入口 |
|---|---|---|
| 1. 输入 | 主链接 `system_prompt` / `battlefield_context` / `tools_json`；旁路接 `map_meta_json` | 运行表单直接填 |
| 1b. 判图/告警 | 到达性第一判 land/sea，输出证据+告警 | 改本节点代码 |
| 2. 参数归一 | 合并阈值默认值 | 改 `DEFAULTS` |
| 3. 规则路由 P0-P9 | 算候选集 + 可视化命中理由 | 改梯判定/阈值 |
| 4. LLM 决策 | 按候选 + 提示词产出 tool_calls | **改 system_prompt** |
| 5. Scope 校验 | 白名单校验 + 越界裁剪（P1 已验证） | 改 SCOPES 表 |
| 6. 响应组装 | 组装 DecisionResponse + 四态 | 改状态语义 |
| 7. 输出 | status / response / chosen_skill / events / 判图复核字段 | — |

**判图复核字段**（在 end 输出）：`map_kind` / `map_evidence` / `map_authoritative` / `map_warn_count` / `map_warnings_md` / `map_review_json` / `opening_plan_json`。重点看 `map_warnings_md`（告警清单）与 `map_review_json`（判图依据）。

---

## 6. 判图口径与关键真相

这是最容易踩坑的地方，务必按此口径：

- **权威判据 = 到达性第一**：陆军能从己方走到敌方 → 陆图；不能 → 海图。旧"见水即海图"口径**已废**（文档标 `[实测] L2`）。
- **`classify_map(meta)` 信号优先级**：① `land_reachable`（L2 权威，True→陆 / False→海）→ ② 地图名含"陆图/海图"（L1）→ ③ 地形弱信号（连通域/水域，**只告警不判档**）→ ④ 缺省落陆图 + 告警。
- **`map_info.type` 不是判据**：它是 `skirmish / basic / mission` 这类**游戏模式**，不是陆海空。已存档 519 局全是 `skirmish`。曾被误当成地形字段，已纠正并写入注释与告警。
- **权威到达性来源尚未解决**：SDK `/v1/map` 只给尺寸和矿点，不含通行网格（`connectivity: UNKNOWN`）。所以 L2 档需要上层喂 `land_reachable`；在那之前走 L1 粗判 + 告警 + 画布人工复核。
- **开局三图**：陆图最厚（全量 P0-P9 + 陆基 `build_order` 标准序列）；海图、空图是薄分支，用户明确"先不管"，文档里也只有陆/海二分，空图无独立判据。

---

## 7. 探针结论：为什么不进热路径

| 探针 | 结论 | 影响 |
|---|---|---|
| **P1** scope 校验进 Code 节点 | **PASS**（10/10 逐字段一致） | scope 校验可放进 Dify |
| **P3** MCP 三态错误区分 | 部分通过：`isError` 恒 false，不可信 | 必须解析 content JSON + 保留 Workflow API 备通道 |
| **P4** MCP 延迟 | **FAIL**：20 次 p95=3.93s（判据 ≤2.5s） | Dify ~3.2s 往返，**不能进 1.25s 逐周期热路径** |

P4 是"Dify 只做监督/微调、不做热路径"的直接证据。版本消歧（C1）：Dify 1.21 的 Start 变量类型必须是 `text-input`，Code 输出必须是 `dict[str, Output]`（不是 list）。

---

## 8. 踩过的坑（接手人别再踩）

1. **画布地址 404**：正确是 `/app/{id}/workflow`；`/console/app/{id}`、`/console` 均 404。`/apps` 是应用列表。历史文档（BRANCH.md §8/§9、IMP-002 §1、IMP-003 §3）里的 `/console/app/...` 是错的。**→ 2026-12-14 晚已更正**：BRANCH.md §8、IMP-002 §1、IMP-003 §3 均已改为 `/app/{id}/workflow`，并各留一行更正说明。
2. **POST draft 409 `draft_workflow_not_sync`**：必须带当前 `hash`（乐观锁），先 GET draft 取 hash。
3. **note 便签节点无法运行**：画布能显示，但运行报 `No class mapping found for node type: note`。该自部署 Dify 不支持 note 节点——**注释一律写 `data.desc`，不要用 note**。
4. **`/export` 用 GET 不是 POST**：POST 拿到的是错误页。
5. **`$$` 导致 401**：cookie jar 路径写固定值（如 `/tmp/shmapjar_20261214`），别用 shell `$$`。
6. **CSRF 抓取**：cookie jar 以 tab 分隔，第 6 字段是 cookie 名、第 7 字段才是 token；凭据行首带空格，用 `splitlines` 提取。
7. **换 key 后仍 402**：Redis 旧凭据缓存；需逐 key 清 `provider*` 缓存 + 重启 api/worker/plugin_daemon + 只读核对 api_key 前缀。
8. **DSL 检查读错 entry**：导出 zip 里 workflow 在 `app.yaml`，别读第一个 `.yaml`。
9. **判图扫描不全的教训**：`/root/rw` 有 101 个顶层目录、20G+；早期 `grep --include` + `head -120` 漏了 Java / TMX / `b11_project/docs`，导致误判"没有判图口径"。全量扫描后确认口径就在 `b11_project/docs/knowledge/铁锈战争终极知识文档.md`。

---

## 9. 验证证据（都跑过，不是摆设）

- **Phase 2 影子链 5/5**：S1 建筑危急→`90_emergency`、S2 敌近→`60_defense`、S3 扩张→`20_expansion`、S4 改 `EXPAND_MIN` 1500→5000→`40_production`（**证明微调真实改变决策**）、S5 无候选→`99_fallback`。
- **判图旁路 4/4**：V1/V2 权威档切 land/sea、V3 见水仍判 land（告警 4）、V4 地图名 land；四组主链 chosen 全为 `20_expansion`（旁路隔离）。
- **判图层自测**：本地 6/6；服务器 `reach_true land` / `reach_false sea` / `water_only land` / `name_陆图 land` / `fastpath script-fastpath` 全过。
- **注释写回后冒烟**：`status=succeeded, map_kind=land, warn=4, chosen=20_expansion`。
- **数据桥**：离线自测 8/8。

### 9.1 交接后独立复核（2026-12-14 晚，只读）

交接完成后另起一轮只读复核，结论：**本交接文档的实质声明全部属实**，同时发现并修掉 4 处文档漂移。复核脚本（本地 `analysis/`）：`_handoff_probe_branch_20261214.py`（分支产物与 SHA）、`_handoff_verify_20261214.py`（哈希来源/同步/主线 SHA）、`_handoff_check_publish_20261214.py`（发布状态）、`_handoff_read_docs_20261214.py`（改前读原文）、`_handoff_fix_docs_20261214.py` + `_handoff_fix_branch_tail_20261214.py` + `_handoff_fix_backtick_20261214.py`（受控修正）。

| 复核项 | 结果 |
|---|---|
| 分支产物 | `/root/rw/b11_hybrid_dify/` 30 个文件全部在位（code / dify / docs 三段） |
| 主线六 `.py` SHA | `agent.py aee1b9a3…` / `strategy.py 71e09f42…` / `llm_client.py e0ef9eea…` / `config.py 9edde322…` 与附录 A **完全一致**（未动） |
| 分支 fork SHA | `opening_plan.py ef01fd3e…` / `dify_adapter.py cd94b5f5…` 一致 |
| 画布 live draft | 8 节点 / 8 边；8 个 `desc` 中文注释齐全；note 节点 0 个；与归档 annotated DSL 逐字段**零差异**（仅 viewport 不同） |
| 影子 app 发布状态 | `workflows` 列表 `items:[]`、`workflow:null` → **未发布**；生产 app `7c9afff1-fba2-4a62-9c45-82f66dc2d3f9` 在位且未被本分支改动 |
| 交接文档同步 | 本地与服务器副本 SHA 一致（修正前 `557cdf…` → 修正后 `c0cffddc…`） |

**已修的 4 处漂移**（改动前均先读原文，改前/改后 SHA 留痕，备份在服务器 `docs/backups/*.pre_docfix_20261214` 等）：

1. BRANCH.md 画布地址 `/console/app/{id}` → `/app/{id}/workflow`（旧地址实测 404）。
2. BRANCH.md 顶部状态行「Phase 0/1 探针未执行」→ 改为 Phase 0/1 已执行、Phase 2/3 画布已落地；并追加 **§10** 记录注释写回、hash 链、复核结论。
3. IMP-002 §1、IMP-003 §3 的同一处错误地址一并更正；IMP-003 产物行补 live hash 口径（viewport 差异说明）。
4. 本文档：§4.2 draft hash 口径与 annotated DSL SHA、附录 A 补 SHA、§8 坑 1 标注「已更正」。

**遗留（非漂移，待你决定）**：影子 app 元数据 `enable_site` / `enable_api` 当前为 `true`；因从未发布版本，公开端点实际不可用，但建议关掉以免误触发。

---

## 10. 未做 / 待放行

| 事项 | 状态 | 需要什么 |
|---|---|---|
| 权威到达性来源（`land_reachable`） | 未解决 | 接感知层 / 地图解析；SDK `/v1/map` 无通行网格 |
| 海图 / 空图开局规则 | 未做 | 用户放行后照旧脚本补（陆图规则最厚、唯一正式档） |
| Phase 3：Python atoms 供给画布 | 未做 | 放行后写 observe→atoms_json，把真实局面喂进画布，仍不提交指令 |
| 生产切换 / 发布工具 | 未做 | 用户明确确认 + 单局游戏内验收 |
| `ARCH-20261214-001` 审批 | `PENDING_APPROVAL` | 人工批准为分支架构基线 |

---

## 11. 怎么继续 / 复核

1. **看画布**：打开 §0 的正确地址，逐节点看注释；点「运行」，在 `map_meta_json` 填：
   - 权威陆图 `{"land_reachable": true, "map_type": "skirmish"}`
   - 权威海图 `{"land_reachable": false}`
   - 只有水信号 `{"water_tiles": 400, "connected_components": 6}`（应落陆图 + 告警）
2. **改口径**：点 `1b. 判图 / 告警` 改代码；改阈值去 `2. 参数归一`；改提示词去 `4. LLM 决策`。
3. **连服务器**：凭据在 `C:\Users\admin\rw\公司服-root.env`；连接用 paramiko（host `189.24.93.63`，user `root`）；密码从 env 文件 "password" 后读取，不打印。
4. **改 draft**：先 GET draft 拿 hash → POST 带 hash → GET 验证持久化 → GET `/export` 导出 DSL → 冒烟跑一遍 → 同步分支。

---

## 附录 A：关键 SHA / ID

```
主线（未动，写前写后一致）
  agent.py       aee1b9a3dc7b4d880772c5a28ce454bcf27672c759fd7d111cdc304d2a5969d9
  strategy.py    71e09f42b2778144dd021890a5deb4a92e3fd855a9c5f13660a5fe69f258ee94
  llm_client.py  e0ef9eeabda4374788d35882618fd637061995239dbb5c6c9f5ab26ec0049a49
  config.py      9edde3221ca53ae459aa189291a7981d226cf0e47c00c435588af80f209c7064
分支 fork（新增）
  opening_plan.py  ef01fd3e5a58d33067573478c6f4bc0562174ab49f29ac0434dacd5d4575a961
  dify_adapter.py  cd94b5f5ff5ff64d020fb9bd126614038233c265dd051630f3ab2331eaa67999
影子 app
  app_id 89aba5a8-eaf4-4be8-b409-29347037e3b1 | 8 节点 8 边 | 未发布
  draft hash  d88263ca…（注释写回记录值）→ feaf22e2…（复核 live 值，仅 viewport 差异）
  annotated DSL zip  33e71991350a5535ce46065fe2e907dd0262c501b3b9ed938fa336157fdb8fe2
生产 workflow
  app_id 7c9afff1… | 未改动
```

## 附录 B：本地脚本索引（`analysis/`）

- 判图勘察：`_hybrid_find_maptype_*`、`_hybrid_read_maptype_*`、`_hybrid_pin_maptype_*`、`_hybrid_read_mapcalc_*`、`_hybrid_read_maptype_values_*`、`_hybrid_scan_step1~5_*`、`_hybrid_read_opening_doc_*`（只读）；`_hybrid_sync_opening_*`（受控写入）
- 影子画布：`_dify_shadow_getdraft_*`、`_dify_shadow_map_draft_*`、`_dify_shadow_map_apply_*`、`_dify_shadow_map_sync_*`、`_dify_shadow_annotate_*`（含 fix / smoke / docs_sync）
- 探针：`_dify_phase0_*`、`_dify_p1_*`、`_dify_p3_probe_*`、`_dify_p4_probe_*`
- 核查：`_dify_verify_app_url_*`（地址实测）、`_handoff_probe_branch_*`（分支核对）

---

*本交接文档只描述现状与边界，不授权任何对主线、生产 workflow 或游戏的改动。任何 Phase 3+ 动作需用户明确放行。*
