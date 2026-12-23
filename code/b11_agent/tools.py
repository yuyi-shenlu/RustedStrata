"""OpenAI-compatible function-call tool definitions for B11 LLM Agent.

Each entry follows the OpenAI Chat Completions tool spec:
    {"type": "function", "function": {...}}

The LLM (DeepSeek flash, thinking disabled) picks tools from this list and
returns structured `tool_calls` entries we pass directly to llm_client.py.
strategy.py consumes them via translate_tool_call() and emits SDK intents.

14 tools total — move/attack_move/attack_unit/stop/set_attack_mode/patrol/guard
for combat and manoeuvre, repair for support, build/train/upgrade for
production, expand/note/query for meta-thinking.

ARCH-20261208-002 v1.0.2 §5/§10 W3:
  - added repair / upgrade / patrol / guard
  - removed rally (setRally is structurally unreachable in SDK 0.2.0 —
    /v1/actions always 400s it; see T-20261208-001 A11–A15)
  - patrol / guard are APPROXIMATIONS degraded to attack_move legs
    (see strategy.py + prompt.py)
"""
from __future__ import annotations


# ---------------------------------------------------------------------------
# Helpers — build the OpenAI tool spec tuple concisely
# ---------------------------------------------------------------------------

def _tool(name: str, description: str, properties: dict, required: list | None = None) -> dict:
    """Return one OpenAI function-call tool entry."""
    fn = {
        "name": name,
        "description": description,
        "parameters": {
            "type": "object",
            "properties": properties,
        },
    }
    if required:
        fn["parameters"]["required"] = required
    else:
        fn["parameters"]["required"] = []
    fn["parameters"]["additionalProperties"] = False
    return {"type": "function", "function": fn}


def _point_schema() -> dict:
    """Schema fragment for a single {x, y} coordinate."""
    return {
        "type": "object",
        "description": "World coordinates in pixels. Use integers or at most two decimal places.",
        "properties": {
            "x": {"type": "number", "description": "X coordinate"},
            "y": {"type": "number", "description": "Y coordinate"},
        },
        "required": ["x", "y"],
        "additionalProperties": False,
    }


# ---------------------------------------------------------------------------
# Tool builder functions
# ---------------------------------------------------------------------------

def move_tool(description: str) -> dict:
    """Move units to a target point (kind='move' on /v1/commands)."""
    return _tool(
        "move",
        description,
        properties={
            "subjects": {
                "type": "array",
                "items": {"type": "string"},
                "description": "List of unit IDs to move (strings, e.g. ['315','316']).",
            },
            "point": _point_schema(),
        },
        required=["subjects", "point"],
    )


def attack_move_tool(description: str) -> dict:
    """Attack-move units to a target point (kind='attack_move' on /v1/commands)."""
    return _tool(
        "attack_move",
        description,
        properties={
            "subjects": {
                "type": "array",
                "items": {"type": "string"},
                "description": "List of unit IDs to attack-move.",
            },
            "point": _point_schema(),
        },
        required=["subjects", "point"],
    )


def attack_unit_tool(description: str) -> dict:
    """Attack a specific visible enemy unit (kind='attack' on /v1/commands)."""
    return _tool(
        "attack_unit",
        description,
        properties={
            "subjects": {
                "type": "array",
                "items": {"type": "string"},
                "description": "List of our unit IDs to attack with.",
            },
            "target_id": {
                "type": "string",
                "description": "The enemy unit ID to attack (must be visible).",
            },
        },
        required=["subjects", "target_id"],
    )


def stop_tool(description: str) -> dict:
    """Stop units at their current position, hold ground (kind='stop')."""
    return _tool(
        "stop",
        description,
        properties={
            "subjects": {
                "type": "array",
                "items": {"type": "string"},
                "description": "List of unit IDs to stop.",
            },
        },
        required=["subjects"],
    )


def set_attack_mode_tool(description: str) -> dict:
    """Switch units' native attack stance (kind='set_attack_mode' + hidden `stance`)."""
    return _tool(
        "set_attack_mode",
        description,
        properties={
            "subjects": {
                "type": "array",
                "items": {"type": "string"},
                "description": "List of unit IDs whose stance to change.",
            },
            "stance": {
                "type": "string",
                "enum": ["aggressive", "defensive", "hold"],
                "description": "aggressive = chase and engage; defensive = engage only nearby; hold = hold position.",
            },
        },
        required=["subjects", "stance"],
    )


def build_tool(description: str) -> dict:
    """Build a structure at a location using a specific builder.

    The `action` parameter is an SDK menu actionId string (e.g. "b_extractorT1",
    "b_landFactory") — ONLY actionIds present in the builder's current actions
    menu are valid.  x/y are REQUIRED: the API cannot place a building without
    a concrete point (the `commands` route needs kind=build + buildType + point).
    """
    return _tool(
        "build",
        description,
        properties={
            "action": {
                "type": "string",
                "description": "actionId from the builder's current actions menu (e.g. 'b_extractorT1', 'b_landFactory'). Must be exactly one of the listed menu actionIds.",
            },
            "builder": {
                "type": "string",
                "description": "The builder unit ID that will construct (e.g. '315').",
            },
            "x": {
                "type": "number",
                "description": "Required: X coordinate of the build spot.",
            },
            "y": {
                "type": "number",
                "description": "Required: Y coordinate of the build spot.",
            },
        },
        required=["action", "builder", "x", "y"],
    )


def train_tool(description: str) -> dict:
    """Queue a unit type in a factory (route='actions', displayType='queueUnit').

    `action` must be an actionId from the factory's current menu (e.g.
    'u_builder', 'u_c_tank', 'u_ship').  Only actionIds currently visible,
    locked=false, available=true in the menu will succeed.
    """
    return _tool(
        "train",
        description,
        properties={
            "action": {
                "type": "string",
                "description": "actionId from the factory's current actions menu (e.g. 'u_builder', 'u_c_tank').",
            },
            "factory": {
                "type": "string",
                "description": "The factory unit ID that will produce (e.g. '402').",
            },
            "cancel": {
                "type": "boolean",
                "description": "Optional (default false). Set true to request cancelling the queued/current order identified by action at this factory. Passed through as the SDK action cancel field; engine playerCancel policy and receipt decide whether cancellation is allowed.",
            },
        },
        required=["action", "factory"],
    )


def repair_tool(description: str) -> dict:
    """Repair a damaged friendly unit/building (kind='repair' on /v1/commands)."""
    return _tool(
        "repair",
        description,
        properties={
            "subjects": {
                "type": "array",
                "items": {"type": "string"},
                "description": "List of builder unit IDs that will do the repairing.",
            },
            "target_id": {
                "type": "string",
                "description": "The damaged friendly unit/building ID to repair (must be owned).",
            },
        },
        required=["subjects", "target_id"],
    )


def upgrade_tool(description: str) -> dict:
    """Queue a tech upgrade on a factory/extractor/turret (route='actions').

    `action` must be an upgrade actionId from the actor's current menu
    (e.g. 'upgradeT2').  Only actionIds currently visible, locked=false,
    available=true will be accepted.
    """
    return _tool(
        "upgrade",
        description,
        properties={
            "action": {
                "type": "string",
                "description": "Upgrade actionId from the actor's current menu (e.g. 'upgradeT2').",
            },
            "actor": {
                "type": "string",
                "description": "The factory/extractor/turret unit ID that will upgrade.",
            },
            "cancel": {
                "type": "boolean",
                "description": "Optional (default false). Set true to request cancelling the queued/current upgrade identified by action at this actor. Passed through as the SDK action cancel field; engine playerCancel policy and receipt decide whether cancellation is allowed.",
            },
        },
        required=["action", "actor"],
    )


def patrol_tool(description: str) -> dict:
    """Patrol units between their current position and a point (APPROXIMATION).

    Native patrol is NOT reachable in SDK 0.2.0.  This is degraded by
    strategy.py into two attack_move legs (out to `point` with queuePolicy
    replace, then back to the subject's current position with queuePolicy
    append).  The unit will fight enemies encountered along the way
    (attack_move behaviour) — it is not a silent loop like native patrol.
    """
    return _tool(
        "patrol",
        description,
        properties={
            "subjects": {
                "type": "array",
                "items": {"type": "string"},
                "description": "List of unit IDs to patrol.",
            },
            "point": _point_schema(),
            "loops": {
                "type": "integer",
                "minimum": 1,
                "maximum": 3,
                "description": "How many out-and-back rounds to queue (default 1).",
            },
        },
        required=["subjects", "point"],
    )


def guard_tool(description: str) -> dict:
    """Guard a position (APPROXIMATION): move there, then hold defensively.

    Native guard is NOT reachable in SDK 0.2.0.  Degraded by strategy.py into
    attack_move to `point` (queuePolicy append) + set_attack_mode defensive,
    so the unit engages only nearby threats and holds its ground.
    """
    return _tool(
        "guard",
        description,
        properties={
            "subjects": {
                "type": "array",
                "items": {"type": "string"},
                "description": "List of mobile combat unit IDs to guard with.",
            },
            "point": _point_schema(),
        },
        required=["subjects", "point"],
    )


def expand_tool(description: str) -> dict:
    """Record a macro-expansion plan (does NOT emit SDK commands — recorded only).

    The executor will read this and decide which builders/factories to dispatch.
    """
    return _tool(
        "expand",
        description,
        properties={
            "target": {
                "type": "string",
                "enum": ["extractors", "factories", "turrets", "tech"],
                "description": "What to expand into.",
            },
            "count": {
                "type": "integer",
                "minimum": 1,
                "description": "How many units/buildings of that category to aim for.",
            },
            "priority": {
                "type": "string",
                "enum": ["low", "normal", "high"],
                "description": "Priority tier for this expansion goal.",
            },
        },
        required=["target", "count"],
    )


def note_tool(description: str) -> dict:
    """Record a strategic observation or decision for future reference.

    NOT translated to SDK commands — stored in agent memory only.
    """
    return _tool(
        "note",
        description,
        properties={
            "text": {
                "type": "string",
                "description": "Free-form note content.",
            },
            "tag": {
                "type": "string",
                "description": "Optional short tag (e.g. 'intel', 'economy', 'attack-plan').",
            },
        },
        required=["text"],
    )


def query_tool(description: str) -> dict:
    """Query reference knowledge (unit roster, building costs, pricing, guide).

    NOT translated to SDK commands — the executor will inject the answer into
    the next context build.  Use this when you need a fact you don't have.
    """
    return _tool(
        "query",
        description,
        properties={
            "target": {
                "type": "string",
                "enum": ["unit", "building", "price", "guide", "roster"],
                "description": "Category of knowledge to look up.",
            },
            "detail": {
                "type": "string",
                "description": "Specific item you need (e.g. 'tank build cost', 'how to expand extractors').",
            },
        },
        required=["target"],
    )


# ---------------------------------------------------------------------------
# Public TOOLS list (exactly 14, in combat→production→macro order)
# ---------------------------------------------------------------------------

TOOLS: list[dict] = [
    # Combat / manoeuvre
    move_tool("Move units to a target point"),
    attack_move_tool("Attack-move units to a target point"),
    attack_unit_tool("Attack a specific visible enemy unit"),
    stop_tool("Stop at current position, hold ground"),
    set_attack_mode_tool("Switch units' attack stance (aggressive/defensive/hold)"),
    patrol_tool("Patrol between current position and a point (approximation: two attack_move legs)"),
    guard_tool("Guard a position (approximation: attack_move there + defensive stance)"),

    # Support / production
    repair_tool("Repair a damaged friendly unit or building with builders"),
    build_tool("Build a structure at a location with a specific builder"),
    train_tool("Queue a unit type in a factory"),
    upgrade_tool("Queue a tech upgrade on a factory/extractor/turret"),

    # Macro / meta
    expand_tool("Expand economic targets (extractors count)"),
    note_tool("Record a strategic observation or decision"),
    query_tool("Query reference knowledge guide/roster/unit/building/prices"),
]


# ---------------------------------------------------------------------------
# Skill decision layer (ARCH-20261209-003 v1.0.1 §10/§11 W3)
# ---------------------------------------------------------------------------

SKILL_IDS = (
    "10_opening_economy", "20_expansion", "30_tech_upgrade", "40_production",
    "50_recon", "60_defense", "70_combat_attack", "75_raid", "80_logistics",
    "90_emergency", "99_fallback",
)


def select_skill_tool(description: str) -> dict:
    """Declare which Skill best describes the LLM's current intent.

    Recommended as the first tool_call. Candidate ordering and tool scopes
    guide the decision but do not hard-reject supported action calls.
    """
    return _tool(
        "select_skill",
        description,
        properties={
            "skill_id": {
                "type": "string",
                "enum": list(SKILL_IDS),
                "description": "Skill id best matching the current battlefield; candidates are recommendations.",
            },
            "step_intent": {
                "type": "string",
                "description": "One-line intent for this cycle (what step of the skill you are executing).",
            },
        },
        required=["skill_id"],
    )


SKILL_TOOL: dict = select_skill_tool(
    "Label the Skill best matching this cycle. Prefer the router candidates; "
    "then emit 1-2 action calls guided by the Skill and current battlefield."
)


def _load_tool_scopes() -> dict[str, tuple[str, ...]]:
    """Read the Skill-to-tool guidance table from skills/_shared/tool_scopes.md.

    Single source of truth. If missing/unparsable, builtin guidance is used;
    supported calls remain available and the agent does not fail closed.
    """
    builtin: dict[str, tuple[str, ...]] = {
        "10_opening_economy": ("build", "train", "move", "note", "query"),
        "20_expansion": ("build", "move", "note", "query"),
        "30_tech_upgrade": ("upgrade", "note", "query"),
        "40_production": ("train", "note", "query"),
        "50_recon": ("train", "move", "attack_move", "patrol", "note", "query"),
        "60_defense": ("build", "move", "attack_move", "stop", "set_attack_mode",
                       "guard", "note", "query"),
        "70_combat_attack": ("attack_unit", "attack_move", "move", "stop",
                             "set_attack_mode", "note", "query"),
        "80_logistics": ("repair", "move", "stop", "note", "query"),
        "90_emergency": ("build", "train", "move", "attack_move", "stop",
                         "guard", "note", "query"),
        "99_fallback": ("note", "query", "move"),
    }
    try:
        import os as _os
        import config as _config
        path = _os.path.join(_config.SKILLS_DIR, "_shared", "tool_scopes.md")
        with open(path, encoding="utf-8") as fh:
            parsed: dict[str, tuple[str, ...]] = {}
            for line in fh:
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                if ":" not in line:
                    continue
                sid, _, rest = line.partition(":")
                sid = sid.strip()
                if sid not in SKILL_IDS:
                    continue
                names = tuple(
                    t.strip() for t in rest.split(",") if t.strip()
                )
                if names:
                    parsed[sid] = names
            if len(parsed) == len(SKILL_IDS):
                return parsed
    except Exception:
        pass
    return builtin


SKILL_TOOL_SCOPES = _load_tool_scopes()

# Hard action boundary (project rule §5): these tools must never appear in any
# scope — static-scan target for the W3 self-check.
FORBIDDEN_TOOLS = frozenset({
    "reclaim", "load_into", "load_up", "rally",
})


_TOOLS_CACHE = None

# ---------------------------------------------------------------------------
# Optional long-horizon scheduling fields (T-20261219-001, minimal: defer_sec + append)
# ---------------------------------------------------------------------------
# The legacy W7 TOOLS list above stays byte-identical (rollback / self-check golden).
# Active skill-path tools (tools_for_skills) expose these optional fields:
#   defer_sec (0..90 s) -> strategy.py sets bundle.defer_until_game_ms
#   append=true         -> strategy.py sets intent.queuePolicy='append'
SCHEDULE_APPEND_TOOLS = frozenset({"move", "attack_move", "attack_unit", "repair", "build"})
SCHEDULE_DEFER_TOOLS = frozenset({"train", "upgrade"})


def _with_schedule_fields(tool: dict) -> dict:
    """Return a copy of one tool spec with optional scheduling fields added."""
    fn = tool.get("function") or {}
    name = fn.get("name")
    if name == "select_skill":
        import copy as _copy
        ext = _copy.deepcopy(tool)
        props = ext["function"]["parameters"]["properties"]
        props["replan_after_sec"] = {
            "type": "number",
            "minimum": 2.5,
            "maximum": 30,
            "description": "Optional: seconds until this daemon should call the LLM again "
                           "(2.5-30). Use 10-20 in quiet phases when your long plan covers the "
                           "next steps; use 2.5-5 when enemies are visible or a plan is urgent. "
                           "Omit = engine default cadence.",
        }
        ext["function"]["description"] = (
            ext["function"].get("description", "")
            + " Optional scheduling: replan_after_sec (2.5-30s until next call).")
        return ext
    if name not in SCHEDULE_APPEND_TOOLS and name not in SCHEDULE_DEFER_TOOLS:
        return tool
    import copy as _copy
    ext = _copy.deepcopy(tool)
    props = ext["function"]["parameters"]["properties"]
    props["defer_sec"] = {
        "type": "number",
        "minimum": 0,
        "maximum": 90,
        "description": "Optional: delay this order by N seconds of game time (0-90). "
                       "Use it to pre-plan future orders (e.g. queue a train/upgrade/build when "
                       "credits arrive: defer_sec≈ceil((cost-credits)/income), or schedule a "
                       "later build step). Omit = execute now.",
    }
    if name in SCHEDULE_APPEND_TOOLS:
        props["append"] = {
            "type": "boolean",
            "description": "Optional: true = append to the tail of this unit's task queue "
                           "without replacing current tasks (e.g. same builder builds mine A "
                           "then mine B). Omit/false = replace current tasks immediately.",
        }
        ext["function"]["description"] = (
            ext["function"].get("description", "")
            + " Optional scheduling: defer_sec (0-90s); append=true queues after current tasks.")
    else:
        ext["function"]["description"] = (
            ext["function"].get("description", "")
            + " Optional scheduling: defer_sec (0-90s); engine auto-defers shortfall if omitted.")
    return ext


def tools_for_skills(skill_ids=None):
    """Expose every supported tool on Skill cycles.

    Byte-stable, built once and cached: keeps the DeepSeek request prefix
    (tools are a top-level param) stable so the static system prefix stays
    cache-hit (DESIGN-20261218-B11-CTX-CACHE).
    """
    global _TOOLS_CACHE
    if _TOOLS_CACHE is None:
        out = [_with_schedule_fields(SKILL_TOOL)]
        out.extend(_with_schedule_fields(t) for t in TOOLS
                   if t["function"]["name"] not in FORBIDDEN_TOOLS)
        _TOOLS_CACHE = out
    return list(_TOOLS_CACHE)