# HANDOFF-20261218-ROLE-SPLIT — B11 分支「双线程角色分工」（经济部长 A / 军事部长 B）

- **task_id**: `T-20261218-005`
- **架构**: `ARCH-20261218-005-ROLE-SPLIT v1.2.1`（冻结；人类 2026-12-18 17:40 批准 D1–D8 全部采纳）
- **状态**: 实现完成 + **独立执行审查 PASS**（`REVIEW-20261218-005-IMPL.md`，0C/0H/1M/2L/5I，阻断项 0）→ 任务卡 `COMPLETED`
- **落地位置**: `/root/rw/b11_hybrid_dify/code/b11_agent/`
- **交接时间**: 2026-12-18 18:00 (+08:00)

---

## 1. 一句话

把「两个完全一样的决策线程（只错峰 1.25s）」改成**两个有专业分工的角色**：A = 经济部长（10/20/30/40），B = 军事部长（90/60/70/80/50）；各自独立静态前缀 + 各自候选集；**不拦意图、不裁工具**。

## 2. 新增/修改文件与 SHA

| 文件 | 改前 SHA | 改后 SHA |
|---|---|---|
| `agent.py` | `87cf74550556600d0b705f1e48dc860e0c2c4525a12c2efb769bc204fabcda6f` | `8d64baf4ba66dfb28a44b5e9cf135a1ca14567ad613abbb3e6ff855013ec1bef` |
| `prompt.py` | `416501ef91e1bc02e0704a985d76293c9d919c3cf6f513f261b8df22f1543323` | `12d74a62a327976e397c225d04f82686859bc54af11ff06f2b104a0263056889` |
| `config.py` | `c39156a307071a404919dc397efa73ddb0d4af13e30936626f23fce826f09ba5` | `65e49377ee4188671f502fd32676489256e65e33956604e83986c94fd677b24e` |
| `run_selfcheck.py` | `f4f721f534cf4a2933e01aae262d657ab03583f9eff3742cc68f99caa0521663` | `8e12ebd4b0888a1ef0bb64634c02050a4c092b2e5456c3e28d09a782b1150624` |
| `README.md` | `5cf689d2c21a98d61c2e58a1cd08f1a26da53150e10091927ee301b3ea152157` | `6732f12fcff0b0690e96183f86d51a6baf435e7c4d469cba7e55a15488e83dc2` |
| `roles/economy_commander.md` | 新建（4,358 字符） | `ff0471d4e18aa56b8477922ec9a2c4437e697d9ffe85a25a8d2260d79352d42f` |
| `roles/military_commander.md` | 新建（4,487 字符） | `6271608270b660379201417eab5412408aa921f909752bfe9c4e1af60cefe659` |
| `test_role_split.py` | 新建（T01–T13） | `6d93a34713d1342962843b2a9af20f7b9338dbc5b437966b735919f028607b8e` |

- 改前备份：`/root/rw/b11_hybrid_dify/code/backups/role_split_20261218/`（5 文件 + `hashes_before.json`）
- **未改**：`tools.py` / `strategy.py` / `llm_client.py` / `test_ctx_cache.py` / `test_receipt_v2.py` / `skills/` 树 44 文件 / `mechanics_table.json` / `policy_prior/` / 主线 `/root/rw/b09_probe/sdk/b11_agent/`

## 3. 开关与生效条件

- 沿用 `B11_ROLE_SPLIT`：`"0"`（默认，行为逐字节同改前）/ `"1"`；非法值归一为 `"0"`；**不新增环境键**。
- 角色分工**仅在同时满足**时生效：`ROLE_SPLIT=1` ∧ `B11_CTX_MODE=history` ∧ `B11_SKILL_LAYER_ENABLED=true` ∧ 对应手册存在。
- 任一不满足 → 原路径，并在首次命中时写一条审计：`role_split_requires_history_ctx`（CTX_MODE 非 history）或 `role_split_fallback_missing_manual`（手册缺失）。

## 4. 机制要点

- **角色手册**（新目录 `code/b11_agent/roles/`，**不入 skills 树**）：8 节骨架 + 证据等级（L3/L4）；数值全部取自既有 SKILL 文档 / profiles，无自造数值。
- **角色静态前缀**：`prompt.build_static_prefix("economy"|"military")` = 角色协议 + 本角色手册 + **仅本角色 Skill 文档** + 共享 `action_boundary.md`；版本行 `CTX_PREFIX=static/ctx-v1-role-{role}`。
  - 服务器实测：基线 48,534 / `0f941c18…c1305`（不变）；economy **34,340** / `53cba333…d7bd76`；military **31,417** / `cb993fdd…d8ca11`。
- **缓存顺序（N2）**：先实时查手册可用性 → 缺失直接回退无角色基线（**不读不写 role 缓存键**）→ 可用才查/写 role 缓存。
- **候选过滤**：发生在上下文构建之前（提示层）；A 只留经济类 + `99_fallback`，B 只留军事类 + `99_fallback`；`candidates=None/[]` 原样。
- **system prompt 永不替换**（旧 `_apply_role_split` 的短 prompt 替换分支已删除；`SYSTEM_PROMPT_ECONOMY/MILITARY` 保留为 deprecated）。
- **audit**：`daemon_<id>_llm_input` 在角色生效时追加 `role / prefix_sha16 / prefix_len / cand_ids`；未生效时逐字节同改前。
- **协作可见性**：`note` 只进审计（meta-only），跨线程可见的只有共享战场切片 + 共享动作回执（带 `[daemon A]`/`[daemon B]` 标签）。
- **红线**：`_consume_dedup_gate` 恒 `("submit", False)`；`tools_for_skills` 恒 15 工具（不裁 schema）。

## 5. 测试结果（服务器实测）

| 测试 | 结果 |
|---|---|
| `python3 -B test_role_split.py` | **13/13 PASS** |
| `python3 -B run_selfcheck.py`（默认，连续 3 次） | **155/168 PASS、13 FAIL**（三次一致）；13 FAIL 集合 `C7a C7c C7f C10a C15f C16a C16d C20f C20h C21b C21c C21f C22b` 与基线逐项一致；**C29a–l 12/12 PASS** |
| `B11_CTX_MODE=legacy B11_RECEIPT_MODE=legacy` 自检 | **155/168 PASS、13 FAIL 同集合** |
| `python3 -B test_receipt_v2.py` / `test_ctx_cache.py` | 15/15 PASS / ALL PASS |

## 6. L4 单局验证（**待人类单独批准**，勿擅自开跑）

- spec 路径：`research/rounds/ctx-role-split-20261218/A01-spec.json`（尚待创建/批准）
- env：`B11_ROLE_SPLIT=1 B11_CTX_MODE=history B11_RECEIPT_MODE=semantic`，单局 300s
- 方向性门槛（n=1，仅方向）：① B 的 `select_skill` 军事占比 ≥60%（基线 5.1%，按 `select_skill.args.skill_id` 计）；② A 经济占比 ≥85% 且无 `attack_unit/patrol`；③ 无动作周期 ≤28%（基线 45.2%）；④ 跨 daemon 窗口重复 ≤10%（基线 19.6%）；⑤ cached/prompt ≥80%（基线 86.18%）；⑥ `llm_input.prefix_sha16` 仅两种且各归各 daemon；⑦ 无 `role_split_fallback_missing_manual` / `receipt_writeback_error`
- 校准脚本：`work_role_split/metrics_role.py`（复用 `metrics_dup.py` 口径；已在三局基线复现 45.16%/23.13%/41.04% 无动作率、20/33/18 窗口重复、19/30/12 跨 daemon、A 经济 96.05%、B 军事 5.13%、cached 86.2%/86.15%）
- **2026-12-19 更新**：A01 单局验证已执行并通过全部方向性门槛（153 次调用 / 134 条意图；B 军事 93.1%、A 经济 100%、无动作周期 22.4%、跨 daemon 同签名重复 0、cached 83.4%、终局 P1 仅剩 CC 796/4000）；A02/A03 为后续 `T-20261219-001/002` 排程改动验证局，详见 `HANDOFF-20261219-SCHEDULING.md`。

## 7. 已知遗留（不阻断）

| 风险 | 说明 | 处置 |
|---|---|---|
| W7 `anchor` NameError | `agent.py:307` 引用仅 `main()` 局部的 `anchor`；`SKILL_LAYER_ENABLED=False` 回退路径运行即报 `daemon_<id>_uncaught_exception`。**非本任务引入，未修** | 已建 `task-card-T-20261218-006-W7-ANCHOR-FIX.md`（BACKLOG）；C29l②/T13 的 skill_layer-off 校验改为纯函数 + AST，**不跑 W7 真实 daemon** |
| `__pycache__` 卫生 | `run_selfcheck.py` C1 的 `py_compile.compile()` 忽略 `-B`，每跑一次自检都会重建 `b11_agent/__pycache__` | 每次跑测后手工 `rm -rf code/b11_agent/__pycache__`（L4 前再清一次） |
| `enrich_owned_units` | `ROLE_SPLIT=1` 时仍向 ownedUnits 注入 `purpose`（对象层差异，零 prompt 影响） | 文档化不修；离线等价判定不得把 ownedUnits 序列化纳入比较 |
| `skills/profiles/` mtime | 自检运行会刷新 mtime，内容 SHA 不变 | 既有行为，无影响 |

## 8. 回滚

- 一键：`B11_ROLE_SPLIT=0`（默认即等价路径），或删除 `roles/` 文件 → 自动降级为基线前缀。
- 代码级：`code/backups/role_split_20261218/` 恢复 5 文件 + 删 `roles/`、`test_role_split.py`，并清 `b11_agent/__pycache__`。

## 9. 相关文档

- 架构：`D:/rwrts_recovery/knowledge/requirements_design/ARCH-20261218-005-ROLE-SPLIT.md`（v1.2.1，FROZEN）
- 任务卡：`knowledge/requirements_design/task-card-T-20261218-005.md`（`COMPLETED`）
- 调研：`knowledge/requirements_design/research-report-T-20261218-005.md`（29 条证据）
- 实现报告：`knowledge/execution_records/implementation-report-T-20261218-005.md`
- 架构审查：`REVIEW-20261218-005-ARCH.md` / `-ARCH-R2.md` / `-ARCH-R3.md`（R3 = PASS）
- 执行审查：`knowledge/execution_records/REVIEW-20261218-005-IMPL.md`（PASS，阻断项 0）
- W7 缺陷卡：`knowledge/requirements_design/task-card-T-20261218-006-W7-ANCHOR-FIX.md`
