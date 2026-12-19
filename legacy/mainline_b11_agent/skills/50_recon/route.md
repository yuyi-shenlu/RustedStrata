# route.md — 路由声明数据（引擎逐行解析 KEY: value；零执行代码）
# 批准链路：T-20261209-003 + ARCH-20261211-001 v1.1.0 §2 M-09/§3-2/§3-3
# atom 口径：no_enemy_visible = 无可见敌持续>RECON_GAP_FRAMES（M-09 决策内容含时长，
# gap 由引擎 ledger fold 维护）；no_recon_alive = 战斗单位≥1 且无 scout/fighter/spyDrone 在场。
skill_id: 50_recon
always_available: false
trigger: no_enemy_visible AND no_recon_alive
score: 30
reason: 无视野敌{no_enemy_frames}帧>RECON_GAP 且无侦察单位
