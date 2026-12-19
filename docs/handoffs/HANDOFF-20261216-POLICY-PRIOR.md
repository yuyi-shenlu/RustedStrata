# 交接文档：MLP 提议层（policy_prior）规划与今日裁决

> **更新提示（2026-12-17）**：最新状态见 `HANDOFF-20261217-B11-HYBRID-DIFY.md`。

- **doc_id**: `HANDOFF-20261216-POLICY-PRIOR`
- **时间**: 2026-12-16 17:45 +08:00
- **分支**: `/root/rw/b11_hybrid_dify/`
- **状态**: 规划完成，未实施；未改代码、未跑游戏
- **前序**: `NOTE-20261216-001-MLP-LLM-SCRIPT-SURVEY`（本地知识库）

---

## 1. 今日结论

MLP + LLM + 脚本**可行**，但必须是「**脚本执行、MLP 提议、LLM 定调**」。
MLP 只对 `rule_router` 已生成的合法候选打分排序，不生成动作、不提交 intent、不进热路径。

## 2. 三层分工

| 层 | 权限 | 延迟预算 | 失败回退 |
|---|---|---|---|
| 脚本 | 唯一执行权：scope / dedup / TTL / 回执 | ≤1.25s/周期 | 自身兜底 |
| MLP | 仅对合法候选打分/排序 | <10ms | 缺省/过期即整块丢弃 |
| LLM | 选 skill、定意图 | 3.9s+（p95） | 超时用缓存或脚本规则 |

## 3. 已拍板（2026-12-16）

1. 本轮**不训练**，先做数据与特征管线。
2. 首版 MLP 只上**影子模式**（shadow），零决策影响。
3. tiebreak 仅在 **LLM 超时/fallback** 路径启用，后续阶段另行放行。
4. M2 管线在服务器**只读流式**跑，不复制 `pairs_v2`（3.7GB）。
5. `LLM_CONTINUATION_MODE` 回 `serial`：已写入 `/root/cnkd_m2_launch_bridge.sh`（备份 `.bak_20261216_1750`）。

## 4. 已完成

- 服务器 385 份 md 中筛出 BC/混编/决策层相关整套，打包 16MB 通读。
- 结论：bc_v2 macro-F1 0.112（move 常数预测器）；bc_p3 class-weight 后 0.330。
- Dify 实测 p95=3.93s，确认不能进 1.25s 热路径。
- 确认 move 占 75.9%，是 macro-F1 天花板主因。

## 5. 未实施（明确）

- `policy_prior.py` / JSON schema / 校验器 / 开关：未写。
- `pairs_v2` schema 审计、候选集重建、C1–C6 特征抽取：未跑。
- `fanout` → `serial`：已写入 bridge launcher；当前无 agent 运行，未涉及重启。
- 已确认服务器无 `fanout` 残留：`config.py` 默认 `two_step`，`.bashrc`/`*.sh` 无覆盖。

## 6. 下一轮 M0–M3

**M0 冻结**：记录分支六 `.py` + `opening_plan.py` + `dify_adapter.py` SHA；备份 `config/agent`。

**M1 契约**：`policy_prior/1` schema；硬约束 = 候选集内、TTL 2s、越界拒收；
开关 `POLICY_PRIOR_MODE=off|shadow|tiebreak`，默认 `off`。

**M2 管线（核心，服务器只读流式）**：
- Step1 `pairs_v2` obs 与运行时 observe 字段对比，单帧跑 `route_candidates`。
- Step2 全量重建候选集，统计真实动作 ∈ 候选集比例。
- Step3 200 局统计：字段覆盖率、分 skill 覆盖、空候选/fallback、profile 分布。
- Step4 抽 C1–C6 特征；全量只出统计，样本落盘 ≤500MB；按 game 分组。

**M3 影子自检**：stub 产生器 + JSONL，验证 schema/TTL/回滚；不算模型效果。

## 7. M2 停止条件

| 条件 | 阈值 |
|---|---|
| required obs 字段缺失 | >5% |
| 真实动作 ∈ 候选集 | <70% |
| build/attack 候选覆盖 | <60% |
| 特征不确定或有未来泄漏 | 任一例 |
| 服务器剩余磁盘 | <5GB |

## 8. 红线

- 主线 `/root/rw/b09_probe/sdk/b11_agent/` 六 `.py` 不动，只写分支。
- MLP 不碰 spool、不提交 intent。
- 不在对局中途改 `.py` 或换权重。
- 决策参数放 `skills/` 数据文件，`.py` 只做数据供给/路由/协议转换。
- 成功以 replay/observe 状态变化为准，不以 `submitted`/日志为准。

## 9. 环境快照

- `pairs_v2`：1.12M actions / 3.7GB；replay 10,910 / 1.9GB。
- 服务器磁盘 91%，剩 8.6GB（已低于早先的 11–12GB，注意 M2 写入上限）；当前无采集进程。
- 分支：`/root/rw/b11_hybrid_dify/`；主线运行目录 `b09_probe/sdk/b11_agent/`。
- 注意：主线 `config.py` / `prompt.py` / `llm_client.py` 当前 SHA 与 `BRANCH.md` 记录的 fork 快照不同（非今日改动，来源待查）；分支同步前需先对齐。

## 10. 明日第一件事

1. 复核 bridge launcher 的 `B11_LLM_CONTINUATION_MODE=serial` 生效（不改主线）。
2. M0 SHA 冻结。
3. M2 Step1 schema 审计。

---

## 附：本轮证据路径

- 服务器文档快照（本地）：`analysis/_server_docs/bcdocs_20261216_172741/`
- 调查结论文档（本地）：`knowledge/requirements_design/NOTE-20261216-001-MLP-LLM-SCRIPT-SURVEY.md`
- 分支上一份交接：`/root/rw/b11_hybrid_dify/HANDOFF-20261214-B11-HYBRID-DIFY.md`
