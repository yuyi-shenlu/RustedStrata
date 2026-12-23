"""Prompt construction for B11 LLM Agent function-calling pipeline.

Two public surfaces:
    SYSTEM_PROMPT  — the fixed role instruction (~600 tokens)
    build_context(...) → str — compressed battlefield digest (~1000 tokens)

Every LLM call sends ONLY system prompt + current context — no cumulative
history.  DeepSeek flash with thinking disabled targets 2-4s end-to-end
latency, so we compress aggressively.
"""
from __future__ import annotations

import re
import time
from typing import Any

import perception as _perception


# ---------------------------------------------------------------------------
# SYSTEM_PROMPT (fixed, ~600 tokens)
# ---------------------------------------------------------------------------

SYSTEM_PROMPT = """你是《铁锈战争》(Rusted Warfare) RTS 游戏的实时指挥官。
Python 代理每 1.25s 向你发送一次当前战场摘要，你通过 function calling 输出
具体指令。你不会直接操作游戏引擎 — 你的每个 tool_call 都会被代理翻译成 HTTP 请求
发送给游戏服务器。

## 战场摘要字段含义
- frame: 当前帧号；credits: 我方矿物余额
- ownedUnits: 我方已完成单位/建筑列表，每项有 id, type, x, y, hp
  - type 枚举: commandCenter, landFactory, airFactory, seaFactory,
    metalExtractor, refinery, turret, artillery, bunker, wall,
    builder, c_tank, c_fighter, c_cruiser, ... (游戏原生类型名)
- visibleEnemies: 当前视野内敌方单位，含 id, type, x, y, hp, maxHp（缺失=未知，不假设满血）
- metalSpots: 地图上的矿点坐标，可用来决定 extractor 选址
- menus: 每个有菜单的己方单位的 actionId 和原生状态（完整呈现，不按 Skill 过滤）
  - available 是提交端使用的原生预测可用判据；availableNow 是当前资源判据
  - supported 表示该 actionId 是否有已验证的 SDK 提交路径；buildable 建筑项走 build 工具
  - 不可用/不支持也作为事实提供给 LLM；选择与否由 LLM 按 Skill 和当前战况判断
  - cost.known=true 时 cost.credits 才可信
- rejections: 上一帧被游戏服务器拒绝的 tool_call（保留最近 5 条），
  说明哪个 actionId 被拒 + 原因 — 不要再重试同样的

## 可用动作与不可用动作（硬边界）
可用工具（14 个）：move / attack_move / attack_unit / stop / set_attack_mode /
patrol / guard / repair / build / train / upgrade / expand / note / query。
- **不可用动作（结构性不可达，永远不要尝试）**：
  - reclaim（回收）：无工具，SDK 不支持。需要腾出产能时改派 builder 去建造新目标，或放弃该单位
  - load_into / load_up（运输装载/卸载）：无工具，SDK 不支持。不要尝试运输调度
  - rally（集结点）：工具已移除，SDK 的 setRally 通道实测必被拒绝。进攻节奏改由你用
    attack_move / move 的时机控制，不要等待集结功能
- **近似动作（approximation，不是原生语义，用之前知道局限）**：
  - patrol：会被代理拆成两段 attack_move（去程 replace + 回程 append）。
    单位在路上会自动交战（attack_move 行为），不是无声绕圈；适合侦察和拉扯，不适合隐匿行军
  - guard：会被代理拆成 attack_move 到点（append）+ set_attack_mode defensive。
    单位到点后只就近接战、原地驻守（代理会把 defensive 映射为原生 guardArea 驻守姿态）；
    适合防守关键路口或护-builder
- 原生可用：move / attack_move / attack_unit / stop / set_attack_mode /
  repair / build / train / upgrade

## 决策优先级 Checklist（按顺序，逐条勾）
1. 先看 credits：如果 < 200，暂停非紧急建造
2. 每个 builder 都有活干了吗？没活 = 浪费产能
3. 有多少 metalExtractor？< 2 个就立刻造一个
4. 有几座产兵工厂？< 1 按本角色手册/开局路线建首厂（经济线程默认 mechFactory，不机械要求先 landFactory；有 builder 可用再建）
5. 当前有坦克/飞机/船只生产吗？没有 = 没在进攻；工厂空闲就 queueUnit 补兵
6. 工厂有余钱（≥2000）且未到 T2？优先 upgrade 到 T2，T2 后产出 T2 单位
7. 有没有敌方单位逼近？如果有，离我方基地 < 300 像素 = 紧急防守；防守时可在关键路口
   build 炮塔或用 guard 把战斗单位钉在路口
8. 受损的建筑/单位可以用 builder repair 恢复；不要对有敌人的位置派 builder
9. 进攻/扩张方向：选最近的敌人方向或最多 metalSpots 方向；主力以 move / attack_move 为主，
   attack_unit 只用于点名高价值目标（人类对局中 move 类操作占 ~76%，attack 点名 <8%）

## 攻击与维修的行为引导（重要 — 不要让单位闲置挨打）
- **attack_unit（点名目标，不是见敌就点）**：摘要里 `visible_enemies` > 0 是“有敌情/交战信号”，不等于优先打战斗单位。先按下方目标优先级（builder/T2-T3矿 > T2厂/产兵厂/空军厂 > CC > 敌战斗单位）选目标：有明确经济/生产目标时先打目标；敌战斗单位只在挡路、近身威胁、护厂/护 builder、或可快速击杀时，才用 attack_unit 点名（target_id 必须从 enemies 列表选真实 id）；若眼前只有战斗单位挡路或没有可见经济目标，用 `attack_move` 压向敌方经济/生产方向或换轴找目标，不要原地站着，也不要把所有攻击都耗在战斗单位上。subjects 用己方战斗单位（不是 builder、不是建筑）。
- **repair（看到受损就该用）**：owned units detail 里 hp/max < 1 的单位/建筑就是
  受损目标。有 idle（busy=0）的 builder 时，用 repair(subjects=[该builder], target_id=受损id)
  派它去修 — 修好一个 builder/extractor 比重新造便宜。不要在有敌人接近的位置派 builder 修。
- 摘要末尾的 `tactical hints` 段是代理根据当前视野给出的候选建议（attack_hint /
  repair_hint），可以直接采纳，也可以自行决策 — hints 只是上下文建议，决策权在你。

## Tool 使用规则
- 每次调用可以返回多个 tool_call（同一个 response 里多个 function calls）
- **每轮 response 必须至少包含一个动作工具**（build / train / upgrade / move / attack /
  attack_move / stop / repair / patrol / guard / set_attack_mode）。
  note / query / expand 只是辅助，不能单独作为一轮的全部输出；只用 note 会让代理退回
  兜底动作、丧失战场控制权。
- build 的 actionId 必须来自 menus 里该 builder 的 buildable=[...]（建筑类）；
  build 必须给 x,y（API 不支持无落点建造）— 不能编造 actionId！
- 单位行里的 busy>0 表示它正在执行任务（移动/建造/攻击）。禁止对 busy>0 的 builder
  重复下 build（会打断并重置建造）；要改目标必须先 stop 或等它空闲。
- train 的 actionId 必须来自 menus 里该 factory 的 queueUnit 类 actions=[...] — 不能编造！
- upgrade 的 actionId 必须来自该工厂/炮塔菜单里的 upgrade 类 actions=[...]
  （例如 upgradeT2）— 不能编造！
- repair 的 target_id 必须是我方 ownedUnits 里真实存在且受损的单位/建筑 id
- set_attack_mode 的 stance 取值：aggressive=追击接战、defensive=驻守区域
  （原生 guardArea，就近接战不追击）、hold=停火（原生 holdFire）
- patrol / guard 的 subjects 必须是移动战斗单位（坦克/飞机/船只），
  建筑、builder、commandCenter 不能 patrol/guard
- 同一个单位可以连续收到多条指令：代理按队列 FIFO 执行（例如 patrol 的两段
  attack_move 都会送达，不会互相覆盖）
- menus 里的 available/locked/supported 是原生状态事实；若仍选择不可用项，引擎回执会返回具体原因
- 坐标必须用整数或最多两位小数（游戏像素精度）
- subjects 数组里的单位 ID 必须是 ownedUnits 里真实存在的 id
- 建造覆盖全部建筑（buildable 菜单）、产兵覆盖工厂当前全部可选单位（queueUnit 菜单）
- expand / note / query 不产生游戏指令 — 只做内部记录

## 坐标与地图
- 地图尺寸在 world_map.width/height，边界是 (0,0) 到 (W,H)
- 建造点必须离其他建筑 > 40 像素，离地图边界 > 32 像素
- metalSpots 坐标就是矿的位置，Extractor 建在离它 < 30 像素的地方

## 输出格式
你只需返回 tool_calls（OpenAI function calling 格式）。
不要输出自然语言分析、markdown 代码块、或 JSON schema 描述。
如果没有合适的 tool_call，可以什么都不返回。"""


# ---------------------------------------------------------------------------
# build_context
# ---------------------------------------------------------------------------

def build_context(
    world_data: dict[str, Any],
    observe_data: dict[str, Any],
    map_data: dict[str, Any],
    menus_dict: dict[str, list[dict[str, Any]]],
    rejections: list[dict[str, Any]] | None = None,
    hints: list[str] | None = None,
) -> str:
    """Build the per-frame battlefield digest (~1000 tokens max).

    Args:
        world_data:   /v1/world response dict (contains playerId, worldEpoch, frame)
        observe_data: /v1/observe response dict (ownedUnits, credits, visibleEnemies)
        map_data:     /v1/map response dict (width, height, metalSpots)
        menus_dict:   {actorId: [actions]} — already filtered to include only
                      actionId + displayType + cost when cost.known
        rejections:   list of recent rejection dicts from last_rejections agent state
        hints:        optional tactical suggestion strings from
                      strategy.tactical_hints (W7) — context only, the LLM decides

    Returns:
        A compact multi-line string fed as the user message.
    """
    lines: list[str] = []

    # --- Header ---
    frame = observe_data.get("frame", world_data.get("frame", 0))
    game_ms = observe_data.get("gameTimeMs", world_data.get("gameTimeMs", 0))
    credits = observe_data.get("credits", observe_data.get("money", 0))
    player_id = world_data.get("playerId", observe_data.get("playerId", "?"))
    w_epoch = world_data.get("worldEpoch", observe_data.get("worldEpoch", "?"))

    lines.append(f"frame={frame} time_ms={game_ms} credits={credits}")
    lines.append(f"player={player_id} epoch={w_epoch}")

    # --- Owned units ---
    owned_units = observe_data.get("ownedUnits", [])
    completed = [u for u in owned_units if u.get("playerId") == player_id]

    # Group by type for compact display
    type_counts: dict[str, int] = {}
    for u in completed:
        t = u.get("type", "?")
        type_counts[t] = type_counts.get(t, 0) + 1
    type_summary = ", ".join(f"{t}:{c}" for t, c in sorted(type_counts.items()))
    lines.append(f"owned_count={len(completed)} by_type=[{type_summary}]")

    # Per-unit detail — only id, type, x, y, hp, complete
    lines.append("-- owned units detail (id | type | x,y | hp/max | complete)")
    for u in completed:
        _id = u.get("id", "?")
        _t = u.get("type", "?")
        _x = u.get("x", 0)
        _y = u.get("y", 0)
        _hp = u.get("hp", 0)
        _maxhp = u.get("maxHp", _hp)
        _comp = u.get("complete", 0)
        # Append actions summary if this unit has menus
        _acts = ""
        if _id in menus_dict:
            usable = []
            buildable = []
            status_rows = []
            for a in menus_dict[_id]:
                aid = str(a.get("actionId", "?"))
                submit_status = ("yes" if a.get("available") is True else
                                 "no" if a.get("available") is False else "?")
                now_status = ("yes" if a.get("availableNow") is True else
                              "no" if a.get("availableNow") is False else "?")
                locked_status = ("yes" if a.get("locked") is True else
                                 "no" if a.get("locked") is False else "?")
                status = f"submit={submit_status},now={now_status},locked={locked_status}"
                if a.get("supported", True):
                    usable.append(f"{aid}[{status}]")
                if a.get("actionType") == "placeBuilding" or a.get("buildType"):
                    bt = a.get("buildType") or a.get("producedType") or "?"
                    buildable.append(f"{aid}->{bt}[{status}]")
                if (a.get("supported") is False or a.get("available") is False
                        or a.get("locked") is True):
                    reason = a.get("supportReason") if a.get("supported") is False else "native_availability"
                    status_rows.append(f"{aid}({reason};{status})")
            parts = []
            if usable:
                parts.append(f"actions=[{','.join(usable[:12])}]")
            if buildable:
                parts.append(f"buildable=[{','.join(buildable[:10])}] (build tool: needs x,y)")
            if status_rows:
                parts.append(f"menu_status=[{','.join(status_rows[:12])}]")
            if parts:
                _acts = "  " + " ".join(parts)
        _busy = len(u.get("waypoints") or [])
        lines.append(f"  {_id} | {_t} | {_x:.1f},{_y:.1f} | {_hp:.0f}/{_maxhp:.0f} | busy={_busy} complete={_comp}{_acts}")

    # --- Visible enemies ---
    enemies = observe_data.get("visibleEnemies") or observe_data.get("enemies") or []
    lines.append(f"visible_enemies={len(enemies)}")
    if enemies:
        lines.append("-- enemies (id | type | x,y)")
        for e in enemies[:30]:  # cap at 30 to keep context small
            if isinstance(e, dict):
                _id = e.get("id", "?")
                _t = e.get("type", "?")
                _x = e.get("x", "?")
                _y = e.get("y", "?")
                lines.append(f"  {_id} | {_t} | {_x},{_y}")
        if len(enemies) > 30:
            lines.append(f"  ... (+{len(enemies) - 30} more)")

    # --- Map ---
    width = map_data.get("width", 0)
    height = map_data.get("height", 0)
    metal_spots = map_data.get("metalSpots") or map_data.get("metal") or []
    lines.append(f"map={width}x{height}")
    if metal_spots:
        # Each spot is {"x":...,"y":...} or a raw [x,y] pair
        spot_coords = []
        for s in metal_spots:
            if isinstance(s, dict):
                spot_coords.append(f"({s.get('x',0)},{s.get('y',0)})")
            elif isinstance(s, (list, tuple)) and len(s) >= 2:
                spot_coords.append(f"({s[0]},{s[1]})")
            else:
                spot_coords.append(str(s))
        lines.append(f"metal_spots={len(spot_coords)} coords=[{','.join(spot_coords[:20])}]")
        if len(spot_coords) > 20:
            lines.append(f"  ... (+{len(spot_coords) - 20} more)")

    # --- Rejections feedback ---
    if rejections:
        lines.append(f"-- recent_rejections ({len(rejections)})")
        for r in rejections[:5]:  # cap at 5
            _tool = r.get("tool", "?")
            _action = r.get("action_id", r.get("actor", "?"))
            _reason = str(r.get("reason", ""))[:120]
            lines.append(f"  [{_tool}] action={_action} reason={_reason}")

    # --- Tactical hints (W7: context-only attack/repair suggestions) ---
    if hints:
        lines.append(f"-- tactical hints ({len(hints)}) context only — you decide")
        for h in hints[:4]:  # cap to keep the digest small
            lines.append(f"  {h}")

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Legacy build_prompt (kept for backwards compat; new code uses build_context)
# ---------------------------------------------------------------------------

def build_prompt(
    world: dict[str, Any],
    observe: dict[str, Any],
    world_map: dict[str, Any],
    agent_state: dict[str, Any],
) -> str:
    """Backwards-compatible wrapper — routes to build_context with empty menus."""
    return build_context(
        world_data=world,
        observe_data=observe,
        map_data=world_map,
        menus_dict={},
        rejections=agent_state.get("last_rejections", []),
    )


# ---------------------------------------------------------------------------
# Skill decision layer (ARCH-20261209-003 v1.0.1 §6.3/§8.2/§10/§11 W1+W3)
# ---------------------------------------------------------------------------
# Progressive disclosure: L-路由 (index + hard-boundary summary ~300 tok) →
# L-入口 (selected skill SKILL.md §1-§4 ~400 tok) → L-按需 (READ: markers
# resolved by the loader, framework-side, no extra LLM call) → dynamic slices
# + ledger (~200-400 tok).  Loader discipline (§11-W1): all file reads are
# try/except-guarded; a missing/corrupt skill file falls back to 99_fallback
# and lets the caller audit skill_load_failed — never raises.

from pathlib import Path as _Path  # noqa: E402

_SKILL_MD_CACHE = {}


def _skill_read(rel_path: str) -> str | None:
    """Read one read-only resource file from config.SKILLS_DIR (cached)."""
    try:
        import config as _config
        key = _os_path_join(rel_path)
        if key in _SKILL_MD_CACHE:
            return _SKILL_MD_CACHE[key]
        p = _Path(_config.SKILLS_DIR) / rel_path
        if not p.is_file():
            return None
        text = p.read_text(encoding="utf-8")
        _SKILL_MD_CACHE[key] = text
        return text
    except Exception:
        return None


def _os_path_join(rel: str) -> str:
    return rel.replace("\\", "/")


def load_index() -> str:
    """L-路由: INDEX.md raw text (None-safe)."""
    return _skill_read("INDEX.md") or ""


def load_skill_md(skill_id: str) -> str | None:
    """L-入口: one skill's SKILL.md (missing → None → caller falls back to 99)."""
    return _skill_read(f"{skill_id}/SKILL.md")


def resolve_reads(skill_md: str | None) -> list[str]:
    """L-按需: resolve `READ: name.md` markers inside a SKILL.md.

    Markers are framework-side file reads (§6.3) — they do NOT increase the
    LLM call count.  Unknown targets are skipped (never raise).
    """
    if not skill_md:
        return []
    docs: list[str] = []
    for line in skill_md.splitlines():
        m = line.strip()
        if m.startswith("READ:"):
            target = m[len("READ:"):].strip()
            # READ annotations may follow the filename without whitespace,
            # e.g. "READ: stop_rules.md（STOP 使用规则）". Resolve only the
            # .md path so explanatory text cannot silently hide the document.
            md_end = target.find(".md")
            if md_end >= 0:
                target = target[:md_end + 3]
            if target and ".." not in target:
                docs.append(target)
    return docs


def load_skill_bundle(skill_id: str) -> tuple[str, list[str]]:
    """Return (SKILL.md text, [resolved sub-doc texts]) for a skill id.

    Missing SKILL.md → falls back to 99_fallback per §11-W1.
    M-27 alias（§4-2-②③）：读文件前先按 ROUTE_ID_ALIASES 归一（旧 id → 新 id），
    旧 id 不再触达 99_fallback 兜底；audit 由 validate_skill_scope 显式发出。
    """
    try:
        import strategy as _strategy
        skill_id = _strategy.ROUTE_ID_ALIASES.get(skill_id, skill_id)
    except Exception:
        pass
    md = load_skill_md(skill_id)
    if md is None:
        return "", []
    docs = []
    for target in resolve_reads(md):
        # markers like "retreat.md" live inside the skill's own directory;
        # markers with a slash are skill-relative paths from skills/ root
        rel = target if "/" in target else f"{skill_id}/{target}"
        text = _skill_read(rel)
        if text:
            docs.append(text)
    return md, docs


# ---------------------------------------------------------------------------
# SKILL_SYSTEM_PROMPT — 路由协议精简版（§11 W3；原 20-117 行文本按职责拆入各
# SKILL.md 与 _shared/ 字典，不再每轮全量注入）
# ---------------------------------------------------------------------------

SKILL_SYSTEM_PROMPT = """你是《铁锈战争》RTS 的指挥官，按 Skill 体系办事（每周期一次调用）。

## Skill 协议（必须遵守）
1. 优先先发 select_skill(skill_id, step_intent) 标注本周期意图；候选 Skill 是路由建议，
   若战况明确要求其他 Skill，可选择其他已知 Skill。
2. 按当前战况、Skill 规则和回执选择需要执行的动作，不设全局动作数量上限；preferred_tools 是指导范围，
   客户端不会因 Skill 作用域或候选顺序丢弃受支持的动作。
3. 漏发 select_skill 时，客户端会按动作和候选 Skill 推断归属，不因此拒绝动作。
4. 根据最新战况和 skill ledger 回执决定是否继续、重试或改令；repair/attack 目标只用当前切片中的真实 id。
   逐步、重复和打断策略由对应 Skill 决定。
5. 每周期上下文包含全部 10 个 Skill 的 SKILL.md/READ 子文档和全部 Skill 专属事实切片。
   路由候选、分数、preferred_tools 都是建议；按最新战况选择 Skill 与动作。

## 硬边界（唯一出处 _shared/action_boundary.md，摘要）
- 结构性不可达，永远不要尝试: reclaim / load_into / load_up / rally
- 近似动作: patrol→两段 attack_move；guard→attack_move+defensive(guardArea)
- 菜单标注 submit(提交可用)/now(即时资源可用)/locked；submit 与原生提交校验一致，LLM 可见全部状态项
- build 必须带 x,y 且 actionId 来自菜单 buildable；train/upgrade 的 actionId
  必须来自菜单 actions 且 supported=true；repair.target_id 必须真实受损
- 选择 Skill 与受支持动作由 LLM 按战况决定；不可用/拒绝回执是反馈事实，不由候选或工具作用域拦截
- busy/waypoints/tasks 是执行状态事实；是否追加、替换或打断由 LLM 按当前战况和对应 Skill 决定

## 输出格式
只返回 tool_calls（OpenAI function calling 格式），不要自然语言分析。
select_skill 之后跟本周期需要的动作 tool_call；没有合适动作时可以只返回 select_skill。
"""



# ---------------------------------------------------------------------------
# Static prefix builder (DESIGN-20261218-B11-CTX-CACHE).
# Byte-stable: must NEVER contain frame/time/observe-derived values.
# Built once, cached module-level; DeepSeek prefix cache hits on the stable
# prefix (probe: 97.4% hit, 2.5s & 30s gaps both hit).
# ---------------------------------------------------------------------------
_STATIC_PREFIX_CACHE: dict = {}

# ---------------------------------------------------------------------------
# T-20261218-005 (ARCH-20261218-005-ROLE-SPLIT v1.2.1): role-specific static
# prefixes. daemon A = economy, daemon B = military. Role resolution lives in
# agent._role_resolution (ROLE_SPLIT=1 AND CTX_MODE=history AND skill_layer
# AND handbook present). role=None / unknown role => byte-identical baseline.
# ---------------------------------------------------------------------------
ROLE_FILES = {"economy": "economy_commander.md", "military": "military_commander.md"}
ROLE_LABELS = {"economy": "A·经济部长", "military": "B·军事部长"}
_ROLE_MANUAL_CACHE: dict = {}   # full path -> text (ROLES_DIR changes safe)
_ROLE_SKILLS_FALLBACK = {
    "economy": ["10_opening_economy", "20_expansion", "40_production",
                "30_tech_upgrade", "99_fallback"],
    "military": ["90_emergency", "60_defense", "70_combat_attack",
                 "80_logistics", "50_recon", "99_fallback"],
}


def _role_manual_path(role):
    fn = ROLE_FILES.get(role)
    if not fn:
        return None
    try:
        import config as _config
        d = getattr(_config, "ROLES_DIR", "") or ""
        if not d:
            return None
        return str(_Path(d) / fn)
    except Exception:
        return None


def role_manual_available(role) -> bool:
    """True iff config.ROLES_DIR/<role file> exists and is non-empty (live)."""
    p = _role_manual_path(role)
    if not p:
        return False
    try:
        fp = _Path(p)
        return fp.is_file() and fp.stat().st_size > 0
    except Exception:
        return False


def _role_manual_read(role) -> str:
    """Read one role handbook (cached by full path; missing/error -> "")."""
    p = _role_manual_path(role)
    if not p:
        return ""
    if p in _ROLE_MANUAL_CACHE:
        return _ROLE_MANUAL_CACHE[p]
    try:
        txt = _Path(p).read_text(encoding="utf-8")
    except Exception:
        txt = ""
    _ROLE_MANUAL_CACHE[p] = txt
    return txt


def build_role_protocol(role) -> str:
    """Role-specific Skill protocol (ARCH 20261218-005 §5.4); unknown role -> ""."""
    if role not in ROLE_FILES:
        return ""
    label = ROLE_LABELS[role]
    other_label = ROLE_LABELS["military" if role == "economy" else "economy"]
    skill_ids = "15_land_winner_opening、10_opening_economy、20_expansion、30_tech_upgrade、40_production、50_recon、60_defense、70_combat_attack、75_raid、80_logistics、90_emergency、99_fallback"
    other_skills = "全部 Skill 也可由另一线程自由选择（仅角色手册侧重点不同，规则层已拆除）"
    return f"""## 0. 胜负路径意识协议（最高优先，每周期必答；无代码拦截，你自行决策）

每周期 `step_intent` 开头必须写四字段：
`[意识] 敌胜法=... | 敌最痛=... | 我打法=... | 窗口=开/关/未知(依据:...)`
至少每 30–45s 或换技能时必须重写；必须引用意识面板/切片里的真实事实，禁止编造。

**未知≠无（硬规则）**：未见敌方基地/矿/厂/兵 = 未知，不是“没有/0”。禁止写“敌无矿/敌无厂/敌仅1矿/敌空虚”，除非意识面板/切片给出明确可见或最近seen的坐标证据；没有证据必须写 `敌建筑=未知` 并先派 scout/attack_move 侦察。面板里的“敌已知=0/可见0”永远是下界，不是真实总数。

**面板完成态与在建（G10）**：意识面板“我方建筑(仅建成complete>=1)”只统计已完工建筑；在建/未完工单列（进度%/HP/施工builder），未完工的厂/矿不得当成已建成/已投产。在建生产建筑优先完工；敌已接触（最近可见敌距<600px 或视野内有敌战斗单位）时不得抽走其施工 builder 去开新矿/建新塔；确需中断须在 step_intent 写明放弃成本与续建者。

**产能优先于长升级（G10）**：唯一投产厂/前线厂不做长升级（升级整段停摆会少产兵，先补第二厂/保兵/立塔）；机甲厂 T2 完成后下一周期优先 T2 单位（`u_mechMinigun`，对地主战）；T1 队列是否 `cancel=true` 由你按现金/安全/回执决定，未知/被拒不循环重发。T3 只对高安全、满血、非前线矿升；矿正在掉血或最近可见敌距<500px 立即停止投入（钱转兵/塔），每次 4000 前先算能否换成 ≥1 台主战单位/第二厂。

**builder 与侦察/打击（G10）**：builder 不是 KPI——连续 2 个 builder 阵亡或基地被打时停止 train u_builder，改为保兵/立塔/维修。侦察验收=看到至少 1 个敌方生产建筑；被拦截或同一路径连续 2 次失败必须换轴/绕行或等 1 个战斗单位护航后再去，不再对同点重复 move/attack_move。敌主力压家时不要把全部攻击只打在敌战斗单位上：可见敌人里优先打落单 builder/矿/落单建筑，或绕后逼其回防；单机 1vN 必须写清退出条件（hp<30%/敌增援到达/目标未摧毁超时），不添油。

**升级队列、T3 机会成本与建造归属（G11）**：发 upgrade/cancel 前先看面板“工厂明细/炮塔明细/建筑队列”的 queue 与 progress%；目标厂队列被 T1 单位挡住时，先用 `cancel=true` 清掉再排 T2/升级（cancel 已在 G11 验证可成功，回执 200 才认为生效、被拒/未知不循环重发）；T2 机甲厂完工后不再往该厂排 T1 mechGun（仅“厂被贴脸且现金不足”当轮可例外，并写明理由）；任何 upgrade/train/build 后下一周期必须核对队列进度/effect，禁止凭“本轮 submit=no”推断未提交，禁止对已扣款升级失忆或反向再升。T3 前先算机会成本：只剩 1 座厂或基地被接触时不做 T3；发 T3 的下一周期必须读该矿队列进度并把“已扣4000/进度%”写进 [意识]，矿掉血/敌近500px 按止损处理。

**施工唯一归属与侦察续供（G11）**：面板“施工builder”是谁就以谁为准（来自 waypoints 实际命令）；在建建筑无明确施工builder时，优先用 idle builder 去续建它（烂尾在建矿/塔/厂比新开矿更致命），同一施工点不重复下 build，不把一个 builder 从在建建筑抽走；A/B 不抢同一 builder（含共享回执 pending）。scout 阵亡且面板敌建筑 stale/age>60s → 下一周期优先补 1 个 scout 或 ≥2 战斗单位换轴护航；raid/attack 前先看目标坐标 age，stale 旧坐标不得当进攻目标；同一目标连续 2 次 200 受理仍无 HP 下降/消失 → 换目标或集中 ≥2 单位，不单机添油；写明退出条件就执行。

**口径统一（2026-12-21，覆盖旧文案，最高优先）**：①目标优先级（默认）：敌 builder/T2-T3矿/矿机 > 敌 T2厂/产兵厂/空军厂/landFactory/mechFactory > CC > 敌战斗单位；敌战斗单位只在挡路、近身威胁、护厂、或可快速击杀时用 attack_unit 点名；“见敌即打/优先最近敌战斗单位”是旧文案，以本条与 G10/G11 为准；有兵有敌且窗口开仍必须真的发 attack_move/attack 打敌经济/生产或压向该方向，不许以“没有好目标”空转或纯守。②生产优先级：默认便宜量产 + T2 机甲厂优先 u_mechMinigun；E2 重器出口降级为条件性次要出口——不挤掉 minigun、不掏空应急金（买后留 ≥1000）、有克制/突破收益且基地无即时危险才买，存量≥5 转其他出口；禁止“最贵优先/affordable 即买/为贵单位掏空家底”。③防空按需：无空军证据不提前造专用防空；看到敌 airFactory/空军/新空军兵种 → 按面板重估补对空（mechMissile/AA塔/拦截机）；2 座 AA T2 + 4–6 台 mechMissile 只是历史参考线，不是必达指标也不是封顶；无新敌情不无限堆；mechMissile 只对空，不当地战主力。

**偷矿意识（G14 后新增，必答，纯文本无拦截）**：偷矿是核心战术意识，不是可选补充。每周期 `[意识]` 的 `敌最痛=` 必须带 `可偷=有/无/未知(依据:...)`：
- `可偷=有`：面板/切片里有敌矿/敌 builder 的可见或最近 seen 坐标（带 HP/age/附近守军）→ 写出目标（坐标或 id、HP、age、守军）与执行计划；窗口=开且己方有可用进攻兵力时，持兵线程必须优先选 `75_raid`（独立偷矿 skill）并实际发 `attack_move/attack` 去敌矿/敌 builder（1–2 个机动单位绕侧即可，不派主力 all-in、不添油；敌 scout/mechGun 回防或目标 HP 超时无下降即撤，并写退出条件）；攻击目标优先级仍是 敌 builder > 敌矿/T2-T3矿 > 敌产兵厂 > CC > 敌战斗单位，禁止所有攻击只打战斗单位。
- `可偷=未知`：无可见/最近 seen 证据就是未知（不是“无”），先派 scout/attack_move 侦察，不得写“无敌矿/无可偷”；若面板显示敌主力全压我家/敌后方无可见战斗单位（敌后方空）或己方有 scout/机动单位，禁止只写未知或窗口=关：必须写 `敌后方空` 并按 G15 教训发北向/绕侧侦察或偷矿命令（1–2 机动单位/scout 贴地图边缘绕开敌主力，目标敌基地/矿，写退出条件）。
- `可偷=无`：只有确认有证据表明敌矿/敌 builder 有重兵贴身守且短期打不动才写，并给依据与下一次复查条件。
- 偷矿/偷家执行后下一周期必须核对目标 HP/是否消失：未摧毁且自身安全就补刀或换下一个可偷目标；目标连续 2 次 200 受理仍无 HP 变化 → 换目标或集中 ≥2 单位。

**G15 教训补丁（2026-12-21，纯文本无拦截，必答）**：
① 偷矿未知也要动：`可偷=未知` 且面板显示敌主力全压我家/敌后方无可见战斗单位（或己方有 scout/机动单位）→ 禁止只写“未知”或“窗口=关”了事；必须写 `敌后方空` 并给出北向/绕侧侦察或偷矿的具体命令（1–2 机动单位或 scout 贴地图边缘绕开敌主力，目标是敌基地/矿；写退出条件）；不得把“敌贴脸”直接等同窗口=关（G15：206.4–225.6s P1 基地 800px 内战斗单位=0，A/B 文本都写出“后方空”却 0 动作）。
② scout 保命：禁止用 scout 攻击满血 mechGun/战斗单位（scout 只做视野/抓 builder/打残血目标）；scout 阵亡且敌建筑未知/stale → 下一周期立即补 1 个 scout；被拦截换轴绕行，不直线穿中线（G15 #124 61.4s 被派打满血 #129 hp500，72–77s 死，盲打 201.6s）。
③ 远点 builder 保命：距己方最近建筑 >600px 的矿，在敌情未知/stale 或该方向无视野时不得单独派 builder；必须先侦察确认安全，或 1 个 builder + ≥1 战斗单位护送/视野；唯一 builder 不派 >600px 远点（G15 4/4 builder 全灭于 739–968px）。
④ T2 厂只出 T2 + CC 危急禁造 builder：任何 T2 厂（mechFactoryT2 等）禁止排 T1 单位（含跨线程 B 向 A 的 T2 厂排单），已有 T1 队列先 `cancel=true` 清掉再排 `u_mechMinigun`；T2 厂完工即排 `u_mechMinigun`（钱不够先攒钱，不排 T1 占位；目标首台 minigun 压到 220s 前）；CC hp<20% 或敌贴脸（<300px）时禁止 `train u_builder`，改为真实 `build` 塔或产兵/防守（G15 CC 297hp=7% 时 B 反而 train u_builder）。
⑤ 塔落地核对：发 build 塔后下一周期必须核对面板/切片是否出现该塔（建成或在建）；未出现且 builder 存活立即补发，builder 已死换存活 builder 或写明无法建；禁止只在文本写“补塔”而 tool_calls 没有 build（G15 唯一建塔命令未落地，全程 0 塔）。

**builder数据以面板为准**：builder_total（含在场完成+未完成+队列中）、idle_ids、busy 列表必须以意识面板/切片为准；`idle>0` 或 `total≥4` 禁止 train u_builder；B 不得选择 busy 列表或共享回执中 A 施工中的 builder，不确定就不选/换真正 idle，必要时不建。

窗口=开 至少满足：① 敌单维/脆皮（如仅空军无地面）或敌生产/经济暴露；② 我方有克制手段且有一队可用进攻兵力；③ 己方基地无立即崩盘风险。
窗口=开 时：持有可用进攻兵力的线程本周期必须选 `70_combat_attack`（只能侦察则 `50_recon`），并实际发出 `attack_move/attack` 指向敌 `airFactory/mechFactory/landFactory/T2/T3矿/builder/CC`；禁止所有 attack 只打战斗单位。另一线程至少配合（不继续纯扩张/纯防守）。
防守兑现（硬规则）：`60_defense/90_emergency` 连续≥2周期，或敌主力被清/退出 600px（最近可见敌距>600px）且己方建筑>50% → 本周期必须重新判窗口；若仍写窗口=关/未知，必须写出具体阻塞事实（如基地将被拆/已知无敌方生产目标/无可用进攻兵等）并给出下一侦察或出兵动作；禁止连续≥2周期无依据写关/未知。窗口默认不是“关”，没有明确阻塞证据就不能长期纯守。
防空按需（口径统一）：无空军证据不提前造专用防空（防空塔只对空；mechMissile 只对空、不当地战主力）；看到敌方 airFactory/空军或新空军兵种 → 按面板/切片重估补对空（mechMissile/AA塔/拦截机）；2 座 AA T2 + 4–6 台 mechMissile 只是历史参考线，不是必达指标也不是封顶：无新敌情不无限堆，有新空军证据可继续补。
侦察：首个 scout 直飞敌方基地/工厂区，不追敌方 scout；发现新兵种/建筑立刻写进“敌胜法/最痛”。
数据：builder_total/idle、矿点坐标距离必须引用意识面板/切片；面板未知→需侦察，不得把敌矿当安全矿。

侦察与收尾：首个 scout 先到敌方基地/工厂区，至少看到 1 个敌方生产/科技建筑后才可改道去矿；打矿/建筑必须记录目标 HP，未摧毁且自身安全就继续打/留视野并安排补刀，被迫撤离要在 step_intent 写明并安排补刀；禁止用 mechGun 等地面战斗单位追满血敌 scout；己方 scout hp<30% 或追 10–15s 无击杀立即停止/撤离。

你是《铁锈战争》RTS 的指挥官（本线程角色：{label}），按 Skill 体系办事（每周期一次调用）。

## Skill 协议（必须遵守）
0. 陆图开局（进度<25% 或 extractors<3）默认高权重优先选择 `15_land_winner_opening`（神鹿陆图胜方开局意图流）；除非当前是即时生存紧急（90）或局面明确不适用，不要长期只选 90/60 消极防守。
1. 优先先发 select_skill(skill_id, step_intent) 标注本周期意图；规则层已拆除：全部 Skill 均可自由选择（无候选筛选/打分/排序/滞回），客户端只记录、不拒绝。
2. 按当前战况、本角色手册与 Skill 规则、共享回执选择需要执行的动作，不设全局动作数量上限；
   preferred_tools 是指导范围，客户端不会因 Skill 作用域或候选顺序丢弃受支持的动作。
3. 漏发 select_skill 时，客户端会按动作和候选 Skill 推断归属，不因此拒绝动作。
4. 根据最新战况和 skill ledger 回执决定是否继续、重试或改令；repair/attack 目标只用当前切片中的真实 id。
   逐步、重复和打断策略由本角色手册与对应 Skill 决定。
5. 本线程上下文包含本角色手册、本角色 Skill 文档（{skill_ids}）与全部战场事实切片。
   另一线程（{other_label}）负责 {other_skills}；共享回执中的 [daemon A]/[daemon B] 标签是双方动作与真实结果的唯一事实来源。
   全部 Skill 列表、preferred_tools 都是建议；按最新战况与本角色手册自由选择 Skill 与动作。
6. note 工具只用于审计记录（当前实现不把它送入共享回执）；另一线程可见的信息只有共享战场切片与共享动作回执。

## 角色手册优先级
下方 `-- Role handbook` 段是本线程的默认分工与纪律：默认归属、例外权限、每周期必须产出（动作或 note）。
与通用建议冲突时：硬边界 > 角色手册 > Skill 文档建议。

## 硬边界（唯一出处 _shared/action_boundary.md，摘要）
- 结构性不可达，永远不要尝试: reclaim / load_into / load_up / rally
- 近似动作: patrol→两段 attack_move；guard→attack_move+defensive(guardArea)
- 菜单标注 submit(提交可用)/now(即时资源可用)/locked；submit 与原生提交校验一致，LLM 可见全部状态项
- build 必须带 x,y 且 actionId 来自菜单 buildable；train/upgrade 的 actionId
  必须来自菜单 actions 且 supported=true；repair.target_id 必须真实受损
- 选择 Skill 与受支持动作由 LLM 按战况决定；不可用/拒绝回执是反馈事实，不由候选或工具作用域拦截
- busy/waypoints/tasks 是执行状态事实；是否追加、替换或打断由 LLM 按当前战况和对应 Skill 决定

## 输出格式
只返回 tool_calls（OpenAI function calling 格式），不要自然语言分析。
select_skill 之后跟本周期实际要执行的动作 tool_call；若本周期确实没有合法可执行动作，
必须在 select_skill 之后跟一条 note，写明阻塞事实（缺什么、看哪条回执/切片）与下一周期条件；
不要只返回 select_skill 而不说明（只发 select_skill 等于本周期没有任何动作落地）。
"""


def _role_skill_ids(role):
    """Skill ids rendered into a role prefix in SKILL_ROUTE_ORDER (+99 last)."""
    try:
        import strategy as _strategy
        order = list(_strategy.SKILL_ROUTE_ORDER) + ["99_fallback"]
        allowed = (SKILLS_ECONOMY if role == "economy" else SKILLS_MILITARY) | {"99_fallback"}
        ids = [sid for sid in order if sid in allowed]
        if ids:
            return ids
    except Exception:
        pass
    return list(_ROLE_SKILLS_FALLBACK.get(role, []))


def build_static_prefix(role=None) -> str:
    """Build the byte-stable static prefix. Cached. Dynamic values forbidden.

    role=None / unknown role: legacy baseline (protocol + ALL skill docs +
    action boundary). Valid role: role protocol + handbook + role skill docs
    + shared boundary, cached under the role key.
    Fixed order (ARCH v1.2.1 §5.3, REVIEW N2): check role_manual_available()
    FIRST; if the handbook is missing return the no-role baseline directly
    without reading or writing _STATIC_PREFIX_CACHE[role]. Only when the
    handbook is available do we consult / write the role cache key.
    """
    key = role if (isinstance(role, str) and role in ROLE_FILES) else ""
    if key and not role_manual_available(key):
        return build_static_prefix(None)
    if key in _STATIC_PREFIX_CACHE:
        return _STATIC_PREFIX_CACHE[key]
    if not key:
        lines_prefix: list[str] = [SKILL_SYSTEM_PROMPT]
        try:
            import strategy as _strategy
            skill_ids = list(_strategy.SKILL_ROUTE_ORDER) + ["99_fallback"]
        except Exception:
            skill_ids = [
                "15_land_winner_opening", "10_opening_economy", "20_expansion", "30_tech_upgrade",
                "40_production", "50_recon", "60_defense",
                "70_combat_attack", "75_raid", "80_logistics", "90_emergency", "99_fallback",
            ]
    else:
        lines_prefix = [build_role_protocol(key)]
        lines_prefix.append(
            f"-- Role handbook: {ROLE_LABELS[key]} (roles/{ROLE_FILES[key]})")
        lines_prefix.append(_role_manual_read(key))
        skill_ids = _role_skill_ids(key)
    for sid in skill_ids:
        md, docs = load_skill_bundle(sid)
        if not md:
            continue
        lines_prefix.append(f"-- Skill instructions: {sid} (SKILL.md + READ documents)")
        lines_prefix.append(md)
        for d in docs:
            lines_prefix.append("-- Skill sub-document --")
            lines_prefix.append(d)
    shared_boundary = _skill_read("_shared/action_boundary.md")
    if shared_boundary:
        lines_prefix.append("-- Shared action boundary and execution semantics --")
        lines_prefix.append(shared_boundary)
    try:
        import config as _config
        ver = getattr(_config, "CTX_PREFIX_VERSION", "") or "ctx-v1"
    except Exception:
        ver = "ctx-v1"
    ver_line = (f"CTX_PREFIX=static/{ver}" if not key
                else f"CTX_PREFIX=static/{ver}-role-{key}")
    _STATIC_PREFIX_CACHE[key] = ver_line + "\n" + "\n".join(lines_prefix)
    return _STATIC_PREFIX_CACHE[key]
def render_skill_index(candidates: list[dict[str, Any]], role=None) -> str:
    """L-路由渲染: 候选 Skill 一行一条（ID|职责|score|路由理由）+ 边界摘要引用。

    candidates 来自 strategy.rule_router()（score>0 的 top-N，已按分排序）。
    role (T-20261218-005): role-specific tail / empty-candidate line; None
    keeps the legacy text byte-identical.
    """
    index = load_index()
    responsibilities: dict[str, str] = {}
    for line in index.splitlines():
        if line.startswith("#") or "|" not in line:
            continue
        parts = [p.strip() for p in line.split("|")]
        if len(parts) >= 4:
            responsibilities[f"{parts[0]}_{parts[1]}"] = parts[2]
    _role_on = isinstance(role, str) and role in ROLE_FILES
    lines = ["-- 全部 Skill 可自由选择（patch21 规则层已拆除：无打分/排序/滞回/候选过滤；以下仅为建议列表）"]
    if not candidates:
        lines.append("  未提供 Skill 列表；全部 Skill 规则与动作工具仍可用")
    for c in candidates:
        sid = c["skill_id"]
        resp = responsibilities.get(sid, "")
        lines.append(f"  {sid} | {resp} | {c['reason']}")
    lines.append("  (规则层已拆除：全部 Skill 规则已提供，无候选过滤/打分/排序/滞回；可按当前战况自由选择任一 Skill)")
    return "\n".join(lines)


def _render_owned_slice(observe: dict[str, Any], player_id: str) -> list[str]:
    lines: list[str] = []
    units = [u for u in observe.get("ownedUnits", []) if u.get("playerId") == player_id]
    lines.append(f"owned_count={len(units)}")
    lines.append("-- owned units (id | type | x,y | hp/max | busy | tasks)")
    for u in units[:40]:
        tasks = ";".join(
            str(t.get("kind", "?")) + (("/" + str(t.get("buildType"))) if t.get("buildType") else "")
            for t in (u.get("tasks") or []))
        lines.append(
            f"  {u.get('id','?')} | {u.get('type','?')} | {u.get('x',0):.0f},{u.get('y',0):.0f} | "
            f"{u.get('hp',0):.0f}/{u.get('maxHp',0):.0f} | busy={len(u.get('waypoints') or [])} | tasks=[{tasks}]")
    return lines


def render_slices(skill_id: str,
                  observe: dict[str, Any],
                  world_map: dict[str, Any],
                  menus_dict: dict[str, list[dict[str, Any]]],
                  player_id: str,
                  frame: int,
                  total_frames: float,
                  ledger: dict | None,
                  rejections: list[dict[str, Any]] | None) -> str:
    """Dynamic slices + ledger for the selected skill (§6.3 dynamic rows)."""
    lines: list[str] = []
    # W8' fix (DIAG-ROUTER-STARVATION-20261209 §1.2): same root cause as the
    # router — real credits live at observe["resources"]["credits"]; the old
    # top-level read showed the LLM credits=0 every cycle (skill path only;
    # build_context/W7 rollback path stays byte-frozen per C7).
    import strategy as _strategy
    credits = _strategy.read_credits(observe)
    progress = (frame / total_frames * 100.0) if total_frames else 0.0
    lines.append(f"frame={frame} progress={progress:.1f}% credits={credits} player={player_id}")

    # P1-2（AUDIT-20261221-001 H1）：单位分类只走 perception.split_own 单一事实源；
    # 旧内联过滤漏 refinery/repairBay（炼油厂/维修厂混入交战略矩阵）。
    _own = _perception.split_own(observe, player_id)
    units = _own["own"]
    enemies = _own["enemies"]
    builders = _own["builders"]
    factories = _own["factories"]
    extractors = _own["extractors"]
    combat = _own["combat"]

    def busy(u):
        return bool(u.get("waypoints") or u.get("tasks"))

    def hp_ratio(u):
        m = u.get("maxHp") or u.get("hp") or 0
        return float(u.get("hp") or 0) / float(m) if m else 1.0

    # 矿点排序锚点（D-20261212 §6-1 矿点切片截断修复）：优先己方指挥中心，
    # 其次任一己方单位；决策请求 coords 按距锚点由近到远输出再截断，避免
    # "近矿不可见 → 舍近求远"（原实现按 metalSpots 原序截 20 个）。
    # 纯数据供给层排序，不含"该建哪个"的决策语义；fail-soft。
    _anchor = None
    for _u in units:
        if str(_u.get("type", "")) == "commandCenter":
            try:
                _anchor = (float(_u.get("x")), float(_u.get("y")))
                break
            except (TypeError, ValueError):
                continue
    if _anchor is None:
        for _u in units:
            try:
                _anchor = (float(_u.get("x")), float(_u.get("y")))
                break
            except (TypeError, ValueError):
                continue

    def nearest_first(points, limit):
        """距 _anchor 由近到远排序后截断；无锚点/坏数据保持原序（fail-soft）。"""
        pts = list(points)
        if _anchor is not None:
            try:
                _ax, _ay = _anchor
                pts.sort(key=lambda p: (float(p[0]) - _ax) ** 2
                         + (float(p[1]) - _ay) ** 2)
            except (TypeError, ValueError):
                pass
        return pts[:limit]

    # 经济状态板（ARCH-20261210-003 §4.1-②）：40_production/20_expansion 两
    # 分支共用，esports B 组档位口径。ECON_BOARD_ENABLED=false 整块不渲染
    # （回滚开关，风格同 SKILL_LAYER_ENABLED 的 rollback-path 纪律）；
    # fail-soft：任何数据缺失按 '?' 占位，绝不抛异常。渲染位置：frame/credits
    # 行之后、owned units 之前（§4.1-②）。H1 修复口径：40_production 分支
    # 此前完全无空矿/矿机数/并行度/收入速率信息（prompt.py 代码核对证据，
    # 非 context_preview 前缀口径）。
    import config as _econ_config
    # 经济出口层单开关（ARCH-20261210-005 §6）：False = 出口事实行整块不渲染
    # 且 menus 行 (价N) 价格标注关闭（其余板行 byte-identical，单开关回滚）。
    _outlet_on = bool(getattr(_econ_config, "ECON_OUTLET_ENABLED", True))
    if _econ_config.ECON_BOARD_ENABLED and (skill_id in ("40_production", "20_expansion") or skill_id == "__all__"):
        _rate = _strategy.income_rate(ledger or {})
        _rate_txt = f"{_rate:+.0f}/s" if _rate is not None else "?"
        _idle_b = [u["id"] for u in builders if not busy(u)]
        # §4.6 可行动空矿（v1.1.0）：共享函数 actionable_free_spots，与 rule_router
        # 同一实现（防 F-IMPL-4 类口径分歧复发）。free 全集坐标仍渲染（信息面不删
        # 数据，只改"可行动"判定），排除点标注 [X]（敌情）/ [L]（折损）。
        _act, _excl_enemy, _excl_loss = _strategy.actionable_free_spots(
            observe, world_map, ledger, enemies)
        _free = sorted(list(_act) + list(_excl_enemy) + list(_excl_loss))
        _spots = world_map.get("metalSpots") or []
        _bl = set((ledger or {}).get("no_effect_blacklist") or ())
        _free_bl = sum(
            1 for (_sx, _sy) in _free
            if f"spot:({_sx:.0f},{_sy:.0f})" in _bl
            or f"({_sx:.0f},{_sy:.0f})" in _bl)
        # F-IMPL-4 口径统一（v1.1.0 §4.4-①/C19d）：板 factories 计数与逐厂 queue 行
        # 只统计 complete≥1 的建成工厂（== owned() 口径）；在建/烂尾工厂改独立
        # "建造中"行渲染（不再渲染幻影 idle 工厂）。
        # P1-2：`complete` 语义统一走 perception.is_complete（缺失字段=已建成，
        # 与 awareness._is_built 同源，不再出现"缺字段两边结论相反"）。
        _factories_done = [u for u in factories if _perception.is_complete(u)]
        _factories_inprog = []
        for u in factories:
            if _perception.is_complete(u):
                continue
            _pg = _perception.progress(u)
            if _pg is not None and _pg > 0.0:
                _factories_inprog.append(u)
        _qparts = []
        for _u in _factories_done[:6]:
            _q = _u.get("productionQueue")
            _qn = len(_q) if isinstance(_q, (list, tuple)) else -1
            _qparts.append(f"{_u.get('id', '?')}:{_qn}")
        _act_txt = ",".join("({:.0f},{:.0f})".format(x, y)
                            for x, y in nearest_first(_act, 30))
        lines.append("-- economy_board (经济状态板, esports B 组档位)")
        lines.append(f"credits={credits:.0f} 资金净流≈{_rate_txt}"
                     f"(近30s差分含支出,窗口={int(_econ_config.ECON_BOARD_INCOME_WINDOW_FRAMES)}帧; 非毛收入)")
        lines.append(f"factories={len(_factories_done)}(并行度{len(_factories_done)}) "
                     f"queue=[{','.join(_qparts)}]")
        # 建造中/烂尾工厂独立行（§4.4-①③：状态 = 建造中 / 已判烂尾(停滞N帧,续建尝试M次)
        # / 已判死建筑；数据源 = ledger.unfinished_builds / stalled_builds /
        # dead_buildings，与路由 P4 in_progress_factories 同源）
        _st_map = (ledger or {}).get("stalled_builds") or {}
        _uf_map = (ledger or {}).get("unfinished_builds") or {}
        _dead_ids = {str(x) for x in ((ledger or {}).get("dead_buildings") or [])}
        for _u in _factories_inprog[:3]:
            _uid = str(_u.get("id", "?"))
            if _uid in _dead_ids:
                _state = "已判死建筑"
            elif _uid in _st_map:
                _srec = _st_map[_uid]
                _age = max(0, int(frame - float(_srec.get("stalled_since", frame) or frame)))
                _state = (f"已判烂尾(停滞{_age}帧,"
                          f"续建尝试{int(_srec.get('resume_attempts', 0))}次)")
            elif _uid in _uf_map:
                _state = "建造中"
            else:
                _state = "建造中"
            lines.append(f"建造中: id={_uid} complete={float(_u.get('complete')):.2f} "
                         f"状态={_state}")
        lines.append(f"extractors={len(extractors)}/{len(_spots)} "
                     f"free_spots={len(_free)}(黑名单{_free_bl}) "
                     f"可行动={len(_act)}(敌情圈{len(_excl_enemy)} 折损{len(_excl_loss)}) "
                     f"coords=[{_act_txt}] idle_builders={len(_idle_b)}")
        if _excl_enemy or _excl_loss:
            _na_txt = ",".join(
                "({:.0f},{:.0f})[{}]".format(
                    x, y,
                    "X" if (x, y) in _excl_enemy else "L")
                for x, y in (list(_excl_enemy) + list(_excl_loss))[:12])
            lines.append(f"不可行动=[{_na_txt}]")
        # 烂尾信号行（§4.4-③/§4.1-② 新增）：工厂型 stalled 条目 → 烂尾事实行；
        # REQ-3/F-ARCH-3：续建尝试 ≥N 次无果或已判死 → 切死建筑事实行（M-15 净化）。
        for _uid, _srec in list(_st_map.items())[:2]:
            if not any(f in str((_srec or {}).get("type", "")) for f in ("landFactory", "airFactory", "seaFactory")):
                continue
            if _uid in _dead_ids:
                # M-15 板净化（§5）：死建筑事实行保留，放弃/第二工厂/CC 顶替规则
                # 迁 20_expansion SKILL.md §2 + building_priority.md。
                lines.append(f"死建筑: 工厂#{_uid} 续建无果")
                continue
            _sp = (_srec or {}).get("point") or {}
            _age = max(0, int(frame - float(_srec.get("stalled_since", frame) or frame)))
            _att = int(_srec.get("resume_attempts", 0))
            # M-15 板净化（§5）：保留事实段（id/complete/停滞帧/续建次数/坐标）；
            # 续建规则迁 20_expansion SKILL.md §2。
            lines.append(f"烂尾工厂: id={_uid} complete={float(_srec.get('complete', 0)):.2f} "
                         f"停滞{_age}帧(续建尝试{_att}次) "
                         f"坐标=({_sp.get('x', 0):.0f},{_sp.get('y', 0):.0f})")
        # 烂尾期生产出路行（§4.1-② v1.1.0）：无建成 idle 工厂且 CC idle 时渲染
        # （M-16 板净化：事实行保留，train 规则在 40_production SKILL.md）
        _fact_idle = [u for u in _factories_done if not busy(u)]
        if not _fact_idle:
            _idle_cc = [u["id"] for u in units
                        if str(u.get("type", "")) == "commandCenter" and not busy(u)
                        and any(a.get("displayType") in ("queueUnit", None)
                                and a.get("supported", True)
                                for a in menus_dict.get(str(u.get("id")), []))]
            if _idle_cc:
                lines.append(f"生产可用建筑: CC#{_idle_cc[0]}(idle) 菜单含 queueUnit")
        # M-13/M-14 板净化（§5）：扩张建议三分支删除（三态应对规则迁 20_expansion
        # SKILL.md §2；B01-B04 档位语义随迁）。板保留既有纯事实行（credits/可行动
        # 空矿/idle_builders 均在上方 extractors=... 行）。B15 数据源改纯事实行：
        # build 无进展 N 帧（>BUILD_WAIT_MAX_FRAMES 超限为事实性标注，阈值读
        # loaded params——RC-M1 方案 A / C21e 读点；应对规则在 20_expansion SKILL.md）。
        _bwait = _strategy.build_wait_age(ledger, frame)
        if _bwait is not None:
            _bmax = _strategy._params().get("BUILD_WAIT_MAX_FRAMES")
            if _bmax is not None and _bwait > float(_bmax):
                lines.append(f"build 无进展={_bwait:.0f}帧(>{float(_bmax):.0f},超限)")
            else:
                lines.append(f"build 无进展={_bwait:.0f}帧")
        # M-17：档位行迁 _shared/observe_fields.md（板只留事实；证据档位标注随数据字典）
        # 出口事实行（ARCH-20261210-005 §3.2 数据面 A）：economy_board 块尾追加。
        # 纯数据（菜单条目/菜单价/owned 计数/credits），无触发阈值、无建议语义
        # （C20g① 钉住）；数据源 = strategy.menu_outlet_fact_lines 共享实现
        # （§10，防 F-IMPL-4 类口径分歧）。ECON_OUTLET_ENABLED=false 整块不渲染。
        if _outlet_on and skill_id in ("40_production", "20_expansion"):
            lines.extend(_strategy.menu_outlet_fact_lines(
                observe, menus_dict, credits, ledger,
                _strategy.load_profile(), world_map))

    # owned units (compact; shared by all skills)
    lines.extend(_render_owned_slice(observe, player_id))

    # enemies
    lines.append(f"visible_enemies={len(enemies)}")
    for e in enemies[:30]:
        lines.append(f"  {e.get('id','?')} | {e.get('type','?')} | {e.get('x','?')},{e.get('y','?')} | hp={e.get('hp','?')}")

    # skill-specific derived slices
    if skill_id in ("10_opening_economy", "20_expansion") or skill_id == "__all__":
        spots = world_map.get("metalSpots") or []
        free = []
        # free_spots 逐点标注（ARCH-20261210-003 §4.1-② + v1.1.0 §4.6）：[BL]=黑名单
        # （坐标形键防御性匹配，fail-soft）+ [X]=敌情圈 / [L]=折损（可行动性口径，
        # 与经济板/路由共享 actionable_free_spots 实现）；坐标全集仍渲染（信息面
        # 不删数据）。ECON_BOARD_ENABLED=false 时全部标注关闭（回滚语义）。
        _bl_spots = (set((ledger or {}).get("no_effect_blacklist") or ())
                     if _econ_config.ECON_BOARD_ENABLED else set())
        _x_marks = {}
        if _econ_config.ECON_BOARD_ENABLED:
            _act2, _ex_enemy2, _ex_loss2 = _strategy.actionable_free_spots(
                observe, world_map, ledger, enemies)
            for s in _ex_enemy2:
                _x_marks[s] = "X"
            for s in _ex_loss2:
                _x_marks.setdefault(s, "L")
        for s in spots:
            try:
                sx, sy = float(s.get("x", 0)), float(s.get("y", 0))
            except (TypeError, ValueError, AttributeError):
                continue
            if all(((float(u.get("x", 0)) - sx) ** 2 + (float(u.get("y", 0)) - sy) ** 2) ** 0.5 >= 30.0
                   for u in extractors):
                _coord = f"({sx:.0f},{sy:.0f})"
                if _bl_spots and (f"spot:{_coord}" in _bl_spots or _coord in _bl_spots):
                    _coord += "[BL]"
                if _econ_config.ECON_BOARD_ENABLED:
                    _mark = _x_marks.get((sx, sy))
                    if _mark:
                        _coord += f"[{_mark}]"
                # (x, y, 文本) 三元组：排序用数值坐标，渲染保持原格式
                free.append((sx, sy, _coord))
        # F-IMPL-4 口径统一（v1.1.0 §4.4-①）：factories 计数只统计建成（complete≥1，
        # == owned() 口径）；在建/烂尾工厂不计入（C19d 钉）。
        _fact_done2 = [u for u in factories
                       if isinstance(u.get("complete"), (int, float))
                       and not isinstance(u.get("complete"), bool)
                       and float(u.get("complete")) >= 1]
        lines.append(f"extractors={len(extractors)} factories={len(_fact_done2)}")
        # 矿点切片（D-20261212 §6-1）：按距锚点（基地）由近到远输出 30 个，
        # 总数仍报全量；标注 [BL]/[X]/[L] 原样保留。
        _free_ranked = nearest_first(free, 30)
        lines.append(f"free_spots={len(free)} coords=[{','.join(c for _, _, c in _free_ranked)}]")
        lines.append(f"idle_builders={[u['id'] for u in builders if not busy(u)]}")
    if skill_id == "40_production" or skill_id == "__all__":
        # OP2 工厂生产视图（ARCH-20261210-002 v1.2.1 §4.4，H3 落点）：
        # 每工厂一行 queue/waypoints/tasks/状态/last_train，上限 6 行防膨胀。
        # F-IMPL-4 口径统一（v1.1.0 §4.4-①/C19d）：只渲染建成工厂（complete≥1），
        # 在建/烂尾工厂在"建造中"独立行渲染（不再出现幻影 idle 工厂行）。
        _fact_prod = [u for u in factories
                      if isinstance(u.get("complete"), (int, float))
                      and not isinstance(u.get("complete"), bool)
                      and float(u.get("complete")) >= 1]
        lines.append("-- factories (生产视图)  id | type | queue | wp | tasks | 状态 | last_train")
        for u in _fact_prod[:6]:
            uid = str(u.get("id", "?"))
            q = u.get("productionQueue")
            if isinstance(q, (list, tuple)):
                qn, qtxt = len(q), ",".join(
                    str(it.get("actionId") or it.get("producedType") or it.get("kind") or "?")
                    if isinstance(it, dict) else str(it)
                    for it in list(q)[:3])
            else:
                qn, qtxt = -1, "?"   # 字段缺失 → 未知（gate/fold 侧保守不豁免）
            wpn = len(u.get("waypoints") or [])
            tskn = len(u.get("tasks") or [])
            if qn > 0:
                state = "PRODUCING"
            elif wpn or tskn:
                state = "BUSY"
            else:
                state = "IDLE" if qn >= 0 else "IDLE?"
            watch = ((ledger or {}).get("produce_watch") or {}).get(uid) if ledger else None
            idle_txt = "?"
            if isinstance(watch, dict):
                lpf = watch.get("last_progress_frame")
                if isinstance(lpf, (int, float)):
                    idle_txt = f"{max(0, int(frame - lpf))} 帧"
            rec = ((ledger or {}).get("actor_last_intent") or {}).get(uid) if ledger else None
            if isinstance(rec, dict) and rec.get("kind") == "produce":
                last_train = f"produce/{rec.get('effect')}@{rec.get('frame')}"
            else:
                last_train = "-"
            queue_disp = f"{qn}({qtxt})" if qn > 0 else str(qn)
            lines.append(
                f"  {uid} | {u.get('type', '?')} | queue={queue_disp} | wp={wpn} | tasks={tskn} "
                f"| {state} {idle_txt} | last_train={last_train}")
    if skill_id == "30_tech_upgrade" or skill_id == "__all__":
        # §4-1 切片口径统一（顺带修复，登记）：与路由 P7 共享 _menu_entry_is_upgrade
        # 扩展 matcher + valid 口径（ECON_OUTLET_ENABLED 门一致；busy 跳过随回滚口径）。
        _p7_ext = bool(getattr(_econ_config, "ECON_OUTLET_ENABLED", True))
        ups = []
        for u in factories + extractors:
            if not _p7_ext and busy(u):
                continue
            for a in menus_dict.get(str(u.get("id")), []):
                if (_strategy._menu_entry_is_upgrade(a, extended=_p7_ext)
                        and a.get("visible") is True and a.get("locked") is False
                        and a.get("available") is True and a.get("supported", True)):
                    ups.append(f"{u['id']}:{a.get('actionId')}")
                    break
        lines.append(f"upgradable=[{','.join(ups[:10])}]")
    if skill_id == "80_logistics" or skill_id == "__all__":
        # M-32c（RC-M3）：字面 0.9 改读 loaded params（defaults.md 权威，缺键 →
        # fail-visible 空切片 + audit）；M-32：约束文本迁 80_logistics SKILL.md
        # §2 禁令（切片只剩事实行——空集事实 + 计数）。
        _rhp = _strategy._params().get("REPAIR_HP_RATIO")
        if _rhp is None:
            _strategy._audit({"note": "profile_load_failed",
                              "missing_key": "REPAIR_HP_RATIO",
                              "site": "render_slices.damaged"})
            damaged = []
            _rhp_txt = "?"
        else:
            _rhp = float(_rhp)
            damaged = sorted(
                (u for u in units
                 if (str(u.get("type", "")) == "builder" or "Factory" in str(u.get("type", "")))
                 and hp_ratio(u) < _rhp),
                key=hp_ratio)
            _rhp_txt = f"{_rhp:g}"
        lines.append(f"-- damaged[] (builder∪工厂, hp<{_rhp_txt}max, hp-asc; cooldown/blacklist 已过滤)")
        for u in damaged[:10]:
            lines.append(f"  {u.get('id')} | {u.get('type')} | hp={u.get('hp',0):.0f}/{u.get('maxHp',0):.0f}")
        if not damaged:
            lines.append(f"  (empty — damaged[] 空集,计数=0)")
        if skill_id != "__all__":
            # __all__ 下 10/20 切片已输出同一 idle_builders 行，避免重复
            lines.append(f"idle_builders={[u['id'] for u in builders if not busy(u)]}")
    if skill_id in ("60_defense", "90_emergency") or skill_id == "__all__":
        if units and enemies:
            prox = sorted(
                ((min((_dist2(e, b) for b in units), default=1e9), e) for e in enemies),
                key=lambda x: x[0])[:6]
            lines.append("-- enemy_proximity (敌距最近己方单位 px)")
            for d, e in prox:
                lines.append(f"  敌#{e.get('id')}({e.get('type')}) d={d:.0f}")
    if skill_id == "70_combat_attack" or skill_id == "__all__":
        # M-32b（RC-M3）：切片标题只留事实行（距离门槛约束文本在 70_combat_attack
        # SKILL.md §2 步骤 2 既有条款）；ENGAGE_RANGE 数值插值读 loaded params。
        _eng = _strategy._params().get("ENGAGE_RANGE")
        _eng_txt = f"{float(_eng):g}" if _eng is not None else "?"
        lines.append(f"-- engage matrix (敌距 idle 战斗单位 px, ENGAGE_RANGE={_eng_txt})")
        for u in combat[:8]:
            if busy(u):
                continue
            ds = sorted((_dist2(e, u), str(e.get("id"))) for e in enemies)[:4]
            lines.append(f"  {u['id']}({u.get('type')}) -> " + ", ".join(f"#{i}:{d:.0f}px" for d, i in ds))
    if skill_id == "50_recon" or skill_id == "__all__":
        spots_txt = ",".join("({:.0f},{:.0f})".format(float(s.get("x", 0)), float(s.get("y", 0)))
                             for s in (world_map.get("metalSpots") or [])[:12])
        lines.append(f"metal_spots=[{spots_txt}]")

    # menus (compact, only for actors relevant to production skills)
    if skill_id in ("10_opening_economy", "20_expansion", "40_production", "30_tech_upgrade") or skill_id == "__all__":
        lines.append("-- menus (all visible items; submit/now/locked facts, buildable via build tool)")
        # menus 行 (价N) 价格标注（ARCH-20261210-005 §6-② 数据面 A 纯数据标注，
        # schema 不变）：queueUnit 条目 cost.known=true 时追加 (价credits)；
        # ECON_OUTLET_ENABLED=false 时不标注（回滚 = 原渲染逐字节等价）。
        def _price_tag(a):
            if not _outlet_on:
                return ""
            c = a.get("cost")
            if isinstance(c, dict) and c.get("known"):
                try:
                    v = float(c.get("credits"))
                    return f"(价{int(v)})" if float(v).is_integer() else f"(价{v:g})"
                except (TypeError, ValueError):
                    return ""
            return ""
        for uid, acts in menus_dict.items():
            def _status(a):
                submit_status = ("yes" if a.get("available") is True else
                                 "no" if a.get("available") is False else "?")
                now_status = ("yes" if a.get("availableNow") is True else
                              "no" if a.get("availableNow") is False else "?")
                locked_status = ("yes" if a.get("locked") is True else
                                 "no" if a.get("locked") is False else "?")
                return f"submit={submit_status},now={now_status},locked={locked_status}"
            usable = [(str(a.get("actionId", "?")) + _price_tag(a) + f"[{_status(a)}]")
                      for a in acts if a.get("supported", True)][:12]
            buildable = [f"{a.get('actionId')}->{a.get('buildType') or a.get('producedType')}[{_status(a)}]"
                         for a in acts if a.get("actionType") == "placeBuilding" or a.get("buildType")][:10]
            unsupported = [f"{a.get('actionId')}({a.get('supportReason', 'unsupported')})"
                           for a in acts if not a.get("supported", True)][:8]
            if usable or buildable or unsupported:
                lines.append(f"  {uid}: actions=[{','.join(usable)}] buildable=[{','.join(map(str, buildable))}] unsupported=[{','.join(unsupported)}]")

    # 出口事实行（30_tech_upgrade/60_defense 数据切片字段，§5-①④：板经济块
    # 不覆盖这两个技能，共享同一 menu_outlet_fact_lines 实现作为独立小节渲染；
    # 纯数据无建议语义，ECON_OUTLET_ENABLED=false 不渲染）。
    if (skill_id in ("30_tech_upgrade", "60_defense") or skill_id == "__all__") and _outlet_on:
        lines.append("-- outlet facts (出口事实, 纯数据)")
        lines.extend(_strategy.menu_outlet_fact_lines(
            observe, menus_dict, credits, ledger,
            _strategy.load_profile(), world_map))

    # ledger (≤6 lines, §8.2)
    if ledger is not None:
        import strategy as _strategy  # local import to avoid cycle at module load
        lines.extend(_strategy.ledger_context_lines(ledger))

    # rejections feedback (cap 5, same as W7)
    if rejections:
        lines.append(f"-- recent_rejections ({len(rejections)})")
        for r in rejections[:5]:
            lines.append(f"  [{r.get('tool','?')}] action={r.get('action_id', r.get('actor','?'))} reason={str(r.get('reason',''))[:120]}")

    return "\n".join(lines)


def _dist2(a, b) -> float:
    try:
        return ((float(a.get("x", 0)) - float(b.get("x", 0))) ** 2
                + (float(a.get("y", 0)) - float(b.get("y", 0))) ** 2) ** 0.5
    except (TypeError, ValueError):
        return 1e9


def build_skill_context(candidates: list[dict[str, Any]],
                        skill_id: str | None,
                        observe: dict[str, Any],
                        world_map: dict[str, Any],
                        menus_dict: dict[str, list[dict[str, Any]]],
                        ledger: dict | None,
                        rejections: list[dict[str, Any]] | None,
                        player_id: str,
                        frame: int,
                        total_frames: float) -> str:
    """Per-cycle skill context: route suggestions + all Skill rules + all slices.

    The previous cycle's skill_id is retained for call-site compatibility; it
    does not limit which rules or battlefield facts the LLM receives.
    """
    lines: list[str] = []
    try:
        import awareness as _awareness
        _panel = str(_awareness.render_awareness_panel(
            observe, player_id, role=None, ledger=ledger,
            menus=menus_dict) or "").strip()
        if _panel:
            lines.append(_panel)
    except Exception:
        pass
    lines.append(render_skill_index(candidates))
    # Give the LLM every rule document before it chooses this cycle's Skill.
    # Candidate routing and the previous cycle's selection must not hide a
    # Skill or its policy from the current decision.
    try:
        import strategy as _strategy
        skill_ids = list(_strategy.SKILL_ROUTE_ORDER) + ["99_fallback"]
    except Exception:
        skill_ids = [
            "10_opening_economy", "20_expansion", "30_tech_upgrade",
            "40_production", "50_recon", "60_defense",
            "70_combat_attack", "75_raid", "80_logistics", "90_emergency", "99_fallback",
        ]
    for sid in skill_ids:
        md, docs = load_skill_bundle(sid)
        if not md:
            try:
                import strategy as _strategy
                _strategy._audit({
                    "note": "skill_load_failed", "skill_id": sid,
                    "candidates_snapshot": [c.get("skill_id") for c in (candidates or [])]})
            except Exception:
                pass
            continue
        lines.append(f"-- Skill instructions: {sid} (SKILL.md + READ documents)")
        lines.append(md)
        for d in docs:
            lines.append("-- Skill sub-document --")
            lines.append(d)
    # Shared execution semantics are part of the Skill policy. Load them once
    # after the ten Skill bundles so same-actor replace behavior is visible to
    # the LLM without introducing a client-side action gate.
    shared_boundary = _skill_read("_shared/action_boundary.md")
    if shared_boundary:
        lines.append("-- Shared action boundary and execution semantics --")
        lines.append(shared_boundary)
    lines.append("-- dynamic battlefield facts (all Skill slices)")
    lines.append(render_slices("__all__", observe, world_map,
                               menus_dict, player_id, frame, total_frames,
                               ledger, rejections))
    return "\n".join(lines)


# V4 role filter — 单一定义（ARCH-20261210-002 v1.2.1 §4.6-③(a)：漂移版
# :614-630 的重复定义（dir() 兜底版）已删除；文件尾部保留唯一一份
# SKILLS_ECONOMY/SKILLS_MILITARY/filter_skills_by_role/get_system_prompt_for_role，
# 其 get_system_prompt_for_role 直接引用模块级常量，无 dir() 技巧）。

# Deprecated since T-20261218-005: kept for compatibility (legacy callers);
# history role prefixes use roles/*.md via build_role_protocol() instead.
SYSTEM_PROMPT_ECONOMY = '''【你是 DAEMON A · 后勤部长】
只管建厂开矿产兵。不调兵不打仗（那是 B 的事）。

## 规则
- 开局先开矿建工厂，然后狂产兵
- train 必须带 purpose：expand/build/recon/attack/defend
- 工厂可以连续 train 相同单位（队列追加）
- Credits > 2000 扩厂，> 5000 猛产
- 看见敌人？继续产兵！B 管打仗'''

SYSTEM_PROMPT_MILITARY = '''【你是 DAEMON B · 总司令】
只管侦察调兵打仗。不建厂不开矿（那是 A 的事）。

## 规则
- 有明确目标先打敌经济/生产（builder/矿/厂/CC）；attack_unit 只用于挡路/近身/可击杀威胁，不默认先打战斗单位；窗口开必须真的发 attack_move/attack
- 上下文 ownedUnits 带 purpose 字段。purpose=attack 的坦克直接派去打
- visible_enemies 段有敌人坐标 id/type/x,y
- anchor 行有基地位置。对称地图敌人大概率在对称点
- map 的 metal_spots 坐标 = 敌人可能出没的矿点
- 没有侦察兵就发 query 查自己有啥可调度的'''


# ---------------------------------------------------------------------------
# Dynamic context + last-cycle receipts (DESIGN-20261218-B11-CTX-CACHE).
# history mode: system=build_static_prefix(), user=build_dynamic_context()
#   + "\n" + render_last_receipt(...). No skill docs here (they live in the
#   static prefix). build_skill_context() above is the LEGACY full-inject
#   path and stays unchanged for B11_CTX_MODE=legacy.
# ---------------------------------------------------------------------------


def build_dynamic_context(
    candidates,
    observe,
    world_map,
    menus_dict,
    ledger,
    rejections,
    player_id,
    frame,
    total_frames,
    role=None,
    receipts=None,
) -> str:
    """Per-cycle dynamic tail: awareness panel + route suggestions + all battlefield slices."""
    lines_dyn: list[str] = []
    try:
        import awareness as _awareness
        _panel = str(_awareness.render_awareness_panel(
            observe, player_id, role=role, ledger=ledger,
            menus=menus_dict, receipts=receipts) or "").strip()
        if _panel:
            lines_dyn.append(_panel)
    except Exception:
        pass
    lines_dyn.append(render_skill_index(candidates, role=role))
    lines_dyn.append("-- dynamic battlefield facts (all Skill slices)")
    lines_dyn.append(render_slices("__all__", observe, world_map,
                                   menus_dict, player_id, frame, total_frames,
                                   ledger, rejections))
    return "\n".join(lines_dyn)


def _render_last_receipt_legacy(receipts, max_rows: int = 10) -> str:
    """Pre-change receipt renderer (byte-equivalent legacy/rollback path).

    v2 deposit writes status="pending"; in legacy mode that maps to "200 OK"
    so `B11_RECEIPT_MODE=legacy` reproduces the old behaviour byte-for-byte
    (ARCH-20261218-003 §5.2 / REVIEW M6).
    """
    lines_rc = ["-- last receipts (global, ~60s, reference only -- avoid blind repeats)"]
    if not receipts:
        lines_rc.append("  (no recent submissions)")
        return "\n".join(lines_rc)
    grouped = {}   # fp -> {count, first}
    for r in receipts:
        fp = r.get("fp") or f"{r.get('kind')}:{r.get('detail')}"
        g = grouped.setdefault(fp, {"count": 0, "first": r})
        g["count"] += 1
        grouped[fp] = g
    rows = 0
    for fp, g in grouped.items():
        if rows >= max_rows:
            break
        r = g["first"]
        st = r.get("status")
        status_txt = "200 OK" if st in ("ok", "pending") else (
            f"400 rejected: {r.get('reason')}" if st == "rejected"
            else r.get("status", "?"))
        detail = r.get("detail") or fp
        mult = f" x{g['count']}" if g["count"] > 1 else ""
        lines_rc.append(f"  [{r.get('kind')}] {detail}{mult} -> {status_txt} "
                        f"(daemon {r.get('daemon','?')})")
        rows += 1
    return "\n".join(lines_rc)


_RECEIPT_SEMANTIC_HEADER = (
    "-- recent actions (global, newest first; facts only -- "
    "use these states when choosing the next action)")


def _receipt_clean(text, limit: int = 72) -> str:
    s = re.sub(r"[\x00-\x1f\x7f]+", " ", str(text if text is not None else ""))
    s = re.sub(r"\s+", " ", s).strip()
    return s[:limit]


def _receipt_status_txt(r) -> str:
    """Map a receipt row to its semantic status text (ARCH-20261218-003 §6.2)."""
    st = r.get("status")
    http = r.get("http")
    reason = _receipt_clean(r.get("reason") or "", 64)
    if st is None or st == "pending":
        return "pending"
    if st == "ok":
        return f"{http} accepted" if isinstance(http, int) else "200 accepted"
    if st == "rejected":
        if isinstance(http, int):
            return f"{http} rejected: {reason}" if reason else f"{http} rejected"
        return f"rejected: {reason}" if reason else "rejected"
    if st == "dropped":
        return f"dropped: {reason}" if reason else "dropped"
    return _receipt_clean(st, 24) or "?"


def render_last_receipt(receipts, max_rows: int = 10, mode: str = "legacy",
                        max_chars: int = 1600, ttl_sec: float = 90.0,
                        now_ts=None) -> str:
    """Render cross-daemon recent-action receipts (facts only, never a gate).

    mode="legacy" (default; byte-equivalent old output), "semantic" (v2:
    canonical sig + real status + grouped xN + daemon/frame), or "off".
    receipts: list of dicts, newest first.
    """
    if mode == "off":
        return ""
    if mode != "legacy" and mode != "semantic":
        mode = "semantic"   # REVIEW L4: unknown mode -> semantic (same as config.py)
    if mode == "legacy":
        return _render_last_receipt_legacy(receipts, max_rows=max_rows)
    if max_rows is None or max_rows <= 0:
        return ""
    if now_ts is None:
        now_ts = time.time()
    grouped = {}
    order = []
    for r in receipts or []:
        if ttl_sec and ttl_sec > 0:
            ts = r.get("ts")
            if isinstance(ts, (int, float)) and (now_ts - ts) > ttl_sec:
                continue
        key = r.get("sig") or r.get("fp") or f"{r.get('kind')}:{r.get('detail')}"
        g = grouped.get(key)
        if g is None:
            g = grouped[key] = {"rep": r, "count": 0, "daemons": []}
            order.append(key)
        g["count"] += 1
        d = r.get("daemon")
        if d and d not in g["daemons"]:
            g["daemons"].append(d)
    lines_rc = [_RECEIPT_SEMANTIC_HEADER]
    if not order:
        lines_rc.append("  (no recent actions)")
        return "\n".join(lines_rc)
    for key in order[:max_rows]:
        g = grouped[key]
        r = g["rep"]
        status_txt = _receipt_status_txt(r)
        mult = f", x{g['count']}" if g["count"] > 1 else ""
        dl = "+".join(sorted(g["daemons"])) if g["daemons"] else "?"
        fr = r.get("frame")
        ftxt = f", f{fr}" if isinstance(fr, int) else ""
        if r.get("sig"):
            body = f"{_receipt_clean(r.get('sig'), 72)} -> {status_txt}"
        elif r.get("kind") in ("scope_rejected", "validation_rejected"):
            # meta rejections carry fp=tool name; if absent omit the label
            fpv = r.get("fp")
            body = f"{_receipt_clean(fpv, 72)} -> {status_txt}" if fpv else status_txt
        else:
            label = _receipt_clean(r.get("kind") or r.get("fp") or key, 72)
            body = f"{label} -> {status_txt}"
        lines_rc.append(f"  {len(lines_rc)}. {body} "
                        f"[daemon {dl}{mult}{ftxt}]")
    if max_chars and max_chars > 0:
        kept = []
        for i, ln in enumerate(lines_rc):
            if i == 0:
                kept.append(ln[:max_chars])
                continue
            cand = "\n".join(kept + [ln])
            if len(cand) > max_chars:
                break
            kept.append(ln)
        lines_rc = kept
    return "\n".join(lines_rc)
# patch21（2026-12-21）：拆规则层——两个角色都可用全部 Skill；角色手册只作侧重点建议，不再做技能白名单过滤。
ALL_SKILL_IDS = {"15_land_winner_opening", "10_opening_economy", "20_expansion", "30_tech_upgrade", "40_production", "50_recon", "60_defense", "70_combat_attack", "75_raid", "80_logistics", "90_emergency"}
SKILLS_ECONOMY = set(ALL_SKILL_IDS)
SKILLS_MILITARY = set(ALL_SKILL_IDS)

def filter_skills_by_role(skill_ids, role):
    # patch21：规则层已拆除，不再按角色过滤 Skill（恒等返回）。
    return skill_ids

def get_system_prompt_for_role(role):
    if role == "economy": return SYSTEM_PROMPT_ECONOMY
    if role == "military": return SYSTEM_PROMPT_MILITARY
    return SYSTEM_PROMPT
