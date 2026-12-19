# B11 LLM Agent 项目归档

> 归档时间：2026-12-09 第二轮（T-20261209-003 Skill 化决策层主线）
> 来源工作区：D:\rwrts_recovery（本地）；服务器源目录：/root/rw/b09_probe/sdk/
> 本目录为只读归档，运行时使用的代码仍在 /root/rw/b09_probe/sdk/b11_agent/

## 目录结构
- code/b11_agent/   —— b11_agent 终态代码快照（W8'' 修复态：六 .py + skills/ 树 27 .md）
- code/backups/     —— 返工备份链（*.rework1/2 → *.preskill → *.postw8fix → *.w8pfix，完整链条）
- work_skill_impl/  —— Skill 化实现工具与自检产物（gen_skills / run_selfcheck 56 断言 / 路由饥饿诊断书 / 负控脚本）
- docs/tasks/       —— 任务卡（T-20261208-001/002、T-20261209-003-SKILL-DECISION-LAYER）
- docs/architecture/—— ARCH-20261208-002 v1.0.2（approved）、ARCH-20261209-003-SKILL-DECISION-LAYER（REV-SKILL-02 PASS，approved）及全部审查报告
- docs/implementation/ —— IMPL-20261209-002 / IMPL-20261209-003-SKILL-LAYER / REV-IMPL-01 / REV-FINAL-02 / REV-SKILL-IMPL-01（PASS）
- docs/handover/    —— 交接文档
- docs/knowledge/   —— 铁锈战争玩家级知识文档
- verification/     —— W5/W6/W7/W8/W8P 覆盖验证报告- W8''（w8q-skill-20261209）终验报告与证据：verification/W8Q-SKILL-COVERAGE-REPORT-20261209.md + evidence/w8q-skill-20261209/
-
- verification/evidence/ —— 各局完整证据（summary/evidence/public/telemetry/manifest）
- analysis/         —— 回放驱动分析（L3-lite）+ H1 路由探针（覆盖率 100%/一致率 97.5%）+ OP 判定脚本
- data/replay_timelines/ —— 回放时间线数据 JSONL

## 主线状态（T-20261209-003 决策层 Skill 化）
- W8 第一次判定无效（deposit bug 已修复）；W8'（w8p）机制层 PASS、策略层 FAIL——根因为 credits 嵌套键读取错误（observe["resources"]["credits"]），零候选→fallback 被越界校验拦截
- 返工 2/2：read_credits() 修复 + fallback_selected_no_candidates 直通放行；自检 56/56 PASS
- W8''（w8q）为终验局，判定 OP1-OP6 操作逻辑清单（AC 百分比判据已废止）

## 终态代码 SHA（code/b11_agent/ 实测）

```
dba5ec9e804a5afbcdabf66672073cea08efa22fff41f74f5180a597ed9e9196  agent.py
982faa0471e435044a28268f9004a837446b83c22f100d265e1eff0aef36b62c  config.py
e9e49edfd73df1083ff95cd14ed7efde7fd3c2818e3c0190afd969e41598c71f  idle_agent.py
e0ef9eeabda4374788d35882618fd637061995239dbb5c6c9f5ab26ec0049a49  llm_client.py
beed6693773b822a9602261e3a7fc97e2c5470f547b4982dd0c1f568a7564462  prompt.py
a98e29232d7c0f3fa39dd5d4074f997e11ef1a054c3cee04ccad258054cb3836  strategy.py
11ba306461c024c4c4ad6f361dd81ec68d93b049178e939d61a75a5fb82330e0  tools.py
```

## 统计
- 文件总数与体积：287M	/root/rw/b11_project | 231

## 第三轮增量（2026-12-10：battleweb 实况 + OP2 生产重试修复）

- docs/tasks/: T-20261210-001（battleweb 实况，COMPLETED）/ T-20261210-002（OP2 生产重试，COMPLETED）/ T-20261210-003（经济层，进行中）
- docs/architecture/: ARCH-20261210-001 v1.1.0 + REV-ARCH-01；ARCH-20261210-002 v1.2.2 + REV-ARCH-01
- docs/implementation/: IMPL-20261210-001（含 F-EX 更正横幅）/ REV-IMPL-01（battleweb 终审 PASS）；IMPL-20261210-002 / REV-IMPL-01（终审：OP-A1/A3/A4/A5 PASS，OP-A2 硬门 FAIL → 经济层任务）
- code/b11_agent/: 终态快照 agent=f880d89d/strategy=e886f99c/prompt=d3ae92b9/config=1d66700b/tools=11ba3064/llm_client=e0ef9eea/dashboard_server=65a97991 + battleweb/（实况前端，含 tilesets）
- code/backups/: + .prebattleweb / .preop2fix（漂移态取证）
- work_battleweb/、work_op2_probe/: 探针脚本、H1/H2 结果、f_rev5 视觉证据、replay_server.py
- verification/evidence/: + op2r-20261210 / op2r2-20261210 / battleweb-live-20261210（summary/manifest/telemetry/run-state；public.jsonl 32MiB 截断故不入档，以 witness/telemetry 为权威口径）
- 归档脚本: analysis/archive_to_server_r3.py

## FAQ 站点（2026-12-18 新增）
- `FAQ.md` —— 项目 FAQ 正文（站点渲染源，v1.0 三问）：https://rts.shenlu.help/
- `docs/handover/HANDOFF-20261218-FAQ-WEB.md` —— 站点部署与两代模型对比结论交接
- 线上应用目录 `/opt/rts_faq_web/`；systemd `rts-faq-web.service`；nginx `rts.shenlu.help.conf`
