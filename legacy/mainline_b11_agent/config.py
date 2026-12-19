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
# NOTE (2026-12-15): these three env vars are the *generic* OpenAI-compatible
# function-calling channel of B11 — the names are historical. Any gateway that
# speaks the OpenAI chat/completions or the Responses wire API can drive B11
# by pointing DEEPSEEK_BASE_URL / DEEPSEEK_API_KEY / DEEPSEEK_MODEL at it.
# The wire protocol is selected by B11_LLM_WIRE below.
DEEPSEEK_API_KEY = os.environ.get("DEEPSEEK_API_KEY", "")
DEEPSEEK_MODEL = os.environ.get("DEEPSEEK_MODEL", "deepseek-flash")
DEEPSEEK_BASE_URL = os.environ.get(
    "DEEPSEEK_BASE_URL", "https://api.deepseek.com/v1"
)


# ---------------------------------------------------------------------------
# Wire protocol selection (env-gated; default preserves legacy behaviour)
# ---------------------------------------------------------------------------
# "chat_completions" -- classic OpenAI chat/completions: POST {base}/chat/completions
#                      with {model, messages, tools, tool_choice:"auto"}; the
#                      reply carries choices[0].message.tool_calls[].
# "responses"        -- OpenAI Responses API: POST {base}/responses with
#                      {model, instructions, input, tools(flat), tool_choice};
#                      reply carries output[] items of type "function_call".
#                      Some gateways (e.g. Codex-oriented relays) expose ONLY
#                      this wire and may additionally require stream=true.
LLM_WIRE = os.environ.get("B11_LLM_WIRE", "chat_completions").lower()

# Responses API reasoning effort ("low" / "medium" / "high"). Empty string omits
# the field entirely. "low" keeps the reasoning-model overhead (and latency) small.
LLM_RESPONSES_EFFORT = os.environ.get("B11_LLM_RESPONSES_EFFORT", "low")

# Responses API transport: "1" = SSE stream (some gateways reject non-streaming),
# "0" = single JSON response.
LLM_RESPONSES_STREAM = os.environ.get(
    "B11_LLM_RESPONSES_STREAM", "1").lower() not in ("0", "false", "no")

# Responses API tool-call continuation rounds (responses wire only).
#
# The relay's Codex-style models (gpt-6.1-sol / gpt-6.x-astra) answer a
# Responses request with AT MOST ONE tool call per response: they emit
# `select_skill` first (the system prompt asks for it first) and then stop,
# waiting for the tool result.  One game cycle needs the skill choice AND the
# action calls together, so the transport continues the conversation in-process:
# the function_call is fed back together with a function_call_output
# acknowledgement and the model continues with the action.
#
# "1" = single request (legacy behaviour).  "5" = up to five requests per
# cycle; the loop stops as soon as the model repeats itself, returns no call,
# or the per-cycle action budget (LLM_MAX_ACTIONS_PER_CYCLE) is reached.
# An action call no longer ends the loop — a cycle may need several calls
# (train + build factory + upgrade) and the relay answers one call per round.
LLM_TOOL_LOOP_ROUNDS = max(1, int(os.environ.get("B11_LLM_TOOL_LOOP_ROUNDS", "5")))

# Maximum action calls (select_skill/note/query/expand excluded) accepted per
# decision cycle.  Bounds the damage of a model that keeps emitting calls and
# keeps the wall-clock cost of one cycle bounded.
LLM_MAX_ACTIONS_PER_CYCLE = max(1, int(os.environ.get("B11_LLM_MAX_ACTIONS", "4")))

# Tool-call continuation strategy (responses wire only).
#
# "two_step" (default) — one game cycle is served in TWO requests:
#   round 1  the normal request (tool list CONTAINS select_skill) picks the
#            skill — the Codex-style relay spends its single call slot on it
#            (measured: 1 call, 6/6 samples);
#   round 2  a request whose tool list does NOT contain select_skill asks for
#            SEVERAL distinct action calls at once — such a "fresh" request
#            is allowed multiple calls (measured: 3 calls, 6/6 samples), while
#            a request replaying function_call_output history is a
#            continuation and yields exactly one call (measured: 1, 4/4).
#   The already-produced actions are handed back as plain text so the request
#   stays fresh and the model can avoid repeating itself.
#   Pure transport-layer change — the strategic content of every action still
#   comes from the Skills.
# "serial" — the classic continuation: one request per round, each fed back
#   with a function_call_output acknowledgement (slower; kept for rollback).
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
# Game-length reference for routing progress (W7 baseline 600.2s @374.9fps).
TOTAL_FRAMES = float(os.environ.get("B11_TOTAL_FRAMES", "225000"))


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
# "1" = daemon A(economy)/B(military) role split (drift behaviour; the three
# defects documented in ARCH §4.6-③ must be cleared before use).
ROLE_SPLIT = os.environ.get("B11_ROLE_SPLIT", "0")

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
        "llm_wire": LLM_WIRE,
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
