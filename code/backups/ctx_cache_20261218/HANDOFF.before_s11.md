# 交接文档：B11 规则+LLM 混编分支（当前状态）

- **doc_id**: `HANDOFF-20261217-B11-HYBRID-DIFY`
- **交接时间**: 2026-12-17 +08:00（初次 00:51；17:20 增补 §3.3/§8；**2026-12-18 增补 §9**：API 切换、3 局单局验证、token 用量追踪、重复决策诊断）
- **项目**: B11 LLM Agent —— 让 Agent 学会打一局《铁锈战争》
- **分支目录**: `/root/rw/b11_hybrid_dify/`
- **主线目录（只读，不得改动）**: `/root/rw/b09_probe/sdk/b11_agent/`
- **当前状态**: 引擎机制接入 P1–P5 已完成；D4-1 机制路由（默认 off）已实施，自检 132/145 PASS、13 项基线 FAIL 不变；分支 LLM 已切到 **DeepSeek 官方 `deepseek-flash`** 并完成 3 局受控单局验证（无死锁）；T-20261218-001 token 用量追踪已实现、独立审查 PASS 并归档；最新 ds 单局已完成重复决策诊断（见 §9）；MLP T-20261217-001 仍 **WAITING_APPROVAL 冻结**；主线、机制表、skills 未修改；**§0 第 2、4 条为 12-17 旧态，已被 §9 覆盖**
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
