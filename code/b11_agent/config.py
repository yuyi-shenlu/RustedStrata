"""B11 LLM Agent skeleton configuration.

All values are env-var overridable so deployments can tune without editing code.
No credentials are hard-coded; the caller must supply B05_URL / B05_TOKEN
(or DEEPSEEK_API_KEY for the new function-calling LLM pipeline) at runtime.
"""
import os


# ---------------------------------------------------------------------------
# LLM backend selection (legacy)
# ---------------------------------------------------------------------------
# "external_api"  -- OpenAI-compatible HTTP endpoint (default, no GPU needed)
# "local_ollama"  -- Ollama running on localhost:11434
# "" or unset      -- skip LLM entirely; agent degenerates to pure fallback
LLM_BACKEND = os.environ.get("B11_LLM_BACKEND", "")

# External API endpoint (OpenAI chat/completions style)
LLM_API_URL = os.environ.get(
    "B11_LLM_API_URL", "https://api.openai.com/v1/chat/completions"
)

# Bearer key for the external API. Empty string = no external LLM available.
# IMPORTANT: never log this value.
LLM_API_KEY = os.environ.get("B11_LLM_API_KEY", "")

# Ollama default host (only used when LLM_BACKEND == "local_ollama")
OLLAMA_HOST = os.environ.get("B11_OLLAMA_HOST", "127.0.0.1")
OLLAMA_PORT = int(os.environ.get("B11_OLLAMA_PORT", "11434"))

# Model identifier (both backends use this)
LLM_MODEL = os.environ.get("B11_LLM_MODEL", "gpt-4o-mini")


# ---------------------------------------------------------------------------
# DeepSeek function-calling backend (primary for B11 phase 2)
# ---------------------------------------------------------------------------
DEEPSEEK_API_KEY = os.environ.get("DEEPSEEK_API_KEY", "")
DEEPSEEK_MODEL = os.environ.get("DEEPSEEK_MODEL", "deepseek-flash")
DEEPSEEK_BASE_URL = os.environ.get(
    "DEEPSEEK_BASE_URL", "https://api.deepseek.com/v1"
)


# ---------------------------------------------------------------------------
# Wire protocol selection (env-gated; backported from mainline 2026-12-17)
# ---------------------------------------------------------------------------
# "chat_completions" -- POST {base}/chat/completions (legacy default)
# "responses"        -- OpenAI Responses API POST {base}/responses (streaming)
LLM_WIRE = os.environ.get("B11_LLM_WIRE", "chat_completions").lower()
LLM_RESPONSES_EFFORT = os.environ.get("B11_LLM_RESPONSES_EFFORT", "low")
LLM_RESPONSES_STREAM = os.environ.get(
    "B11_LLM_RESPONSES_STREAM", "1").lower() not in ("0", "false", "no")
LLM_TOOL_LOOP_ROUNDS = max(1, int(os.environ.get("B11_LLM_TOOL_LOOP_ROUNDS", "5")))
LLM_MAX_ACTIONS_PER_CYCLE = max(1, int(os.environ.get("B11_LLM_MAX_ACTIONS", "4")))
LLM_CONTINUATION_MODE = os.environ.get("B11_LLM_CONTINUATION_MODE", "two_step").lower()


# ---------------------------------------------------------------------------
# Dual-daemon timing
# ---------------------------------------------------------------------------
# "true" = run two staggered daemons A/B for 1.25s effective decision cadence
# "false" = single daemon (legacy behaviour, interval=LLM_DAEMON_INTERVAL_SEC)
LLM_DUAL_MODE = os.environ.get("B11_LLM_DUAL_MODE", "true").lower() == "true"

# Wall-clock interval between consecutive LLM calls for one daemon (seconds)
LLM_DAEMON_INTERVAL_SEC = float(os.environ.get("B11_LLM_DAEMON_INTERVAL_SEC", "2.5"))

# Stagger offset: daemon B starts N seconds after daemon A.
# Effective decision cadence = LLM_DAEMON_INTERVAL_SEC / 2 when dual-mode on.
LLM_STAGGER_SEC = float(os.environ.get("B11_LLM_STAGGER_SEC", "1.25"))

# T-20261219-002 adaptive daemon cadence (default OFF for rollback safety):
# when enabled, each cycle sleeps up to replan_after_sec (LLM select_skill arg)
# or LLM_IDLE_INTERVAL_SEC in quiet phases, waking early on enemy/HP/reject events.
ADAPTIVE_SLEEP_ENABLED = os.environ.get("B11_LLM_ADAPTIVE_SLEEP", "0").lower() in ("1", "true", "yes")
LLM_IDLE_INTERVAL_SEC = min(max(float(os.environ.get("B11_LLM_IDLE_INTERVAL_SEC", "8")),
                                LLM_DAEMON_INTERVAL_SEC), 30.0)
LLM_ADAPTIVE_MAX_SEC = 30.0
LLM_ADAPTIVE_COMBAT_INTERVAL_SEC = min(max(
    float(os.environ.get("B11_LLM_ADAPTIVE_COMBAT_INTERVAL_SEC", "2.5")),
    LLM_DAEMON_INTERVAL_SEC), 10.0)

# Hard-coded — DeepSeek flash best latency comes with thinking disabled.
LLM_THINKING_DISABLED = True

# User-id used by each daemon so the backend scheduler can isolate them.
LLM_USER_ID_A = os.environ.get("B11_LLM_USER_ID_A", "rw-agent-daemon-A")
LLM_USER_ID_B = os.environ.get("B11_LLM_USER_ID_B", "rw-agent-daemon-B")


# ---------------------------------------------------------------------------
# Legacy timing knobs (kept for backwards compatibility; agent.py phase-2
# uses LLM_DAEMON_INTERVAL_SEC instead)
# ---------------------------------------------------------------------------
LLM_INTERVAL_SEC = int(os.environ.get("B11_LLM_INTERVAL_SEC", "30"))
LLM_MIN_GAP_GAME_MS = int(os.environ.get("B11_LLM_MIN_GAP_MS", "30000"))
LLM_TIMEOUT_SEC = int(os.environ.get("B11_LLM_TIMEOUT", "60"))
STRATEGY_EXPIRE_TICKS = int(os.environ.get("B11_STRATEGY_EXPIRE_TICKS", "300"))
# Automatic Python strategy fallback is disabled by default: battlefield decisions
# belong to the LLM and its Skills. Set B11_AUTO_FALLBACK=1 only for an
# explicitly requested degraded-mode session.
AUTO_FALLBACK_ENABLED = os.environ.get("B11_AUTO_FALLBACK", "0").lower() in ("1", "true", "yes")

# D3 decision shadow log (ARCH-20261216-LLM-SKILL-IMPROVEMENT v1.2.0 §4.2 c):
# default off -> no file created, zero behaviour change. When enabled, agent.py
# appends one JSON line per decision cycle to <out>/decision_shadow.jsonl
# (append-only, exception-isolated, capped at DECISION_SHADOW_MAX_BYTES).
DECISION_SHADOW_ENABLED = os.environ.get("B11_DECISION_SHADOW", "0").lower() in ("1", "true", "yes")
try:
    DECISION_SHADOW_MAX_BYTES = int(os.environ.get("B11_DECISION_SHADOW_MAX_BYTES", "20971520"))
except (TypeError, ValueError):
    DECISION_SHADOW_MAX_BYTES = 20971520

# --- MLP policy prior shadow (T-20261218-004; ARCH-20261217-001 v1.0 revision) ---
# Shadow-only scoring of rule_router candidates from SDK-only observe features.
# "off" (default) = no inference, no extra shadow field, zero behaviour change.
# "shadow" = score candidates, append `mlp_prior` to decision_shadow records only.
# "tiebreak" = not implemented -> explicit skipped/tiebreak_not_implemented block.
# "drive" = MLP prior picks the skill; LLM is demoted to executor inside
#   that skill's tool scope (controlled experiment mode; requires shadow ON).
# Double-gated: inference happens only when B11_DECISION_SHADOW is also on.
POLICY_PRIOR_MODE = os.environ.get("B11_POLICY_PRIOR_MODE", "off").strip().lower()
if POLICY_PRIOR_MODE not in ("off", "shadow", "tiebreak", "drive"):
    POLICY_PRIOR_MODE = "off"
# Weights dir (model + adapter_spec.json + SHA256SUMS); relative to branch root
# (b11_agent lives at <branch>/code/b11_agent, weights at <branch>/policy_prior_weights).
POLICY_PRIOR_WEIGHTS_DIR = os.environ.get(
    "B11_POLICY_PRIOR_WEIGHTS_DIR",
    os.path.normpath(os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "..", "..", "policy_prior_weights")),
)

# --- B11 context mode (DESIGN-20261218-B11-CTX-CACHE) ---
# "history" (default): static prefix (DeepSeek prefix-cache hit) + dynamic
#   battlefield tail + last-cycle receipts (cross-daemon dedup visibility).
# "legacy": previous stateless single-shot behavior (rollback path, byte-
#   equivalent with the pre-change behavior).
CTX_MODE = os.environ.get("B11_CTX_MODE", "history").lower()
CTX_RECEIPT_MAX = int(os.environ.get("B11_CTX_RECEIPT_MAX", "10"))
# Static version tag embedded in the system prefix (audit: distinguish
# intentional doc upgrade vs cache eviction).
CTX_PREFIX_VERSION = os.environ.get("B11_CTX_PREFIX_SHA", "ctx-v1")

# --- B11 receipt v2 (ARCH-20261218-003-RECEIPT-V2) ---
# "semantic" (default): sig + real HTTP status + group xN + short reason;
# "legacy": pre-change renderer (byte-equivalent rollback); "off": no block.
RECEIPT_MODE = os.environ.get("B11_RECEIPT_MODE", "semantic").strip().lower()
if RECEIPT_MODE not in ("semantic", "legacy", "off"):
    RECEIPT_MODE = "semantic"
# Total character cap of the rendered receipt block (<=0 = unlimited).
try:
    RECEIPT_MAX_CHARS = int(os.environ.get("B11_RECEIPT_MAX_CHARS", "1600"))
except (TypeError, ValueError):
    RECEIPT_MAX_CHARS = 1600
# Only receipts with (now - ts) <= RECEIPT_TTL_SEC are rendered (<=0 = no filter).
try:
    RECEIPT_TTL_SEC = float(os.environ.get("B11_RECEIPT_TTL_SEC", "90"))
except (TypeError, ValueError):
    RECEIPT_TTL_SEC = 90.0

# Idle mode: connect + write ready only; no LLM daemons, no fallback.
# Used when an external controller (practice session) drives the SDK API directly.
IDLE_MODE = os.environ.get("B11_IDLE", "") == "1"
# Active LLM intent lifetime (wall-clock seconds) for the fingerprint bucket
# (dedup/evidence observation window).
# D-USER-20261211-SKILLUNBLOCK：本键不再参与 fallback 接管判定——fallback STOP
# 只看 LLM 后端存活（LLM_ALIVE_WALL_SEC），不再看 intent 过期。
INTENT_TTL_WALL_SEC = float(os.environ.get("B11_INTENT_TTL_WALL_SEC", "30"))

# D-USER-20261211-SKILLUNBLOCK：fallback STOP 最低保障触发判据（非决策——
# 判定"LLM 后端死亡/不可用"）。任一 daemon 最近一次成功 LLM 调用距今超过该
# 秒数（且已过开局宽限）→ 后端视为不可用，.py 才允许发兜底 STOP；LLM intent
# 存活期内绝不发 STOP（是否停/停谁的决策在 skills/）。
LLM_ALIVE_WALL_SEC = float(os.environ.get("B11_LLM_ALIVE_WALL_SEC", "90"))

# ---------------------------------------------------------------------------
# Intent queue limits (ARCH-20261208-002 v1.0.2 §5 / §10 W1)
# ---------------------------------------------------------------------------
# Max envelopes queued per actor in pending_intents before the oldest is
# dropped (deque overflow guard). 0 = unlimited.
PENDING_QUEUE_MAX_PER_ACTOR = int(os.environ.get("B11_PENDING_QUEUE_MAX_PER_ACTOR", "8"))
# Max envelopes in the deferred list before the oldest is dropped. 0 = unlimited.
DEFERRED_QUEUE_MAX = int(os.environ.get("B11_DEFERRED_QUEUE_MAX", "64"))


# ---------------------------------------------------------------------------
# Skill decision layer (ARCH-20261209-003 v1.0.1 §10/§11 W1-W2)
# ---------------------------------------------------------------------------
# Single rollback switch: False = exact W7-terminal behaviour path (code
# coexistence per §13; verified by offline equivalence assertions in W3).
SKILL_LAYER_ENABLED = os.environ.get("B11_SKILL_LAYER_ENABLED", "true").lower() == "true"

# Read-only skill resource directory (project rule §6 approved 2026-12-09).
SKILLS_DIR = os.environ.get(
    "B11_SKILLS_DIR",
    os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "skills")),
)

# Game mode for profiles/duel.md vs profiles/melee.md parameter overrides.
GAME_MODE = os.environ.get("B11_GAME_MODE", "duel").lower()

# Route ladder thresholds — MIGRATED (ARCH-20261211-001 v1.1.0 §2 M-18/§3-5,
# RC-M1 方案 A + R3 人类裁决 2026-12-11)：15 路由阈值 + 4 经济层参数的唯一权威
# 出处 = skills/profiles/defaults.md（→ profiles/<mode>.md 两层覆盖）。本文件不再
# 持有策略数值类引导缺省（fail-visible：缺键 audit profile_load_failed + 消费点
# 该周期不出候选，绝不静默用旧值）。produce 豁免 5 协议参数兜底保留（见下节，
# RC-m3③/R3 方案 A：协议参数类 fail-closed 组成）。

# §7.3 fallback circuit breaker: N consecutive zero-candidate cycles.
FALLBACK_STRIKE_LIMIT = int(os.environ.get("B11_FALLBACK_STRIKE_LIMIT", "8"))
# §13 skill-oscillation hysteresis: keep the current skill >=N cycles
# unless a P0-P2 (score>=80) candidate appears.
SKILL_HOLD_CYCLES = int(os.environ.get("B11_SKILL_HOLD_CYCLES", "3"))

# --- §13 hysteresis hardening (AUDIT-20261221-001 P0-2 / H2) --------------
# Latch minimum dwell before a switch is allowed; a score>=80 challenger may
# preempt only after SKILL_LATCH_PREEMPT_MIN_CYCLES consecutive cycles in the
# current skill and once dwell elapsed or the score gap exceeds the margin.
SKILL_LATCH_MIN_HOLD_SEC = float(os.environ.get("B11_SKILL_LATCH_MIN_HOLD_SEC", "3.0"))
SKILL_LATCH_PREEMPT_MIN_CYCLES = int(os.environ.get("B11_SKILL_LATCH_PREEMPT_MIN_CYCLES", "2"))
SKILL_LATCH_SWITCH_MARGIN = float(os.environ.get("B11_SKILL_LATCH_SWITCH_MARGIN", "10"))
# Dual-threshold exit radii: entry thresholds stay in skills/profiles/defaults.md
# (DEFENSE_RADIUS=300 / ENGAGE_RANGE=700); exit radii are derived proportionally.
ROUTE_DEFENSE_EXIT_RADIUS = float(os.environ.get("B11_ROUTE_DEFENSE_EXIT_RADIUS", "380"))
ROUTE_ENGAGE_EXIT_RANGE = float(os.environ.get("B11_ROUTE_ENGAGE_EXIT_RANGE", "820"))
# H3 (P1-1): per-daemon ledger buckets for decision state.
DAEMON_LEDGER_BUCKETS = os.environ.get("B11_DAEMON_LEDGER_BUCKETS", "1").lower() not in ("0", "false", "no")
# Game-length reference for routing progress (W7 baseline 600.2s @374.9fps).
TOTAL_FRAMES = float(os.environ.get("B11_TOTAL_FRAMES", "225000"))
# TASK-20261221-006 B2: opening horizon used for routing `progress` when
# /v1/map carries no totalFrames (2026-12-21: map response has none, so the
# old 225000-frame (3750s) fallback pinned progress≈0 in multi-minute games).
OPENING_HORIZON_SEC = float(os.environ.get("B11_OPENING_HORIZON_SEC", "600"))
# TASK-20261221-006 A3: re-check envelopes against the current frame's
# observe/menus right before submit (stale actor/menu → local skip, no HTTP).
# patch21（2026-12-21）：拆规则层——默认不再本地丢弃 stale envelope（无效命令由 SDK 404/400 回执反馈 LLM）；
# 如需旧行为可显式 B11_PRE_SUBMIT_REVALIDATE=1。
PRE_SUBMIT_REVALIDATE_ENABLED = os.environ.get(
    "B11_PRE_SUBMIT_REVALIDATE", "0").lower() not in ("0", "false", "no")


# ---------------------------------------------------------------------------
# OP2 production-retry fix (ARCH-20261210-002 v1.2.1 §4.1)
# D-USER-20261211-SKILLUNBLOCK（2026-12-11 人工指令）：produce 豁免 gate 已随
# D-USER-20261210-GATES-OPEN 失效（dedup 全放行），本节 5 个豁免参数连同
# strategy 侧 gate 函数一并删除——produce 重试节奏规则在
# skills/40_production/produce_retry.md。
# ---------------------------------------------------------------------------
# Deprecated compatibility knob. Skill scopes are guidance only and no longer
# gate supported action calls; this value is retained for old self-check/config
# callers but has no effect on dispatch.
SCOPE_BYPASS = os.environ.get("B11_SCOPE_BYPASS", "0")
# "1" = daemon A(economy)/B(military) role split. T-20261218-005
# (ARCH-20261218-005-ROLE-SPLIT v1.2.1): takes effect only when CTX_MODE ==
# "history" AND SKILL_LAYER_ENABLED AND the role handbook exists (see
# agent._role_resolution). Default "0" keeps the old behaviour byte-identical;
# illegal values normalize to "0".
ROLE_SPLIT = os.environ.get("B11_ROLE_SPLIT", "0")
if ROLE_SPLIT not in ("0", "1"):
    ROLE_SPLIT = "0"
# Role handbooks live next to skills/ (outside the frozen skills tree).
ROLES_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "roles")

# D-USER-20261211-SKILLUNBLOCK：原 produce 豁免 5 参数键（idle 帧基准/双闸限频
# wall+frame/局级上限/队列深）删除（gate 已不存在，参数零消费）。

# V7 audit truncation (ARCH §4.6-④): context_preview cap; system_prompt is
# never written in full (length only).
AUDIT_CONTEXT_PREVIEW_CHARS = int(os.environ.get("B11_AUDIT_CONTEXT_PREVIEW_CHARS", "1500"))


# ---------------------------------------------------------------------------
# Economy-layer tuning (ARCH-20261210-003 §4.2; defaults = one-game validation)
# ---------------------------------------------------------------------------
# Economy board master switch (§4.1-② info plane + §4.1-① P6 expand-ready
# branch gating per REV F-REV-3): False = board not rendered AND routing
# reverts to the legacy 58 weighting (single-switch rollback, .preecon-like).
ECON_BOARD_ENABLED = os.environ.get("B11_ECON_BOARD_ENABLED", "true").lower() == "true"
# Income-rate differential window in game frames (30s @374.9fps = 11250).
ECON_BOARD_INCOME_WINDOW_FRAMES = float(
    os.environ.get("B11_ECON_BOARD_INCOME_WINDOW_FRAMES", "11250"))
# D-USER-20261211-SKILLUNBLOCK：原 gate 队列深豁免参数（§4.1-④）随 gate 删除。
# ── v1.1.0 新增四项（ARCH-20261210-003 v1.1.0 §4.2/§4.2.1；全部 env 可覆盖）──
# 烂尾判定（§4.4-②）：建筑 complete 进度差分停滞 > N 帧 → stalled_builds。
# 定标：esports A17"到点后 3000 帧无新建筑"判据 [V] 迁移（迁移用法 L0 先验）。
UNFINISHED_STALL_FRAMES = float(
    os.environ.get("B11_UNFINISHED_STALL_FRAMES", "3000"))
# 空矿敌情剔除半径 px（§4.6-①）：op2r3 实测 builder 死亡距最近敌 70~202px（11/11 阵亡）
# 上限 202 + 余量 → 250；esports E11"敌 400px 内不派 builder" [V] 为上限参照（收紧避免
# 全图过度剔除）。
SPOT_ENEMY_EXCLUSION_PX = float(
    os.environ.get("B11_SPOT_ENEMY_EXCLUSION_PX", "250"))
# builder 折损矿点软排除 TTL（§4.6-②）：登记后排除 N 帧自动解禁重评（≈80s @374.9fps，
# 与 H15"404 冷却 11250 帧"同量级"足够长但可重评"档；防唯一矿永久拉黑 B37 死局）。L0 先验。
SPOT_LOSS_EXCLUDE_FRAMES = float(
    os.environ.get("B11_SPOT_LOSS_EXCLUDE_FRAMES", "30000"))
# B15 build 等待上限（§4.8-③）：pending build 无进展 > N 帧 → 板建议行切"不再傻等——
# 考虑改道/重建"。定标：op2r3 builder 89 自 103,200 永久 busy 呆等 >10 万帧 [P]；
# 6000 帧（≈16s）覆盖正常 build 到位+开工。与 EFFECT_WINDOW_FRAMES=3000 的关系（REQ-2
# 钉死）：3000 = 单次 build 受理的效果结算窗（no_effect → 黑名单）；6000 = 板建议行
# 切换阈值（数据源 = ledger["build_wait_since"] 最老条目年龄，不随效果结算清零）。
BUILD_WAIT_MAX_FRAMES = float(
    os.environ.get("B11_BUILD_WAIT_MAX_FRAMES", "6000"))


# ── 经济出口层（ARCH-20261210-005 v1.0.0 §6；仅 2 协议键）──
# 子开关（单开关回滚）：False = 出口事实行整块不渲染 AND P7 matcher 扩展关闭
# （30_tech_upgrade 候选回退旧口径 "upgrade in actionId" + busy 跳过），其余行为不变。
# 注意：E2/E4 出口阈值语义（affordable 即升 / 贵价族≥800 档）按红线 2
# D-USER-20261210-SKILL-ONLY v2 全部写在 skills/ 的 skill 文本内——本文件
# 不含任何出口阈值常量（v0.9.0-draft 提出的两个出口阈值渲染门常量已在定稿
# 删除，ARCH-20261210-005 §0.3 迁移对照）。
ECON_OUTLET_ENABLED = os.environ.get("B11_ECON_OUTLET_ENABLED", "true").lower() == "true"
# 板预算约束（非决策）：出口事实行渲染行数上限（溢出按 ARCH §4.3-③ 口径裁剪）。
ECON_OUTLET_MAX_FACT_LINES = int(
    os.environ.get("B11_ECON_OUTLET_MAX_FACT_LINES", "3"))

# ---------------------------------------------------------------------------
# SDK client path
# ---------------------------------------------------------------------------
AGENT_SDK_PATH = os.environ.get(
    "AGENT_SDK_PATH",
    os.path.normpath(
        os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "agent-sdk")
    ),
)


# ---------------------------------------------------------------------------
# Derived helpers
# ---------------------------------------------------------------------------

def llm_enabled() -> bool:
    """True when a usable backend configuration is present.

    Priority: DeepSeek function-calling backend (DEEPSEEK_API_KEY +
    DEEPSEEK_BASE_URL) first, then the legacy LLM_BACKEND chain.
    """
    # Primary: DeepSeek function-calling
    if DEEPSEEK_API_KEY and DEEPSEEK_BASE_URL:
        return True

    # Legacy chain
    if not LLM_BACKEND:
        return False
    if LLM_BACKEND == "external_api":
        return bool(LLM_API_KEY and LLM_API_URL)
    if LLM_BACKEND == "local_ollama":
        return True
    return False


def describe() -> dict:
    """Safe summary (no secrets) for audit / debug."""
    summary = {
        # Primary DeepSeek backend
        "deepseek_api_key_set": bool(DEEPSEEK_API_KEY),
        "deepseek_base_url_set": bool(DEEPSEEK_BASE_URL),
        "deepseek_base_url": DEEPSEEK_BASE_URL,
        "deepseek_model": DEEPSEEK_MODEL,
        "thinking_disabled": LLM_THINKING_DISABLED,
        "dual_mode": LLM_DUAL_MODE,
        "daemon_interval_sec": LLM_DAEMON_INTERVAL_SEC,
        "stagger_sec": LLM_STAGGER_SEC,
        "user_id_a": LLM_USER_ID_A,
        "user_id_b": LLM_USER_ID_B,
        # Legacy (kept for diagnostics)
        "llm_backend": LLM_BACKEND or "<disabled>",
        "llm_api_url_set": bool(LLM_API_URL),
        "llm_api_key_set": bool(LLM_API_KEY),
        "llm_model": LLM_MODEL,
        "ollama_host_port": f"{OLLAMA_HOST}:{OLLAMA_PORT}",
        "llm_interval_sec": LLM_INTERVAL_SEC,
        "llm_timeout_sec": LLM_TIMEOUT_SEC,
        "auto_fallback_enabled": AUTO_FALLBACK_ENABLED,
        "sdk_path": AGENT_SDK_PATH,
    }
    # Skill-layer diagnostics (ARCH-20261209-003) — gated so the rollback
    # path (SKILL_LAYER_ENABLED=False) keeps byte-identical describe() output.
    if SKILL_LAYER_ENABLED:
        summary["skill_layer_enabled"] = SKILL_LAYER_ENABLED
        summary["skills_dir"] = SKILLS_DIR
        summary["game_mode"] = GAME_MODE
        # Economy-layer diagnostics (ARCH-20261210-003 §4.2) — same gate so
        # the SKILL_LAYER_ENABLED=False rollback path stays byte-identical.
        summary["econ_board_enabled"] = ECON_BOARD_ENABLED
        summary["econ_board_income_window_frames"] = ECON_BOARD_INCOME_WINDOW_FRAMES
        # v1.1.0 四键诊断（ARCH-20261210-003 v1.1.0 §4.2，同一门控）
        summary["unfinished_stall_frames"] = UNFINISHED_STALL_FRAMES
        summary["spot_enemy_exclusion_px"] = SPOT_ENEMY_EXCLUSION_PX
        summary["spot_loss_exclude_frames"] = SPOT_LOSS_EXCLUDE_FRAMES
        summary["build_wait_max_frames"] = BUILD_WAIT_MAX_FRAMES
        # 经济出口层诊断（ARCH-20261210-005 §6，同一门控）
        summary["econ_outlet_enabled"] = ECON_OUTLET_ENABLED
        summary["econ_outlet_max_fact_lines"] = ECON_OUTLET_MAX_FACT_LINES
    return summary
