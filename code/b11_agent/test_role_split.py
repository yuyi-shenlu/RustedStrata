# -*- coding: utf-8 -*-
"""Independent unit tests for T-20261218-005 role split
(ARCH-20261218-005-ROLE-SPLIT v1.2.1 §8.2, T01–T13).

Run on the server branch:
    PYTHONDONTWRITEBYTECODE=1 python3 -B test_role_split.py

No pytest dependency; pure-function assertions + one stub-LLM runtime test.
Exit code 0 iff every check passes.
"""
import ast
import hashlib
import itertools
import json
import os
import shutil
import sys
import tempfile
import threading
import time
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
for _cand in ("/root/rw/b09_probe/sdk/agent-sdk",):
    if os.path.isdir(_cand) and os.path.isfile(os.path.join(_cand, "client.py")):
        os.environ["AGENT_SDK_PATH"] = _cand
        break
os.environ["B11_SKILLS_DIR"] = os.path.join(HERE, "skills")
os.environ.setdefault("B11_GAME_MODE", "duel")
os.environ.pop("B11_ROLE_SPLIT", None)
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import prompt as prompt_mod  # noqa: E402
import strategy as strategy_mod  # noqa: E402
import tools as tools_mod  # noqa: E402
import config as config_mod  # noqa: E402
import agent as agent_mod  # noqa: E402

RESULTS = []
BASE_SHA = "0f941c1807ba499aae09c3412b1ee918f0802aa9b1eeefe77e799985fbec1305"
BASE_LEN = 48534
GOLD_INDEX_SHA = "994861202c4a127d67720af113d5b9a981d0ddae0bda262b399697816ebcbb72"
GOLD_CTX_SHA = "876f9ac98f0761351dd33fb4137b1f9f41cb309ed58299e7345468edb300e055"
BANNED = ["[ai]", "reclaim", "load_into", "load_up", "rally", "系统会拒绝",
          "200 即成功", "永远不做", "必须等待", "禁止选择候选外"]
SKELETON = ["角色定位与归属", "每周期动作纪律", "主循环", "工具调用与参数纪律",
            "被拒与无效果的处理", "共享回执", "模式差异与参数出处", "证据等级"]
COMMON_KW = ["select_skill", "note", "400", "404", "回执", "daemon A", "daemon B",
             "L3", "99_fallback"]


def check(name, ok, detail=""):
    RESULTS.append((name, bool(ok)))
    print(("PASS " if ok else "FAIL ") + name
          + ((" -- " + str(detail)) if (detail and not ok) else ""))


def run(name, fn):
    try:
        ok, detail = fn()
    except Exception as exc:  # never abort the whole file on one failure
        ok, detail = False, "exc=%r" % (exc,)
    check(name, ok, detail)


def sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def manual(role):
    p = os.path.join(getattr(config_mod, "ROLES_DIR", ""), prompt_mod.ROLE_FILES[role])
    if not os.path.isfile(p):
        return ""
    with open(p, "r", encoding="utf-8") as f:
        return f.read()


def has_title(text, sid):
    return ("-- Skill instructions: %s (SKILL.md + READ documents)" % sid) in text


def unit(uid, utype, x, y, hp, maxhp):
    return {"id": uid, "type": utype, "x": x, "y": y, "hp": hp, "maxHp": maxhp,
            "playerId": "0", "complete": 1, "waypoints": []}


def observe_rt():
    return {"playerId": "0", "credits": 20000, "frame": 5000,
            "ownedUnits": [
                unit("3", "commandCenter", 990, 1670, 4000, 4000),
                unit("135", "builder", 990, 1730, 170, 170),
                unit("10", "landFactory", 850, 1700, 800, 4700),
                unit("7", "extractorT1", 1070, 1790, 800, 800),
                unit("8", "extractorT1", 1590, 1050, 800, 800)],
            "visibleEnemies": []}


# ---------------------------------------------------------------- T01 config
def t01():
    ok = (getattr(config_mod, "ROLE_SPLIT", "0") == "0"
          and os.path.isdir(getattr(config_mod, "ROLES_DIR", ""))
          and getattr(config_mod, "ROLES_DIR", "").endswith(os.path.join("b11_agent", "roles")))
    return ok, "ROLE_SPLIT=%r ROLES_DIR=%r" % (getattr(config_mod, "ROLE_SPLIT", None),
                                                getattr(config_mod, "ROLES_DIR", None))


# ---------------------------------------------------------------- T02 manuals
def t02():
    bad = []
    for role, first in (("economy", "# 经济部长手册（economy_commander.md）"),
                        ("military", "# 军事部长手册（military_commander.md）")):
        txt = manual(role)
        if not (2500 <= len(txt) <= 7000):
            bad.append("%s len=%d" % (role, len(txt)))
        if txt.splitlines()[:1] != [first]:
            bad.append("%s first line" % role)
        for kw in SKELETON:
            if not any(ln.startswith("## ") and kw in ln for ln in txt.splitlines()):
                bad.append("%s skeleton %s" % (role, kw))
        for kw in COMMON_KW:
            if kw not in txt:
                bad.append("%s kw %s" % (role, kw))
        for b in BANNED:
            if b in txt:
                bad.append("%s banned %s" % (role, b))
    return not bad, bad


# ---------------------------------------------------------------- T03 baseline
def t03():
    base = prompt_mod.build_static_prefix()
    return (len(base) == BASE_LEN and sha(base) == BASE_SHA
            and prompt_mod.build_static_prefix(None) == base
            and prompt_mod.build_static_prefix() == base), "len=%d" % len(base)


# ---------------------------------------------------------------- T04 prefixes
def t04():
    econ = prompt_mod.build_static_prefix("economy")
    mil = prompt_mod.build_static_prefix("military")
    ok = ("CTX_PREFIX=static/ctx-v1-role-economy" in econ
          and "-- Role handbook: A·经济部长 (roles/economy_commander.md)" in econ
          and manual("economy") in econ
          and all(has_title(econ, s) for s in ("10_opening_economy", "20_expansion",
                                               "40_production", "30_tech_upgrade", "99_fallback"))
          and all(not has_title(econ, s) for s in ("50_recon", "60_defense",
                                                   "70_combat_attack", "80_logistics", "90_emergency"))
          and "CTX_PREFIX=static/ctx-v1-role-military" in mil
          and "-- Role handbook: B·军事部长 (roles/military_commander.md)" in mil
          and manual("military") in mil
          and all(has_title(mil, s) for s in ("90_emergency", "60_defense", "70_combat_attack",
                                              "80_logistics", "50_recon", "99_fallback"))
          and all(not has_title(mil, s) for s in ("10_opening_economy", "20_expansion",
                                                   "30_tech_upgrade", "40_production"))
          and econ != mil)
    return ok, "econ=%d mil=%d" % (len(econ), len(mil))


# ---------------------------------------------------------------- T05 determinism
def t05():
    econ = prompt_mod.build_static_prefix("economy")
    mil = prompt_mod.build_static_prefix("military")
    e_sha, m_sha = sha(econ), sha(mil)
    prompt_mod._STATIC_PREFIX_CACHE.clear()
    econ2 = prompt_mod.build_static_prefix("economy")
    mil2 = prompt_mod.build_static_prefix("military")
    dyn = [t for t in ("frame=", "progress=", "credits=") if t in econ or t in mil]
    iso = [m for m in __import__("re").findall(r"\d{4}-\d{2}-\d{2}", econ + mil)]
    ok = (sha(econ2) == e_sha and sha(mil2) == m_sha and econ2 == econ and mil2 == mil
          and econ != mil and not dyn and not iso
          and 20000 <= len(econ) < BASE_LEN and 20000 <= len(mil) < BASE_LEN)
    return ok, "dyn=%s iso=%s len=%d/%d" % (dyn, iso[:3], len(econ), len(mil))


# ---------------------------------------------------------------- T06 filtering
def t06():
    save = (config_mod.CTX_MODE, config_mod.ROLE_SPLIT)
    sp = [{"skill_id": "40_production", "score": 58, "reason": "x"},
          {"skill_id": "60_defense", "score": 30, "reason": "y"},
          {"skill_id": "70_combat_attack", "score": 80, "reason": "z"}]
    try:
        config_mod.CTX_MODE, config_mod.ROLE_SPLIT = "history", "1"
        a_p, a_c = agent_mod._apply_role_split("A", "BASE", sp)
        b_p, b_c = agent_mod._apply_role_split("B", "BASE", sp)
        n_p, n_c = agent_mod._apply_role_split("A", "BASE", None)
        e_p, e_c = agent_mod._apply_role_split("A", "BASE", [{"skill_id": "90_emergency", "score": 1, "reason": "e"}])
        config_mod.CTX_MODE = "legacy"
        l_p, l_c = agent_mod._apply_role_split("A", "BASE", sp)
        config_mod.CTX_MODE, config_mod.ROLE_SPLIT = "history", "0"
        o_p, o_c = agent_mod._apply_role_split("A", "BASE", sp)
        config_mod.ROLE_SPLIT = "yes"
        y_p, y_c = agent_mod._apply_role_split("A", "BASE", sp)
    finally:
        config_mod.CTX_MODE, config_mod.ROLE_SPLIT = save
    ok = (a_p == "BASE" and [c["skill_id"] for c in a_c] == ["40_production"]
          and b_p == "BASE" and [c["skill_id"] for c in b_c] == ["60_defense", "70_combat_attack"]
          and n_p == "BASE" and n_c is None
          and e_p == "BASE" and e_c == []
          and l_p == "BASE" and l_c == sp
          and o_p == "BASE" and o_c == sp
          and y_p == "BASE" and y_c == sp
          and prompt_mod.filter_skills_by_role(
              {"10_opening_economy", "40_production", "60_defense", "70_combat_attack",
               "90_emergency", "99_fallback"}, "economy")
          == {"10_opening_economy", "40_production", "99_fallback"}
          and prompt_mod.filter_skills_by_role(
              {"10_opening_economy", "40_production", "60_defense", "70_combat_attack",
               "90_emergency", "99_fallback"}, "military")
          == {"60_defense", "70_combat_attack", "90_emergency", "99_fallback"})
    return ok, "A=%s B=%s" % ([c["skill_id"] for c in a_c], [c["skill_id"] for c in b_c])


# ---------------------------------------------------------------- T07 resolution
def t07():
    cases = (
        agent_mod._role_resolution("A", role_split="1", ctx_mode="history", skill_layer=True, manuals_exist=True),
        agent_mod._role_resolution("B", role_split="1", ctx_mode="history", skill_layer=True, manuals_exist=True),
        agent_mod._role_resolution("A", role_split="0"),
        agent_mod._role_resolution("A", role_split="1", ctx_mode="legacy"),
        agent_mod._role_resolution("A", role_split="1", ctx_mode="history", skill_layer=False),
        agent_mod._role_resolution("A", role_split="1", ctx_mode="history", manuals_exist=False),
        agent_mod._role_resolution("C11", role_split="1"),
    )
    expect = (("economy", "ok"), ("military", "ok"), (None, "split_off"), (None, "legacy_ctx"),
              (None, "skill_layer_off"), (None, "manual_missing"), (None, "unknown_daemon"))
    return cases == expect, str(cases)


# ---------------------------------------------------------------- T08 golden
def t08():
    cands = [{"skill_id": "80_logistics", "score": 70, "reason": "受损builder"},
             {"skill_id": "60_defense", "score": 30, "reason": "敌近基地"}]
    obs = {"playerId": "0", "credits": 5000, "frame": 5000,
           "ownedUnits": [unit("135", "builder", 990, 1730, 170, 170),
                          unit("10", "landFactory", 850, 1700, 800, 4700)],
           "visibleEnemies": []}
    kw = dict(observe=obs, world_map={"metalSpots": [], "width": 2000, "height": 2000},
              menus_dict={}, ledger=strategy_mod.new_ledger(), rejections=[],
              player_id="0", frame=5000, total_frames=225000)
    idx = prompt_mod.render_skill_index(cands)
    ctx_none = prompt_mod.build_dynamic_context(candidates=cands, role=None, **kw)
    ctx_plain = prompt_mod.build_dynamic_context(candidates=cands, **kw)
    idx_role = prompt_mod.render_skill_index(cands, role="economy")
    ok = (sha(idx) == GOLD_INDEX_SHA and sha(ctx_none) == GOLD_CTX_SHA
          and ctx_none == ctx_plain
          and "以上为本角色 Skill 路由建议" in idx_role
          and "以上为本角色 Skill 路由建议" not in idx)
    return ok, "idx=%s ctx=%s" % (sha(idx)[:12], sha(ctx_none)[:12])


# ---------------------------------------------------------------- T09 audit shape
def t09():
    src = open(os.path.join(HERE, "agent.py"), "r", encoding="utf-8").read()
    tree = ast.parse(src)
    dl = None
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == "daemon_loop":
            dl = node
            break
    four = {"role", "prefix_sha16", "prefix_len", "cand_ids"}
    if_role_dict = False
    else_dict = False
    if dl is not None:
        for node in ast.walk(dl):
            if isinstance(node, ast.If):
                t = node.test
                is_role = ((isinstance(t, ast.Name) and t.id == "_role")
                           or (isinstance(t, ast.Compare) and isinstance(t.left, ast.Name)
                               and t.left.id == "_role"))
                for sub in ast.walk(node):
                    if isinstance(sub, ast.Call) and isinstance(sub.func, ast.Name) \
                            and sub.func.id == "audit" and sub.args and isinstance(sub.args[0], ast.Dict):
                        keys = {k.value for k in sub.args[0].keys if isinstance(k, ast.Constant)}
                        if four <= keys:
                            if_role_dict = True
                        elif "context_len" in keys:
                            else_dict = True
    return if_role_dict and else_dict, "if_role=%s else=%s" % (if_role_dict, else_dict)


# ---------------------------------------------------------------- T10 red lines
def t10():
    t1 = tools_mod.tools_for_skills(["10_opening_economy"])
    t2 = tools_mod.tools_for_skills(["60_defense"])
    t0 = tools_mod.tools_for_skills()
    env = {"intent": {"subjects": ["17"]}, "kind": "produce", "intent_id": "i-test"}
    gate = agent_mod._consume_dedup_gate(
        env, "fp-test", "17", {}, strategy_mod.new_ledger(),
        {"playerId": "0", "resources": {"credits": 1000}}, 100, 1000.0,
        Counter(), lambda *a, **k: None)
    skills_dir = getattr(config_mod, "SKILLS_DIR", "")
    n_md = sum(len(files) for _, _, files in os.walk(skills_dir)) if os.path.isdir(skills_dir) else -1
    roles_inside = os.path.isdir(os.path.join(skills_dir, "roles"))
    ok = (len(t1) == 15 and t1 == t2 == t0 and gate == ("submit", False)
          and n_md == 44 and not roles_inside)
    return ok, "tools=%d gate=%r skills_files=%d roles_in_skills=%s" % (
        len(t1), gate, n_md, roles_inside)


# ---------------------------------------------------------------- T11 AST wiring
def t11():
    src = open(os.path.join(HERE, "agent.py"), "r", encoding="utf-8").read()
    tree = ast.parse(src)
    dl = None
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == "daemon_loop":
            dl = node
            break
    if dl is None:
        return False, "no daemon_loop"
    if_sl = None
    for node in ast.walk(dl):
        if isinstance(node, ast.If) and isinstance(node.test, ast.Name) and node.test.id == "skill_layer":
            if_sl = node
            break
    if if_sl is None:
        return False, "no if skill_layer"
    w7_src = "".join((ast.get_source_segment(src, st) or "") + "\n" for st in if_sl.orelse)
    res_line = apply_line = dyn_line = prefix_line = None
    in_role = False
    role_if_ranges = []
    for node in ast.walk(dl):
        if isinstance(node, ast.Call):
            fname = node.func.id if isinstance(node.func, ast.Name) else getattr(node.func, "attr", "")
            if fname == "_role_resolution" and res_line is None:
                res_line = node.lineno
            if fname == "_apply_role_split" and apply_line is None:
                apply_line = node.lineno
            if fname == "build_static_prefix":
                for kw in node.keywords:
                    if kw.arg == "role":
                        prefix_line = node.lineno
            if fname == "build_dynamic_context":
                for kw in node.keywords:
                    if kw.arg == "role":
                        dyn_line = node.lineno
        if isinstance(node, ast.If):
            t = node.test
            is_role = ((isinstance(t, ast.Name) and t.id == "_role")
                       or (isinstance(t, ast.Compare) and isinstance(t.left, ast.Name)
                           and t.left.id == "_role"))
            if is_role and node.body:
                role_if_ranges.append(
                    (min(st.lineno for st in node.body),
                     max(getattr(st, "end_lineno", st.lineno) for st in node.body)))
    in_role = bool(apply_line) and any(lo <= apply_line <= hi for lo, hi in role_if_ranges)
    ok = (res_line is not None and res_line < if_sl.lineno
          and apply_line is not None and dyn_line is not None
          and if_sl.lineno < apply_line < dyn_line and in_role
          and prefix_line is not None
          and w7_src and "_role" not in w7_src
          and "build_static_prefix(role" not in w7_src
          and "build_dynamic_context(" not in w7_src)
    return ok, "res=%s sl=%s apply=%s dyn=%s prefix=%s in_role=%s" % (
        res_line, if_sl.lineno, apply_line, dyn_line, prefix_line, in_role)


# ---------------------------------------------------------------- T12 manuals semantics
def t12():
    """Cross-ownership: any line in one role handbook that mentions the other
    role's default actions must carry an explicit negation / attribution
    marker (not a literal blacklist)."""
    econ = manual("economy")
    mil = manual("military")
    markers = ("默认不发", "不归你发", "归军事", "不抢", "不调兵", "默认不选",
               "不由", "不得", "不做", "不建", "归 daemon", "对方", "非本角色")
    econ_off = ("attack_unit", "attack_move", "patrol")
    mil_off = ("extractor", "landFactory", "产兵", "建矿")
    bad = []
    for ln in econ.splitlines():
        if any(k in ln for k in econ_off) and not any(m in ln for m in markers):
            bad.append("econ> " + ln[:90])
    for ln in mil.splitlines():
        if any(k in ln for k in mil_off) and not any(m in ln for m in markers):
            bad.append("mil> " + ln[:90])
    ok = (not bad
          and "99_fallback" in econ and "99_fallback" in mil
          and "note" in econ and "note" in mil
          and "回执" in econ and "回执" in mil
          and "extractor" in econ and "landFactory" in econ
          and "attack_unit" in mil and "attack_move" in mil
          and "repair" in mil and "guard" in mil and "patrol" in mil)
    return ok, bad


# ---------------------------------------------------------------- T13 runtime stub
def _spawn(daemon_id, user_id, obsv, calls, n_inputs=1):
    prev_call = agent_mod.llm_client.call
    prev_enabled = config_mod.llm_enabled
    prev_interval = config_mod.LLM_DAEMON_INTERVAL_SEC
    captured, audit_rows = [], []

    _uid = user_id

    def _stub(messages, tools=None, user_id=None, timeout=None, **_kw):
        # llm_client.call(messages, tools=..., user_id=..., timeout=...)
        if user_id != _uid:
            return []          # N3 isolation: never feed other daemons
        captured.append({"messages": messages})
        return list(calls)

    state = {"_lock": threading.Lock(), "playerId": "0", "worldEpoch": "e",
             "_shared_observe": obsv, "_shared_menus": {},
             "_shared_world_map": {"metalSpots": [], "width": 2000, "height": 2000},
             "_shared_frame": 5000, "last_rejections": []}
    config_mod.LLM_DAEMON_INTERVAL_SEC = 0.15
    fn = agent_mod.make_llm_daemon(
        daemon_id, user_id, state, {}, threading.Lock(), [], threading.Lock(),
        itertools.count(1), audit_rows.append, strategy_mod.new_ledger(),
        strategy_mod.load_profile("duel"))
    agent_mod.llm_client.call = _stub
    config_mod.llm_enabled = lambda: True
    th = threading.Thread(target=fn, daemon=True, name="t13-" + user_id)
    th.start()
    deadline = time.time() + 15
    while time.time() < deadline:
        hits = [a for a in audit_rows if a.get("note") == ("daemon_%s_llm_input" % daemon_id)]
        if len(hits) >= n_inputs:
            break
        time.sleep(0.02)
    config_mod.llm_enabled = lambda: False
    agent_mod.llm_client.call = prev_call
    config_mod.LLM_DAEMON_INTERVAL_SEC = prev_interval
    config_mod.llm_enabled = prev_enabled
    hits = [a for a in audit_rows if a.get("note") == ("daemon_%s_llm_input" % daemon_id)]
    return {"captured": captured, "audit": audit_rows, "hits": hits}


def t13():
    save = (config_mod.ROLE_SPLIT, config_mod.CTX_MODE, config_mod.SKILL_LAYER_ENABLED)
    calls = [{"name": "select_skill", "args": {"skill_id": "10_opening_economy", "step_intent": "t13"}},
             {"name": "note", "args": {"text": "t13"}}]
    try:
        config_mod.ROLE_SPLIT, config_mod.CTX_MODE, config_mod.SKILL_LAYER_ENABLED = "1", "history", True
        ra = _spawn("A", "t13-A", observe_rt(), calls, 1)
        rb = _spawn("B", "t13-B", observe_rt(), calls, 1)
        config_mod.CTX_MODE = "legacy"
        rl = _spawn("A", "t13-L", observe_rt(), [{"name": "note", "args": {"text": "legacy"}}], 2)
    finally:
        config_mod.ROLE_SPLIT, config_mod.CTX_MODE, config_mod.SKILL_LAYER_ENABLED = save
    econ_txt = prompt_mod.build_static_prefix("economy")
    mil_txt = prompt_mod.build_static_prefix("military")
    ma = ra["captured"][0]["messages"] if ra["captured"] else []
    mb = rb["captured"][0]["messages"] if rb["captured"] else []
    ha = ra["hits"]
    hb = rb["hits"]
    ua = ma[1]["content"] if len(ma) > 1 else ""
    ub = mb[1]["content"] if len(mb) > 1 else ""
    econ_set = {"10_opening_economy", "20_expansion", "30_tech_upgrade", "40_production", "99_fallback"}
    mil_set = {"50_recon", "60_defense", "70_combat_attack", "80_logistics", "90_emergency", "99_fallback"}
    ok = (len(ma) > 1 and len(mb) > 1
          and ma[0]["content"] == econ_txt and mb[0]["content"] == mil_txt
          and "以上为本角色 Skill 路由建议" in ua and "以上为本角色 Skill 路由建议" in ub
          and "80_logistics(" not in ua and "10_opening_economy(" not in ub
          and ha and hb
          and ha[0].get("role") == "economy" and hb[0].get("role") == "military"
          and ha[0].get("prefix_sha16") == sha(econ_txt)[:16]
          and hb[0].get("prefix_sha16") == sha(mil_txt)[:16]
          and ha[0].get("prefix_len") == len(econ_txt)
          and hb[0].get("prefix_len") == len(mil_txt)
          and set(ha[0].get("cand_ids") or []) and set(ha[0].get("cand_ids") or []) <= econ_set
          and set(hb[0].get("cand_ids") or []) and set(hb[0].get("cand_ids") or []) <= mil_set
          and not any(a.get("note", "").endswith("uncaught_exception") for a in ra["audit"] + rb["audit"])
          and len(rl["hits"]) >= 2
          and all("role" not in a for a in rl["hits"])
          and rl["captured"][0]["messages"][0]["content"] == prompt_mod.SKILL_SYSTEM_PROMPT
          and len([a for a in rl["audit"] if a.get("note") == "role_split_requires_history_ctx"]) == 1)
    return ok, "ha=%s hb=%s rl=%d" % (bool(ha), bool(hb), len(rl["hits"]))


run("T01 config：ROLE_SPLIT 默认 0、ROLES_DIR 指向 b11_agent/roles", t01)
run("T02 两份角色手册：存在/2500–7000/首行/8 骨架/关键词/无禁用词", t02)
run("T03 基线前缀逐字节保持（48,534 / 0f941c18…）", t03)
run("T04 角色前缀结构（economy 手册+10/20/40/30/99；military 手册+90/60/70/80/50/99）", t04)
run("T05 角色前缀确定性/缓存隔离/无动态值/长度范围", t05)
run("T06 候选过滤与开关矩阵（split/legacy/off/非法/None/空）", t06)
run("T07 _role_resolution 六种 reason 矩阵", t07)
run("T08 改前 golden 保持（render_skill_index / build_dynamic_context role=None）", t08)
run("T09 llm_input audit 双分支（角色四字段仅在 if _role）", t09)
run("T10 红线：15 工具不裁、dedup gate 不拦、skills 树 44 文件零改动", t10)
run("T11 daemon_loop 接线 AST（角色过滤在 context 构建之前、W7 分支不含角色引用）", t11)
run("T12 两份手册互不越界（经济不默认进攻、军事不默认造经济）", t12)
run("T13 运行时 stub daemon A/B + legacy 回退（唯一 user_id 隔离）", t13)

fails = [r for r in RESULTS if not r[1]]
print("")
print("ROLE-SPLIT TESTS: %d/%d PASS, %d FAIL" % (len(RESULTS) - len(fails), len(RESULTS), len(fails)))
for name in fails:
    print("  FAIL:", name)
sys.exit(1 if fails else 0)
