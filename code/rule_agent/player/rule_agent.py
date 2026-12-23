# -*- coding: utf-8 -*-
"""规则层决策树在线玩家：用“胜方操作”决策树在真实对局里出命令。

协议契约同 agent-sdk/reference_agent.py：
  python3 rule_agent.py --out <dir> --ready <marker>
  env: B05_URL / B05_TOKEN / B06_CLIENT_WALL / AGENT_SDK_PATH / RULE_AGENT_ROOT

每轮：
  1. GET /v1/world + /v1/map + /v1/observe
  2. 把观察转成训练同款 104 维特征（复用 train_trees_v2.row_vector）
  3. 开局阶段用 opening_factory_tree / opening_unit_tree 定第一座厂和第一个兵
  4. 之后 intent_tree 选战术意图（进攻/生产/建造/巡逻守卫/维修回收/运输/升级）
     - 生产 → choice_produce_tree 选兵 → /v1/actions 排队
     - 建造 → choice_build_tree 选建筑 → /v1/commands build（矿点/基地旁）
     - 进攻 → attack_target_tree 选目标类别 → attack / attack_move
     - 巡逻守卫 → 守家或派 scout 去敌基地方向
     - 维修回收 → builder repair 受损/未完工建筑
     - 升级 → choice_upgrade_tree 选升级项 → /v1/actions
"""
from __future__ import annotations

import argparse
import base64
import gzip
import hashlib
import json
import math
import os
import random
import re
import struct
import sys
import time
import uuid
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
RULE_ROOT = Path(os.environ.get("RULE_AGENT_ROOT", "/root/rw/rule_agent"))
if str(RULE_ROOT) not in sys.path:
    sys.path.insert(0, str(RULE_ROOT))
SDK_PATH = os.environ.get("AGENT_SDK_PATH", "/root/rw/b09_probe/sdk/agent-sdk")
if SDK_PATH not in sys.path:
    sys.path.insert(0, SDK_PATH)

from client import API_VERSION, SDK_VERSION, Client  # noqa: E402
import train_trees_v2 as tt  # noqa: E402

# 2026-12-22 人类定调「重点是意识和机制，微操不是重点」新增三层（默认开启，可用 env 关闭以便回滚/A-B）：
#   RULE_MECHANISM=0 / RULE_BELIEF=0 / RULE_STRATEGY=0 / RULE_STRATEGY_REINFORCE=0
try:
    from mechanism import MechanismDB  # noqa: E402
    from belief import EnemyBelief  # noqa: E402
    from strategy import StrategyFSM  # noqa: E402
except Exception:  # pragma: no cover - 缺失新模块时退回旧行为
    MechanismDB = EnemyBelief = StrategyFSM = None


def _enable(name, default="1"):
    return os.environ.get(name, default).strip().lower() not in ("0", "false", "off", "no", "")

MODEL_DIR = RULE_ROOT / "models_v2"
BUILDER_TYPES = {"builder", "builderShip", "editorOrBuilder"}
TURRET_HINTS = ("turret", "antiair", "laser", "defence", "defense", "sam", "flak", "shield")
BUILDING_HINTS = ("commandcenter", "extractor", "factory", "turret", "antiair", "repair",
                  "nuke", "fabricator", "supplydepot", "wall", "fogrevealer")


def unit_class(t, bld=False):
    if not t:
        return "unknown"
    tl = str(t).lower()
    if tl in {x.lower() for x in BUILDER_TYPES} or "builder" in tl:
        return "builder"
    if "extractor" in tl:
        return "extractor"
    if "factory" in tl:
        return "factory"
    if "commandcenter" in tl:
        return "cc"
    if any(k in tl for k in TURRET_HINTS):
        return "turret"
    if bld or any(h in tl for h in BUILDING_HINTS):
        return "building"
    return "army"


def _feat_val(x, f):
    """训练/推理特征一致性：缺省/None 统一按 -1.0（league_ml._matrix 同口径）。"""
    v = x.get(f)
    try:
        return float(v) if v is not None else -1.0
    except Exception:
        return -1.0


def _eval_flat_tree(tp, x, features=None):
    """遍历导出的 GBDT 扁平树。tp["f"] 存的是**特征列号**（训练矩阵下标），
    必须经 features[列号] 映射为特征名再查 x（否则所有特征都取不到，退化成常数输出）。"""
    f, t, l, r, v = tp["f"], tp["t"], tp["l"], tp["r"], tp["v"]
    i = 0
    while f[i] >= 0:
        col = f[i]
        fname = features[col] if features is not None else col
        i = l[i] if _feat_val(x, fname) <= t[i] else r[i]
    return v[i]


class Tree:
    """单棵 CART（旧模型 cart）或 GBDT 集成（gbdt_v1，多分类 softmax(raw/temperature)）。
    gbdt_v1 带 calibrated=True，供上层做弃权门控。"""

    def __init__(self, path):
        d = json.load(open(path, encoding="utf-8"))
        self.classes = d["classes"]
        self.features = d["features"]
        self.fmt = d.get("format", "cart")
        self.calibrated = self.fmt.startswith("gbdt")
        self.temperature = float(d.get("temperature", 1.0))
        if self.fmt == "gbdt_v1":
            self.n_classes = int(d.get("n_classes") or len(self.classes))
            self.trees = d["trees"]
            self.nodes = None
        else:
            self.nodes = d["nodes"]
            self.trees = None

    def predict_probs(self, x):
        if self.trees is not None:
            C = self.n_classes
            raw = [0.0] * C
            for k, tp in enumerate(self.trees):
                raw[k % C] += _eval_flat_tree(tp, x, self.features)
            inv_t = 1.0 / max(self.temperature, 1e-3)
            z = [r * inv_t for r in raw]
            m = max(z)
            e = [math.exp(v - m) for v in z]
            s = sum(e) or 1.0
            order = sorted(range(C), key=lambda i: -e[i])
            return [(self.classes[i], round(e[i] / s, 6)) for i in order if e[i] > 0]
        ni = 0
        while not self.nodes[ni].get("leaf"):
            nd = self.nodes[ni]
            f = self.features[nd["feat"]]
            ni = nd["left"] if _feat_val(x, f) <= nd["thr"] else nd["right"]
        nd = self.nodes[ni]
        order = sorted(range(len(self.classes)), key=lambda i: -nd["probs"][i])
        return [(self.classes[i], float(nd["probs"][i])) for i in order if nd["probs"][i] > 0]

    def predict(self, x):
        out = self.predict_probs(x)
        return out[0] if out else ("?", 0.0)


class ValueHead:
    """二分类胜率头（gbdt_bin_v1）：p = sigmoid(sum(raw trees) / temperature)。"""

    def __init__(self, path):
        d = json.load(open(path, encoding="utf-8"))
        if d.get("format") != "gbdt_bin_v1":
            raise ValueError("unsupported value head format: %r" % (d.get("format"),))
        self.features = d["features"]
        self.trees = d["trees"]
        self.temperature = float(d.get("temperature", 1.0))
        self.calibrated = True

    def predict(self, x):
        raw = sum(_eval_flat_tree(tp, x, self.features) for tp in self.trees)
        z = raw / max(self.temperature, 1e-3)
        if z >= 0:
            return 1.0 / (1.0 + math.exp(-z))
        ez = math.exp(z)
        return ez / (1.0 + ez)


def _choice_abstained(tree, probs):
    """已校准（gbdt）选择器：top1 低于阈值视为弃权，不执行该意图（交回其他候选/规则）。"""
    if tree is None or not getattr(tree, "calibrated", False) or not probs:
        return False
    if not _enable("RULE_ABSTAIN", "1"):
        return False
    return float(probs[0][1]) < float(os.environ.get("RULE_CHOICE_ABSTAIN_P", "0.20"))


KNN_WEIGHTS = {
    "produce": {"t": 0.7, "funds": 2.5, "own_builders": 1.8, "own_extractors": 1.2, "own_factories": 1.2,
                "own_army": 1.0, "own_value": 0.5, "own_mechFactory": 1.0, "own_extractorT1": 0.8,
                "own_extractorT2": 0.8, "own_scout": 0.8, "enemy_total": 0.5, "enemy_army": 0.5,
                "enemy_dist_min": 0.4, "own_mechFactoryT2": 1.8, "own_airFactory": 1.2,
                "own_mechMinigun": 1.5, "own_plasmaTank": 1.2, "own_amphibiousJet": 1.0,
                "own_gunShip": 1.0, "own_heavyInterceptor": 0.8, "own_extractorT3": 1.0,
                "own_c_turret_t2_flame": 0.8},
    "build": {"t": 0.8, "funds": 2.5, "own_builders": 1.2, "own_extractors": 1.5, "own_factories": 1.5,
              "own_army": 0.8, "own_c_turret_t1": 2.5, "own_mechFactory": 1.2, "own_extractorT1": 1.0,
              "own_extractorT2": 1.0, "own_landFactory": 0.8, "enemy_total": 0.4, "enemy_army": 0.4,
              "enemy_dist_min": 0.4, "own_mechFactoryT2": 1.5, "own_airFactory": 1.5,
              "own_extractorT3": 1.2, "own_mechMinigun": 1.0, "own_plasmaTank": 0.8},
    "upgrade": {"t": 0.8, "funds": 2.0, "own_extractors": 1.2, "own_factories": 1.0, "own_army": 0.8,
                "own_builders": 1.0, "own_extractorT1": 1.0, "own_extractorT2": 1.0, "own_mechFactory": 1.0,
                "own_mechFactoryT2": 1.2, "own_extractorT3": 1.0, "own_airFactory": 0.8},
    "attack_target": {"own_army": 1.0, "own_value": 0.8, "enemy_army": 1.2, "enemy_value": 0.8,
                      "enemy_builders": 1.2, "enemy_extractors": 1.2, "enemy_factories": 1.2,
                      "enemy_total": 1.0, "enemy_dist_min": 1.0, "t": 0.5, "enemy_cc": 1.0,
                      "enemy_turret": 0.8},
    # 神鹿 replay 里 move 微操 1037 条（retreat 57% / advance 26% / side 17%）
    "move": {"t": 0.5, "own_army": 1.2, "enemy_army": 1.2, "enemy_dist_min": 1.2, "own_damaged": 1.5,
             "own_value": 0.6, "enemy_value": 0.6, "army_ratio": 1.0, "value_ratio": 1.0,
             "own_mechGun": 0.8, "own_mechMinigun": 0.8, "enemy_mechGun": 0.6,
             "own_builders": 0.4, "own_factories": 0.4, "funds": 0.3},
}


class KnnTree:
    """在神鹿 Volcano 真实操作窗口里找最相似的 k 个局面，照她当时的选择做。"""

    def __init__(self, data, task):
        self.features = data["features"]
        self.task = task
        t = data["tasks"][task]
        self.X = t["X"]
        self.y = t["y"]
        n = len(self.X)
        d = len(self.features)
        self.mean = []
        self.std = []
        for j in range(d):
            col = [row[j] for row in self.X]
            mu = sum(col) / n
            var = sum((v - mu) ** 2 for v in col) / n
            self.mean.append(mu)
            self.std.append(math.sqrt(var) if var > 1e-12 else 0.0)
        wmap = KNN_WEIGHTS.get(task, {})
        self.w = [float(wmap.get(f, 0.0)) for f in self.features]

    def predict_probs(self, x):
        vec = [float(x.get(f, 0.0)) for f in self.features]
        dists = []
        for i, row in enumerate(self.X):
            dd = 0.0
            for j in range(len(vec)):
                wj = self.w[j]
                s = self.std[j]
                if wj <= 0.0 or s == 0.0:
                    continue
                diff = abs(vec[j] - row[j]) / s
                if diff > 3.0:
                    diff = 3.0
                dd += wj * diff * diff
            dists.append((dd, i))
        dists.sort(key=lambda z: z[0])
        k = min(5, len(dists))
        score = Counter()
        tot = 0.0
        for dd, i in dists[:k]:
            w = 1.0 / (0.2 + dd)
            score[self.y[i]] += w
            tot += w
        return [(lab, s / tot) for lab, s in score.most_common()]

    def predict(self, x):
        out = self.predict_probs(x)
        return out[0] if out else ("?", 0.0)


def load_specialist_volcano():
    """Volcano 专用“神鹿操作”策略：默认 /root/rw/rule_agent/models_volcano_uniq8。
    目录里若有 knn.json，则选兵/选建筑/选升级/进攻目标改用 kNN（照最像的神鹿局面做）。"""
    d = Path(os.environ.get("RULE_SPECIALIST_VOLCANO", "/root/rw/rule_agent/models_volcano_uniq10"))
    if not (d / "intent_tree.tree.json").is_file():
        return None, ""
    trees = {}
    for name in ("intent_tree", "choice_produce_tree", "choice_build_tree", "choice_upgrade_tree",
                 "attack_target_tree", "opening_factory_tree", "opening_unit_tree"):
        fp = d / (name + ".tree.json")
        if fp.is_file():
            trees[name] = Tree(fp)
    knn_path = d / "knn.json"
    if knn_path.is_file():
        kd = json.load(open(knn_path, encoding="utf-8"))
        for task, tname in (("produce", "choice_produce_tree"), ("build", "choice_build_tree"),
                            ("upgrade", "choice_upgrade_tree"), ("attack_target", "attack_target_tree")):
            if task in (kd.get("tasks") or {}):
                trees[tname] = KnnTree(kd, task)
    # 选兵单独用带 T2 厂/高级兵种特征的 112 维 kNN（建筑/升级仍用 96 维，避免改节奏）
    p112 = d / "knn_produce_112.json"
    if p112.is_file():
        kd2 = json.load(open(p112, encoding="utf-8"))
        if "produce" in (kd2.get("tasks") or {}):
            trees["choice_produce_tree"] = KnnTree(kd2, "produce")
    pmv = d / "knn_move.json"
    if pmv.is_file():
        kd3 = json.load(open(pmv, encoding="utf-8"))
        if "move" in (kd3.get("tasks") or {}):
            trees["move_tree"] = KnnTree(kd3, "move")
    return trees, str(d)


def load_models():
    base = MODEL_DIR
    latest = base / "latest.txt"
    if latest.is_file():
        p = Path(latest.read_text(encoding="utf-8").strip())
        if (p / "intent_tree.tree.json").is_file():
            base = p
    trees = {}
    for name in ("intent_tree", "choice_produce_tree", "choice_build_tree", "choice_upgrade_tree",
                 "attack_target_tree", "opening_factory_tree", "opening_unit_tree"):
        fp = base / (name + ".tree.json")
        if fp.is_file():
            trees[name] = Tree(fp)
    vh = base / "value_head.tree.json"
    if vh.is_file() and _enable("RULE_VALUE_HEAD", "1"):
        try:
            # 值头只在验证集 AUC 达标时启用（小样本噪声期自动不接进攻闸门，退回旧规则）
            _vd = json.load(open(vh, encoding="utf-8"))
            _min_auc = float(os.environ.get("RULE_VALUE_HEAD_MIN_AUC", "0.55"))
            # 值头启用三重门：验证 AUC 达标 + 验证集覆盖足够局数/样本量
            # （小样本下按局分组验证的 AUC 方差极大：10 局留一局 AUC 0.001~0.931，均值 0.478）
            _min_val = int(os.environ.get("RULE_VALUE_HEAD_MIN_VAL", "300"))
            _min_games = int(os.environ.get("RULE_VALUE_HEAD_MIN_GAMES", "3"))
            if (float(_vd.get("val_auc", 0.0)) >= _min_auc
                    and int(_vd.get("val_n", 0)) >= _min_val
                    and int(_vd.get("val_groups", 0)) >= _min_games):
                trees["value_head"] = ValueHead(vh)
        except Exception:
            pass
    prices = {}
    if (MODEL_DIR / "prices.json").is_file():
        prices = json.load(open(MODEL_DIR / "prices.json", encoding="utf-8"))
    mapfeat = {}
    if (MODEL_DIR / "map_features.json").is_file():
        mapfeat = json.load(open(MODEL_DIR / "map_features.json", encoding="utf-8"))
    return trees, prices, mapfeat, str(base)


def feat_type(t):
    """神鹿样本里矿只记成 extractorT1/T2/T3；游戏里升级后的矿会带变体后缀
    （如 extractorT3_reinforced、extractorT3_overclocked_0），统计特征时归回主类型。"""
    tl = str(t or "?")
    for base in ("extractorT3", "extractorT2", "extractorT1"):
        if tl.startswith(base) and tl != base:
            return base
    return tl


def summarize_units(units, prices):
    c = Counter()
    buildings = builders = extractors = factories = army = damaged = 0
    value = 0.0
    for u in units or []:
        t = u.get("type") or "?"
        c[feat_type(t)] += 1
        cl = unit_class(t, bool(u.get("bld")))
        if cl in ("extractor", "factory", "cc", "turret", "building"):
            buildings += 1
            if cl == "extractor":
                extractors += 1
            if cl == "factory":
                factories += 1
        elif cl == "builder":
            builders += 1
        else:
            army += 1
            value += float(prices.get(t, 0) or 0)
        hp, mh = u.get("hp"), u.get("maxHp")
        if hp is not None and mh and hp < mh * 0.99:
            damaged += 1
    return {"total": len(units or []), "buildings": buildings, "builders": builders,
            "extractors": extractors, "factories": factories, "army": army,
            "damaged": damaged, "value": round(value, 1), "by_type": dict(c)}


class Terrain:
    """从游戏 tmx 的 Ground 层解出可建造地形（L=陆地/W=水/V=熔岩/C=山崖）。"""

    def __init__(self, tmx_path):
        self.w = self.h = 0
        self.grid = []
        try:
            root = ET.parse(tmx_path).getroot()
            self.w = int(root.attrib.get("width", 0))
            self.h = int(root.attrib.get("height", 0))
            rng = []
            for ts in root.findall("tileset"):
                fg = int(ts.attrib.get("firstgid", 0))
                nm = (ts.attrib.get("name") or ts.attrib.get("source") or "").lower()
                rng.append((fg, nm))
            rng.sort()

            def cat(gid):
                gid = gid & 0x1FFFFFFF
                if gid <= 0:
                    return "L"
                nm = ""
                for fg, name in rng:
                    if gid >= fg:
                        nm = name
                    else:
                        break
                if "water" in nm:
                    return "W"
                if "lava" in nm:
                    return "V"
                if "mountain" in nm or "ridge" in nm:
                    return "C"
                return "L"
            ground = ""
            for lay in root.findall("layer"):
                if (lay.attrib.get("name") or "").lower() == "ground":
                    ground = lay.findtext("data") or ""
            if ground.strip():
                raw = gzip.decompress(base64.b64decode(ground.strip()))
                gids = struct.unpack("<%dI" % (len(raw) // 4), raw)
                self.grid = [cat(g) for g in gids]
        except Exception:
            self.grid = []

    def at(self, x, y):
        if not self.grid:
            return "?"
        tx, ty = int(x / 20), int(y / 20)
        if 0 <= tx < self.w and 0 <= ty < self.h:
            return self.grid[ty * self.w + tx]
        return "?"

    def buildable(self, x, y, radius=0):
        if not self.grid:
            return True
        for dx in range(-radius, radius + 1):
            for dy in range(-radius, radius + 1):
                tx, ty = int(x / 20) + dx, int(y / 20) + dy
                if not (0 <= tx < self.w and 0 <= ty < self.h):
                    return False
                if self.grid[ty * self.w + tx] != "L":
                    return False
        return True


class RulePlayer:
    def __init__(self, client, trees, prices, mapfeat, out_dir, volcano_trees=None):
        self.client = client
        self.base_trees = trees
        self.volcano_trees = volcano_trees
        self.trees = trees
        self.prices = prices
        self.mapfeat = mapfeat
        self.out = out_dir
        self.player_id = None
        self.epoch = None
        self.menu_cache = {}
        self.menu_frame = None
        self.enemy_base_guess = None
        self.enemy_cc_guess = None
        self.enemy_bld_guess = None
        self.enemy_bld_time = 0.0
        self.last_seen_enemy = None
        self.focus_target = None
        self.scout_idx = 0
        self.scout_wp = None
        self.last_cmd = {}
        self.decisions = []
        self.action_log = open(out_dir / "decisions.jsonl", "a", encoding="utf-8")
        self.cmd_seq = 0
        self.spent = 0.0
        self.opening_done = {"factory": False, "unit": False}
        self.opening_factory_choice = None
        self.rid_meta = {}
        self.produced = Counter()
        self.build_fail = Counter()
        self.last_build_attempt = {}
        self.recent_builds = []
        self.terrains = {}
        self.current_map = ""
        self.pending = None
        self.latest = None
        # ---- L1 机制事实库 / 对手信念 / 战略意图状态机（2026-12-22 定调新增，可 env 关闭）----
        self.mech = None
        if MechanismDB is not None and _enable("RULE_MECHANISM", "1"):
            fp = os.environ.get("RULE_MECHANISM_FACTS") or str(HERE / "mechanism_facts.json")
            if Path(fp).is_file():
                try:
                    self.mech = MechanismDB(fp)
                except Exception:
                    self.mech = None
        self.belief = EnemyBelief(self.mech) if (EnemyBelief is not None and _enable("RULE_BELIEF", "1")) else None
        self.strategy = None
        if StrategyFSM is not None and _enable("RULE_STRATEGY", "1"):
            self.strategy = StrategyFSM(reinforce=_enable("RULE_STRATEGY_REINFORCE", "1"))
        self.air_factory_seen_t = None

    # ---------------- protocol helpers ----------------
    def next_rid(self):
        self.cmd_seq += 1
        return "rule-p%s-%s-%05d" % (self.player_id, self.nonce, self.cmd_seq)

    def submit(self, route, body, tag):
        rid = self.next_rid()
        full = dict(body, requestId=rid, worldEpoch=self.epoch)
        try:
            prepared = self.client.prepare(route, full)
        except Exception as e:
            return None, {"error": "prepare:%s" % e}
        reply = self.client.submit(prepared)
        self.last_cmd[tag] = time.time()
        self.rid_meta[rid] = tag
        if self.latest is not None:
            self.latest[rid] = reply.data
        if self.pending is not None and reply.status not in (400, 401, 403, 404, 409, 422):
            self.pending[rid] = (prepared, time.monotonic())
        return rid, reply.data

    def on_result(self, rid, data):
        tag = self.rid_meta.get(rid, "")
        result = (data or {}).get("result")
        if tag.startswith("build:") and result in ("rejected", "cancelled", "interrupted"):
            self.build_fail[tag.split(":", 1)[1]] += 1

    def menu(self, unit_id, frame):
        if self.menu_frame != frame:
            self.menu_cache = {}
            self.menu_frame = frame
        if unit_id in self.menu_cache:
            return self.menu_cache[unit_id]
        r = self.client.actions(unit_id)
        acts = []
        if r.status == 200 and r.data.get("worldEpoch") == self.epoch:
            acts = r.data.get("actions") or []
        self.menu_cache[unit_id] = acts
        return acts

    @staticmethod
    def valid(a):
        return a.get("visible") is True and a.get("locked") is False and a.get("available") is True

    @staticmethod
    def _fog_proxy(t):
        """fog_mean 线上不可见：用训练集获胜方样本按分钟的雾值中位数拟合代理曲线（[IN] 近似）。
        旧实现 min(0.33, 0.05+0.05*t/60) 会让 3 分钟后样本掉出训练分布。"""
        anchors = ((0.0, 0.16), (60.0, 0.32), (120.0, 0.39), (240.0, 0.41),
                   (300.0, 0.41), (360.0, 0.63), (420.0, 0.65), (540.0, 0.70), (1200.0, 0.70))
        if t <= anchors[0][0]:
            return anchors[0][1]
        for (t0, v0), (t1, v1) in zip(anchors, anchors[1:]):
            if t <= t1:
                if t1 == t0:
                    return v1
                return round(v0 + (v1 - v0) * (t - t0) / (t1 - t0), 4)
        return anchors[-1][1]

    # ---------------- features ----------------
    def build_features(self, obs, world, mp, own, enemies, allies, map_name):
        mf = self.mapfeat.get(map_name) or self.mapfeat.get("__avg__")
        if not mf:
            mf = {"land_pct": 0.0, "water_pct": 0.0, "lava_pct": 0.0, "bridge_pct": 0.0,
                  "cliff_pct": 0.0, "tiles_w": mp.get("width", 3000) / 20.0,
                  "tiles_h": mp.get("height", 3000) / 20.0,
                  "resources_n": len(mp.get("metalSpots") or [])}
        t = (obs.get("gameTimeMs") or 0) / 1000.0
        so = summarize_units(own, self.prices)
        se = summarize_units(enemies, self.prices)
        sa = summarize_units(allies, self.prices)
        edist = None
        if own and enemies:
            cx = sum(u.get("x", 0.0) for u in own) / len(own)
            cy = sum(u.get("y", 0.0) for u in own) / len(own)
            edist = round(min(math.hypot(u.get("x", cx) - cx, u.get("y", cy) - cy) for u in enemies), 1)
        credits = (obs.get("resources") or {}).get("credits", 0)
        # 训练集 state_v2 实测：income = 18 + 8 * extractors（旧线上写 19 差 1）；
        # expense 全量样本恒 0、ghosts_n 恒 0、n_teams 1v1=2、self_defeated=False，与训练一致。
        income = 18.0 + 8.0 * so["extractors"]
        # fog_mean 线上 API 不公开，用训练集获胜方样本按分钟雾值中位数拟合代理（[IN]）；
        # 旧实现上限 0.33 会使 3 分钟后样本 OOD（训练中位数 0~10 分钟约 0.16→0.70）。
        fog = self._fog_proxy(t)
        n_teams = 2
        for src in (obs, world):
            if isinstance(src, dict):
                for k in ("n_teams", "teamCount", "teamsCount"):
                    if isinstance(src.get(k), int) and src[k] >= 2:
                        n_teams = src[k]
        row = {
            "t": round(t, 2), "funds": credits, "income": income, "expense": 0.0,
            "own": so, "enemy": se, "ally": sa,
            "fog": {}, "fog_mean": fog, "ghosts_n": 0,
            "enemy_dist_min": edist, "n_teams": n_teams, "enemy_teams_defeated": 0,
            "self_defeated": False, "view_id": None,
        }
        vec = tt.row_vector(row, {None: mf})
        feats = {name: float(vec[i]) for i, name in enumerate(tt.FEATURE_NAMES)}
        # ---- 状态级空间特征（v3b，与 build_state_samples_v2 同公式；缺值 -1 对齐训练）----
        def _sp_xy(u):
            try:
                return float(u.get("x")), float(u.get("y"))
            except Exception:
                return None
        def _sp_cen(us):
            pts = [q for q in (_sp_xy(u) for u in us) if q]
            if not pts:
                return None
            return (sum(q[0] for q in pts) / len(pts), sum(q[1] for q in pts) / len(pts))
        def _sp_dist(a, b):
            if not a or not b:
                return None
            return round(((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** 0.5, 1)
        def _sp_mind(pt, us):
            if not pt:
                return None
            ds = []
            for u in us:
                q = _sp_xy(u)
                if q:
                    ds.append(((q[0] - pt[0]) ** 2 + (q[1] - pt[1]) ** 2) ** 0.5)
            return round(min(ds), 1) if ds else None
        def _sp_cl(u):
            try:
                return unit_class(u.get("type"), bool(u.get("bld")))
            except Exception:
                return unit_class(u.get("type"))
        own_cc = next((u for u in own if _sp_cl(u) == "cc"), None)
        en_cc = next((u for u in enemies if _sp_cl(u) == "cc"), None)
        own_cc_pt = _sp_xy(own_cc) if own_cc else None
        en_cc_pt = _sp_xy(en_cc) if en_cc else None
        own_ar = [u for u in own if _sp_cl(u) == "army"]
        en_ar = [u for u in enemies if _sp_cl(u) == "army"]
        oc = _sp_cen(own_ar) or _sp_cen(own)
        ec = _sp_cen(en_ar) or _sp_cen(enemies)
        own_econ = [u for u in own if _sp_cl(u) in ("extractor", "factory", "builder")]
        d_cc = _sp_dist(own_cc_pt, en_cc_pt)
        mix = [x for x in (_sp_mind(_sp_xy(u), en_ar) for u in own_econ) if x is not None]
        def _fv(v):
            return float(v) if v is not None else -1.0
        feats.update({
            "sp_enemy_cc_vis": 1.0 if en_cc_pt else 0.0,
            "sp_d_cc": _fv(d_cc),
            "sp_army_gap": _fv(_sp_dist(oc, ec)),
            "sp_army_to_own_cc": _fv(_sp_dist(oc, own_cc_pt)),
            "sp_army_to_enemy_cc": _fv(_sp_dist(oc, en_cc_pt)),
            "sp_enemy_army_to_own_cc": _fv(_sp_mind(own_cc_pt, en_ar)),
            "sp_enemy_army_to_own_econ": float(round(min(mix), 1)) if mix else -1.0,
        })
        # ---- 细化空间特征 v4（与 build_state_samples_v2 同公式；仅当前可见状态）----
        def _pts_cls4(us, cls):
            return [q for q in (_sp_xy(u) for u in us if _sp_cl(u) == cls) if q]
        en_ext4 = _pts_cls4(enemies, "extractor")
        en_fac4 = _pts_cls4(enemies, "factory")
        en_bld4 = _pts_cls4(enemies, "builder")
        en_tur4 = _pts_cls4(enemies, "turret")
        en_army4 = _pts_cls4(enemies, "army")
        own_tur4 = _pts_cls4(own, "turret")
        own_econ4 = [q for q in (_sp_xy(u) for u in own_econ) if q]
        en_econ4 = en_ext4 + en_fac4 + en_bld4
        def _mind4(pt, pts):
            if not pt or not pts:
                return -1.0
            return float(round(min(((pt[0] - q[0]) ** 2 + (pt[1] - q[1]) ** 2) ** 0.5 for q in pts), 1))
        def _spread4(cen, us):
            if not cen or not us:
                return -1.0
            ds = [((q[0] - cen[0]) ** 2 + (q[1] - cen[1]) ** 2) ** 0.5 for q in (_sp_xy(u) for u in us) if q]
            return float(round(sum(ds) / len(ds), 1)) if ds else -1.0
        mw4 = float(mp.get("width", 3000.0) or 3000.0)
        mh4 = float(mp.get("height", 3000.0) or 3000.0)
        prog4 = -1.0
        if oc and own_cc_pt and en_cc_pt:
            vx, vy = en_cc_pt[0] - own_cc_pt[0], en_cc_pt[1] - own_cc_pt[1]
            vv = vx * vx + vy * vy
            if vv > 1e-6:
                prog4 = float(round(max(0.0, min(1.0, ((oc[0] - own_cc_pt[0]) * vx + (oc[1] - own_cc_pt[1]) * vy) / vv)), 4))
        near_en_econ4 = None
        if oc and en_econ4:
            near_en_econ4 = min(en_econ4, key=lambda q: (q[0] - oc[0]) ** 2 + (q[1] - oc[1]) ** 2)
        guard4 = -1.0
        if near_en_econ4 is not None:
            guard4 = 1.0 if (en_tur4 and min(((q[0] - near_en_econ4[0]) ** 2 + (q[1] - near_en_econ4[1]) ** 2) ** 0.5 for q in en_tur4) <= 260.0) else 0.0
        d_army_tur4 = _mind4(oc, en_tur4)
        in_tur4 = -1.0 if d_army_tur4 < 0 else (1.0 if d_army_tur4 <= 380.0 else 0.0)
        spread_units4 = own_ar or own
        feats.update({
            "sp_army_cx": float(round(oc[0] / mw4, 4)) if oc else -1.0,
            "sp_army_cy": float(round(oc[1] / mh4, 4)) if oc else -1.0,
            "sp_army_spread": _spread4(oc, spread_units4),
            "sp_army_progress": prog4,
            "sp_d_army_en_army": _mind4(oc, en_army4),
            "sp_d_army_en_builder": _mind4(oc, en_bld4),
            "sp_d_army_en_extractor": _mind4(oc, en_ext4),
            "sp_d_army_en_factory": _mind4(oc, en_fac4),
            "sp_d_army_en_turret": d_army_tur4,
            "sp_d_army_en_econ": _mind4(oc, en_econ4),
            "sp_d_army_own_econ": _mind4(oc, own_econ4),
            "sp_d_army_own_turret": _mind4(oc, own_tur4),
            "sp_n_en_extractor": float(len(en_ext4)),
            "sp_n_en_factory": float(len(en_fac4)),
            "sp_n_en_turret": float(len(en_tur4)),
            "sp_en_turret_guards_econ": guard4,
            "sp_army_in_en_turret_range": in_tur4,
        })
        self._last_feats = feats
        return feats, so, se

    def queued_count(self, own, key):
        n = 0
        for u in own:
            for q in u.get("productionQueue") or []:
                if key in (q.get("actionId") or "").lower():
                    n += int(q.get("count") or 1)
        return n

    HUMAN_UNIT_CAPS = {"builder": 3, "scout": 1}
    HUMAN_BUILD_CAPS = {"mechFactory": 6, "airFactory": 2}
    HUMAN_UPGRADE_CAPS = {"mechFactoryT2": 1, "extractorT3": 3, "c_turret_t2_flame": 3}

    def human_cap_reached(self, own, kind):
        # 神鹿 g8-g17 十局真实操作观察到的上限：建造者整局最多 3 个、侦察最多 1 个、炮塔最多 3 座；
        # 机甲厂最多 6 座（含 T2）、空军厂最多 2 座、T2 机甲厂最多升 1 次、T3 矿最多升 3 次、
        # 火焰塔（c_turret_t2_flame）最多升 3 次。
        # 兵种数量上限（mechGun≤20 等）试过：规则 AI 兵的操作质量不如神鹿，压到 20 个机枪机甲后
        # 打不过旧模型（smoke39/40 连败），已撤回，只在 builder/scout 上用累计上限防止死一个补一个。
        if kind == "turret":
            return sum(1 for u in own if unit_class(u.get("type")) == "turret") >= 3
        cap = self.HUMAN_UNIT_CAPS.get(kind)
        if cap:
            return self.produced.get(kind, 0) >= cap
        cap = self.HUMAN_BUILD_CAPS.get(kind)
        if cap:
            pts = []
            have = 0
            for u in own:
                t = u.get("type") or ""
                if kind == "extractor":
                    same = "extractor" in t.lower()
                else:
                    same = t == kind or (kind == "mechFactory" and t == "mechFactoryT2")
                if same:
                    have += 1
                    pts.append((u.get("x", 0.0), u.get("y", 0.0)))
            # 已提交但 builder 还在路上的建造也算（施工单位还没出现在观察里，smoke48 因此多盖了第 3 座空军厂）
            now = time.time()
            for x, y, ts, bt in self.recent_builds:
                if now - ts > 90.0:
                    continue
                if kind == "extractor":
                    same = "extractor" in (bt or "").lower()
                else:
                    same = bt == kind or (kind == "mechFactory" and bt == "mechFactoryT2")
                if not same:
                    continue
                if any(math.hypot(x - px, y - py) < 90 for px, py in pts):
                    continue
                have += 1
            return have >= cap
        cap = self.HUMAN_UPGRADE_CAPS.get(kind)
        if cap:
            return self.produced.get("upg:" + kind, 0) >= cap
        return False

    # ---------------- geometry ----------------
    def base_anchor(self, own):
        cc = next((u for u in own if unit_class(u.get("type")) == "cc"), None)
        if cc:
            return cc["x"], cc["y"]
        if own:
            return sum(u["x"] for u in own) / len(own), sum(u["y"] for u in own) / len(own)
        return 500.0, 500.0

    def clamp(self, x, y, mp):
        w, h = mp.get("width", 3000.0), mp.get("height", 3000.0)
        return {"x": round(min(max(32.0, x), w - 32.0), 2), "y": round(min(max(32.0, y), h - 32.0), 2)}

    def enemy_guess(self, own, mp):
        # 优先记住的敌方 CC/基地位置，其次信念层最后已知的压迫点（侦察更新的 CC/厂/矿），
        # 再其次 40 秒内见过的敌方工厂，最后镜像点；避免停在已拆掉的旧建筑废墟上
        if self.enemy_cc_guess:
            return self.enemy_cc_guess
        if self.belief is not None:
            p = self.belief.push_point()
            if p is not None:
                return p
        if self.enemy_base_guess:  # 旧实现只写不读的死字段，现在作为信念层缺失时的兜底接入决策
            return self.enemy_base_guess
        if self.enemy_bld_guess and (time.monotonic() - self.enemy_bld_time) < 40.0:
            return self.enemy_bld_guess
        bx, by = self.base_anchor(own)
        return (mp.get("width", 3000.0) - bx, mp.get("height", 3000.0) - by)

    def get_terrain(self, map_name):
        if map_name in self.terrains:
            return self.terrains[map_name]
        terrain = None
        cands = [
            os.environ.get("RULE_MAP_DIR", ""),
            str(RULE_ROOT.parent / "b11_live" / "runtime" / "assets" / "maps" / "skirmish"),
            "/root/rw/b11_live/runtime/assets/maps/skirmish",
        ]
        for d in cands:
            if not d:
                continue
            fp = Path(d) / (map_name + ".tmx")
            if fp.is_file():
                terrain = Terrain(str(fp))
                break
        self.terrains[map_name] = terrain
        return terrain

    def build_point(self, btype, own, mp, attempt=0, busy=None):
        bl = btype.lower()
        busy = busy or []
        bx, by = self.base_anchor(own)
        terrain = self.get_terrain(self.current_map)
        spots = mp.get("metalSpots") or []
        if "extractor" in bl and spots:
            own_ext = [(u["x"], u["y"]) for u in own if unit_class(u.get("type")) == "extractor"]
            cands = sorted(spots, key=lambda s: math.hypot(s["x"] - bx, s["y"] - by))
            good = []
            for s in cands:
                # 神鹿基地 (1390,430) 的矿 5 座、最远 1568px；smoke58 试过 1600px + 矿上限 5，
                # 终局只剩 3 座矿（远矿被拆），还是 1200px + 矿上限 5 更稳（smoke47-56 都是 5 座）
                if math.hypot(s["x"] - bx, s["y"] - by) > 1200:
                    continue
                if any(math.hypot(s["x"] - ex, s["y"] - ey) <= 110 for ex, ey in own_ext):
                    continue
                if any(math.hypot(s["x"] - ex, s["y"] - ey) <= 110 for ex, ey in busy):
                    continue
                if terrain is not None and not terrain.buildable(s["x"], s["y"], 0):
                    continue
                good.append(s)
            if good:
                s = good[min(attempt, len(good) - 1)]
                return self.clamp(s["x"], s["y"], mp)
            # 附近没有空矿点了：不要在基地旁随便找块地当矿盖
            return None
        # 建筑：在基地附近找可建造陆地（避开悬崖/水/熔岩），优先自家后方
        ex, ey = self.enemy_guess(own, mp)
        dx, dy = bx - ex, by - ey
        d = math.hypot(dx, dy) or 1.0
        back = (dx / d, dy / d)
        taken = [(u["x"], u["y"]) for u in own
                 if unit_class(u.get("type")) in ("extractor", "factory", "cc", "turret", "building")] + busy
        W, H = mp.get("width", 3000.0), mp.get("height", 3000.0)
        cands = []
        for r in range(100, 760, 20):
            for k in range(24):
                ang = math.pi * 2 * k / 24
                ox, oy = math.cos(ang), math.sin(ang)
                x, y = bx + ox * r, by + oy * r
                if not (40 < x < W - 40 and 40 < y < H - 40):
                    continue
                if terrain is not None and not terrain.buildable(x, y, 1):
                    continue
                if any(math.hypot(x - tx, y - ty) < 90 for tx, ty in taken):
                    continue
                bias = ox * back[0] + oy * back[1]
                cands.append((-r + bias * 120.0, x, y))
        if cands:
            cands.sort(key=lambda t: -t[0])
            picked = []
            for _, x, y in cands:
                if all(math.hypot(x - px, y - py) > 60 for px, py in picked):
                    picked.append((x, y))
                if len(picked) > 8:
                    break
            x, y = picked[min(attempt, len(picked) - 1)]
            return self.clamp(x, y, mp)
        return self.clamp(bx + 200, by + 200, mp)

    # ---------------- actions ----------------
    def try_produce(self, unit, own, frame, game_ms):
        producers = [u for u in own if u.get("complete", 1) >= 1 and
                     unit_class(u.get("type")) in ("factory", "cc")]
        # 工厂优先
        producers.sort(key=lambda u: 0 if unit_class(u.get("type")) == "factory" else 1)
        for prod in producers:
            acts = self.menu(prod["id"], frame)
            for a in acts:
                if (a.get("displayType") == "queueUnit" and a.get("producedType") == unit
                        and a.get("supported") is True and self.valid(a)
                        and (a.get("parameters") or {}).get("point") == "none"):
                    queue = prod.get("productionQueue") or []
                    if len(queue) >= 2:
                        continue
                    if a.get("available") is False:
                        # 菜单里可见但当前不可用（多数是钱不够，如 mechMinigun 要 5000），跳过不提交
                        continue
                    rid, data = self.submit("actions", {"actorId": prod["id"], "actionId": a["actionId"]},
                                            "produce:" + unit)
                    if rid:
                        self.produced[unit] += 1
                    return rid, data, prod["id"], a["actionId"]
        return None, None, None, None

    def try_build(self, btype, own, mp, frame, game_ms):
        if self.mech is not None and self.mech.can_build_now(btype, own) is False:
            return None, None, None, None  # 机制事实库：当前无对应建造者/只能升级得到，不提交
        now = time.time()
        if now - self.last_build_attempt.get(btype, 0) < 3.0:
            return None, None, None, None
        # 协议里 builder 的 build waypoint 不带 buildType，只能拿到目标坐标；
        # 把这些“正在赶去/正在造”的点收集起来，选点时避开，避免两三个 builder 抢同一个矿点
        busy = []
        for u in own:
            for wp in u.get("waypoints") or []:
                if wp.get("kind") == "build":
                    pt = wp.get("point") or {}
                    if pt.get("x") is not None and pt.get("y") is not None:
                        busy.append((float(pt["x"]), float(pt["y"])))
        # 刚提交过的建造点先占住 180 秒：builder 走路慢（远矿点要 80-120 秒才到），
        # 60 秒就过期会让另一个空闲 builder 反复点同一个矿点（smoke43 里 5 个矿点各重复 2-3 次）
        self.recent_builds = [(x, y, ts, bt) for x, y, ts, bt in self.recent_builds if now - ts < 180.0]
        busy += [(x, y) for x, y, _, _ in self.recent_builds]
        attempt = self.build_fail.get(btype, 0)
        builders = [u for u in own if u.get("complete", 1) >= 1 and unit_class(u.get("type")) == "builder"]
        builders.sort(key=lambda u: len(u.get("waypoints") or []))
        for b in builders:
            if b.get("waypoints"):
                continue
            acts = self.menu(b["id"], frame)
            for a in acts:
                if (a.get("commandRoute") == "build" and a.get("buildType") == btype
                        and self.valid(a)):
                    pt = self.build_point(btype, own, mp, attempt, busy)
                    if pt is None:
                        return None, None, None, None
                    body = {"subjects": [b["id"]], "kind": "build", "buildType": a.get("buildType"),
                            "tech": a.get("buildTech", 1), "point": pt, "queuePolicy": "replace"}
                    rid, data = self.submit("commands", body, "build:" + btype)
                    self.last_build_attempt[btype] = now
                    self.recent_builds.append((pt["x"], pt["y"], now, btype))
                    return rid, data, b["id"], pt
        return None, None, None, None

    def try_upgrade(self, target, own, frame, game_ms):
        # 人类胜方常在建筑还没盖完时就点升级（g14 0.43 / g17 0.73 进度），所以不要求 complete；
        # 但已经排着升级/生产队列的建筑不重复提交，且只认主升级（actionId 形如 target_数字，
        # 如 extractorT3_0 / mechFactoryT2_2）；extractorT3_reinforced_1 这种 T3 二段变体分支
        # 神鹿 g8-g17 十局从未点过，不跟。
        pat = re.compile(r"^" + re.escape(target) + r"_\d+$")
        if self.mech is not None and self.mech.can_upgrade_now(target, own) is False:
            return None, None, None, None  # 机制事实库：前置建筑不存在，不浪费提交
        for u in own:
            if u.get("productionQueue"):
                continue
            if self.mech is not None and self.mech.has_upgrade_base(u.get("type"), target, own) is False:
                continue  # 不是该升级的前置建筑（例如 T3 变体矿/已升级变体）
            acts = self.menu(u["id"], frame)
            for a in acts:
                if a.get("displayType") == "upgrade" and a.get("supported") is True and self.valid(a):
                    aid = a.get("actionId") or ""
                    if pat.match(aid):
                        rid, data = self.submit("actions", {"actorId": u["id"], "actionId": aid},
                                                "upgrade:" + target)
                        if rid:
                            self.produced["upg:" + target] += 1
                        return rid, data, u["id"], aid
        return None, None, None, None

    def try_attack(self, target_class, own, enemies, frame, target=None):
        army = [u for u in own if u.get("complete", 1) >= 1 and unit_class(u.get("type")) == "army"]
        if not army or not enemies:
            return None, None
        subs = [u["id"] for u in army][:40]
        ax = sum(u.get("x", 0) for u in army) / len(army)
        ay = sum(u.get("y", 0) for u in army) / len(army)

        def dist(u):
            return math.hypot(u.get("x", ax) - ax, u.get("y", ay) - ay)
        if target is not None:
            tgt = target
        else:
            pref = [e for e in enemies if unit_class(e.get("type")) == target_class]
            pool = pref if pref else enemies
            if target_class == "army":
                # 神鹿 g8-g17 的 66 次可辨认目标攻击里 68% 打的是同类里残血的：650px 内优先集火血最少的
                near = [e for e in pool if dist(e) < 650]
                cand = near if near else pool
                tgt = min(cand, key=lambda e: (e.get("hp", 1e9), dist(e)))
            else:
                tgt = min(pool, key=dist)
        # 神鹿打基地/工厂会一直盯着同一个目标打到死：记住焦点，别每 4 秒换目标
        tcls = unit_class(tgt.get("type"))
        if tcls in ("cc", "factory", "extractor", "builder"):
            self.focus_target = (tgt.get("id"), tcls)
        body = {"subjects": subs, "kind": "attack", "targetId": tgt["id"], "queuePolicy": "replace"}
        rid, data = self.submit("commands", body, "attack:" + str(target_class))
        return rid, data

    def try_attack_move(self, own, point, frame, tag="attack_move"):
        army = [u for u in own if u.get("complete", 1) >= 1 and unit_class(u.get("type")) == "army"]
        if not army:
            return None, None
        subs = [u["id"] for u in army][:40]
        body = {"subjects": subs, "kind": "attack_move", "point": {"x": round(point[0], 2), "y": round(point[1], 2)},
                "queuePolicy": "replace"}
        rid, data = self.submit("commands", body, tag)
        return rid, data

    def raid_target(self, own, enemies, mp):
        """偷矿目标：可见敌矿 → 对手模型记住的敌矿 → 敌方半场离敌方基地猜点最近的空矿点。"""
        bx, by = self.base_anchor(own)
        army = [u for u in own if u.get("complete", 1) >= 1 and unit_class(u.get("type")) == "army"]
        vis_ext = [e for e in enemies if unit_class(e.get("type")) == "extractor"]
        if vis_ext and army:
            e = min(vis_ext, key=lambda e: math.hypot(e.get("x", 0) - bx, e.get("y", 0) - by))
            return e, (e.get("x"), e.get("y"))
        if self.belief is not None and getattr(self.belief, "extractors", None):
            pts = list(self.belief.extractors.values())
            if pts:
                p = min(pts, key=lambda p: math.hypot(p[0] - bx, p[1] - by))
                return None, (p[0], p[1])
        ex, ey = self.enemy_guess(own, mp)
        spots = mp.get("metalSpots") or []
        own_ext = [(u["x"], u["y"]) for u in own if unit_class(u.get("type")) == "extractor"]
        cands = [s2 for s2 in spots if math.hypot(s2["x"] - bx, s2["y"] - by) > 900 and
                 not any(math.hypot(s2["x"] - ox, s2["y"] - oy) <= 110 for ox, oy in own_ext)]
        if cands:
            sp = min(cands, key=lambda s2: math.hypot(s2["x"] - ex, s2["y"] - ey))
            return None, (sp["x"], sp["y"])
        return None, None

    def try_raid_mine(self, own, enemies, mp, frame):
        """偷矿（照神鹿 g8-g17 的 17 次 attack extractor）：只派离目标最近的 1-2 个兵，
        可见敌矿直接 attack，看不见矿就 attack_move 到矿点；不全军压上。"""
        army = [u for u in own if u.get("complete", 1) >= 1 and unit_class(u.get("type")) == "army"]
        if len(army) < 4:
            return None, None
        e, pt = self.raid_target(own, enemies, mp)
        if pt is None:
            return None, None
        squad = sorted(army, key=lambda a: math.hypot(a.get("x", 0) - pt[0], a.get("y", 0) - pt[1]))[:2]
        subs = [a["id"] for a in squad]
        if e is not None:
            self.focus_target = (e.get("id"), "extractor")
            body = {"subjects": subs, "kind": "attack", "targetId": e["id"], "queuePolicy": "replace"}
            rid, data = self.submit("commands", body, "raid:extractor")
        else:
            c = self.clamp(pt[0], pt[1], mp)
            body = {"subjects": subs, "kind": "attack_move",
                    "point": {"x": round(c["x"], 2), "y": round(c["y"], 2)}, "queuePolicy": "replace"}
            rid, data = self.submit("commands", body, "raid:move")
        return rid, data

    def strength_assessment(self, own, enemies):
        """实力比闸门（2026-12-22 用户拍板）：我方军队价值 vs 视野内敌方军队价值。
        返回 (weak, ratio, own_val, enemy_val)。
        - 只算 army 单位（按 prices 估价，不含 builder/scout/建筑）；
        - 视野里没有敌 army → 无从判断，weak=False（不知道就不避让）；
        - weak：own_val / enemy_val < RULE_STRENGTH_AVOID_RATIO（默认 0.8，即对面强 25% 以上）。
        """
        try:
            thr = float(os.environ.get("RULE_STRENGTH_AVOID_RATIO", "0.8"))
        except Exception:
            thr = 0.8
        own_val = 0.0
        own_n = 0
        for u in own or []:
            if u.get("complete", 1) < 1:
                continue
            if unit_class(u.get("type")) != "army":
                continue
            own_val += float(self.prices.get(u.get("type"), 0) or 0)
            own_n += 1
        en_val = 0.0
        en_n = 0
        for e in enemies or []:
            if unit_class(e.get("type")) != "army":
                continue
            en_val += float(self.prices.get(e.get("type"), 0) or 0)
            en_n += 1
        if en_n == 0 or own_n == 0:
            return False, None, own_val, en_val
        ratio = own_val / en_val if en_val > 0 else None
        return bool(ratio is not None and ratio < thr), ratio, own_val, en_val

    def avoid_raid_target(self, own, enemies, mp):
        """劣势避让时的主线目标：离敌兵群远的经济目标（敌矿/敌工厂/建造者），不打打不赢的敌军队。
        返回 (kind, payload)：kind ∈ {"unit", "point", None}。"""
        bx, by = self.base_anchor(own)
        e_army = [e for e in enemies if unit_class(e.get("type")) == "army"]

        def far_from_enemy_army(p):
            return all(math.hypot(p[0] - ea.get("x", 0), p[1] - ea.get("y", 0)) > 500 for ea in e_army)

        # 1) 视野内、离敌兵群远的经济建筑（矿 / 厂）
        vis_econ = [e for e in enemies if unit_class(e.get("type")) in ("extractor", "factory")]
        vis_econ = [e for e in vis_econ if far_from_enemy_army((e.get("x", 0), e.get("y", 0)))]
        if vis_econ:
            e = min(vis_econ, key=lambda e: math.hypot(e.get("x", 0) - bx, e.get("y", 0) - by))
            return "unit", e
        # 2) 对手模型记住的敌矿/敌厂位置（150s 内）
        if self.belief is not None:
            pts = []
            for store in (getattr(self.belief, "extractors", {}) or {}, getattr(self.belief, "factories", {}) or {}):
                for v in store.values():
                    if isinstance(v, (list, tuple)) and len(v) >= 2:
                        pts.append((v[0], v[1]))
            pts = [p for p in pts if far_from_enemy_army(p)]
            if pts:
                p = min(pts, key=lambda p: math.hypot(p[0] - bx, p[1] - by))
                return "point", p
        # 3) 敌方半场矿点（靠 enemy_guess 推断）
        ex, ey = self.enemy_guess(own, mp)
        spots = mp.get("metalSpots") or []
        own_ext = [(u["x"], u["y"]) for u in own if unit_class(u.get("type")) == "extractor"]
        cands = [s2 for s2 in spots if math.hypot(s2["x"] - bx, s2["y"] - by) > 900 and
                 not any(math.hypot(s2["x"] - ox, s2["y"] - oy) <= 110 for ox, oy in own_ext) and
                 far_from_enemy_army((s2["x"], s2["y"]))]
        if cands:
            sp = min(cands, key=lambda s2: math.hypot(s2["x"] - ex, s2["y"] - ey))
            return "point", (sp["x"], sp["y"])
        return None, None

    def avoid_waypoint(self, own, enemies, target_xy, mp):
        """绕开挡路的敌兵群：若我军→目标直线上（300px 内）有敌 army，就取垂直偏移 500px 的绕行点。"""
        army = [u for u in own if u.get("complete", 1) >= 1 and unit_class(u.get("type")) == "army"]
        if not army:
            return target_xy
        ax = sum(u.get("x", 0) for u in army) / len(army)
        ay = sum(u.get("y", 0) for u in army) / len(army)
        tx, ty = target_xy
        vx, vy = tx - ax, ty - ay
        L = math.hypot(vx, vy) or 1.0
        ux, uy = vx / L, vy / L
        e_army = [e for e in enemies if unit_class(e.get("type")) == "army"]
        blocked = False
        for e in e_army:
            ex, ey = e.get("x", 0), e.get("y", 0)
            t = (ex - ax) * ux + (ey - ay) * uy
            if t < 0 or t > L:
                continue
            perp = abs((ex - ax) * (-uy) + (ey - ay) * ux)
            if perp < 300:
                blocked = True
                break
        if not blocked:
            return target_xy
        mx, my = ax + ux * L * 0.55, ay + uy * L * 0.55
        cand1 = (mx - uy * 500, my + ux * 500)
        cand2 = (mx + uy * 500, my - ux * 500)
        if e_army:
            d1 = min(math.hypot(cand1[0] - e.get("x", 0), cand1[1] - e.get("y", 0)) for e in e_army)
            d2 = min(math.hypot(cand2[0] - e.get("x", 0), cand2[1] - e.get("y", 0)) for e in e_army)
            w = cand1 if d1 >= d2 else cand2
        else:
            w = cand1
        c = self.clamp(w[0], w[1], mp)
        return (c["x"], c["y"])

    def try_avoid_raid(self, own, enemies, mp, frame, tag="avoid_raid"):
        """劣势时：不跟对手正面打，绕开敌兵群去做主线（偷矿/偷厂）。返回 (rid, data, label)。"""
        army = [u for u in own if u.get("complete", 1) >= 1 and unit_class(u.get("type")) == "army"]
        if not army:
            return None, None, None
        kind, tgt = self.avoid_raid_target(own, enemies, mp)
        if kind == "unit" and tgt is not None:
            tcls = unit_class(tgt.get("type"))
            self.focus_target = (tgt.get("id"), tcls)
            body = {"subjects": [u["id"] for u in army][:40], "kind": "attack",
                    "targetId": tgt["id"], "queuePolicy": "replace"}
            rid, data = self.submit("commands", body, tag + ":unit")
            return rid, data, "unit_" + tcls
        if kind == "point" and tgt is not None:
            wp = self.avoid_waypoint(own, enemies, tgt, mp)
            c = self.clamp(wp[0], wp[1], mp)
            body = {"subjects": [u["id"] for u in army][:40], "kind": "attack_move",
                    "point": {"x": round(c["x"], 2), "y": round(c["y"], 2)}, "queuePolicy": "replace"}
            rid, data = self.submit("commands", body, tag + ":point")
            return rid, data, "econ_point"
        return None, None, None

    def try_scout(self, own, point, mp, frame):
        scouts = [u for u in own if u.get("complete", 1) >= 1 and (u.get("type") or "").lower() == "scout"]
        if not scouts:
            return None, None
        s = scouts[0]
        body = {"subjects": [s["id"]], "kind": "move", "point": self.clamp(point[0], point[1], mp),
                "queuePolicy": "replace"}
        rid, data = self.submit("commands", body, "scout")
        return rid, data

    def next_scout_point(self, own, mp):
        # 神鹿的侦察兵不是只去敌基地：先看敌方基地，再绕地图边/矿点一圈探路（每局 5-24 次 move）
        ex, ey = self.enemy_guess(own, mp)
        w = mp.get("width", 3000.0)
        h = mp.get("height", 3000.0)
        wps = [(ex, ey), (w * 0.15, h * 0.5), (w * 0.15, h * 0.85), (w * 0.85, h * 0.85),
               (w * 0.85, h * 0.5), (w * 0.5, h * 0.15)]
        scouts = [u for u in own if (u.get("type") or "").lower() == "scout"]
        if scouts and self.scout_wp is not None:
            s = scouts[0]
            if math.hypot(s.get("x", 0) - self.scout_wp[0], s.get("y", 0) - self.scout_wp[1]) < 220:
                self.scout_idx = (self.scout_idx + 1) % len(wps)
        self.scout_wp = wps[self.scout_idx % len(wps)]
        return self.scout_wp

    def try_micro_retreat(self, own, enemies, mp, frame):
        # 神鹿打架时频繁用小股部队（1-2 个）朝远离敌人方向挪 250-330px；这里先把残血单位拉回
        army = [u for u in own if u.get("complete", 1) >= 1 and unit_class(u.get("type")) == "army"]
        if not army or not enemies:
            return None, None
        ax = sum(u.get("x", 0) for u in army) / len(army)
        ay = sum(u.get("y", 0) for u in army) / len(army)
        near = [e for e in enemies if math.hypot(e.get("x", 0) - ax, e.get("y", 0) - ay) < 700]
        if not near:
            return None, None
        bx, by = self.base_anchor(own)
        if any(math.hypot(e.get("x", 0) - bx, e.get("y", 0) - by) < 600 for e in enemies):
            return None, None  # 基地被打，不后撤，先守家
        hurt = []
        for u in army:
            mh = u.get("maxHp") or u.get("hp") or 1
            if u.get("hp", 0) < 0.55 * mh and math.hypot(u.get("x", 0) - bx, u.get("y", 0) - by) >= 300:
                hurt.append(u)
        if not hurt:
            return None, None
        hurt.sort(key=lambda u: u.get("hp", 0) / (u.get("maxHp") or u.get("hp") or 1))
        group = hurt[:2]
        subs = [u["id"] for u in group]
        cx = sum(u.get("x", 0) for u in group) / len(group)
        cy = sum(u.get("y", 0) for u in group) / len(group)
        # 残血后撤朝自家基地方向退 280px（smoke27 里朝远离敌人方向退，结果残兵跑到地图角落 (2519,1014)）
        vx, vy = bx - cx, by - cy
        d = math.hypot(vx, vy) or 1.0
        pt = self.clamp(cx + vx / d * 280, cy + vy / d * 280, mp)
        body = {"subjects": subs, "kind": "move", "point": pt, "queuePolicy": "replace"}
        rid, data = self.submit("commands", body, "micro:retreat")
        return rid, data

    def try_micro_move(self, own, enemies, mp, mode):
        """照神鹿 move 微操：advance 前排 1-2 个兵朝最近敌人推 300px；side 垂直侧移 250px。"""
        army = [u for u in own if u.get("complete", 1) >= 1 and unit_class(u.get("type")) == "army"]
        if not army or not enemies:
            return None, None
        ax = sum(u.get("x", 0) for u in army) / len(army)
        ay = sum(u.get("y", 0) for u in army) / len(army)
        near = [e for e in enemies if math.hypot(e.get("x", 0) - ax, e.get("y", 0) - ay) < 700]
        if not near:
            return None, None
        bx, by = self.base_anchor(own)
        if any(math.hypot(e.get("x", 0) - bx, e.get("y", 0) - by) < 600 for e in enemies):
            return None, None  # 基地被打，先守家不乱走位

        def ed(u):
            return min(math.hypot(e.get("x", 0) - u.get("x", 0), e.get("y", 0) - u.get("y", 0)) for e in near)

        army.sort(key=ed)
        group = army[:2]
        cx = sum(u.get("x", 0) for u in group) / len(group)
        cy = sum(u.get("y", 0) for u in group) / len(group)
        e = min(near, key=lambda e: math.hypot(e.get("x", 0) - cx, e.get("y", 0) - cy))
        vx, vy = e.get("x", 0) - cx, e.get("y", 0) - cy
        d = math.hypot(vx, vy) or 1.0
        if mode == "advance":
            step = min(300.0, max(0.0, d - 120.0))  # 走到敌人前 120px 左右，不叠到敌人身上
            pt = self.clamp(cx + vx / d * step, cy + vy / d * step, mp)
        else:
            sign = 1.0 if (int(group[0].get("id") or 0) % 2 == 0) else -1.0
            pt = self.clamp(cx - vy / d * 250 * sign, cy + vx / d * 250 * sign, mp)
        body = {"subjects": [u["id"] for u in group], "kind": "move", "point": pt, "queuePolicy": "replace"}
        rid, data = self.submit("commands", body, "micro:" + mode)
        return rid, data

    def try_repair(self, own, frame):
        builders = [u for u in own if u.get("complete", 1) >= 1 and unit_class(u.get("type")) == "builder"
                    and not u.get("waypoints")]
        if not builders:
            return None, None
        damaged = [u for u in own if u.get("complete", 1) >= 1 and
                   unit_class(u.get("type")) in ("extractor", "factory", "cc", "turret", "building") and
                   u.get("hp", 0) < u.get("maxHp", 1) * 0.99]
        incomplete = [u for u in own if u.get("complete", 1) < 1]
        tgt = (damaged or incomplete)
        if not tgt:
            return None, None
        t = tgt[0]
        b = builders[0]
        body = {"subjects": [b["id"]], "kind": "repair", "targetId": t["id"], "queuePolicy": "replace"}
        rid, data = self.submit("commands", body, "repair")
        return rid, data

    # ---------------- 机制 / 信念 / 战略辅助（2026-12-22） ----------------
    def _has_complete_type(self, own, utype):
        for u in own:
            if u.get("complete", 1) >= 1 and self.mech is not None and self.mech.norm(u.get("type")) == utype:
                return True
        return False

    def _plan(self, t, own, enemies, so, credits, x=None):
        """感知 -> 信念 -> 值头 -> 战略状态。返回 (st, ctx)；关闭新层时返回 (None, None)。"""
        if self.mech is None and self.belief is None and self.strategy is None:
            return None, None
        bx, by = self.base_anchor(own)
        own_army = [u for u in own if u.get("complete", 1) >= 1 and unit_class(u.get("type")) == "army"]
        base_threat = [e for e in enemies if math.hypot(e.get("x", 0) - bx, e.get("y", 0) - by) < 900]
        aa = self.mech.anti_air_coverage(own) if self.mech is not None else {"units": 0, "dps": 0.0, "ok": False}
        anti_armor = sum(1 for u in own_army
                         if self.mech is not None and "anti_armor" in self.mech.roles(u.get("type")))
        enemy_air = self.belief.enemy_air() if self.belief is not None else 0.0
        enemy_heavy = self.belief.enemy_heavy() if self.belief is not None else 0.0
        enemy_ext = self.belief.extractor_count() if self.belief is not None else 0.0
        enemy_fac = self.belief.factory_count() if self.belief is not None else 0.0
        visible_army = sum(1 for e in enemies if unit_class(e.get("type")) == "army")
        idle_fac = 0
        for u in own:
            if u.get("complete", 1) >= 1 and unit_class(u.get("type")) in ("factory", "cc") and \
                    len(u.get("productionQueue") or []) < 2:
                idle_fac += 1
        bs = self.belief.summary() if self.belief is not None else {}
        # value/胜率头：从当前状态特征估 p_win，交给 strategy 做进攻闸门（缺模型时 None，退回旧规则）
        p_win = None
        _vh = self.base_trees.get("value_head") if isinstance(getattr(self, "base_trees", None), dict) else None
        if _vh is not None and isinstance(x, dict):
            try:
                p_win = round(float(_vh.predict(x)), 4)
            except Exception:
                p_win = None
        ctx = {
            "t": t, "funds": float(credits or 0.0), "army_n": len(own_army),
            "factories": int(so.get("factories") or 0), "extractors": int(so.get("extractors") or 0),
            "enemy_air": enemy_air, "enemy_heavy": enemy_heavy,
            "enemy_extractors": enemy_ext, "enemy_factories": enemy_fac,
            "enemy_cc_seen": bool(self.belief is not None and self.belief.cc_pos),
            "enemy_visible_army": visible_army,
            "enemy_fac_known": bool(bs.get("fac_known")), "enemy_ext_known": bool(bs.get("ext_known")),
            "enemy_army_known": bool(bs.get("army_known")),
            "idle_factories": idle_fac,
            "aa_units": aa["units"], "aa_dps": aa["dps"], "anti_armor_units": anti_armor,
            "base_threat": bool(base_threat), "base_threat_n": len(base_threat),
            "has_air_factory": self._has_complete_type(own, "airFactory"),
            "aa": aa, "p_win": p_win,
        }
        st = self.strategy.update(ctx) if self.strategy is not None else None
        # 空军厂建成时刻：留给机制层“有空军厂却 0 空军”的首架触发（默认 8s 后仍未出空军即补 1 架）
        if ctx["has_air_factory"]:
            if self.air_factory_seen_t is None:
                self.air_factory_seen_t = t
        else:
            self.air_factory_seen_t = None
        return st, ctx

    def _mechanism_forced_units(self, t, own, credits, st, ctx):
        """机制层要求优先尝试的单位（排在 kNN 候选前；失败会自然回落到原 kNN 选择）。"""
        if self.mech is None:
            return []
        out = []
        enemy_air = float((ctx or {}).get("enemy_air") or 0.0)
        aa_units = int((ctx or {}).get("aa_units") or 0)
        need_aa = (enemy_air >= 1.0 and aa_units == 0) or \
                  (st is not None and "anti_air" in (st.prefer_roles or ()))
        if need_aa:
            for u in self.mech.aa_candidates(own, funds=credits)[:2]:
                if self.mech.can_produce_now(u, own) is not False:
                    out.append((u, "aa_counter"))
        if (ctx or {}).get("has_air_factory") and self.mech.army_air_units(own) == 0 and \
                self.air_factory_seen_t is not None and t - self.air_factory_seen_t >= 8.0:
            airs = self.mech.air_factory_units(
                own, funds=credits,
                # 神鹿十局空军厂实际出过的空军：两栖飞机、炮艇、重型拦截机（不优先轻炮艇/拦截机）
                preferred=("amphibiousJet", "gunShip", "heavyInterceptor"))
            if enemy_air >= 1.0:
                airs = [u for u in airs if "anti_air" in self.mech.roles(u)] or airs
            if airs:
                out.append((airs[0], "air_first"))
        return out

    def _aux_fields(self, st):
        d = {}
        if st is not None:
            d["state"] = st.state
            d["goal"] = st.goal
            d["strat_note"] = st.note
        if self.belief is not None:
            d["belief"] = self.belief.summary()
        return d

    # ---------------- decision cycle ----------------
    def decide(self, obs, world, mp, game_ms, frame):
        pid = str(self.player_id)
        all_owned = [u for u in obs.get("ownedUnits", []) if str(u.get("playerId")) == pid]
        own = all_owned
        enemies = obs.get("visibleEnemies") or []
        allies = obs.get("visibleAllies") or []
        t = (obs.get("gameTimeMs") or 0) / 1000.0
        if self.belief is not None:
            # 只喂当前可见敌人（GET /observe），写带时间戳/衰减的对手模型
            self.belief.update(t, enemies, own)
        map_name = (world.get("map") or "").split("/")[-1].replace(".tmx", "")
        self.current_map = map_name
        if self.volcano_trees and "volcano" in map_name.lower():
            self.trees = self.volcano_trees
        else:
            self.trees = self.base_trees
        # 记忆敌方基地位置：只认真 CC/厂区，别被路上的兵/前哨塔带偏
        for e in enemies:
            self.last_seen_enemy = (e.get("x"), e.get("y"))
            cl = unit_class(e.get("type"))
            if cl == "cc":
                self.enemy_cc_guess = (e.get("x"), e.get("y"))
                self.enemy_base_guess = (e.get("x"), e.get("y"))
            elif cl == "factory":
                self.enemy_bld_guess = (e.get("x"), e.get("y"))
                self.enemy_bld_time = time.monotonic()
                if not self.enemy_base_guess:
                    self.enemy_base_guess = (e.get("x"), e.get("y"))
        x, so, se = self.build_features(obs, world, mp, own, enemies, allies, map_name)
        st, sctx = self._plan(t, own, enemies, so, float(x.get("funds") or 0.0), x=x)
        rec = {"t": round(t, 1), "frame": frame, "funds": x.get("funds"), "own_army": so["army"],
               "own_builders": so["builders"], "own_factories": so["factories"],
               "own_extractors": so["extractors"], "enemy_visible": se["total"], "cmd": None}
        rec.update(self._aux_fields(st))
        if sctx and sctx.get("p_win") is not None:
            rec["p_win"] = sctx["p_win"]
        if st is not None:
            rec["ttl_left"] = None if st.ttl_left == float("inf") else round(st.ttl_left, 1)
        now = time.time()
        # 神鹿实战造兵约 2.4 次/分钟（一局 12-50 次），Volcano 专用策略默认 8 秒一次；
        # 通用模型保持原来 1.5 秒。环境变量 RULE_PRODUCE_GAP 可覆盖（自测时双方设同一个值公平对比）
        gap = float(os.environ.get("RULE_PRODUCE_GAP", "8.0" if self.trees is self.volcano_trees else "1.5"))
        if st is not None and st.gap_factor != 1.0:
            # 溃兵/被压/转兵种期间加快补兵（默认 ×0.5，最低 2s），解决 8 秒补不上死亡速度
            gap = max(2.0, gap * st.gap_factor)
        # ---- 开局优先：首厂 / 首兵 ----
        if t <= 120.0:
            # 开局厂选择在最早的开局状态上算一次并缓存（训练里开局树样本=开局第一帧状态）
            if self.opening_factory_choice is None and self.trees.get("opening_factory_tree"):
                self.opening_factory_choice = self.trees["opening_factory_tree"].predict(x)
            has_factory = so["factories"] > 0 or any(
                unit_class(u.get("type")) == "factory" and u.get("complete", 1) < 1 for u in own)
            has_extractor_plan = so["extractors"] > 0
            for u in own:
                for wp in u.get("waypoints") or []:
                    bt = (wp.get("buildType") or "").lower()
                    if wp.get("kind") == "build":
                        if "factory" in bt:
                            has_factory = True
                        if "extractor" in bt:
                            has_extractor_plan = True
            if has_factory:
                self.opening_done["factory"] = True
            # 1) 先开矿（神鹿 Volcano 开局：frame0 就 build extractorT1）
            if not has_extractor_plan and now - self.last_cmd.get("open_extractor", 0) > 1.5:
                btype = "extractorT1"
                if self.trees.get("choice_build_tree"):
                    bt, bp = self.trees["choice_build_tree"].predict(x)
                    if "extractor" in (bt or "").lower():
                        btype = bt
                rid, data, bid, pt = self.try_build(btype, own, mp, frame, game_ms)
                if rid:
                    rec.update(intent="开局开矿", choice=btype, p=1.0, cmd="build", rid=rid)
                    self.last_cmd["open_extractor"] = now
                    return rec
            # 2) 首兵：先 builder 再 scout（神鹿 g10-g17 每局开局都同时排 builder+scout）
            if self.trees.get("opening_unit_tree") and now - self.last_cmd.get("open_unit", 0) > 1.0:
                cc = next((u for u in own if unit_class(u.get("type")) == "cc"), None)
                if cc is not None and len(cc.get("productionQueue") or []) < 2:
                    cands = list(self.trees["opening_unit_tree"].predict_probs(x)[:3])
                    if (so["by_type"].get("scout", 0) or 0) + self.produced["scout"] < 1 and \
                            all(u != "scout" for u, _ in cands):
                        cands.append(("scout", 0.5))
                    for unit, cp in cands:
                        if unit == "builder" and so["builders"] + self.produced["builder"] >= 2:
                            continue
                        if unit == "scout" and (so["by_type"].get("scout", 0) or 0) + self.produced["scout"] >= 1:
                            continue
                        rid, data, aid, action_id = self.try_produce(unit, own, frame, game_ms)
                        if rid:
                            rec.update(intent="开局首兵", choice=unit, p=round(cp, 2), cmd="produce", rid=rid)
                            self.last_cmd["open_unit"] = now
                            return rec
                        break
            # 3) 矿在建/建成后再建厂（神鹿 ~9s mechFactory）
            if has_extractor_plan and not has_factory and self.trees.get("opening_factory_tree") and \
                    now - self.last_cmd.get("open_factory", 0) > 2.0:
                fac, p = self.opening_factory_choice
                if fac != "none":
                    rid, data, bid, pt = self.try_build(fac, own, mp, frame, game_ms)
                    if rid:
                        self.opening_done["factory"] = True
                        rec.update(intent="开局建厂", choice=fac, p=round(p, 2), cmd="build", rid=rid)
                        self.last_cmd["open_factory"] = now
                        return rec
        # ---- 正常意图：按“最久没做过的类型优先”轮转，让建造/生产/升级/进攻像人类一样并行推进 ----
        _itree = self.trees.get("intent_tree")
        raw_intents = _itree.predict_probs(x) if _itree else [("生产", 1.0)]
        # 弃权门控（仅对已校准的 gbdt 模型生效）：意图树 top1 概率低于阈值时不信树，
        # 改由下方选择器置信度 + strategy 显式补入的意图驱动（低置信不硬执行）。
        if _itree is not None and getattr(_itree, "calibrated", False) and _enable("RULE_ABSTAIN", "1") and raw_intents:
            _p1 = float(raw_intents[0][1])
            _p2 = float(raw_intents[1][1]) if len(raw_intents) > 1 else 0.0
            _abst_thr = float(os.environ.get("RULE_ABSTAIN_P", "0.30"))
            if _p1 < _abst_thr or (_p1 - _p2) < float(os.environ.get("RULE_ABSTAIN_MARGIN", "0.0")):
                rec["abstain"] = True
                raw_intents = []
        raw_intents = [(alias_intent_label(a), b) for a, b in raw_intents if alias_intent_label(a) not in ("机动", "其他")]
        _abstained = not raw_intents
        if not raw_intents:
            raw_intents = [("生产", 1.0)]
        top_intent, top_p = raw_intents[0]
        if _abstained:
            # 树弃权：不把任何来自意图树的低置信意图塞进候选（仅保留下面按选择器阈值/战略补入的）
            intents = []
        else:
            intents = [(it, p) for it, p in raw_intents if p >= 0.10][:5] or raw_intents[:1]
        # 神鹿同一时间段会同时造矿/造兵/升级（意图树只记窗口第一条动作），所以升级/生产/建造
        # 只要各自的选择器置信度够高，也加入候选，再由“最久没做过优先”轮转执行。
        _names = {it for it, _ in intents}
        for it, tkey, thr in (("生产", "choice_produce_tree", 0.5), ("建造", "choice_build_tree", 0.5),
                              ("升级", "choice_upgrade_tree", 0.5)):
            _ct = self.trees.get(tkey)
            if it in _names or not _ct:
                continue
            _cp = _ct.predict_probs(x)
            if not _cp or _choice_abstained(_ct, _cp):  # 已校准选择器低置信弃权：不再硬塞意图
                continue
            lab, cp = _cp[0]
            if lab and cp >= thr:
                intents.append((it, round(cp, 2)))
        if "进攻" not in _names:
            army_u = [u for u in own if u.get("complete", 1) >= 1 and unit_class(u.get("type")) == "army"]
            if len(army_u) >= 6:
                intents.append(("进攻", 0.5))  # 神鹿主力 6+ 就会推进/压基地
            elif army_u and enemies and self.trees.get("attack_target_tree"):
                _at = self.trees["attack_target_tree"]
                _ap = _at.predict_probs(x)
                if _ap and not _choice_abstained(_at, _ap):
                    lab, cp = _ap[0]
                    if lab and cp >= 0.5:
                        intents.append(("进攻", round(cp, 2)))
        if "微操" not in _names:
            army_u2 = [u for u in own if u.get("complete", 1) >= 1 and unit_class(u.get("type")) == "army"]
            if army_u2 and enemies:
                ax2 = sum(u.get("x", 0) for u in army_u2) / len(army_u2)
                ay2 = sum(u.get("y", 0) for u in army_u2) / len(army_u2)
                if any(math.hypot(e.get("x", 0) - ax2, e.get("y", 0) - ay2) < 700 for e in enemies) and \
                        any(u.get("hp", 0) < 0.55 * (u.get("maxHp") or u.get("hp") or 1) for u in army_u2):
                    intents.append(("微操", 0.4))
        if "巡逻/守卫" not in _names:
            has_scout = any((u.get("type") or "").lower() == "scout" and u.get("complete", 1) >= 1 for u in own)
            if has_scout:
                intents.append(("巡逻/守卫", 0.3))
        if "偷矿" not in _names:
            # 2026-12-22 用户拍板：加入「偷矿」意图（照神鹿 g8-g17 的 17 次 attack extractor）
            # 有 4+ 兵且不在被压防守期时作为候选参与轮转；执行时只派 1-2 个兵小股去偷
            _army_r = [u for u in own if u.get("complete", 1) >= 1 and unit_class(u.get("type")) == "army"]
            if len(_army_r) >= 4 and (st is None or st.state not in ("DEFEND",)) and random.random() < 0.35:
                intents.append(("偷矿", 0.45))

        _keymap = {"生产": "produce", "建造": "build", "进攻": "attack", "巡逻/守卫": "patrol",
                   "维修/回收": "repair", "升级": "upgrade", "运输": "attack", "微操": "micro", "偷矿": "raid"}
        if st is not None:
            _names2 = {it for it, _ in intents}
            # 战略状态所需意图若未被 kNN/启发式给出，由状态机显式补入（不靠概率碰）
            if st.state in ("CONSERVE", "DEFEND", "TECHSWITCH", "ATTACK", "ENDGAME") and "生产" not in _names2:
                intents.append(("生产", 0.6))
            if st.state in ("ATTACK", "ENDGAME") and "进攻" not in _names2:
                intents.append(("进攻", 0.6))
            if st.state == "DEFEND" and "进攻" not in _names2:
                intents.append(("进攻", 0.7))  # DEFEND 下该意图只做就地防守（见下方 hold 限制）
        intents = sorted(intents, key=lambda ip: (
            self.last_cmd.get(_keymap.get(ip[0], ip[0]), 0.0) + (st.offset(ip[0]) if st is not None else 0.0),
            -ip[1]))
        cmd_done = None
        used_intent = None
        for intent, p in intents:
            # 实力比闸门（2026-12-22 用户拍板）：打不过就不跟对手接敌，避让并做自己的主线（偷矿/偷厂），不是退回基地。
            if intent in ("进攻", "巡逻/守卫"):
                _weak, _ratio, _ov, _ev = self.strength_assessment(own, enemies)
                if _weak:
                    rec["weak"] = True
                    rec["strength_ratio"] = round(_ratio, 2) if _ratio is not None else None
                    _issued = False
                    if now - self.last_cmd.get("avoid_raid", 0) >= 4.0:
                        rid, data, _lab = self.try_avoid_raid(own, enemies, mp, frame)
                        if rid:
                            cmd_done = ("attack_move", _lab or "avoid_raid", rid, 0.0)
                            used_intent = (intent, p)
                            self.last_cmd["avoid_raid"] = now
                            rec["strength"] = [_ov, _ev]
                            _issued = True
                    if not _issued and intent == "巡逻/守卫" and now - self.last_cmd.get("patrol", 0) >= 3.0:
                        rid, data = self.try_scout(own, self.next_scout_point(own, mp), mp, frame)
                        if rid:
                            cmd_done = ("scout", "enemy_base", rid, 0.0)
                            used_intent = (intent, p)
                            _issued = True
                    if _issued:
                        break
                    continue
            if intent == "生产" and now - self.last_cmd.get("produce", 0) >= gap:
                tree = self.trees.get("choice_produce_tree")
                if tree is None:
                    choices = [("c_tank", 1.0)]
                elif isinstance(tree, KnnTree):
                    # 按神鹿邻居的投票比例抽样选兵，复现她“多数机枪机甲 + 约 1/4 混高级兵种”的多样性
                    probs = tree.predict_probs(x)
                    pick = probs[0] if probs else ("c_tank", 1.0)
                    r = random.random()
                    acc = 0.0
                    for lab, pp in probs:
                        acc += pp
                        if r <= acc:
                            pick = (lab, pp)
                            break
                    choices = [pick] + [kp for kp in probs if kp[0] != pick[0]]
                else:
                    choices = tree.predict_probs(x)
                    if _choice_abstained(tree, choices):
                        rec["abstain"] = True
                        choices = []
                if self.mech is not None:
                    # 机制事实库：先过滤“当前没有对应工厂可造”的单位（未知类型 fail-open），
                    # 再插入反制（对空/首架空军）候选；采样分布仍来自 kNN
                    _credits = float(x.get("funds") or 0.0)
                    if choices:
                        _filtered = [(u, cp) for u, cp in choices if self.mech.can_produce_now(u, own) is not False]
                        if _filtered:
                            choices = _filtered
                    _forced = self._mechanism_forced_units(t, own, _credits, st, sctx)
                    if _forced:
                        _seen = {u for u, _ in _forced}
                        choices = [(u, 1.0) for u, _ in _forced] + \
                                  [(u, cp) for u, cp in choices if u not in _seen]
                    if st is not None and st.state == "TECHSWITCH" and (sctx or {}).get("enemy_heavy", 0.0) >= 4.0:
                        # 对手重甲成群：反甲候选提到前面（仍保留 kNN 其他候选做兜底）
                        choices = sorted(choices, key=lambda uc: (
                            0 if "anti_armor" in self.mech.roles(uc[0]) else 1, -uc[1]))
                for unit, cp in choices[:8]:
                    if cp < 0.05:
                        break
                    if self.trees is self.volcano_trees and self.human_cap_reached(own, unit):
                        # 照神鹿的建造者/侦察上限（整局 3 个 / 1 个），死了不无限补
                        continue
                    if unit == "builder" and self.human_cap_reached(own, "builder"):
                        continue
                    rid, data, aid, action_id = self.try_produce(unit, own, frame, game_ms)
                    if rid:
                        cmd_done = ("produce", unit, rid, round(cp, 2))
                        break
            elif intent == "建造" and now - self.last_cmd.get("build", 0) >= 2.0 and \
                    (st is None or st.allow_build):
                _btree = self.trees.get("choice_build_tree")
                choices = _btree.predict_probs(x) if _btree else []
                if _choice_abstained(_btree, choices):
                    rec["abstain"] = True
                    choices = []
                if self.mech is not None:
                    # 机制事实库：只能靠升级得到的建筑/当前没有建造者的建筑不再尝试；对手有空军且己方无对空时补防空塔
                    _credits = float(x.get("funds") or 0.0)
                    choices = [(b, cp) for b, cp in choices if self.mech.can_build_now(b, own) is not False]
                    if sctx and (sctx.get("enemy_air") or 0.0) >= 1.0 and int(sctx.get("aa_units") or 0) == 0 and \
                            not self.human_cap_reached(own, "turret"):
                        _has = {b for b, _ in choices}
                        for b in self.mech.aa_building_candidates(own, funds=_credits):
                            if b not in _has:
                                choices = [(b, 1.0)] + choices
                                break
                for btype, cp in choices[:5]:
                    if cp < 0.05:
                        break
                    if "turret" in (btype or "").lower() and self.human_cap_reached(own, "turret"):
                        continue
                    if self.trees is self.volcano_trees and self.human_cap_reached(
                            own, "extractor" if "extractor" in (btype or "").lower() else btype):
                        # 照神鹿的建筑上限（机甲厂≤6、空军厂≤2、矿≤5），钱多时不无限盖厂
                        continue
                    if unit_class(btype) == "army":
                        # 树把某些厂产单位也放进 build 类，走生产
                        rid, data, aid, action_id = self.try_produce(btype, own, frame, game_ms)
                        if rid:
                            cmd_done = ("produce_from_build", btype, rid, round(cp, 2))
                            break
                        continue
                    if "seafactory" in btype.lower() and (self.mapfeat.get(map_name, {}) or {}).get("water_pct", 0.0) < 0.05:
                        continue
                    rid, data, bid, pt = self.try_build(btype, own, mp, frame, game_ms)
                    if rid:
                        cmd_done = ("build", btype, rid, round(cp, 2))
                        break
            elif intent == "进攻" and now - self.last_cmd.get("attack", 0) >= 4.0:
                atree = self.trees.get("attack_target_tree")
                if isinstance(atree, KnnTree) and self.trees is self.volcano_trees:
                    # 神鹿 g8-g17 的 133 次 attack 里只有 33% 打部队，67% 打建筑/经济/builder
                    # （factory 33 / builder 20 / extractor 17 / cc 16）；按邻居投票比例抽样，复现这个比例
                    aprobs = atree.predict_probs(x)
                    pick = aprobs[0] if aprobs else ("army", 0.0)
                    r = random.random()
                    acc = 0.0
                    for lab, pp in aprobs:
                        acc += pp
                        if r <= acc:
                            pick = (lab, pp)
                            break
                    tc, tp = pick
                else:
                    tc, tp = atree.predict(x) if atree else ("army", 0.0)
                army_u = [u for u in own if u.get("complete", 1) >= 1 and unit_class(u.get("type")) == "army"]
                army_n = len(army_u)
                bx, by = self.base_anchor(own)
                local = [e for e in enemies if math.hypot(e.get("x", 0) - bx, e.get("y", 0) - by) < 900]
                if army_n >= 4:
                    # 兵够多才在野外接敌；兵少（1-3 个）时远处遇到敌人不追，走 else 分支去集结位
                    # （smoke53 里兵少还在打，66 个兵打光、钱攒到 2 万 5）
                    _lid = {e.get("id") for e in local}
                    local += [e for e in enemies
                              if e.get("id") not in _lid
                              and any(math.hypot(e.get("x", 0) - a.get("x", 0), e.get("y", 0) - a.get("y", 0)) < 700 for a in army_u)]
                if st is not None and local:
                    # 战略层目标偏置：DEFEND 优先打基地附近敌兵；ATTACK/ENDGAME 且对手经济差时优先压矿/厂
                    if st.target_bias == "defend":
                        _lcl_army = [e for e in local if unit_class(e.get("type")) == "army"]
                        if _lcl_army:
                            tc = "army"
                        else:
                            tc = unit_class(local[0].get("type")) or tc
                    elif st.target_bias == "economy":
                        for _pref in ("extractor", "factory", "builder", "cc"):
                            if any(unit_class(e.get("type")) == _pref for e in local):
                                tc = _pref
                                break
                if local:
                    done_focus = False
                    focus = next((e for e in local if self.focus_target and e.get("id") == self.focus_target[0]), None)
                    if focus is not None and army_n:
                        ax = sum(u.get("x", 0) for u in army_u) / army_n
                        ay = sum(u.get("y", 0) for u in army_u) / army_n
                        enemy_army_close = any(unit_class(e.get("type")) == "army"
                                               and math.hypot(e.get("x", 0) - ax, e.get("y", 0) - ay) < 700
                                               for e in local)
                        if not enemy_army_close:
                            fcls = unit_class(focus.get("type"))
                            rid, data = self.try_attack(fcls, own, local, frame, target=focus)
                            if rid:
                                cmd_done = ("attack", "focus_" + fcls, rid, round(tp, 2))
                                done_focus = True
                    if not done_focus:
                        vis_same = [e for e in local if unit_class(e.get("type")) == tc]
                        _hold = bool(st.hold) if st is not None else False
                        if tc in ("cc", "factory", "extractor", "builder", "turret") and not vis_same and \
                                army_n >= 5 and not _hold:
                            # 树要打的是基地/工厂/矿/建造者但当前没看到：兵力够就继续压向记住的敌方基地
                            pt = self.enemy_guess(own, mp)
                            rid, data = self.try_attack_move(own, pt, frame, "attack_push")
                            if rid:
                                cmd_done = ("attack_move", "push_" + tc, rid, round(tp, 2))
                        else:
                            rid, data = self.try_attack(tc, own, local, frame)
                            if rid:
                                cmd_done = ("attack", tc, rid, round(tp, 2))
                else:
                    ex, ey = self.enemy_guess(own, mp)
                    _hold = bool(st.hold) if st is not None else False
                    _push_n = 4 if (st is not None and st.state == "ENDGAME") else 6
                    if army_n >= _push_n and not _hold:
                        # 神鹿压基地/工厂时都是主力 10+ 才推进；没看到敌人且兵够多才全军压向敌方基地
                        rid, data = self.try_attack_move(own, (ex, ey), frame, "enemy_base")
                        if rid:
                            cmd_done = ("attack_move", "enemy_base", rid, 0.0)
                    elif army_n >= 1:
                        # 兵少/防守/溃兵期：在前线 25% 处集结，不要一个个送进敌方基地
                        rid, data = self.try_attack_move(own, (bx + (ex - bx) * 0.25, by + (ey - by) * 0.25), frame, "stage")
                        if rid:
                            cmd_done = ("attack_move", "stage", rid, 0.0)
            elif intent == "微操" and now - self.last_cmd.get("micro", 0) >= (
                    3.0 if self.trees is self.volcano_trees else 2.5):
                mtree = self.trees.get("move_tree") if self.trees is self.volcano_trees else None
                mlabel = None
                # 默认关闭：smoke52 里 advance/side 打断集火、2 个兵推进 300px 变成送兵，600 秒打平
                # （没开这模型的 smoke50 是 401 秒胜）。保留 knn_move.json 与 try_micro_move，设 RULE_MOVE_MODEL=1 可再试
                if isinstance(mtree, KnnTree) and os.environ.get("RULE_MOVE_MODEL", "0") == "1":
                    # 神鹿 replay 里 move 是她的主操作（1037 条：retreat 57% / advance 26% / side 17%）
                    mprobs = mtree.predict_probs(x)
                    pick = mprobs[0] if mprobs else ("retreat", 0.0)
                    r = random.random()
                    acc = 0.0
                    for lab, pp in mprobs:
                        acc += pp
                        if r <= acc:
                            pick = (lab, pp)
                            break
                    mlabel = pick[0]
                if mlabel == "advance":
                    rid, data = self.try_micro_move(own, enemies, mp, "advance")
                elif mlabel == "side":
                    rid, data = self.try_micro_move(own, enemies, mp, "side")
                else:
                    rid, data = self.try_micro_retreat(own, enemies, mp, frame)
                if rid:
                    cmd_done = ("micro", mlabel or "retreat_lowhp", rid, 0.0)
            elif intent == "巡逻/守卫" and now - self.last_cmd.get("patrol", 0) >= 3.0:
                # 神鹿 g8-g17 十局里从不把主力拉去“巡逻/守卫”（0 次）：只做近身防卫和侦察兵探路
                bx, by = self.base_anchor(own)
                ex, ey = self.enemy_guess(own, mp)
                army_u = [u for u in own if u.get("complete", 1) >= 1 and unit_class(u.get("type")) == "army"]
                local = [e for e in enemies
                         if math.hypot(e.get("x", 0) - bx, e.get("y", 0) - by) < 900
                         or any(math.hypot(e.get("x", 0) - a.get("x", 0), e.get("y", 0) - a.get("y", 0)) < 700 for a in army_u)]
                if local:
                    rid, data = self.try_attack("army", own, local, frame)
                    if rid:
                        cmd_done = ("guard_attack", "nearest", rid, 0.0)
                else:
                    # 侦察兵：先看敌方基地，再绕地图边/矿点探路（照神鹿的 move 路线）
                    rid, data = self.try_scout(own, self.next_scout_point(own, mp), mp, frame)
                    if rid:
                        cmd_done = ("scout", "enemy_base", rid, 0.0)
            elif intent == "维修/回收" and now - self.last_cmd.get("repair", 0) >= 2.0:
                rid, data = self.try_repair(own, frame)
                if rid:
                    cmd_done = ("repair", "damaged_or_incomplete", rid, 0.0)
            elif intent == "升级" and now - self.last_cmd.get("upgrade", 0) >= 2.0 and \
                    (st is None or st.allow_upgrade):
                _utree = self.trees.get("choice_upgrade_tree")
                choices = _utree.predict_probs(x) if _utree else []
                if _choice_abstained(_utree, choices):
                    rec["abstain"] = True
                    choices = []
                for target, cp in choices[:5]:
                    if cp < 0.05:
                        break
                    if self.trees is self.volcano_trees and self.human_cap_reached(own, target):
                        # 照神鹿的升级上限（T2 机甲厂最多 1 座、T3 矿最多 3 座），钱多时不反复升
                        continue
                    rid, data, uid, action_id = self.try_upgrade(target, own, frame, game_ms)
                    if rid:
                        cmd_done = ("upgrade", target, rid, round(cp, 2))
                        break
            elif intent == "偷矿" and now - self.last_cmd.get("raid", 0) >= 40.0 and not (st is not None and st.state == "DEFEND"):
                rid, data = self.try_raid_mine(own, enemies, mp, frame)
                if rid:
                    cmd_done = ("raid", "mine", rid, round(p, 2))

            elif intent == "运输" and now - self.last_cmd.get("attack", 0) >= 4.0:
                rid, data = self.try_attack_move(own, self.enemy_guess(own, mp), frame, "transport_fallback")
                if rid:
                    cmd_done = ("transport_fallback", "attack_move", rid, 0.0)
            if cmd_done:
                used_intent = (intent, p)
                break
        if cmd_done:
            kind, choice, rid, cp = cmd_done
            rec.update(intent=used_intent[0], p=round(used_intent[1], 2), cmd=kind, choice=choice, cp=cp, rid=rid)
            key = kind.split("_")[0]
            if key == "guard":
                key = "patrol"
            elif key == "transport":
                key = "attack"
            self.last_cmd[key] = now
        else:
            rec.update(intent=top_intent, p=round(top_p, 2))
        return rec


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--ready", required=True)
    ap.add_argument("--decision-interval", type=float, default=1.0)
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=False)
    sample_log = None
    _slog = os.environ.get("RULE_SAMPLE_LOG", "").strip()
    if _slog:
        try:
            Path(_slog).parent.mkdir(parents=True, exist_ok=True)
            sample_log = open(_slog, "a", encoding="utf-8")
        except Exception:
            sample_log = None
    began = time.monotonic()
    budget = float(os.environ.get("B06_CLIENT_WALL", "650"))
    public = (out / "public.jsonl").open("x", encoding="utf-8")
    telemetry = (out / "telemetry.jsonl").open("x", encoding="utf-8")
    counts, latest, pending = Counter(), {}, {}
    state = {"playerId": None, "worldEpoch": None, "reason": "wall_budget_reached",
             "clientPid": str(os.getpid()), "sdkVersion": SDK_VERSION, "apiVersion": API_VERSION,
             "agent": "rule_agent_trees_v2"}
    logged_bytes = 0
    client = None
    trees, prices, mapfeat, model_base = load_models()
    volcano_trees, volcano_base = load_specialist_volcano()
    state["modelBase"] = model_base
    state["volcanoModelBase"] = volcano_base
    state["trees"] = sorted(trees.keys())
    state["layers"] = {"mechanism": _enable("RULE_MECHANISM", "1"),
                       "belief": _enable("RULE_BELIEF", "1"),
                       "strategy": _enable("RULE_STRATEGY", "1"),
                       "strategy_reinforce": _enable("RULE_STRATEGY_REINFORCE", "1")}

    def audit(row):
        nonlocal logged_bytes
        counts["httpCalls"] += 1
        if row["status"] is None:
            counts["transportUnknown"] += 1
        elif row["status"] >= 400:
            counts["httpErrors"] += 1
        line = client.redact(json.dumps(row, ensure_ascii=False, allow_nan=False)) + "\n"
        size = len(line.encode("utf-8"))
        if logged_bytes + size <= 32 * 1024 * 1024:
            public.write(line)
            public.flush()
            logged_bytes += size

    player = None
    last_decision_wall = -1e9
    last_reconcile_wall = -1e9
    last_telemetry_ms = -100000
    try:
        client = Client.from_environment(audit=audit, timeout=3.0)
        # bootstrap: 等世界 RUNNING 并写 ready marker
        anchor = None
        while time.monotonic() - began < budget:
            w = client.world()
            if w.status == 200 and w.data.get("state") in ("CLOSING", "CLOSED", "ERROR"):
                state["reason"] = "world_" + w.data["state"].lower()
                return
            if w.status == 200 and w.data.get("state") == "RUNNING":
                if w.data.get("apiVersion") != API_VERSION:
                    state["reason"] = "api_version_mismatch"
                    return
                mp, obs = client.map(), client.observe()
                if (mp.status == obs.status == 200 and "ownedUnits" in obs.data
                        and mp.data.get("worldEpoch") == obs.data.get("worldEpoch") == w.data["worldEpoch"]):
                    state.update(playerId=w.data["playerId"], worldEpoch=w.data["worldEpoch"])
                    player = RulePlayer(client, trees, prices, mapfeat, out, volcano_trees=volcano_trees)
                    state["mechanismFacts"] = getattr(player.mech, "path", None)
                    state["mechanismUnits"] = len(player.mech.units) if player.mech is not None else 0
                    player.pending = pending
                    player.latest = latest
                    player.player_id = w.data["playerId"]
                    player.epoch = w.data["worldEpoch"]
                    player.nonce = uuid.uuid4().hex[:12]
                    base = next((u for u in obs.data.get("ownedUnits", []) if u.get("type") == "commandCenter"),
                                next(iter(obs.data.get("ownedUnits", [])), None))
                    if base is None:
                        state["reason"] = "no_owned_start_object"
                        return
                    anchor = (base["x"], base["y"])
                    ready = Path(args.ready)
                    ready.parent.mkdir(parents=True, exist_ok=True)
                    with ready.open("x", encoding="utf-8") as marker:
                        json.dump({"publicReady": True, "apiVersion": API_VERSION,
                                   "worldEpoch": state["worldEpoch"], "playerId": state["playerId"],
                                   "clientPid": state["clientPid"]}, marker)
                    break
            time.sleep(0.1)
        else:
            state["reason"] = "bootstrap_unresolved"
            return

        world_map = mp.data
        while time.monotonic() - began < budget:
            w = client.world()
            if w.status == 200:
                if w.data.get("worldEpoch") != state["worldEpoch"]:
                    state["reason"] = "world_epoch_changed"
                    break
                if w.data.get("state") in ("CLOSING", "CLOSED", "ERROR"):
                    state["reason"] = "world_" + w.data["state"].lower()
                    break
            reply = client.observe()
            if reply.status != 200 or "ownedUnits" not in reply.data:
                time.sleep(0.1)
                continue
            observation = reply.data
            if observation.get("worldEpoch") != state["worldEpoch"]:
                state["reason"] = "world_epoch_changed"
                break
            frame, game_ms = observation["frame"], observation["gameTimeMs"]
            # 结算 pending 请求：每 0.5s 最多查 4 条，8s 没定论就丢弃（避免空转刷请求）
            now_mono = time.monotonic()
            if now_mono - last_reconcile_wall >= 0.5 and pending:
                last_reconcile_wall = now_mono
                for rid, (prepared, t_added) in list(pending.items())[:4]:
                    if now_mono - t_added > 8.0:
                        pending.pop(rid, None)
                        continue
                    receipt = client.request(rid)
                    if receipt.status == 200 and receipt.data.get("requestId") == rid:
                        latest[rid] = receipt.data
                        player.on_result(rid, receipt.data)
                        if receipt.data.get("result") in ("effect_confirmed", "rejected", "cancelled", "interrupted"):
                            pending.pop(rid, None)
                    elif receipt.status in (400, 401, 403, 409, 422):
                        latest[rid] = receipt.data
                        player.on_result(rid, receipt.data)
                        pending.pop(rid, None)
                    elif receipt.status == 404:
                        # 回执未登记：不重复提交，直接放弃该条
                        pending.pop(rid, None)
            # 决策
            if time.monotonic() - last_decision_wall >= args.decision_interval:
                last_decision_wall = time.monotonic()
                rec = player.decide(observation, w.data if w.status == 200 else {"map": ""},
                                    world_map, game_ms, frame)
                if rec.get("cmd"):
                    state.setdefault("decisions", []).append(rec)
                    if len(state["decisions"]) > 2000:
                        state["decisions"] = state["decisions"][-2000:]
                player.action_log.write(json.dumps(rec, ensure_ascii=False) + "\n")
                player.action_log.flush()
                if sample_log is not None and rec.get("cmd") and isinstance(getattr(player, "_last_feats", None), dict):
                    try:
                        sample_log.write(json.dumps({"x": player._last_feats, "cmd": rec.get("cmd"),
                                                     "intent": rec.get("intent"), "choice": rec.get("choice"),
                                                     "state": rec.get("state"), "t": rec.get("t")}, ensure_ascii=False) + "\n")
                        sample_log.flush()
                    except Exception:
                        pass
                counts["decisions"] += 1
                if rec.get("cmd"):
                    counts["submitted"] += 1
            if game_ms - last_telemetry_ms >= 15000:
                row = {"worldEpoch": state["worldEpoch"], "playerId": state["playerId"], "frame": frame,
                       "gameTimeMs": game_ms, "ownedCount": len(observation.get("ownedUnits", [])),
                       "submitted": counts["submitted"], "decisions": counts["decisions"],
                       "latestResults": dict(Counter(r.get("result", "unknown") for r in latest.values()))}
                telemetry.write(client.redact(json.dumps(row, ensure_ascii=False)) + "\n")
                telemetry.flush()
                last_telemetry_ms = game_ms
            time.sleep(0.1)
    except Exception as failure:
        import traceback
        state["reason"] = "client_error"
        state["errorType"] = type(failure).__name__
        state["error"] = traceback.format_exc()[-1200:]
    finally:
        if player is not None:
            try:
                player.action_log.close()
            except Exception:
                pass
        state.update(counts=dict(counts), wallSeconds=round(time.monotonic() - began, 2),
                     latestRequests={k: v.get("result") for k, v in list(latest.items())[-50:]},
                     pendingUnknownIds=sorted(pending)[-50:], publicLogBytes=logged_bytes)
        public.close()
        telemetry.close()
        text = json.dumps(state, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
        (out / "summary.json").write_text(client.redact(text) if client else text, encoding="utf-8")


# ---- 2026-12-22 v3 新标签（labels_docs_v1）→ 规则层既有意图的别名映射 ----
_RULE_INTENT_ALIAS = {
    "补兵": "生产", "补建造者": "生产",
    "开矿/扩张": "建造", "建厂": "建造", "建塔防守": "建造", "建造": "建造",
    "升科技": "升级",
    "偷矿": "偷矿",
    "骚扰/偷建造者": "进攻", "偷厂/拆厂": "进攻", "压基地/斩首": "进攻",
    "拆防御": "进攻", "正面交战": "进攻", "正面推进": "进攻", "小股骚扰/偷矿": "进攻",
    "侦察": "巡逻/守卫",
    "巡逻/守卫": "巡逻/守卫", "维修/回收": "维修/回收", "运输": "运输",
}


def alias_intent_label(it):
    return _RULE_INTENT_ALIAS.get(it, it)


if __name__ == "__main__":
    main()

