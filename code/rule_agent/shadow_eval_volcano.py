# -*- coding: utf-8 -*-
"""规则 AI 离线影子评估 v2（Volcano archive / 过开局后）。

T-20261222-002；按 researcher002 报告 R1–R8 修订：
  - 多臂 A/B：off / m / mb / mbs / mbs_noreinf，可选 --greedy（KnnTree 取 top1，去采样噪声）；
  - 每臂独立设置 4 个 env 并断言三层对象状态，跨臂同 seed、--repeats 次重复；
  - 口径：主表只在 A 窗（神鹿该窗有 ≥1 条非机动战略动作）上算；A/A^c 分层报 P(cmd|A)、P(cmd|A^c)、P(none)；
    影子 cmd（窗口分母）与神鹿动作（动作条分母）分列，不相减；攻击目标按 econ 定义；
  - ENDGAME oracle（witness 全图真值，仅评分）：误判率 / 漏判率；ENDGAME 三条件命中窗数；信念 flags 覆盖率；
  - 可见性半径敏感性（--radius-scan）；
  - witness.units[].tasks 恢复 builder waypoints（build/repair/move）；producer 队列不可观测（无任务）；
  - 菜单合成覆盖率（kNN 标签能否被 mechanism_facts 解析）；
  - 关键 KPI 按局 cluster bootstrap CI；|Δ|<5pp 标噪声。

边界：开环（影子提交不改变后续快照）、每快照只 decide 一次（结构上限 ≤12.5 条/分；8s 生产 gap 量化为 9.6s）、
      无 productionQueue 观测、敌方可见性 R 像素近似、模型在这些对局上训练过（in-sample，非留出评估）。
"""
from __future__ import annotations

import argparse
import collections
import gzip
import json
import math
import os
import random
import re
import sys
import tempfile
import time as _time
from pathlib import Path

HERE = Path(__file__).resolve().parent
if (HERE / "player" / "mechanism_facts.json").is_file():
    ROOT = HERE
elif (HERE.parent / "player" / "mechanism_facts.json").is_file():
    ROOT = HERE.parent
else:
    ROOT = Path(os.environ.get("RULE_AGENT_ROOT", "/root/rw/rule_agent"))
os.environ.setdefault("RULE_AGENT_ROOT", str(ROOT))
if "AGENT_SDK_PATH" not in os.environ:
    for cand in ("/root/rw/b09_probe/sdk/agent-sdk", str(HERE / "test_stubs"),
                 str(HERE.parent / "test_stubs")):
        if Path(cand, "client.py").is_file():
            os.environ["AGENT_SDK_PATH"] = cand
            break
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "player"))

import rule_agent as ra  # noqa: E402
import train_trees_v2 as tt  # noqa: E402

ARCHIVE = os.environ.get("SHADOW_ARCHIVE", "/root/rw/b11_live/archive")
ACTIONS = os.environ.get("SHADOW_ACTIONS",
                         str(ROOT / "data" / "volcano_only" / "state_actions_volcano.jsonl.gz"))
MAP_TMX = "maps/skirmish/[p8]Volcano (8p).tmx"
# 真实 /v1/map 响应里的 metalSpots（smoke39 采得，[CC]）
VOLCANO_SPOTS = [
    {"x": 330.0, "y": 210.0}, {"x": 2610.0, "y": 210.0}, {"x": 1390.0, "y": 350.0},
    {"x": 590.0, "y": 650.0}, {"x": 2310.0, "y": 710.0}, {"x": 1450.0, "y": 1210.0},
    {"x": 2630.0, "y": 1390.0}, {"x": 310.0, "y": 1430.0}, {"x": 1150.0, "y": 1470.0},
    {"x": 1770.0, "y": 1470.0}, {"x": 1430.0, "y": 1730.0}, {"x": 590.0, "y": 2250.0},
    {"x": 2430.0, "y": 2290.0}, {"x": 2750.0, "y": 2690.0}, {"x": 1450.0, "y": 2710.0},
    {"x": 290.0, "y": 2730.0},
]
MAP_MP = {"width": 3000.0, "height": 3000.0, "metalSpots": VOLCANO_SPOTS, "map": MAP_TMX}
ECON_TARGETS = {"extractor", "factory", "builder", "cc"}
LAYER_KEYS = ("RULE_MECHANISM", "RULE_BELIEF", "RULE_STRATEGY", "RULE_STRATEGY_REINFORCE")
ARMS = {
    "off": {"RULE_MECHANISM": "0", "RULE_BELIEF": "0", "RULE_STRATEGY": "0", "RULE_STRATEGY_REINFORCE": "0"},
    "m": {"RULE_MECHANISM": "1", "RULE_BELIEF": "0", "RULE_STRATEGY": "0", "RULE_STRATEGY_REINFORCE": "0"},
    "mb": {"RULE_MECHANISM": "1", "RULE_BELIEF": "1", "RULE_STRATEGY": "0", "RULE_STRATEGY_REINFORCE": "0"},
    "mbs": {"RULE_MECHANISM": "1", "RULE_BELIEF": "1", "RULE_STRATEGY": "1", "RULE_STRATEGY_REINFORCE": "1"},
    "mbs_noreinf": {"RULE_MECHANISM": "1", "RULE_BELIEF": "1", "RULE_STRATEGY": "1", "RULE_STRATEGY_REINFORCE": "0"},
}
CFG = {"start": 150.0, "end": None, "radius": 900.0}


# ---------------------------------------------------------------- clock / client
class VClock:
    def __init__(self):
        self._t = 1e6

    def set(self, t):
        self._t = 1e6 + float(t)

    def time(self):
        return self._t

    def monotonic(self):
        return self._t

    def sleep(self, *_a, **_k):
        return None

    def __getattr__(self, k):
        return getattr(_time, k)


class _ZeroRandom:
    """greedy 臂：KnnTree 的 random.random() 恒 0 → 总取概率最高标签。"""

    @staticmethod
    def random():
        return 0.0

    @staticmethod
    def seed(*_a, **_k):
        return None


class _Reply:
    __slots__ = ("status", "data")

    def __init__(self, status, data):
        self.status = status
        self.data = data


class FakeClient:
    """只记录提交的假 client；菜单由 MechanismDB 合成（available 按 price<=credits 近似 [IN]）。"""

    def __init__(self, mech, epoch="shadow-epoch"):
        self.mech = mech
        self.epoch = epoch
        self.unit_types = {}
        self.credits = 0.0
        self.submitted = []
        self.http_calls = 0

    def _price(self, t):
        p = self.mech.price(t) if self.mech is not None else None
        return 0.0 if p is None else float(p)

    def prepare(self, route, body):
        self.http_calls += 1
        return {"route": route, "body": body}

    def submit(self, prepared):
        self.http_calls += 1
        self.submitted.append((prepared["route"], prepared["body"]))
        return _Reply(200, {"requestId": prepared["body"].get("requestId"), "result": "accepted"})

    def actions(self, unit_id):
        self.http_calls += 1
        ut = self.unit_types.get(str(unit_id), "")
        out = []
        rec = self.mech.record(ut) if self.mech is not None else None
        if rec:
            roles = set(rec.get("roles") or [])
            builds = rec.get("builds") or []
            if "builder" in roles:
                for b in builds:
                    brec = self.mech.record(b)
                    if not brec or not brec.get("building"):
                        continue
                    out.append({"actionId": "build_" + b, "commandRoute": "build", "buildType": b,
                                "buildTech": int(brec.get("tech") or 1), "displayType": "build",
                                "supported": True, "visible": True, "locked": False,
                                "available": self._price(b) <= self.credits})
            for u in builds:
                urec = self.mech.record(u)
                if not urec or urec.get("building"):
                    continue
                out.append({"actionId": "produce_" + u, "displayType": "queueUnit", "producedType": u,
                            "parameters": {"point": "none"}, "supported": True, "visible": True,
                            "locked": False, "available": self._price(u) <= self.credits})
            for tg in rec.get("upgrades_to") or []:
                out.append({"actionId": tg + "_0", "displayType": "upgrade", "supported": True,
                            "visible": True, "locked": False, "parameters": {},
                            "available": self._price(tg) <= self.credits})
        return _Reply(200, {"worldEpoch": self.epoch, "actions": out})


# ---------------------------------------------------------------- data loading
def load_samples(game):
    p = Path(ARCHIVE) / game / "host" / "state-samples.jsonl"
    if not p.is_file():
        p = Path(ARCHIVE) / game / "state-samples.jsonl"
    if not p.is_file():
        return []
    out = []
    for line in open(p, encoding="utf-8"):
        line = line.strip()
        if line:
            out.append(json.loads(line))
    out.sort(key=lambda r: int(r.get("frame") or 0))
    return out


def load_actuals(games, player=1):
    out = {g: collections.defaultdict(list) for g in games}
    if not Path(ACTIONS).is_file():
        return out
    seen = set()
    with gzip.open(ACTIONS, "rt", encoding="utf-8") as fh:
        for line in fh:
            try:
                r = json.loads(line)
            except Exception:
                continue
            m = re.match(r"volcano_([a-z0-9]+)_p(\d+)_r(\d+)$", r.get("view_id") or "")
            if not m:
                continue
            g, p, rr = m.group(1), int(m.group(2)), int(m.group(3))
            if g not in out or p != int(player) or rr != 0:
                continue
            key = round(float(r.get("t") or 0.0), 1)
            sig = (r.get("action_type"), json.dumps(r.get("args") or {}, sort_keys=True),
                   r.get("target_class"), r.get("target_type"))
            if (g, key, sig) in seen:
                continue
            seen.add((g, key, sig))
            out[g][key].append(r)
    return out


def tasks_to_waypoints(u):
    wps = []
    for tk in (u.get("tasks") or []):
        k = tk.get("kind")
        if k in ("build", "repair", "move"):
            wps.append({"kind": k, "point": {"x": tk.get("x"), "y": tk.get("y")},
                        "buildType": tk.get("buildType") if k == "build" else None,
                        "targetId": tk.get("targetId")})
    return wps


def obs_from_sample(s, player, mech, radius):
    w = s.get("witness") or {}
    own, foes = [], []
    for u in (w.get("units") or []):
        if u.get("dead"):
            continue
        pl = u.get("player")
        if pl is None or int(pl) < 0:
            continue
        t = u.get("type")
        rec = mech.record(t) if mech is not None else None
        hp = float(u.get("hp") or 0.0)
        mx = max(float((rec or {}).get("hp") or 0.0), hp, 1.0)
        d = {"id": str(u.get("id")), "type": t, "playerId": str(pl),
             "x": float(u.get("x") or 0.0), "y": float(u.get("y") or 0.0),
             "hp": hp, "maxHp": mx,
             "complete": float(u.get("built") if u.get("built") is not None else 1.0),
             "tech": int((rec or {}).get("tech") or 1), "waypoints": [], "productionQueue": []}
        if int(pl) == int(player):
            d["waypoints"] = tasks_to_waypoints(u)
            own.append(d)
        else:
            foes.append(d)
    vis = [e for e in foes if any(math.hypot(e["x"] - o["x"], e["y"] - o["y"]) <= radius for o in own)]
    truth = {"ext": 0, "fac": 0, "army": 0, "cc": 0, "total": len(foes)}
    for e in foes:
        cl = ra.unit_class(e.get("type"))
        if cl in ("extractor", "factory", "army", "cc"):
            truth[{"extractor": "ext", "factory": "fac"}.get(cl, cl)] += 1
    credits = 0.0
    cr = w.get("credits")
    if isinstance(cr, (list, tuple)) and len(cr) > player:
        credits = float(cr[player] or 0.0)
    game_ms = int(s.get("gameTimeMs") or 0)
    frame = int(s.get("frame") or 0)
    obs = {"playerId": str(player), "frame": frame, "gameTimeMs": game_ms,
           "resources": {"credits": credits}, "ownedUnits": own, "visibleEnemies": vis,
           "visibleAllies": []}
    world = {"map": MAP_TMX, "playerId": str(player), "state": "RUNNING",
             "frame": frame, "gameTimeMs": game_ms, "worldEpoch": "shadow-epoch"}
    return obs, world, credits, truth


# ---------------------------------------------------------------- labels
def coarse_intent(it):
    try:
        it = ra.alias_intent_label(it)
    except Exception:
        pass
    if it in ("开矿/扩张", "建厂", "建塔/防御", "建造"):
        return "建造"
    if it in ("巡逻/守卫", "维修/回收", "运输", "其他"):
        return "其他"
    return it if it else "无"


def shadow_intent(rec):
    return coarse_intent(rec.get("intent"))


def shadow_cmd(rec):
    c = rec.get("cmd")
    if not c:
        return "none"
    if c in ("produce", "build", "upgrade", "repair"):
        return c
    if c in ("attack", "attack_move", "guard_attack"):
        return "attack"
    if c in ("scout", "micro"):
        return "move"
    return c


def coarse_cmd_from_actual(action_type):
    if action_type == "reclaim":
        return "repair"
    if action_type in ("produce", "build", "upgrade", "repair"):
        return action_type
    if action_type in ("attack", "attackMove", "attack_move", "guard"):
        return "attack"
    if action_type in ("move", "patrol"):
        return "move"
    return action_type or "other"


def shadow_attack_target(rec):
    c = rec.get("cmd")
    if c not in ("attack", "attack_move", "guard_attack"):
        return None, None
    ch = str(rec.get("choice") or "")
    if c == "attack":
        base = ch[6:] if ch.startswith("focus_") else ch
        if base in ECON_TARGETS:
            return "econ", base
        if base == "army":
            return "army", base
        return "other", base
    if c == "guard_attack":
        return "army", "army"
    if ch.startswith("push_"):
        tc = ch[5:]
        return ("econ" if tc in ECON_TARGETS else "other"), tc
    if ch in ("enemy_base", "stage", "transport_fallback"):
        return "pos", "pos"
    return "other", ch


def actual_attack_target(row):
    a = row.get("action_type")
    if a not in ("attack", "attackMove", "attack_move", "guard"):
        return None, None
    tc = row.get("target_class")
    if tc in ECON_TARGETS:
        return "econ", tc
    if tc == "army":
        return "army", tc
    if tc is None:
        return "pos", "pos"
    return "other", str(tc)


def attach_actuals(rows_by_game, actuals):
    """给影子每行挂上同窗口的神鹿实际动作摘要（窗口对齐，0.1s 容差）。"""
    for g, rows in rows_by_game.items():
        acts = actuals.get(g) or {}
        for r in rows:
            key = round(float(r.get("t") or 0.0), 1)
            ars = acts.get(key)
            if ars is None:
                for kk in (round(key + 0.1, 1), round(key - 0.1, 1)):
                    if kk in acts:
                        ars = acts[kk]
                        r["near_matched"] = True
                        break
            ars = ars or []
            want = [a for a in ars if tt.intent_of(a) not in tt.STRATEGIC_EXCLUDE]
            r["a_has"] = bool(want)
            r["a_intents"] = sorted({coarse_intent(tt.intent_of(a)) for a in want})
            r["a_first_intent"] = coarse_intent(tt.intent_of(want[0])) if want else None
            r["a_first_cmd"] = coarse_cmd_from_actual(want[0].get("action_type")) if want else None
            r["a_cmds"] = [coarse_cmd_from_actual(a.get("action_type")) for a in want]
            r["a_atk"] = [actual_attack_target(a)[0] for a in want
                          if actual_attack_target(a)[0] is not None]
    return rows_by_game


# ---------------------------------------------------------------- run one arm
def set_arm_env(arm):
    env = dict(ARMS[arm])
    for k in LAYER_KEYS:
        os.environ[k] = env[k]
    os.environ.pop("RULE_PRODUCE_GAP", None)


def layer_state(pl):
    return {"mech": pl.mech is not None, "belief": pl.belief is not None, "strategy": pl.strategy is not None}


def run_arm(arm, games, player, samples_by_game, clock, trees, vtrees, prices, mapfeat,
            shadow_mech, repeats, greedy=False, radius=900.0, tag=None):
    set_arm_env(arm)
    arows = collections.defaultdict(list)
    layer_meta = None
    old_random = ra.random
    if greedy:
        ra.random = _ZeroRandom()
    tmp = tempfile.mkdtemp(prefix="shadow_%s_" % arm.replace("+", "_"))
    try:
        for rep in range(repeats):
            for g in games:
                samples = samples_by_game.get(g) or []
                if not samples:
                    continue
                out_dir = Path(tmp) / ("%s_r%d" % (g, rep))
                out_dir.mkdir(parents=True, exist_ok=True)
                client = FakeClient(mech=shadow_mech, epoch="shadow-epoch")
                pl = ra.RulePlayer(client, trees, prices, mapfeat, out_dir, volcano_trees=vtrees)
                layer_meta = layer_state(pl)
                pl.player_id = str(player)
                pl.epoch = "shadow-epoch"
                pl.nonce = "shadow"
                pl.pending = None
                pl.latest = None
                forced_log = []
                if pl.mech is not None and hasattr(pl, "_mechanism_forced_units"):
                    orig_forced = pl._mechanism_forced_units

                    def _wrapped(*a, **k):
                        out = orig_forced(*a, **k)
                        if out:
                            forced_log.append([u for u, _ in out])
                        return out
                    pl._mechanism_forced_units = _wrapped
                for s in samples:
                    obs, world, credits, truth = obs_from_sample(s, player, pl.mech, radius)
                    t = (s.get("gameTimeMs") or 0) / 1000.0
                    clock.set(t)
                    client.unit_types = {u["id"]: u["type"] for u in obs["ownedUnits"]}
                    client.credits = credits
                    forced_log.clear()
                    if not greedy:
                        random.seed(20261222 + rep * 1000 + int(s.get("frame") or 0))
                    try:
                        rec = pl.decide(obs, world, MAP_MP, int(s.get("gameTimeMs") or 0),
                                        int(s.get("frame") or 0))
                    except Exception as e:
                        rec = {"t": round(t, 2), "frame": s.get("frame"), "cmd": None,
                               "intent": None, "state": None, "funds": credits,
                               "error": "%s: %s" % (type(e).__name__, e)}
                    evis_army = sum(1 for e in obs["visibleEnemies"]
                                    if ra.unit_class(e.get("type")) == "army")
                    ec, lab = shadow_attack_target(rec)
                    row = {k: rec.get(k) for k in ("t", "frame", "funds", "own_army", "own_builders",
                                                   "own_factories", "own_extractors", "enemy_visible",
                                                   "intent", "p", "cmd", "choice", "cp", "state", "goal",
                                                   "strat_note", "belief", "error")}
                    row.update({"arm": tag or arm, "rep": rep, "greedy": bool(greedy), "shadow_intent": shadow_intent(rec),
                                "shadow_cmd": shadow_cmd(rec), "econ": ec, "atk_label": lab,
                                "evis_army": evis_army, "evis_total": len(obs["visibleEnemies"]),
                                "truth_ext": truth["ext"], "truth_fac": truth["fac"],
                                "truth_army": truth["army"], "truth_cc": truth["cc"],
                                "forced": forced_log[0] if forced_log else []})
                    arows[g].append(row)
    finally:
        ra.random = old_random
    return arows, layer_meta


# ---------------------------------------------------------------- metrics
def _arm_rows(rows_by_game, arm, rep=None):
    out = collections.defaultdict(list)
    for g, rows in rows_by_game.items():
        for r in rows:
            if r.get("arm") != arm:
                continue
            if rep is not None and r.get("rep") != rep:
                continue
            out[g].append(r)
    return out


def _filter(rows, start, end):
    return [r for r in rows if (r.get("t") or 0) >= start and (end is None or (r.get("t") or 0) < end)
            and not r.get("error")]


def kpi(rows, start=None, end=None):
    start = CFG["start"] if start is None else start
    end = CFG["end"] if end is None else end
    rs = _filter(rows, start, end)
    n = len(rs) or 1
    A = [r for r in rs if r.get("a_has")]
    na = len(A) or 1
    atk = [r for r in rs if r.get("shadow_cmd") == "attack"]

    def frac(num, den):
        return round(num / den, 4) if den else None
    return {
        "windows": len(rs), "A_windows": len(A),
        "intent_match": frac(sum(1 for r in A if r.get("shadow_intent") == r.get("a_first_intent")), na),
        "intent_set_cover": frac(sum(1 for r in A if r.get("shadow_intent") in (r.get("a_intents") or [])), na),
        "attack_share_all": frac(sum(1 for r in rs if r.get("shadow_cmd") == "attack"), n),
        "attack_share_A": frac(sum(1 for r in A if r.get("shadow_cmd") == "attack"), na),
        "move_share": frac(sum(1 for r in rs if r.get("shadow_cmd") == "move"), n),
        "build_upgrade_share_A": frac(sum(1 for r in A if r.get("shadow_cmd") in ("build", "upgrade")), na),
        "produce_share_A": frac(sum(1 for r in A if r.get("shadow_cmd") == "produce"), na),
        "econ_share": frac(sum(1 for r in atk if r.get("econ") == "econ"), len(atk)),
        "endgame_share": frac(sum(1 for r in rs if r.get("state") == "ENDGAME"), n),
        "no_cmd_share": frac(sum(1 for r in rs if r.get("shadow_cmd") == "none"), n),
        "funds_ge1500_share": frac(sum(1 for r in rs if (r.get("funds") or 0) >= 1500), n),
        "mean_funds": round(sum((r.get("funds") or 0) for r in rs) / n, 1),
    }


KPI_KEYS = ("intent_match", "intent_set_cover", "attack_share_all", "attack_share_A", "move_share",
            "build_upgrade_share_A", "produce_share_A", "econ_share", "endgame_share", "no_cmd_share",
            "funds_ge1500_share")


def cluster_boot_ci(rows_by_game, n_boot=400, seed=7):
    games = sorted(rows_by_game.keys())
    if not games:
        return {}
    rows_by_game = {g: [r for r in rows_by_game[g] if not r.get("error")] for g in games}
    rng = random.Random(seed)
    vals = []
    for _ in range(n_boot):
        pick = [rng.choice(games) for _ in games]
        rows = [r for g in pick for r in rows_by_game[g]]
        if rows:
            vals.append(kpi(rows))
    out = {}
    for k in KPI_KEYS:
        xs = sorted(v[k] for v in vals if v.get(k) is not None)
        if xs:
            out[k] = [round(xs[int(0.025 * len(xs))], 4), round(xs[min(len(xs) - 1, int(0.975 * len(xs)))], 4)]
    return out


def detailed(rows, start=None, end=None):
    start = CFG["start"] if start is None else start
    end = CFG["end"] if end is None else end
    rs = _filter(rows, start, end)
    A = [r for r in rs if r.get("a_has")]
    d = collections.defaultdict(collections.Counter)
    for r in rs:
        d["intent_shadow_all"][r.get("shadow_intent")] += 1
        d["cmd_shadow_all"][r.get("shadow_cmd")] += 1
        if r.get("state"):
            d["states"][r.get("state")] += 1
        if r.get("shadow_cmd") == "attack":
            d["attack_target_shadow"][r.get("atk_label")] += 1
            if r.get("econ"):
                d["attack_econ_shadow"][r.get("econ")] += 1
        if r.get("forced"):
            for u in r.get("forced"):
                d["forced_units"][u] += 1
            d["forced_windows"]["任何"] += 1
    for r in A:
        d["intent_shadow_A"][r.get("shadow_intent")] += 1
        d["cmd_shadow_A"][r.get("shadow_cmd")] += 1
        d["intent_actual_first"][r.get("a_first_intent")] += 1
        d["cmd_actual_first"][r.get("a_first_cmd")] += 1
        for c in (r.get("a_cmds") or []):
            d["cmd_actual_all"][c] += 1
        if r.get("state"):
            d["states_A"][r.get("state")] += 1
        for l in (r.get("a_atk") or []):
            d["actual_attack_targets"][l] += 1
    for r in rs:
        if r.get("a_has"):
            continue
        d["cmd_shadow_NA"][r.get("shadow_cmd")] += 1
        d["intent_shadow_NA"][r.get("shadow_intent")] += 1
    out = {k: dict(v.most_common()) for k, v in d.items()}
    out["windows"] = len(rs)
    out["A_windows"] = len(A)
    out["NA_windows"] = len(rs) - len(A)
    nA = out["NA_windows"] or 1
    out["P_cmd_ge1_given_A"] = round(sum(1 for r in A if r.get("shadow_cmd") != "none") / max(1, len(A)), 4)
    out["P_cmd_ge1_given_NA"] = round(sum(1 for r in rs if not r.get("a_has") and r.get("shadow_cmd") != "none") / nA, 4)
    out["P_none"] = round(sum(1 for r in rs if r.get("shadow_cmd") == "none") / max(1, len(rs)), 4)
    out["actual_attack_targets"] = dict(d["actual_attack_targets"].most_common())
    out["actual_attack_econ_n"] = int(out["actual_attack_targets"].get("econ", 0))
    # 信念 flags 覆盖率
    bf = collections.Counter()
    nu = []
    for r in rs:
        b = r.get("belief")
        if isinstance(b, dict):
            bf["windows_with_belief"] += 1
            for k in ("cc_seen", "fac_known", "ext_known", "army_known", "fac_seen_ever", "ext_seen_ever"):
                if b.get(k):
                    bf[k] += 1
            nu.append(b.get("known_unit_types") or 0)
    if bf:
        bf["known_types_mean"] = round(sum(nu) / max(1, len(nu)), 2)
    out["belief_flags"] = dict(bf)
    # ENDGAME 条件命中 + oracle
    cond = collections.Counter()
    ed = ed_mis = non = weak_non = 0
    for r in rs:
        b = r.get("belief") or {}
        army = int(r.get("own_army") or 0)
        ev = int(r.get("evis_army") or 0)
        hits = []
        if army >= 10:
            if b.get("ext_known") and float(b.get("extractors") or 0.0) <= 1.0:
                hits.append("c1_ext<=1")
            if b.get("cc_seen") and ev <= 2:
                hits.append("c2_cc_seen&evis_army<=2")
            if (r.get("t") or 0) >= 240 and b.get("fac_known") and float(b.get("factories") or 0.0) == 0.0 \
                    and b.get("army_known") and ev <= 1:
                hits.append("c3_t240&fac0&army<=1")
        for h in hits:
            cond[h] += 1
        if hits:
            cond["any"] += 1
        mis = (int(r.get("truth_ext") or 0) >= 2 or int(r.get("truth_army") or 0) >= 5)
        weak = (int(r.get("truth_ext") or 0) <= 1 and int(r.get("truth_army") or 0) <= 2)
        if r.get("state") == "ENDGAME":
            ed += 1
            if mis:
                ed_mis += 1
        else:
            non += 1
            if weak:
                weak_non += 1
    out["endgame_conditions"] = dict(cond)
    out["endgame_oracle"] = {
        "endgame_windows": ed, "endgame_misjudge": ed_mis,
        "endgame_misjudge_rate": round(ed_mis / ed, 4) if ed else None,
        "non_endgame_windows": non, "weak_true_not_endgame": weak_non,
        "miss_rate": round(weak_non / non, 4) if non else None,
        "def": "misjudge:=ENDGAME 且真实敌 ext>=2 或 army>=5；miss:=非 ENDGAME 且真实敌 ext<=1 且 army<=2",
    }
    return out


def menu_coverage(models_dir, mech):
    res = {}
    try:
        k1 = json.load(open(Path(models_dir) / "knn.json", encoding="utf-8"))
        k2 = json.load(open(Path(models_dir) / "knn_produce_112.json", encoding="utf-8"))
    except Exception as e:
        return {"error": str(e)}
    for label, task, kd in (("produce", "produce", k2), ("build", "build", k1),
                            ("upgrade", "upgrade", k1), ("attack_target", "attack_target", k1)):
        labels = sorted({str(v) for v in ((kd.get("tasks") or {}).get(task) or {}).get("y") or []})
        got, miss = [], []
        for lab in labels:
            if task == "produce":
                ok = any(lab in (mech.record(nm).get("builds") or []) for nm in mech.units)
            elif task == "build":
                ok = any(lab in (mech.record(nm).get("builds") or [])
                         for nm in mech.units if "builder" in (mech.record(nm).get("roles") or []))
            elif task == "upgrade":
                ok = any(lab in (mech.record(nm).get("upgrades_to") or []) for nm in mech.units)
            else:
                ok = ra.unit_class(lab) in ("army", "extractor", "factory", "builder", "cc", "turret") \
                    and mech.known(lab)
            (got if ok else miss).append(lab)
        res[task] = {"labels": len(labels), "resolved": len(got), "unresolved": miss}
    return res


def md_table(title, sh, act):
    keys = list(dict.fromkeys(list(sh.keys()) + list(act.keys())))
    ds = sum(sh.values()) or 1
    da = sum(act.values()) or 1
    lines = ["#### %s" % title, "", "| 项目 | 影子 | 神鹿实际 | 差(pp) |", "|---|---|---|---|"]
    for k in keys:
        a, b = sh.get(k, 0), act.get(k, 0)
        lines.append("| %s | %d (%.1f%%) | %d (%.1f%%) | %+.1f |" % (
            k, a, 100.0 * a / ds, b, 100.0 * b / da, 100.0 * a / ds - 100.0 * b / da))
    lines += ["", "分母：影子 %d 条 / 实际 %d 条。" % (ds, da), ""]
    return "\n".join(lines)


def fmt_ci(k, s, ci):
    v = s.get(k)
    if v is None:
        return "-"
    t = "%.1f%%" % (100 * v)
    lh = ci.get(k)
    if lh:
        t += " [%.1f, %.1f]" % (100 * lh[0], 100 * lh[1])
    return t


# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--games", default="g10,g11,g12,g13,g14,g15,g16,g17")
    ap.add_argument("--player", type=int, default=1)
    ap.add_argument("--mode", default="all",
                    choices=("off", "m", "mb", "mbs", "mbs_noreinf", "both", "all"))
    ap.add_argument("--greedy", action="store_true", help="追加确定性臂（后缀 +g，KnnTree 取 top1，repeats=1）")
    ap.add_argument("--repeats", type=int, default=5)
    ap.add_argument("--start", type=float, default=150.0)
    ap.add_argument("--end", type=float, default=None)
    ap.add_argument("--vis-radius", type=float, default=900.0)
    ap.add_argument("--radius-scan", default="", help="如 600,900,1200：对 mbs 臂在不同可见半径下跑 R=1")
    ap.add_argument("--models-dir", default=os.environ.get("RULE_SPECIALIST_VOLCANO",
                                                          "/root/rw/rule_agent/models_volcano_uniq10"))
    ap.add_argument("--out-json", default=None)
    ap.add_argument("--out-md", default=None)
    args = ap.parse_args()
    CFG.update(start=args.start, end=args.end, radius=args.vis_radius)
    os.environ["RULE_SPECIALIST_VOLCANO"] = args.models_dir
    games = [x.strip() for x in args.games.split(",") if x.strip()]
    if args.mode == "all":
        arms = ["off", "m", "mb", "mbs", "mbs_noreinf"]
    elif args.mode == "both":
        arms = ["off", "mbs"]
    else:
        arms = [args.mode]
    clock = VClock()
    ra.time = clock
    trees, prices, mapfeat, mb = ra.load_models()
    vtrees, vb = ra.load_specialist_volcano()
    shadow_mech = None
    if ra.MechanismDB is not None:
        fp = os.environ.get("RULE_MECHANISM_FACTS") or str(ROOT / "player" / "mechanism_facts.json")
        if Path(fp).is_file():
            shadow_mech = ra.MechanismDB(fp)
    samples_by_game = {g: load_samples(g) for g in games}
    counts = {g: len(v) for g, v in samples_by_game.items()}
    actuals = load_actuals(games, args.player)
    print("[load] base=%s volcano=%s maps=%d samples=%s" % (mb, vb, len(mapfeat), counts))
    out = {"task": "T-20261222-002", "script_version": "v2", "start_t": args.start, "end_t": args.end,
           "vis_radius": args.vis_radius, "repeats": args.repeats, "player": args.player,
           "models": {"base": mb, "volcano": vb}, "samples": counts, "arms": {}}
    layer_meta = {}

    def do_arm(label, arm, greedy=False, radius=None):
        reps = 1 if greedy else args.repeats
        rows, lmeta = run_arm(arm, games, args.player, samples_by_game, clock, trees, vtrees, prices,
                              mapfeat, shadow_mech, reps, greedy=greedy,
                              radius=(args.vis_radius if radius is None else radius), tag=label)
        attach_actuals(rows, actuals)
        layer_meta[label] = lmeta
        if label in ARMS:  # 臂纯度断言
            exp = {"mech": ARMS[label]["RULE_MECHANISM"] == "1",
                   "belief": ARMS[label]["RULE_BELIEF"] == "1",
                   "strategy": ARMS[label]["RULE_STRATEGY"] == "1"}
            assert lmeta == exp, "arm %s layer mismatch: %s != %s" % (label, lmeta, exp)
        byg = _arm_rows(rows, label)
        flat = [r for g in byg for r in byg[g]]
        ci = cluster_boot_ci(byg)
        k = kpi(flat)
        det = detailed(flat)
        det["kpi"] = k
        det["kpi_ci_by_game"] = ci
        det["rows_rep0"] = {g: [r for r in byg[g] if r.get("rep") == 0] for g in byg}
        out["arms"][label] = det
        print("== arm %-10s layers=%s win=%d A=%d | match=%s attackA=%s econ=%s endgame=%s move=%s" % (
            label, lmeta, k["windows"], k["A_windows"], fmt_ci("intent_match", k, ci),
            fmt_ci("attack_share_A", k, ci), fmt_ci("econ_share", k, ci),
            fmt_ci("endgame_share", k, ci), fmt_ci("move_share", k, ci)))

    for arm in arms:
        do_arm(arm, arm)
    if args.greedy:
        for arm in arms:
            do_arm(arm + "+g", arm, greedy=True)

    radius_metrics = {}
    if args.radius_scan:
        for rr in [float(x) for x in args.radius_scan.split(",") if x.strip()]:
            rows, _ = run_arm("mbs", games, args.player, samples_by_game, clock, trees, vtrees, prices,
                              mapfeat, shadow_mech, 1, greedy=False, radius=rr)
            attach_actuals(rows, actuals)
            flat = [r for g in rows for r in rows[g]]
            d = detailed(flat)
            radius_metrics[str(int(rr))] = {"kpi": kpi(flat), "states": d.get("states", {}),
                                            "attack_target_shadow": d.get("attack_target_shadow", {}),
                                            "endgame_oracle": d.get("endgame_oracle", {})}
        out["vis_radius_scan"] = radius_metrics
        print("[radius-scan]", json.dumps({k: v["kpi"] for k, v in radius_metrics.items()}, ensure_ascii=False))

    out["layer_meta"] = layer_meta
    out["menu_coverage"] = menu_coverage(args.models_dir, shadow_mech) if shadow_mech is not None else {}
    out["facts"] = {
        "tasks_recoverable": True,
        "tasks_note": "witness.units[].tasks 含 builder 的 build/repair/move(x,y,buildType) → 恢复为 waypoints；"
                      "producer 无生产队列任务 → productionQueue 恒空（队列不可观测，影子高估可提交性）",
        "structural_upper_bound": "每次 decide 最多 1 条命令；4.8s/窗 → ≤12.5 条/分；produce 8s gap 量化为 9.6s → ≤6.25 次/分",
        "leakage": "models_volcano_uniq10（kNN/树）训练自同一批 Volcano 对局 → in-sample，意图一致率/选择分布偏乐观；非留出评估",
    }

    # ---------------- Markdown
    md = ["# 规则 AI 离线影子评估报告 v2（Volcano archive / t>=%.0fs）" % args.start, "",
          "## 口径、边界与限制（先读）", "",
          "- 输入：`archive/%s/host/state-samples.jsonl`（共 %d 条 witness 快照，每 4.8s），t≥%.0f 为评估窗；"
          "g10–g17 在 168–389s 结束，**无 5–20 分钟后期样本**。" % (",".join(games), sum(counts.values()), args.start),
          "- 影子：每个快照调 `RulePlayer.decide()` 一次；虚拟时钟推进到对局秒；菜单由 mechanism_facts 合成、submit 只记录；"
          "builder waypoints 由 `witness.units[].tasks` 恢复，**producer 的 productionQueue 不可观测（恒空）**；"
          "敌方可见性用 **%dpx** 半径近似（witness 为全图）。" % int(args.vis_radius),
          "- 开环：影子提交不改变后续快照；结论只用于意图/目标/选择倾向与状态分布，**不能给胜率/闭环效果**；"
          "模型（models_volcano_uniq10）在同类 Volcano 对局上训练 → **in-sample**，数值偏乐观。",
          "- 结构上限：每快照最多 1 条命令 → ≤12.5 条/分；produce 8s gap 被 4.8s 量化成 9.6s → ≤6.25 次/分。"
          "神鹿每窗 1–3 条、人类混联赛 28.9 条/分、smoke39 28–30 条/分都**不能与影子按“条/分”直接比**。",
          "- 神鹿实际：`volcano_only/state_actions_volcano.jsonl.gz` r0（40 次过采样去重），**只含战略动作**"
          "（produce/attack/attackMove/build/upgrade/repair），**不含 move**；**A 窗** = 神鹿该窗有 ≥1 条非机动战略动作的窗口。",
          "- 统计：每臂 R=%d 次独立 seed 重复后池化；CI 为按局 cluster bootstrap 95%%区间；|Δ|<5pp 视为噪声内。" % args.repeats,
          ""]
    md += ["## 0. 臂汇总（关键 KPI，含 95% CI）", "",
           "| 臂 | 层(mech/belief/strategy) | 窗数 | A 窗 | intent 一致 | intent 集合覆盖 | attack 占比(A) | econ 占比(攻击条) | build+upgrade(A) | ENDGAME 占比 | move 占比 | none |",
           "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for label in out["arms"]:
        s = out["arms"][label]
        k = s["kpi"]
        ci = s["kpi_ci_by_game"]
        lm = layer_meta.get(label) or {}
        md.append("| %s | %s/%s/%s | %d | %d | %s | %s | %s | %s | %s | %s | %s | %s |" % (
            label, int(lm.get("mech", 0)), int(lm.get("belief", 0)), int(lm.get("strategy", 0)),
            k["windows"], k["A_windows"], fmt_ci("intent_match", k, ci), fmt_ci("intent_set_cover", k, ci),
            fmt_ci("attack_share_A", k, ci), fmt_ci("econ_share", k, ci),
            fmt_ci("build_upgrade_share_A", k, ci), fmt_ci("endgame_share", k, ci),
            fmt_ci("move_share", k, ci), fmt_ci("no_cmd_share", k, ci)))
    md.append("")
    main_arm = "mbs" if "mbs" in out["arms"] else list(out["arms"])[0]
    s = out["arms"][main_arm]
    md += ["以下明细主臂 = **%s**。" % main_arm, ""]
    md.append(md_table("意图分布（A 窗：影子 vs 神鹿窗口首个动作）", s.get("intent_shadow_A", {}),
                       s.get("intent_actual_first", {})))
    md.append(md_table("命令粗类（A 窗：影子 vs 神鹿窗口首个动作）", s.get("cmd_shadow_A", {}),
                       s.get("cmd_actual_first", {})))
    md.append(md_table("命令粗类（影子全窗，描述性；含 none 与 move）", s.get("cmd_shadow_all", {}),
                       s.get("cmd_actual_all", {})))
    md += ["- P(cmd≥1 | A 窗)=%.3f；P(cmd≥1 | 非 A 窗)=%.3f；P(none)=%.3f" % (
        s.get("P_cmd_ge1_given_A", 0), s.get("P_cmd_ge1_given_NA", 0), s.get("P_none", 0)), ""]
    sh_at = s.get("attack_target_shadow", {})
    ac_at = s.get("actual_attack_targets", {})
    md.append(md_table("攻击目标类别（影子攻击条 vs 神鹿攻击动作条，动作分母）", sh_at, ac_at))
    md += ["- 影子 econ 占比（含 push_* 经济目标）= **%s**；神鹿攻击动作 econ 条数 = %d/%d = %.1f%%。" % (
        fmt_ci("econ_share", s["kpi"], s["kpi_ci_by_game"]), s.get("actual_attack_econ_n", 0),
        sum(ac_at.values()), 100.0 * s.get("actual_attack_econ_n", 0) / max(1, sum(ac_at.values()))), ""]
    md += ["### 信念 / ENDGAME 诊断（%s 臂）" % main_arm, "",
           "- 信念 flags 覆盖（窗数）：`%s`" % json.dumps(s.get("belief_flags", {}), ensure_ascii=False),
           "- ENDGAME 条件命中（desired 近似，窗数）：`%s`" % json.dumps(s.get("endgame_conditions", {}), ensure_ascii=False),
           "- ENDGAME oracle：`%s`" % json.dumps(s.get("endgame_oracle", {}), ensure_ascii=False),
           "- 机制强制插入候选计数：`%s`" % json.dumps(s.get("forced_units", {}), ensure_ascii=False), ""]
    md += ["### 分局面板（%s 臂，rep0）" % main_arm, ""]
    for g in games:
        rows = [r for r in (s.get("rows_rep0", {}).get(g) or []) if (r.get("t") or 0) >= args.start]
        A = [r for r in rows if r.get("a_has")]
        st = collections.Counter(r.get("state") for r in rows)
        ed = [r for r in rows if r.get("state") == "ENDGAME"]
        mi = sum(1 for r in ed if (r.get("truth_ext") or 0) >= 2 or (r.get("truth_army") or 0) >= 5)
        mm = sum(1 for r in A if r.get("shadow_intent") == r.get("a_first_intent"))
        md.append("- %s：窗 %d / A %d，一致 %d（%s），ENDGAME %d（oracle 误判 %d），状态 %s" % (
            g, len(rows), len(A), mm, ("%.0f%%" % (100.0 * mm / len(A))) if A else "-",
            len(ed), mi, json.dumps(dict(st), ensure_ascii=False)))
    md.append("")
    if radius_metrics:
        md += ["### 可见性半径敏感性（mbs 臂，R=1）", "",
               "| 半径 | windows | A | intent 一致 | attack(A) | econ | ENDGAME | move | ENDGAME 误判率 |",
               "|---|---|---|---|---|---|---|---|---|"]
        for rr, v in radius_metrics.items():
            k = v["kpi"]
            md.append("| %spx | %d | %d | %.1f%% | %.1f%% | %.1f%% | %.1f%% | %.1f%% | %s |" % (
                rr, k["windows"], k["A_windows"], 100 * (k["intent_match"] or 0),
                100 * (k["attack_share_A"] or 0), 100 * (k["econ_share"] or 0),
                100 * (k["endgame_share"] or 0), 100 * (k["move_share"] or 0),
                v["endgame_oracle"].get("endgame_misjudge_rate")))
        md.append("")
    md += ["### 菜单合成覆盖率 / 已恢复观测", "",
           "- `%s`" % json.dumps(out.get("menu_coverage", {}), ensure_ascii=False),
           "- tasks 恢复：%s" % out["facts"]["tasks_note"], ""]
    md += ["### 附：人类混联赛基线（量级对照，不与影子混算）", "",
           "- 过开局后（min4-10）28.9 命令/分/玩家；move 60.5%、attack+attackMove 8.1%、produce 9.8%、build 11.2%、upgrade 4.5%。",
           "- 口径差异：人类为 1s 命令级、含 move 微操、FFA 多地图；与影子（4.8s 决策窗、in-sample Volcano、结构上限 ≤12.5/分）不可直接相减，仅作量级带。", ""]
    # next steps by fixed criteria
    md += ["## 1. 下一轮最该改的问题（数据判据自动定位）", ""]
    off_label = "off" if "off" in out["arms"] else main_arm
    s0 = out["arms"][off_label]
    k_sm, k_off = s["kpi"], s0["kpi"]
    act_tot = max(1, sum(ac_at.values()))
    io = s.get("endgame_oracle", {})
    md += ["1. **ENDGAME 证据门（条件 2）**：%s 臂 ENDGAME 占 %s，oracle 误判率 %s（ENDGAME 窗 %d 中误判 %d），"
           "条件命中 `%s`。`strategy._desired` 条件 2 `(enemy_cc and enemy_field_army<=2)` 的 `enemy_cc=曾见过CC`、"
           "`field=当前可见敌军` → 建议 `enemy_cc` 改“最近 10s 见到过敌方 CC”，并把 ENDGAME 的 push 门槛 4 恢复到 6。" % (
               main_arm, fmt_ci("endgame_share", k_sm, s["kpi_ci_by_game"]),
               io.get("endgame_misjudge_rate"), io.get("endgame_windows", 0), io.get("endgame_misjudge", 0),
               json.dumps(s.get("endgame_conditions", {}), ensure_ascii=False)),
           "2. **预算/队列执行缺口**：%s 臂 `funds≥1500 窗占比` %s、build+upgrade 占 A 窗 %s、attack 占 A 窗 %s；"
           "smoke 真局末段资金 27k–35k → `budget` 只记录未约束；建议把 `StrategyDecision.budget` 接到意图排序/花费过滤。" % (
               main_arm, fmt_ci("funds_ge1500_share", k_sm, s["kpi_ci_by_game"]),
               fmt_ci("build_upgrade_share_A", k_sm, s["kpi_ci_by_game"]),
               fmt_ci("attack_share_A", k_sm, s["kpi_ci_by_game"])),
           "3. **进攻/目标结构**：%s vs %s 的 A 窗 attack 占比 %s vs %s、econ 占比 %s vs %s；"
           "神鹿攻击动作 econ 占比 %.1f%%。若要更贴神鹿，可在 ATTACK/ENDGAME 提高进攻 offset、降低 build/upgrade 频次；"
           "若要更贴人类混联赛（attack 8%%），则需另立目标（二者不可兼得，需人类定夺）。" % (
               main_arm, off_label,
               fmt_ci("attack_share_A", k_sm, s["kpi_ci_by_game"]),
               fmt_ci("attack_share_A", k_off, s0["kpi_ci_by_game"]),
               fmt_ci("econ_share", k_sm, s["kpi_ci_by_game"]),
               fmt_ci("econ_share", k_off, s0["kpi_ci_by_game"]),
               100.0 * s.get("actual_attack_econ_n", 0) / act_tot), ""]
    md += ["## 2. 复现", "",
           "```bash", "cd /root/rw/rule_agent",
           "python3 shadow_eval_volcano.py --games g10,g11,g12,g13,g14,g15,g16,g17 --mode all --greedy \\",
           "  --repeats 5 --start 150 --radius-scan 600,900,1200 --out-json shadow_report.json --out-md shadow_report.md",
           "```", ""]
    text = "\n".join(md) + "\n"
    if args.out_md:
        Path(args.out_md).write_text(text, encoding="utf-8")
        print("[write]", args.out_md)
    if args.out_json:
        Path(args.out_json).write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
        print("[write]", args.out_json)


if __name__ == "__main__":
    main()
