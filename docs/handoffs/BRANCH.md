# B11 规则+LLM 混编分支（Dify 编排）

> 建立时间：2026-12-14
> 分支目录：`/root/rw/b11_hybrid_dify/`
> 状态：`ARCH-20261214-001 v1.0` PENDING_APPROVAL；Phase 0/1 探针已执行，Phase 2/3 影子画布已落地（见 §8–§10）；未跑游戏、未发布影子 app。

## 1. 分流边界（重要）

本项目已分为两条线，**不得混用**：

| 线 | 定位 | 目录 | 决策形态 |
|---|---|---|---|
| 主线 | 纯 llm-skill 决策 | `/root/rw/b09_probe/sdk/b11_agent/` | rule_router → SKILL.md 渐进披露 → function calling → scope 校验 → translate |
| 本分支 | 规则 + LLM 混编（Dify 编排） | `/root/rw/b11_hybrid_dify/` | Dify Workflow 承载 LLM 决策 + Code 节点校验；Python 侧保留协议/状态闭环 |
| 归档 | 只读历史快照 | `/root/rw/b11_project/` | 不参与运行 |

**铁律**：本分支的一切修改不得写回主线 `b09_probe/sdk/b11_agent/`；主线运行时代码仍需保持可独立运行。

## 2. 分支内容

- `code/b11_agent/`：主线代码 fork 起点（六个 .py + run_selfcheck.py + skills/），供改造为 Dify 适配层；**当前为未修改的 fork 快照**。
- `docs/architecture/`：架构草案 `ARCH-20261214-001-DIFY-B11-ORCHESTRATION.md`（PENDING_APPROVAL）。
- `docs/research/`：门禁 C 调研报告 `research-report-T-20261214-001.md`（38 事实 / 11 未核实 / 4 冲突 + 迁移边界表）。
- `docs/tasks/`：任务卡 `task-card-T-20261214-001.md`（WAITING_APPROVAL）。
- `dify/`：预留，存放 workflow graph 导出 / DecisionRequest-Response 契约。
- `verification/evidence/`：预留，影子对照与单局游戏内证据。
- `analysis/`：预留，最小探针脚本。

注：看板层（dashboard_server.py / dashboard.html / dashboard_venv）未 fork，属观测附属，按需从主线引用，不构成本分支决策链的一部分。

## 3. fork 源 SHA-256（主线只读来源）

```
agent.py       aee1b9a3dc7b4d880772c5a28ce454bcf27672c759fd7d111cdc304d2a5969d9
config.py      9edde3221ca53ae459aa189291a7981d226cf0e47c00c435588af80f209c7064
prompt.py      de89e7fdff1d130b11bf9419d069413c16d15ba92ca4b138d9610290564f9f11
strategy.py    71e09f42b2778144dd021890a5deb4a92e3fd855a9c5f13660a5fe69f258ee94
tools.py       1dd8f09f73a46b1494c0c8542c724ed16d70098180829a34a89aec7c9bfe6df3
llm_client.py  e0ef9eeabda4374788d35882618fd637061995239dbb5c6c9f5ab26ec0049a49
skills/INDEX.md a0f24d1ac1a6230cc21535cd2cbeb73b51ce5e41611cd5201b764c4a8201b1d8
```

fork 时间：2026-12-14。以上哈希用于证明分支起点，后续改动应记录差异。

## 4. 架构结论摘要（来自 ARCH-20261214-001）

- Dify 只能承载**无状态决策与校验**：LLM 节点 + Code 节点的 scope 校验。
- Code 沙箱禁文件 IO / 网络、无跨周期状态，不能整体吞下 `rule_router`、SKILL 加载、dedup/TTL/evidence/回执。
- Python 侧保留：profile 选择、SKILL.md 文件读取、`translate_tool_call`、IntentEnvelope、提交与回执闭环。
- 知识库按 id 精确取 SKILL.md 能力**未证实**，本版不使用；仍走 Python 文件读取。
- 换 key 后仍 402 的根因是 Redis 旧凭据缓存；"逐 key 清缓存 + 只读核对 api_key 前缀"是配置生效/回滚的一等步骤。

## 5. 下一步（需人工批准）

1. 批准 `ARCH-20261214-001 v1.0` 作为本分支架构基线。
2. Phase 0/1：备份 + 4 个最小探针（临时 workflow / 只读脚本），**不改现有 workflow、不改主线 .py、不跑游戏**。
3. Phase 2-5：改 Dify 节点、影子对照、单局切换、游戏内验收——需再次放行。

## 6. 验收与证据规则

- 成功必须由**游戏内状态变化**（replay/observe 时间线）证明，不以 `submitted`、日志或静态推理为准。
- duel 与 melee 分开观察，不混用策略。
- 所有结论标注证据等级 L0/L1/L2/L3/L4。

## 7. 规则层参考资产

混编路线的"规则"半边复用主线现成的确定性规则层，不重新发明。盘点见
`docs/knowledge/RULE_LAYER_REFERENCE.md`：`strategy.py` 的 `rule_router`/`route_candidates`/
`validate_skill_scope` + `skills/*/route.md` 数据化规则梯 + 90_emergency/99_fallback 最小动作集
+ profiles 的 duel/melee 分档。已随 fork 进入 `code/b11_agent/`。
Dify Code 节点无状态/禁 IO，故有状态的 ledger/profile/文件读取留在 Python 侧，
Dify 只做 LLM 决策与无状态 scope 校验（详见参考文档第 2 节）。内置 AI 规则参数禁止复用。


---

## 8. Phase 2 可视化编排（2026-12-14）

- **定位修正**：Dify 用于监督/微调/可视化编排，不接管决策热路径（用户 2026-12-14 澄清；P4 延迟佐证）。
- **影子 app**：`B11-HYBRID-SHADOW-20261214`（app_id `89aba5a8-eaf4-4be8-b409-29347037e3b1`），画布 `https://chaowei.shenlu.help:8081/app/89aba5a8-eaf4-4be8-b409-29347037e3b1/workflow`。未发布、不接游戏。
  > 2026-12-14 晚更正：原记的 `/console/app/{id}` 路径实测 404，正确路径为 `/app/{id}/workflow`（见交接文档 §8 坑 1）。
- **7 节点决策链**（Phase 2 形态；Phase 3 加入判图旁路后为 8 节点，见 §9/§10）：输入→规则参数→规则路由P0-P9→LLM决策→Scope校验→响应组装→输出。规则参数与 system_prompt 可在画布微调。
- **验证**：5/5 样例通过；S4 证明改 `EXPAND_MIN` 真实改变决策（扩张→生产）。
- **DSL**：`dify/shadow-workflow-dsl-20261214.zip`（SHA `53558f07…`）。
- **数据桥**：`code/b11_agent/dify_adapter.py`（备查，不接入热路径；离线自测 8/8）。
- **边界**：生产 workflow 与主线六 .py 未动；未跑游戏。详见 `docs/implementation/IMP-20261214-002.md`。


---

## 9. 判图告警接入影子画布（2026-12-14）

- **诉求**：把 `classify_map` 判图层接进影子画布，告警可视化供人工复核。
- **做法**：主决策链 7 节点不动，并行加 `map_classify` 旁路节点（start→map_classify→end）；start 加可编辑 `map_meta_json`；end 暴露判图结论/证据/告警 7 项输出。
- **口径**：到达性第一——`land_reachable` 权威档切 land/sea；地图名 L1；见水只告警不判档；缺省 land+告警；`map_type` 排除作判据（逐字对齐 opening_plan.py 与文档 §3.1/§9.3）。
- **验证**：4/4 通过；见水仍判 land（V3）、权威档可切（V1/V2）、主链 chosen 四组一致（旁路隔离）；画布持久化 8 节点、DSL 含判图节点。
- **产物**：`dify/shadow_map_draft_builder.py`、`dify/shadow_map_draft_payload.json`、`dify/shadow_map_run_result_20261214.json`、`dify/shadow-workflow-dsl-map-20261214.zip`；报告 `docs/implementation/IMP-20261214-003.md`。
- **边界**：影子 app draft hash d70b088a→80eeca10（后续注释写回与复核见 §10）；生产/主线/工具均未动；未跑游戏。详见 IMP-003。


---

## 10. 画布注释写回与交接后复核（2026-12-14 晚）

- **注释写回**：8 个节点全部写入中文 `data.desc`（作用 / 依据 / 证据等级 / 微调入口）；note 便签节点已移除——该自部署 Dify 运行器不支持 note 类型，运行报 `No class mapping found for node type: note`。注释一律写 `data.desc`。
- **draft hash 链**：`d70b088a…` → `80eeca10…`（判图旁路）→ `dc2e5198…`（含 note）→ `d88263ca…`（移除 note 后记录值）→ `feaf22e2…`（交接后复核 live 值）。
  末两个值的差异**仅来自 viewport（画布平移缩放）**：live draft 与归档 DSL `dify/shadow-workflow-dsl-annotated-20261214.zip`（SHA `33e71991…`）逐节点 `title/type/desc/code` 及全部边比对为**零差异**，画布内容未被改动。
- **交接后独立复核（只读；未跑游戏、未发布、未改主线）**：主线六 `.py` SHA 与分支 fork SHA 与交接文档附录 A 完全一致；影子 app `workflows` 列表为空、`workflow:null` → **未发布**；生产 app `7c9afff1-fba2-4a62-9c45-82f66dc2d3f9` 在位且未被本分支改动。
- **文档更正**：本文件 §8 画布地址、`IMP-20261214-002` §1、`IMP-20261214-003` §3 的 `/console/app/...` 均已改为 `/app/{id}/workflow`。
- **待办（未做）**：影子 app 元数据 `enable_site` / `enable_api` 当前为 `true`；因从未发布版本，公开端点实际不可用，但建议关掉以免误触发。
