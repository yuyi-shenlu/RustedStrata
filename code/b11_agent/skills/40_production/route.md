# route.md — 路由声明数据（引擎逐行解析 KEY: value；零执行代码）
# 批准链路：T-20261209-003 + ARCH-20261211-001 v1.1.0 §2 M-07/§3-2/§3-3
# P6 语义：idle_factories 为空时 idle CC 顶替出候选（{produce_body}=factory|CC顶替）；
# B05 让位分支（expand_ready ∧ credits>FSL → 维持基础分 45 不加权，让位 20_expansion）
# 受 ECON_BOARD_ENABLED 门控（F-REV-3，单开关回滚到 58 加权）——门语义在 expand_ready atom 供给侧。
skill_id: 40_production
always_available: true
trigger: (idle_factories_n>0 OR idle_cc_trainable) AND credits>PRODUCE_MIN
score_rule: expand_ready AND credits>FORCE_SPEND_LIMIT -> 45
score_rule: credits>FORCE_SPEND_LIMIT -> 58
score: 45
reason: {produce_body} idle 且 credits={credits}>PRODUCE_MIN
reason_alt:1: {produce_body} idle 且 credits={credits}>PRODUCE_MIN >强制消费上限但扩张前置齐备(空矿/idle_builder/工厂<2)→不加权让位 20_expansion(B05/B10/B15)
reason_alt:2: {produce_body} idle 且 credits={credits}>PRODUCE_MIN >强制消费上限→加权(囤钱解药)
