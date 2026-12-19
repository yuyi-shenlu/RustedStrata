# 交接文档：B11 规则+LLM 混编分支（当前状态）

- **doc_id**: `HANDOFF-20261217-B11-HYBRID-DIFY`
- **交接时间**: 2026-12-17 +08:00（初次 00:51；17:20 增补 §3.3/§8；**2026-12-18 增补 §9**：API 切换、3 局单局验证、token 用量追踪、重复决策诊断）
- **项目**: B11 LLM Agent —— 让 Agent 学会打一局《铁锈战争》
- **分支目录**: `/root/rw/b11_hybrid_dify/`
- **主线目录（只读，不得改动）**: `/root/rw/b09_probe/sdk/b11_agent/`
- **当前状态**: 引擎机制接入 P1–P5 已完成；D4-1 机制路由（默认 off）已实施，自检 132/145 PASS、13 项基线 FAIL 不变；分支 LLM 已切到 **DeepSeek 官方 `deepseek-flash`** 并完成 3 局受控单局验证（无死锁）；T-20261218-001 token 用量追踪已实现、独立审查 PASS 并归档；最新 ds 单局已完成重复决策诊断（见 §9）；MLP T-20261217-001 仍 **WAITING_APPROVAL 冻结**；主线、机制表、skills 未修改；**§0 第 2、4 条为 12-17 旧态，已被 §9 覆盖**；**2026-12-19 增补 §13：T-20261219-001/002 长周期排程（defer_sec/append/自动延迟）+ replan 自适应休眠已实施并完成 A02/A03 单局验证，专题交接见 `HANDOFF-20261219-SCHEDULING.md`**
- **前序交接**: `HANDOFF-20261214-B11-HYBRID-DIFY.md`（Dify 影子画布）、`HANDOFF-20261216-POLICY-PRIOR.md`（MLP/policy_prior 规划，其中"未实施"已被 P5 与 §3.3 更新）

---

## 0. 30 秒上手

1. **分支只动 `/root/rw/b11_hybrid_dify/`**；主线 `b09_probe/sdk/b11_agent/` 绝不动；分支 `agent-sdk`/`analysis` 是只读符号链接，不要改链接目标。
2. **本轮唯一影响决策的改动**：`skills/10_opening_economy/route.md` 的 trigger 从恒真 `progress>=0` 改为 `progress < 0.10 OR extractors_n < 2`，并同步 `exit_conditions.md`。其余新功能默认关闭。
3. **默认开关**：
   - `B11_DECISION_SHADOW` 默认 `0`（关闭）；开启后只向 `<out>/decision_shadow.jsonl` 追加记录，不改候选/动作/LLM 调用。
   - `B11_REPAIR_DOMAIN_MODE` 未设置 = `legacy`；`extended` 只做过离线对比，**未启用**。
   - `damage_rules` 默认 `none`；离线模拟 `model` 默认 `legacy`；`policy_prior` 仅 shadow 样例，**未接入运行时**。
4. **~~没有分支运行期日志~~（2026-12-18 已更新）**：现已完成 3 局受控单局验证，运行期日志位于 `/root/rw/b09_probe/sdk/research/attempts/{d4-validation-20261217-A01,kimi-validation-20261218-A01,ds-validation-20261218-A01}/`，详见 §9。
5. **服务器磁盘**：约 7.6GiB 可用（92% 已用），不要复制 `pairs_v2` 或落大文件。

---

## 1. 三条线边界（不变）

| 线 | 定位 | 目录 | 状态 |
|---|---|---|---|
| 主线 | 纯 llm-skill 运行时 | `/root/rw/b09_probe/sdk/b11_agent/` | 只读；本轮所有改动均未写入 |
| 本分支 | 规则+LLM 混编 + 机制表 + policy_prior + 诊断/日志 | `/root/rw/b11_hybrid_dify/` | 当前工作区 |
| 归档 | 只读历史快照 | `/root/rw/b11_project/` | 不参与运行 |

红线：
- 不改主线、不改 `agent-sdk` 符号链接目标、不改 Dify 生产 workflow（app `7c9afff1…`）；
- 不改 P4/P5 已验收的 `mechanics_table.json` 与 `policy_prior/`（除非人类明确批准新任务）；
- 不重写旧 golden/自检期望；P4 分支基线已有 13 项 FAIL，作为基线债保留，不新增；
- 成功以 replay/observe 状态变化为准，不以 `submitted`/日志为准；
- 不泄露服务器/API 凭据；启动游戏、训练、上线切换均需人类明确批准。

---

## 2. 当前分支目录

```
/root/rw/b11_hybrid_dify/
├── BRANCH.md
├── HANDOFF-20261214-B11-HYBRID-DIFY.md   # 旧交接（Dify 影子画布）
├── HANDOFF-20261216-POLICY-PRIOR.md      # 旧交接（policy_prior 规划）
├── HANDOFF-20261217-B11-HYBRID-DIFY.md   # 本文档（最新）
├── code/
│   ├── b11_agent/                        # fork 分支：6 py + skills + run_selfcheck.py
│   └── backups/                          # P4/P5/D3 备份
├── policy_prior/                         # P5：__init__/policy_prior.py/schema/validator/run_m2/reports
├── analysis_llmskill/                    # D3：离线路由评估 + shadow 汇总 + 小样例
├── docs/                                 # 旧文档 + 代码表完整 md
├── dify/                                 # 影子画布 DSL/脚本
└── verification/                         # 验证输出（只读参考）
```

---

## 3. 已完成工作

### 3.1 引擎机制接入（P1–P5）

- **P1/P2/P3（本地 `tools/offsim/`，未上传服务器）**：
  - 生成 `unit_mechanics.json` / `unit_aliases.json`；`mechanics.py`/`unit_alias.py` 只读接口；legacy golden 冻结。
  - 离线模拟器新增可选 `model="v2"` 与 `damage_rules` 开关；默认仍 `legacy`/`none`。
  - P3 核对 DR-01/DR-02 公式并补字段；因本地数据 `armour` 0/132、无护盾/建筑目标，`dr01/dr01_dr02` 与 v2 逐字节一致（no-op，`keep_legacy_default`）。
- **P4（服务器分支）**：
  - 新增 `code/b11_agent/skills/_shared/mechanics_table.json`（当前 v1.0.1，168,905 B，SHA `e0a170c4…e1a194`；P5 返工扩表，旧表备份在 `code/backups/p5_mechanics_table_20261216/`）。
  - `strategy.py` 加载机制表 fail-visible，新增 6 个只读诊断 atom（未被 route.md 引用，默认不影响决策）。
  - `run_selfcheck.py` 新增 C24a–e；`C9a/C9b/C24a–e` PASS；分支 fork 既有 13 项 FAIL（`C7a/C7c/C7f/C10a/C15f/C16a/C16d/C20f/C20h/C21b/C21c/C21f/C22b`）作为基线债保留，不改旧 golden。
- **P5（服务器分支 `policy_prior/`）**：
  - 特征表首版 shadow C1–C4，100 个特征；`feature_version=1.1.0`，`alias_version=1.0.0`；`mode=off` 默认；`decide()` 返回 `None`，零决策影响。
  - M2 只读抽样：rich `/root/rw/pairs_v2` → `GO`（required 缺失 0.0%、动作∈候选集 97.20%、严格第二指标 85.23%、build/attack 99.61%）；stripped `/root/rw/train_data/pairs_v2` → `STOP`（required 缺失 38.31%）。
  - 候选覆盖明确为“工具范围并集上界代理”，非严格可执行命令；未训练模型、未接运行时 hook、C5/C6 延后。

### 3.2 llm-skill 诊断与 D3 最小改进

- **D1 诊断**（本地 `knowledge/execution_records/DIAG-20261216-LLM-SKILL-D1.md`）：
  - 分支可下发原生命令仅 SDK 0.2.0 的 7 种 `move/attack_move/attack/stop/set_attack_mode/build/repair` + `actions` 路由的 `produce/upgrade`；`patrol/guard` 为近似；`reclaim/load_into/load_up/rally` 被 `FORBIDDEN_TOOLS` 禁止；`follow/setPassiveTarget/touchTarget`、自定义 action/触发器无运行时接口；`[ai]` 不可复用。
  - 分支 12-14 fork 后无运行期日志；旧 `pairs_v2` 统计：`move` 75.95%、`attack` 7.68%、`produce` 7.62%、`build` 2.96%、`attack_move` 2.01%、`repair` 0.88%、`reclaim` 0.84%、`patrol` 0.79%、`unknown` 0.62%、`guard` 0.40%、`upgrade` 0.23%、`load_into` 0.03%；obs 抽样单位 idle 58.0%、builder idle 41.17%、生产建筑 queue=0 66.65%。
  - `10_opening_economy` 的 `trigger: progress>=0` 恒真 → 候选出现率 100%；严格覆盖 85.23%，`repair` 21/79，`patrol/upgrade/reclaim/load_into/unknown` 0%。
  - mainline `bridge.log`（非分支 Dify）219 请求中 160 超时（73.06%），仅作风险提示。
- **D2 设计**（本地 `knowledge/requirements_design/ARCH-20261216-LLM-SKILL-IMPROVEMENT.md` v1.2.0，approved）：
  - 人类批准（2026-12-16）：实施 D3；接受限缩 D-USER-GATES-OPEN（`progress>=0.10 AND extractors_n>=2` 时 10 不再候选；滞回最多回填 3 周期例外）；接受先“去除恒真+运行期度量”；暂不启动受控对局。
- **D3 实现（服务器分支）**：
  - `skills/10_opening_economy/route.md`：保留 `always_available: true`；trigger 改为 `progress < 0.10 OR extractors_n < 2`；`exit_conditions.md` 同步写明限缩与 3 周期例外。
  - `skills/_shared/action_boundary.md`：补齐 SDK 0.2.0 可用/近似/禁止边界与不可调用接口清单（保留 C8f 关键词）。
  - `skills/_shared/unit_classes.md` + `strategy.py`：repair 域数据开关，默认 `legacy`；`_repair_types_for_mode` / `B11_REPAIR_DOMAIN_MODE` 支持离线单次 legacy/extended 对比；extended 未默认启用。
  - `config.py` / `agent.py`：新增默认 off 的 `decision_shadow`（`B11_DECISION_SHADOW=0`），每周期 submit/结果处理后、循环继续前调用 helper，只追加、异常隔离、20MB 上限、`schema=decision-shadow/1`，不改候选/翻译/提交/LLM 结果。
  - 新增 `analysis_llmskill/`：`eval_skill_route.py`（离线评估 M1/M2/M3、10 候选率/opening share、空候选率、repair legacy/extended）与 `summarize_decision_shadow.py`（只读汇总 JSONL）。
  - `run_selfcheck.py` 新增 C25a–f；未改写旧期望。
  - 验证结果：`PYTHONDONTWRITEBYTECODE=1 python3 -B run_selfcheck.py` → **126/139 PASS, 13 FAIL**，13 项 FAIL 集合与基线完全一致；C9a/C9b/C19i/C21a①/C8f/C21h/C24a–e/C25a–f 全 PASS。
  - 离线评估（pairs_v2 5,000 obs / 9,084 actions，约 6 秒）：开局 10 候选率 100%、非开局 0%、overall 93.84%（仅披露，不据此调参）、空候选 0.02%、route 错误 0；M1=85.2268%、M2=97.0057%、M3=90.0098%，`verdict=GO`。
  - repair 对比：legacy 26.58%（21/79）→ extended 49.37%（39/79），但 `80_logistics` 候选率 +13.78pp > 10pp 门禁，`repair_switch_recommended=false`，**默认保持 legacy**。
  - shadow：默认关闭零写入；开启只追加、前缀保持、off/on 候选/翻译/payload 逐字段一致；未启动受控对局。

### 3.3 本地 MLP proposer 训练与 shadow hook 架构设计（2026-12-17 续作，T-20261217-001）

> 本轮为本地续作，**未改服务器任何文件、未动主线/冻结文件、未跑游戏/训练**。会话在 12-17 10:49「e11 过门禁 → 设计 branch shadow hook」处因 provider 429/401 中断，本轮接续完成架构阶段并停在 WAITING_APPROVAL。

- **MLP 训练（本地 `work_mlp/`，P5 全量只读导出 641,415 obs / 1,121,265 actions）**：
  - 12 组消融 e1–e12；最佳 **e11**（`mlp_p5_e11_acts_delta_feat.pt`）：test bc_p3-10 类 macro-F1 **0.4440**（基线 bc_p3 0.3302）、accuracy 0.7468；10 个非 move 类 recall 全 ≥ bc_p3；候选 top1 any-hit 0.9710 vs 规则 0.9009（proxy 口径，乐观偏差）。
  - e12 加 types/time 无增益（0.4416 < 0.4440）；act 计数 + 一阶差分是主要增益（+0.1212）。
  - checkpoint：`in_dim=625`、`best_epoch=13`、`seed=42`、`history_k=15`、`acts_delta=True`、`add_time=False`、194,829 参数；SHA256 `a2e64582bc15a68dfb41e3eb9ff373aca4777f287d99c6b2c358de7b789a35de`（803,014 B）。
- **特征维度警告（落地硬门禁）**：625 维 = 基础 **160 维**（线上 100 字段经 `prepare_features` 展开成 84 数值 + 76 掩码）+ **465 维**额外数据（delta 178 + act 26 + act 一阶差分 66 + history 195）；旧稿写「100+…=525」加不平（实为 565），已按 `train_p5_v2.py:184-247/471-518` 与日志逐项纠正。线上 `build_features` 原生只产 100 字段，其余 465 维需运行时适配器：delta 要上一帧 observe，act/差分/history 共 287 维要动作历史。能否实时复现未验证（探针 P1，≤15 min）；失败则改训「只用线上 100 字段」降级模型。
- **架构阶段（ai-team-workflow 四角色全流程完成）**：
  - 任务卡 `T-20261217-001`（门禁 A/B）；独立子代理调研报告 `RESEARCH-20261217-001`（门禁 C，25 来源/23 事实/3 冲突已消歧：schema 标识、torch 版本、权重状态）。
  - 架构 `ARCH-20261217-001 v1.0`：MLP 仅对 `rule_router` 合法候选打分，**默认 `POLICY_PRIOR_MODE=off`、log-only、零决策影响**；复用 D3 `append_decision_shadow`（`decision-shadow/1`，schema 新增 `mlp_prior` 字段），不重写日志通道；tiebreak 不实现，另案审批。
  - 独立审查 `REVIEW-20261217-001-ARCH`：**PASS**（CRITICAL/HIGH/MEDIUM 0；LOW 1 措辞、INFO 3）。冻结文件 SHA、两份 `policy_prior.py` 逐字节、checkpoint 元数据均已独立核验。
  - 状态 **WAITING_APPROVAL**；架构未冻结，须人类批准后进入实施。
- **遗留三项人类审批**：①是否实施默认 off 的 shadow hook（先跑 P1–P5 探针，任一失败即停）；②是否开一次最小受控对局采 replay/observe 以证零决策影响与 <10ms；③tiebreak 是否另开任务（本轮明确不做）。

---

## 4. 当前关键 SHA / 体积

### 4.1 分支改动文件（2026-12-17 实测）

| 文件 | SHA256 |
|---|---|
| `code/b11_agent/strategy.py` | `2fcc6ff3ff2538237bf6e49a552e1ecd627cbb911b9c2c1190fd0facdb805cae` |
| `code/b11_agent/run_selfcheck.py` | `705f6b5f92549a03ae732f0aa0662d7ee783a816a215f49c1a2399af2edd0ab3` |
| `code/b11_agent/agent.py` | `ffe8212b2fdd31bd3a1a46ab339a00da1a68da9cff288678261f694ae9caf569` |
| `code/b11_agent/config.py` | `76a4d549e9a9ee28c3cf5a24f6d21c177618847dad2607520a118aec366e4170` |
| `skills/10_opening_economy/route.md` | `8e662ee30e166a27b9de968753df9dd4a04b23bd1c9374bf739186b3fb0aa65b` |
| `skills/10_opening_economy/exit_conditions.md` | `0dd367e0a61d39ccb7a227a17383724c69d85f79bfd388b4a8d07b10dd711dd8` |
| `skills/_shared/action_boundary.md` | `1f62c067b2bafcf542ea99e1e4f174a04d3841ab0c080228280d36598e9a02e6` |
| `skills/_shared/unit_classes.md` | `5bda133244da591e53e6da869b420fe74aec01b1b93ee9c14a9e4f250d995c01` |
| `skills/_shared/mechanics_table.json` | `e0a170c4e7d012e92d98aabafa816a491337d93c1d98a1a192607eb4d1e1a194` |
| `docs/代码表1.15超强版(兼容)0830_完整版.md` | `0adc051815b8ad6e9f36dba11613ab75a27ce87ea3e7397732376d584575feb6`（213,636 B） |

其他 D3 文件：`skills/80_logistics/repair_rules.md`、`skills/80_logistics/SKILL.md`（hash 见 `IMP-20261216-LLM-SKILL-D3.md`）；`analysis_llmskill/` 下 5 个文件。

### 4.2 主线当前 SHA（本轮未改动）

```
agent.py        aee1b9a3dc7b4d880772c5a28ce454bcf27672c759fd7d111cdc304d2a5969d9
config.py       762745bfcf656b8fe1d90f94dfd5d672930953805b555f3e6f45fcb122b9e18e
llm_client.py   227d1552f6a2403a1f5f7fce98dc4a183070677a73c973e82735dc20a38fd79b
prompt.py       3c9d2db1a4449928c3f0bc3cc5c03b6ab99e499ac119ff3b7f248c00627c8682
strategy.py     71e09f42b2778144dd021890a5deb4a92e3fd855a9c5f13660a5fe69f258ee94
tools.py        1dd8f09f73a46b1494c0c8542c724ed16d70098180829a34a89aec7c9bfe6df3
run_selfcheck.py 833330d5db10eeb02883e1d593cedd5e66f223f632ad616e53a8fda0bb32dba1
```

> 注意：主线 `config.py`/`llm_client.py` 等 SHA 与旧交接 `HANDOFF-20261214` 记录不同（旧 `config.py 9edde322…`、`llm_client.py e0ef9eea…`）；不是本轮改动，来源待查，同步前需先对齐。

### 4.3 备份与报告

- 分支备份：`code/backups/d3_llmskill_20261216/`（10 个改前文件 + `hashes_before.json`，460,319 B）；`code/backups/p4_mechanics_20261216/`；`code/backups/p5_mechanics_table_20261216/`；`code/backups/*.phase0_20261214`。
- 本地报告：`knowledge/execution_records/IMP-20261216-ENGINE-MECHANICS-P{1..5}.md`、`VERIFY-20261216-ENGINE-MECHANICS-DR01-DR02.md`、`DIAG-20261216-LLM-SKILL-D1.md`、`IMP-20261216-LLM-SKILL-D3.md`；本地设计 `knowledge/requirements_design/ARCH-20261216-LLM-SKILL-IMPROVEMENT.md` v1.2.0。
- 服务器 `policy_prior/reports/`：M2/validate/shadow 样例；`analysis_llmskill/reports/`：route_v2_report.json、decision_shadow_summary.json、decision_shadow_sample.jsonl（2,015 B 合成样例）。

---

## 5. 已知限制 / 未完成

1. **无分支运行期日志**：没有真实分支对局数据，无法给出分支 LLM 真实失败率/超时率/技能选择率；D3 的候选统计来自旧 `pairs_v2` 代理，不能直接调参。
2. **SDK 0.2.0 接口限制**：`patrol/guard` 近似；`reclaim/load_into/load_up/rally` 被禁止；`follow/setPassiveTarget/touchTarget`、自定义 `displayType`、触发器、`addWaypoint_*` 无运行时接口；`[ai]` 仅引擎内置配置，不可复用。
3. **10_opening_economy 修复程度**：仅去掉恒真；旧 replay 代理下 overall 仍约 93.84%（开局样本占 93.84%），非开局为 0%；后续需运行期数据再评估收紧。
4. **repair 扩展未启用**：extended 覆盖 49.37% 但 `80_logistics` 增幅 13.78pp 超门禁，默认 legacy。
5. **机制知识未进入决策**：P4 机制 atom 仅诊断；`damage_rules` 默认关；`policy_prior` 仅 shadow、无模型/无 hook（本地已有 e11 权重，但**未上传服务器、未接运行时**）；`armour/shield/limitingMinRange` 等源缺失仍 mask。
6. **P4 基线债**：13 项 FAIL 仍在（含 C21b manifest digest 旧期望 `dc3eec80…` vs 实际 `507de5a0…`），未改写旧期望。
7. **Dify/LLM 延迟**：分支 Dify 路径未单独度量；mainline bridge 73% 超时仅作风险提示。
8. **受控对局未启动**；未跑训练；C5/C6 特征延后。
9. **MLP hook 落地硬门禁**：e11 依赖的 625 维特征仅 100 维线上可得，525 维复现未验证（探针 P1）；架构处 WAITING_APPROVAL，未获批准前不得实施。
10. **MLP 代理指标乐观偏差**：top1 any-hit 0.9710 是 skill 工具作用域并集口径，含 `patrol/guard/reclaim` 等不可执行类；成功必须以 replay/observe 状态变化为准。

---

## 6. 下一步（均需人类批准/另开任务）

1. 批准启动一次最小受控对局，开启 `B11_DECISION_SHADOW=1` 采集真实 skill/工具/effect/LLM 延迟；注意 20MB 上限约 1–2 小时触顶（可调 `B11_DECISION_SHADOW_MAX_BYTES`）。
2. 基于真实日志再决定是否收紧 `10_opening_economy` trigger、是否切 repair extended、是否补接口。
3. D4：机制 atom / damage_rules / policy_prior 接入决策的评估与审批。
4. 另立任务清理 13 项基线 FAIL / 对齐主线 fork 漂移（先查清主线 SHA 差异来源）。
5. 若继续更新文档/代码：改前备份、记录改前/改后 SHA、不覆盖旧备份、清理临时文件/pyc、不打印凭据。

### 6.1 新增（T-20261217-001，均需人类逐项批准）
6. 批准实施 `ARCH-20261217-001 v1.0` 的 shadow hook（默认 off、零决策影响）：先跑 P1–P5 探针（特征复现 / 权重身份 / 跨版本加载 / <10ms / off-on 逐字段一致），任一失败即停并回滚；通过后按 §8 步骤改分支 `agent.py`/`config.py` 并新增适配器。
7. 批准一次最小受控对局采集 replay/observe，验证零决策影响与真实推理延迟（20MB shadow 上限约 1–2h 触顶）。
8. tiebreak（LLM 超时路径用 MLP 排序）另开任务审批；本阶段明确不实现。

---

## 7. 参考

- 旧交接：`/root/rw/b11_hybrid_dify/HANDOFF-20261214-B11-HYBRID-DIFY.md`、`HANDOFF-20261216-POLICY-PRIOR.md`
- 分支说明：`/root/rw/b11_hybrid_dify/BRANCH.md`
- 代码表完整 md：`/root/rw/b11_hybrid_dify/docs/代码表1.15超强版(兼容)0830_完整版.md`
- 本地任务卡（旧）：`knowledge/execution_records/TASK-20261216-LLM-SKILL-IMPROVEMENT.md`（COMPLETED）
- 本地本轮（T-20261217-001，均在 `D:/rwrts_recovery/knowledge/`）：`requirements_design/task-card-T-20261217-001.md`（WAITING_APPROVAL）、`requirements_design/research-report-T-20261217-001.md`（CONFLICTED→已消歧）、`requirements_design/ARCH-20261217-001-MLP-SHADOW-PROPOSER.md`（v1.0，未冻结）、`execution_records/REVIEW-20261217-001-ARCH.md`（PASS）；训练产物见 `work_mlp/README.md`。

---

## 8. 本轮增补记录（2026-12-17 17:20 +08:00）

- 触发：会话在 10:49「e11 过门禁」处中断，本轮接续完成架构阶段并更新本交接文档。
- 更新前文档 SHA256：`88cc3417ceef7e01e22d2389bdf010b9b734a0b8ee1bff7e4639b6920317cb69`（与服务器实时版本逐字节一致，更新前已备份为本地 `HANDOFF-20261217-B11-HYBRID-DIFY.md.bak-before-T001`）。
- 更新范围：仅交接文档本身（新增 §3.3、§5 第 9–10 条、§6.1、§7 参考、§8）；**未改分支/主线代码、未改冻结文件、未跑游戏/训练/Dify**。
- 服务器同步：服务器端原文档已备份为 `HANDOFF-20261217-B11-HYBRID-DIFY.md.bak-before-T001`（改前 SHA 同为 `88cc3417…`）；更新后本地快照与服务器权威版本逐字节一致（三新章节落地），最终 SHA 以当前文件实测为准。
- 后续接手者注意：实施前必须重下服务器 `agent.py`/`config.py` 校验 SHA（行号可能漂移）；本轮只动交接文档与本地知识库，未动任何运行时代码。

---

## 9. 本轮增补记录（2026-12-18 +08:00）

- 触发：用户要求继续推进 llm-skill + 规则脚本路线，先做单局验证、切新 API、补 token 成本追踪，并诊断最新一局的重复决策问题。
- 更新前文档 SHA256：`c3b42477a6535c07fb9c95ceb50aa439d95eb9d1d6e3fc00d548dd40f618cb3d`（20,400 B，已备份为 `HANDOFF-20261217-B11-HYBRID-DIFY.md.bak-before-20261218`）。
- 更新范围：仅本交接文档；未改分支/主线代码、未改冻结文件、未跑训练、未改 Dify。

### 9.1 LLM API 与运行时配置（服务器 `/root/.bashrc`，密钥不入文档）

| 项 | 当前值 |
|---|---|
| Base URL | `https://api.deepseek.com/v1` |
| 模型 | `deepseek-flash`（接口显示名称 `DeepSeek-V4.1-Flash`；显式名 `deepseek-v4.1-flash-1214` 接口不认，报 400） |
| 协议 | `B11_LLM_WIRE=chat_completions`（流式/非流式 Responses 仍在 `llm_client` 支持但不再使用） |
| 超时 / fallback | `B11_LLM_TIMEOUT=45`、`B11_AUTO_FALLBACK=1` |
| 凭据 | `/root/.bashrc` 中 `DEEPSEEK_API_KEY`（env 内存注入；**不写入日志/文档/输出**） |
| 备份 | `/root/.bashrc.bak-before-kimi-20261217`（Kimi 前）、`/root/.bashrc.bak-before-deepseek-20261218`（DeepSeek 前） |

- 接口实测：`/v1/models` 返回 `deepseek-flash`、`deepseek-v4-pro`；`deepseek-flash` 单次工具调用约 1.3–2.4s；响应 `usage` 含 `prompt_tokens/completion_tokens/total_tokens/prompt_cache_hit_tokens/prompt_tokens_details.cached_tokens/completion_tokens_details.reasoning_tokens`。
- 历史切换：openminds Responses → Kimi CN `kimi-k3.1-pro`（`chat_completions`，63 次 429 限流）→ DeepSeek 官方 `deepseek-flash`（当前）。
- 分支 `llm_client.py` 12-17 曾从主线回移 Responses 传输层以修复 chat/completions 404；备份在 `code/backups/d4_runtime_llm_wire_20261217/`；主线未动。

### 9.2 三局单局验证（Small Island，1× 实时，safetyWallSeconds=300，对手 `reference_agent`）

所有局 `manifest.failure=null`、双端 native/agent exit 0、replay 在位、`world_closed` 正常收尾，**无死锁**；对手是 SDK 自带弱脚本 `reference_agent.py`（不是真人/强 AI）。

| 运行 ID | LLM | 结果摘要 |
|---|---|---|
| `d4-validation-20261217-A01` | openminds（Responses） | 5 条决策落地（build 3 + produce 2）；1 次 timeout、单 cycle ~44s；只建 3 矿机 + 2 builder，无工厂/无兵 |
| `kimi-validation-20261218-A01` | Kimi `kimi-k3.1-pro` | 12 条决策落地（build 7 + produce 3 + upgrade 2）、14 次技能选择；63 次 HTTP 429；首次建成 2 座陆军工厂，但无兵无战斗 |
| `ds-validation-20261218-A01` | DeepSeek `deepseek-flash` | **139 次 LLM 决策周期**（A 69/B 70；5 次空响应）、134 次技能选择；99 条意图提交并消费，**74 条 200 接受 / 25 条被拒**；0 超时/0 LLM 错误/fallback 0；终局 P0：CC×1、采矿机×3、builder×5、陆军工厂×1、坦克×8、T2 炮塔×3、T1 炮塔×1；P1 只剩 CC×1（builder/工厂/坦克全灭） |

- `ds` 局证据：`/root/rw/b09_probe/sdk/research/attempts/ds-validation-20261218-A01/`（本地记录 `d:\rwrts\knowledge\execution_records\IMP-20261218-DEEPSEEK-FLASH-VALIDATION.md`）。
- 三局均未判胜（300s 墙钟到点）；ds 局第一次真正完成“开矿→建厂→出坦克→进攻”，但对手弱且没拆掉 CC。
- 历史单局 token 未记录；按 `context_len` 估算 ds 局 139 次调用 × 平均约 5.9 万字符 ≈ 825 万字符（粗估 300–500 万 input tokens，不含隐藏 reasoning，实际以账单为准）。

### 9.3 T-20261218-001：LLM token 用量与成本追踪（已完成，独立审查 PASS）

- 改动（仅分支 3 个文件，备份 `/root/rw/b11_hybrid_dify/code/backups/llm_usage_tracking_20261218/`）：
  - `llm_client.py`（改后 SHA `c5144d3d66561a2f23765eeabf4bea3addb9de99dbdd60c6b6f5ec5c57e8a180`）：线程局部 `_USAGE_TLS`，捕获 chat/Responses 两路 `usage`，归一化 `requests/prompt_tokens/completion_tokens/total_tokens/cached_prompt_tokens/reasoning_tokens`，新增 `get_last_usage()` 返回副本；返回/异常契约不变。
  - `agent.py`（SHA `d522e3d5e78efff696ddcbaa5e0802023ef5d1cc66fc2b97e0e186330d327146`）：成功调用写 `daemon_{A|B}_llm_usage` 审计（含 frame/model/上述字段），线程安全累计，`summary.json` 新增 `llmUsage`（含 model/calls + 同字段）。
  - `README.md`（SHA `fece9a5764d46f3e77752a959c7bce224fd2525ec3dba5093bce267da1c435c1`）：新增「LLM token 用量与成本追踪」章节（字段、聚合、成本/效果口径；不硬编码单价）。
- 不写入 `decision_shadow.jsonl`（避免同 cycle 多 intent 重复计数），`daemon_X_llm_usage` 是唯一逐调用账本。
- 验证：py_compile 通过；真实 `deepseek-flash` 小调用返回 `{"requests":1,"prompt_tokens":267,"completion_tokens":36,"total_tokens":303,"cached_prompt_tokens":128,"reasoning_tokens":0}`；合成测试归一化/线程隔离/失败不残留全部通过；`run_selfcheck.py` 仍 `132/145 PASS, 13 FAIL` 且 FAIL 集合与基线一致；主线 9 py、skills 44/43、mechanics_table SHA 未变。
- 审查：`REVIEW-20261218-001-IMPL.md` **PASS**（0 CRITICAL/HIGH/MEDIUM；LOW：Responses 多请求中途失败不记已收 usage、流式缺 completed 漏记；当前默认 chat_completions 单请求无实际影响）。
- 下一局即可在 `public.jsonl` 看到 `daemon_X_llm_usage`、在 `summary.json` 看到 `llmUsage` 真实总数（尚未在整局中实测落盘）。
- 本地文档：`TASK-20261218-001-LLM-USAGE-TRACKING.md`（COMPLETED）、`IMP-20261218-LLM-USAGE-TRACKING.md`、`REVIEW-20261218-001-IMPL.md`；`project_memory.md` 已加入追踪约定。

### 9.4 `ds-validation-20261218-A01` 重复决策与动作诊断（下一步低效优化依据）

- 134 个技能周期中 **55 个（约 41%）无战场动作**：35 个仅 `select_skill`，17 个 `note + select_skill`，3 个仅 `note`。
- 动作工具调用 122 次（含 24 次 `note`），**仅 78 个不同签名，多出 44 次重复**：
  - `train u_c_tank {"action":"u_c_tank","factory":"37"}` ×21（完全相同，最终存活 8 辆坦克）
  - `train u_builder {"action":"u_builder","factory":"3"}` ×10（完全相同，最终 5 个 builder）
  - `build b_extractorT1` ×21 但只有 4 个不同坐标（builder7 在 (1590,1050) 重复 6 次等）
  - `upgrade c_turret_t2_gun_0` 同一 actor `132` ×3
  - `attack_unit` 同一 subjects/target 组合重复（如 `[60,63,65,66,67]`→target 9 ×3）
  - `build b_landFactory` ×8（7 个不同坐标），最终只有 1 座工厂
- 现有去重/拒收信号：`llm_intent_dedup_open_passthrough` 40 次（重复被放行）、`llm_intents_expired` 45 次；99 条提交中 25 条被拒（400 ×19、404 ×6，例如 `repair unit_unavailable`、炮塔升级 `native_unavailable_predictive`）；`skill_not_in_candidates_allowed` 35 次（`60_defense` 被选 19 次但不在候选）、`tool_out_of_scope_allowed` 13 次、`missing_select_skill_allowed` 6 次。
- 结论：当前核心浪费是 **跨 daemon 重复下单 + 无效/重复提交 + 大量无动作决策周期**；每次调用都携带约 5.9 万字符技能/上下文，重复轮次直接烧 token。

### 9.5 D4 机制路由状态（不变）

- D4-1 已于 12-17 在分支实现（8 文件改动，默认 `_MECH_ROUTE_MODE: off`，自检新增 C26a–f，离线评估 `GO_ACTIVE_ELIGIBLE`），独立审查 PASS；**D4-2 切 `active` 尚未获人类批准，仍为 off**。
- 相关本地记录：`IMP-20261217-LLM-SKILL-D4.md`、`REVIEW-20261217-002-IMPL.md`；分支备份 `code/backups/d4_mech_route_20261217/`。
- 上一轮 MEDIUM-1（`mech_defense_air_branch` 不进 `_MECH_ATOM_NAMES` 但注册 `_route_atoms`）仍待确认归档形式；不影响运行。

### 9.6 下一步（建议，需人类批准后再动代码/开局）

1. **先做效率修复（最高优先、最小改动）**：把 pending/建造中/已存在单位/被拒原因提供给 A/B 两个 daemon，跨 daemon 抑制重复 build/train/upgrade/attack；修正 `skill_not_in_candidates` 选择（候选为空/不匹配时给出明确回退或路由）；目标把 41% 无动作周期与 44 次重复动作显著降下来。
2. **再跑一局单局验证**：用 `deepseek-flash`，建议墙钟放宽到约 450s（仍在受控规格内）验证：`summary.llmUsage` 真实 token/缓存数据、动作浪费下降、能否拆掉 CC 判胜。仍用 `reference_agent` 保持与上一局可比，之后再找更强对手。
3. 之后另行审批 D4-2 切 `active`（验证机制路由对对空/防守决策影响）；MLP/policy_prior 继续冻结（T-20261217-001 WAITING_APPROVAL）。
4. 另立任务清理 13 项基线 FAIL 与主线 fork SHA 漂移；继续遵守“改前备份、SHA 记录、不打印凭据、不复制大文件”。

### 9.7 相关证据与文件位置

- 服务器分支：`/root/rw/b11_hybrid_dify/code/b11_agent/{llm_client.py,agent.py,README.md}`
- 备份：`/root/rw/b11_hybrid_dify/code/backups/llm_usage_tracking_20261218/`、`d4_mech_route_20261217/`、`d4_runtime_llm_wire_20261217/`
- 单局证据：`/root/rw/b09_probe/sdk/research/attempts/{d4-validation-20261217-A01,kimi-validation-20261218-A01,ds-validation-20261218-A01}/`
- 本地知识库（`d:\rwrts\knowledge\execution_records\`）：`IMP-20261218-DEEPSEEK-FLASH-VALIDATION.md`、`IMP-20261218-KIMI-API-VALIDATION.md`、`TASK-20261218-001-LLM-USAGE-TRACKING.md`、`IMP-20261218-LLM-USAGE-TRACKING.md`、`REVIEW-20261218-001-IMPL.md`

---

*本文档只描述现状与边界；不授权启动游戏、训练、改 Dify 或改主线。*


---

## §10 增补（2026-12-18）：obs-sdk-v1 数据 schema 对齐完成

**新交接文档**：`HANDOFF-20261218-OBS-SDK-V1.md`（同目录）

T-20261218-001 已完成实施：产出 obs-sdk-v1 schema 对齐导出器 `pair_replay_obs_sdk.py` + 143,954 obs 数据（本地 Windows），解决 T-20261217-001 MLP shadow 接入的根因（pairs_v2 obs-v1 schema ≠ SDK observe schema）。

- **T-20261217-001 状态**：HUMAN_DECISION（两次 REWORK FAIL，根因实锤为训练-运行时 schema 不匹配）
- **T-20261218-001 状态**：实施完成，产物在本地 `D:\rwrts_recovery\work_obs_sdk\`，服务器零改动
- **下一步**：人类决策是否从完整采集目录重导出（346→3533 视角）+ actions 配对 + baseline MLP 探针
- 详见：`HANDOFF-20261218-OBS-SDK-V1.md`

---

## §11 增补（2026-12-18）：上下文优化 —— 静态前缀缓存 + 上轮回执（T-20261218-002，已实施 + 单局验证）

**设计/计划文档（本地 Windows）**：`c:\Users\admin\rw\docs\superpowers\specs\2026-12-18-b11-ctx-cache-design.md`（`DESIGN-20261218-B11-CTX-CACHE` v1.0）、`c:\Users\admin\rw\docs\superpowers\plans\2026-12-18-b11-ctx-cache.md`（10 Task，TDD）
**本轮性质**：只改分支 `code/b11_agent/`；主线、`policy_prior/`、`mechanics_table.json`、`build_context`（W7/C7 golden）全部未动。对应 §9.6 建议第 1、2 条（效率修复 + 再跑一局验证）。

### 11.1 改动清单（6 文件，改前备份 `code/backups/ctx_cache_20261218/`）

| 文件 | 改动 | 改前 SHA256（前 16） | 改后 SHA256 | 体积 |
|---|---|---|---|---|
| `config.py` | 新增 3 开关（109–113 行） | `76e5505ff643950f` | `c743601d72f3629c07a3cfbe02fe806a2ec5f0d209b14e69b49d043747b3d70e` | 17,512 B |
| `prompt.py` | 新增 `build_static_prefix()`(428) / `build_dynamic_context()`(1033) / `render_last_receipt()`(1053)；`_STATIC_PREFIX_CACHE`(425)；`build_skill_context()`(938) **原样保留** | `de89e7fdff1d130b` | `21bad5704b1104c3dd8d256837c507fc9d427a03d790c67469670023240da8d1` | 58,347 B |
| `tools.py` | `tools_for_skills()` 改模块级缓存 `_TOOLS_CACHE`(509)，逐字节稳定 n=15 | `1dd8f09f73a46b14` | `a1575b4e7cf6449c27d17b31de3ee2a6d436621d275ffa08f4d6c992eef44d2d` | 18,509 B |
| `agent.py` | skill 路径按 `CTX_MODE` 分支组装（255–292）；三处写共享 `_ctx_receipts` deque(maxlen=64)：scope_rejected(503) / validation_rejected(553) / intent_deposited(631) | `d522e3d5e78efff6` | `be25e5068aef948b4ea59d1b13d4fe4e8afbfe663019756077b489eba01a6c5f` | 102,783 B |
| `run_selfcheck.py` | 新增 C27a–d(4062–4079)；C26f 回归汇总移到 C27 之后并重算(4081–4097)，`_c26f_need` 纳入 C27 | — | `df9f3371420958d852ec5e57242c9e40f7680f740a1b62695dfae3aa0011499f` | 240,433 B |
| `test_ctx_cache.py` | **新建**，独立断言脚本（不依赖 pytest），19 项 | — | `6a04e81ab21302bede73aacdbb3767600a6ab9ea857df20bf7615f20c6154d68` | 3,238 B |

### 11.2 开关与回滚

| 开关 | 默认 | 作用 |
|---|---|---|
| `B11_CTX_MODE` | `history` | `history`=静态前缀+动态尾部+回执；`legacy`=改前全量注入行为（一键回滚） |
| `B11_CTX_RECEIPT_MAX` | `10` | 回执条数上限（同指纹归并计 `xN`）；设 `0` 可只关回执、保留前缀缓存 |
| `B11_CTX_PREFIX_SHA` | `ctx-v1` | 写入 system 首行 `CTX_PREFIX=static/ctx-v1`，用于区分"手册升级失效"与"服务端 evict" |

回滚路径（均为已实现项）：① `B11_CTX_MODE=legacy` 立即回到改前行为（已实测 import 与 selfcheck 通过）；② 严重时从 `code/backups/ctx_cache_20261218/` 恢复 4 文件（`hashes_before.json` 已记录改前 SHA）。

### 11.3 离线验证（改完即跑，全部实测）

- **TDD `test_ctx_cache.py`：19/19 ALL PASS** —— 前缀字节稳定（`len=48534`，两次调用逐字节相同）、含版本行、不含 `frame=/credits=/progress=/owned_count=` 任一动态标记；回执去重归并（同 fp `x2`）、rejected 原因透出、空列表安全回退、`max_rows` 生效；动态段含切片且**不含**手册文本；tools 两次调用逐字节相同、无 FORBIDDEN、含 `select_skill`。
- **`run_selfcheck.py`：`136/149 PASS, 13 FAIL`**（改前基线 `132/145 PASS, 13 FAIL`）。PASS +4 = C27a–d 全通过；**FAIL 集合与基线逐项一致**（C7a/C7c/C7f/C10a/C15f/C16a/C16d/C20f/C20h/C21b/C21c/C21f/C22b），C26f 回归汇总 `missing_pass=[]`。
- **Task 8 长度对比（同一 observe）**：legacy `build_skill_context` = **48,470** 字符（手册全量注入 user）；history = 静态前缀 **48,534** + 动态段 **1,088** + 回执 **96** = user 侧仅 **1,184** 字符。手册从"每轮全价"变为"一次构建 + 缓存价"。

### 11.4 真实对局验证 `ctx-cache-20261218-A01`（人类批准 2026-12-18，Small Island，1× 实时，safetyWall=300s，对手 `reference_agent`）

运行状态：`manifest.failure=null`、phases `CREATING→WAITING_FOR_BOTH_READY→RUNNING→NATIVE_PROCESSES_CLOSED`、`summary.reason=world_closed`、`logTruncated=false`、双端 exit 0、无死锁；frame 11..17812，墙钟 ~310s。spec：`research/rounds/ctx-cache-20261218/A01-spec.json`（复制 ds 局 spec，仅改 matchId/attemptId/ruleVersion/scope，单局 G01）。

**Token 与缓存（`summary.llmUsage`，T-20261218-001 口径）**

| 项 | 值 |
|---|---|
| model / calls / requests | `deepseek-flash` / 152 / 152 |
| prompt_tokens | 4,758,812（每次均值 31,308） |
| **cached_prompt_tokens** | **4,067,840（每次均值 26,762）** |
| **整体命中率** | **85.48%** |
| **静态段命中率** | **≈100%**（cached 恒定 27,008–27,136，仅差 2 个 64-token 块，来自 user 段起始的对齐边界；全程无 evict、无重建） |
| completion_tokens / reasoning | 27,348 / 0 |

> 口径说明：设计目标"命中率 ≥95%"指**静态 system+tools 段自身**的命中（探针实测 97.4%），本轮静态段实测 ≈100%；整体 85.48% 是被每轮全价的动态 user 段（~4.2K tokens）稀释的结果，符合设计预期。按缓存价 ≈1/10 计，每轮等价全价 ≈ 26,762×0.1 + 4,546 ≈ **7.2K tokens**，对比 legacy 每轮 ≈31K 全价 → **成本降约 75%**（设计目标 50%+，超额）。ds 局跑在 usage 追踪落地之前，无 token 数可直接对比。

**决策效率（与 §9.4 ds 局同口径重算，两局均用同一分析脚本）**

| 指标 | history（本轮） | legacy（ds 局） | 变化 |
|---|---|---|---|
| LLM 决策周期（`*_tool_calls`） | 147 | 134 | +9.7% |
| **无战场动作周期** | **34（23.1%）** | **55（41.0%）** | **−17.9 个百分点** ✅ |
| 其中"仅 select_skill" | 29 | 35 | −6 |
| 动作工具调用总数 | 160 | 98 | **+63.3%** ✅ |
| 意图提交并消费（`intent_deposited`） | 159 | 99 | **+60.6%** ✅ |
| 技能选择次数 | 147 | 134 | +9.7% |
| `skill_not_in_candidates_allowed` | **22** | 35 | **−37.1%** ✅ |
| `missing_select_skill_allowed` | **1** | 6 | **−83%** ✅ |
| 空响应 / LLM 错误 / fallback | 5 / 0 / 0 | 5 / 0 / 0 | 持平 ✅ |
| `llm_intents_expired` | 64 | 45 | +42% ⚠️ |
| `tool_out_of_scope_allowed` | **41** | 13 | **+215%** ❌ |
| HTTP 错误（400/404/503） | 81（48/11/22） | 36（19/11/6） | +125% ⚠️ |
| **重复放行 `llm_intent_dedup_open_passthrough`** | **71** | **40** | **+77.5%** ❌ |
| **动作签名重复**（总/去重/重复） | 169 / 94 / **75** | 122 / 78 / **44** | 重复率 44.4% vs 36.1% ❌ |

**重复指标解读（重要，避免误判）**：本局 host 侧只有一个 `agent.py` 进程，A/B 双 daemon 是**同进程线程**，`agent_state["_ctx_receipts"]` 确实跨 daemon 共享（回执机制按设计生效）。重复绝对数上升的主因是**提交总量 +60.6%**；按比率看：重复放行占提交比 44.7%（71/159）vs 40.4%（40/99），动作签名重复率 44.4% vs 36.1% —— **比率小幅上升，未达设计目标"<10 / <15"**。可能成因（待查证，非本轮结论）：① 回执在**提交之后**才 `appendleft`，同一周期内 A/B 先后下单时对方回执尚未可见；② 手册从 user 段移入 system 前缀后，"不得重复下单"类约束对 LLM 的即时约束力下降；③ 回执定位为信息供给（`D-USER-GATES-OPEN` 不拦截），LLM 可无视。

**终局构成（`state-samples.jsonl` witness，frame 17700，两局同帧）**

| | P0（我方）存活 21 | P0（我方）存活 22 |
|---|---|---|
| history | c_tank 7、builder 6、extractorT1 3、landFactory 2、c_turret_t1 2、commandCenter 1；credits 507 | — |
| legacy | — | c_tank 8、builder 5、extractorT1 3、c_turret_t2_gun 3、c_turret_t1 1、landFactory 1、commandCenter 1；credits 715 |

两局 P1 均只剩 `commandCenter`×1（`eligibleLoss=[False,False]`，300s 墙钟到点未判胜）。**总体不退化**（经济/兵力规模相当，工厂 2>1、坦克 7≈8）；差异在炮塔科技：history 全程 **0 次** `30_tech_upgrade`（legacy 5 次）→ 无 T2 炮塔。技能分布对比：history `60_defense` 42 / `10_opening_economy` 37 / `20_expansion` 36 / `40_production` 17 / `70_combat_attack` 11 / `90_emergency` 3 / `80_logistics` 1；legacy `10_opening_economy` 41 / `40_production` 33 / `20_expansion` 23 / `60_defense` 19 / `70_combat_attack` 10 / `30_tech_upgrade` 5 / `80_logistics` 2 / `90_emergency` 1。

### 11.5 验收判定

| 验收项 | 目标 | 实测 | 判定 |
|---|---|---|---|
| 静态段缓存命中 | ≥95% | ≈100%（cached 恒定 27,008–27,136） | **PASS** |
| 每轮 token 成本 | 降 50%+ | 降约 75%（等价全价 31K→7.2K） | **PASS** |
| selfcheck 回归 | PASS 不降、13 FAIL 集合不变 | 136/149，FAIL 集合逐项一致 | **PASS** |
| 决策不退化 | skills 落地/终局构成不退化 | 动作 +63%、提交 +61%、无动作周期 41%→23.1%、终局构成相当 | **PASS** |
| 重复放行 | <10 | 71（比率 44.7% vs 基线 40.4%） | **FAIL** |
| 相同签名重复 | <15 | 75（重复率 44.4% vs 36.1%） | **FAIL** |

**当前状态**：`B11_CTX_MODE=history` 保持默认开启（成本/效率两项核心目标达成，无稳定性回退）；**重复治理目标未达成，列为已知问题**，不建议因此回滚 legacy（legacy 在成本与无动作周期两项均明显更差）。

> 计划 Task 9 Step 4 的验收规则为「任一 FAIL → 回滚 legacy（先试 `B11_CTX_RECEIPT_MAX=0` 只关回执再评估）」。本轮**未执行该回滚**，保持 history 默认；是否回滚/只关回执/继续迭代，**待人类决策**。

### 11.6 红线复核（本轮实测）

- 主线 `/root/rw/b09_probe/sdk/b11_agent/` 9 个 .py **未改**：`agent.py aee1b9a3dc7b4d88`、`config.py 762745bfcf656b8f`、`llm_client.py 227d1552f6a2403a`、`prompt.py 3c9d2db1a4449928`、`strategy.py 71e09f42b2778144`、`tools.py 1dd8f09f73a46b14`；主线文件中 `CTX_MODE/build_static_prefix/_ctx_receipts` 命中数 = 0。
- `skills/_shared/mechanics_table.json` SHA `e0a170c4e7d012e9…` **未变**；skills 树 44 文件未变；`policy_prior/` 未动。
- `build_context`（W7 回退路径）与 `build_skill_context`（legacy skill 路径）均**未改**，`B11_CTX_MODE=legacy` 实测可用。
- 未拦截/丢弃任何 LLM 意图（回执仅信息供给）；未打印凭据（runner 自带 `credential_leak_detected` 扫描通过）；未复制大文件；磁盘 `/` 剩 **7.2 G**（93% 已用，需留意）。
- 训练数据集未触碰。

### 11.7 下一步（均需人类批准 / 另开任务）

1. **重复治理（承接 §9.6-1，本轮未达标）**：先把 `_ctx_receipts` 长度与内容摘要写入审计（确认 A/B 互相可见的实际时序），再评估两种改法：① 回执提前到"意图生成后、提交前"写入（同周期内可见）；② 在 system 前缀内强化"先查回执再下单"的约束文本（仍不拦截，遵守 `D-USER-GATES-OPEN`）。
2. **`tool_out_of_scope_allowed` 41 次（+215%）根因**：查是否与手册移入 system 后工具边界感知下降有关；必要时在动态段补一行 allowed_calls 提示（会略增动态 token）。
3. **`30_tech_upgrade` 零选择**：确认是 `rule_router` 候选未出现（战局轨迹差异）还是 LLM 偏好变化；若属候选缺失则与本轮改动无关。
4. **严格对照局（可选）**：同 spec 显式 `B11_CTX_MODE=legacy` 跑一局，排除轨迹随机性后再定重复指标基线。
5. 13 项基线 FAIL 与主线 fork SHA 漂移仍待另立任务清理。

### 11.8 证据与文件位置

- 本轮对局：`/root/rw/b09_probe/sdk/research/attempts/ctx-cache-20261218-A01/`（`manifest.json`、`run-state.json`、`native/host/public/{public.jsonl,summary.json,telemetry.jsonl,evidence.jsonl}`、`native/host/state-samples.jsonl`）
- 对照基线：`/root/rw/b09_probe/sdk/research/attempts/ds-validation-20261218-A01/`
- spec：`/root/rw/b09_probe/sdk/research/rounds/ctx-cache-20261218/A01-spec.json`
- 改前备份：`/root/rw/b11_hybrid_dify/code/backups/ctx_cache_20261218/`（4 文件 + `hashes_before.json`）
- 回归脚本：`/root/rw/b11_hybrid_dify/code/b11_agent/test_ctx_cache.py`（保留在分支，供后续回归）
- 分析脚本（本轮临时，可删）：`/tmp/_analyze_match.py`、`/tmp/_followup.py`、`/tmp/_endgame.py`；运行日志 `/tmp/ctx_cache_run_ctx-cache-20261218-A01.log`


---

## 12. T-20261218-005 双线程角色分工（经济部长 A / 军事部长 B）— 2026-12-18 18:00

- **状态**：实现完成 + 独立执行审查 **PASS**（0C/0H/1M/2L/5I，阻断项 0）；任务卡 `COMPLETED`。专题交接见 **`HANDOFF-20261218-ROLE-SPLIT.md`**。
- **新增**：`code/b11_agent/roles/{economy_commander,military_commander}.md`（两份角色手册，4,358 / 4,487 字符，**不入 skills 树**）、`code/b11_agent/test_role_split.py`（T01–T13）。
- **修改**：`config.py`（`ROLES_DIR` + `ROLE_SPLIT` 非法值归一）、`prompt.py`（角色前缀/协议/缓存顺序）、`agent.py`（角色解析 + 候选过滤 + audit 四字段）、`run_selfcheck.py`（C29a–l + C14c 更新）、`README.md`（角色分工节）。
- **改前备份**：`code/backups/role_split_20261218/`（5 文件 + `hashes_before.json`）。
- **开关**：沿用 `B11_ROLE_SPLIT`（默认 `"0"` 不变、非法值归 `"0"`、不新增环境键）；生效需 `CTX_MODE=history` ∧ `SKILL_LAYER_ENABLED=true` ∧ 手册存在，否则走原路径并写一次性降级审计。
- **前缀**：基线 48,534 / SHA `0f941c18…c1305` 不变；economy 34,340（`53cba333…`）、military 31,417（`cb993fdd…`），各自独立命中 DeepSeek 前缀缓存。
- **回归**：`test_role_split` 13/13；selfcheck **155/168 PASS + 13 FAIL 同基线集合**（默认 3 连跑一致、legacy 同集合）；`test_receipt_v2` 15/15；`test_ctx_cache` ALL PASS；`skills/` 44 文件 / 主线 9 py / `mechanics_table.json` / `policy_prior` 零改动。
- **L4 单局验证（2026-12-19 更新）**：A01 已于 2026-12-18 23:16 +08 完成（153 次调用 / 134 条意图 / P1 CC 剩 796 血；方向性指标全部达标）；A02/A03 为后续排程改动验证局，详见 §13 与 `HANDOFF-20261219-SCHEDULING.md`。
- **遗留**：W7（`SKILL_LAYER_ENABLED=False`）既有 `anchor` NameError **不修**，另立 `task-card-T-20261218-006-W7-ANCHOR-FIX.md`；`run_selfcheck.py` C1 的 `py_compile` 会重建 `code/b11_agent/__pycache__`，**每次跑完自检请手工清理**。


---

## 13. 增补（2026-12-19）：长周期排程 + 自适应休眠（T-20261219-001 / 002）

- **状态**：实现 + 单局验证完成（A02/A03）；独立执行审查未做；未改 skills / 主线 / 机制表 / policy_prior。专题交接见 **`HANDOFF-20261219-SCHEDULING.md`**。
- **新增/修改**：`tools.py`（活跃 Skill 工具加可选 `defer_sec`/`append`，`select_skill` 加 `replan_after_sec`；legacy TOOLS / SKILL_TOOL 逐字节不变）、`strategy.py`（`defer_sec`→`defer_until_game_ms`、`append`→`queuePolicy=append`、资金不足自动延迟兜底）、`agent.py`（提交期重基/去重/审计、自适应休眠与事件唤醒）、`config.py`（`B11_LLM_ADAPTIVE_SLEEP` 默认 0、空闲 8s、交战 2.5s）、两份角色手册（排程规则强化）、新增 `test_schedule_args.py`（36 PASS）。
- **备份**：`code/backups/scheduling_20261219/`（含 `hashes_before.json` / `hashes_after.json`）。
- **回归**：`test_schedule_args` 36 PASS；`test_role_split` 13/13；`test_ctx_cache` ALL PASS；`run_selfcheck` 155/168 PASS + 13 项基线 FAIL 不变（C7a C7c C7f C10a C15f C16a C16d C20f C20h C21b C21c C21f C22b）。
- **A02（最小 defer/append，自适应关）**：148 次调用（A73/B75）、125 意图、cached 84.9%、≈0.694 元；B 用 append 3 次全 200，`defer_sec` 0 次；P1 仅剩 CC 2715/4000。
- **A03（提示强化 + 自动延迟 + replan + 自适应开）**：134 次调用（A65/B71）、124 意图、cached 84.3%、≈0.665 元；quiet 休眠 planned 中位 12s / slept 9.75s（共 189.5s），交战 2.5s 上限 + 事件唤醒（掉血 52 / 敌人可见 18 / 拒绝 16 / 损失 13 / timer 35）；显式 defer 12 次（4 次 upgrade actionId 幻觉被校验拒）、自动延迟 5 次、延迟释放 11 条（8×200 / 3×400）；append 5 次（B 全 attack_move 200）；A `build append` 仍 0 次；P1 仅剩 CC 2225/4000，P0 18 单位。
- **开关**：`B11_LLM_ADAPTIVE_SLEEP` 默认 `"0"`（A03 显式 `=1`）；`B11_LLM_IDLE_INTERVAL_SEC=8`、`B11_LLM_ADAPTIVE_COMBAT_INTERVAL_SEC=2.5`；不传新参数时行为同改前；回滚见专题交接 §3。
- **下一步（需批准）**：是否把自适应默认改 1；推动 A 用 `build append`；修 upgrade actionId 与延迟释放 400；补自适应休眠离线单测；处理 A/B 共享工厂冲突；如流程需要补独立审查。
