# -*- coding: utf-8 -*-
"""兼容性验证：原有 volcano 专用模型（旧 112/96 维树与 kNN）在去重后的 build_features 字典上仍可推理。"""
import os, sys, json, tempfile
from pathlib import Path
HERE = Path(__file__).resolve().parent
ROOT = HERE if (HERE / "player" / "mechanism_facts.json").is_file() else HERE.parent
PLAYER = ROOT / "player"
if (HERE / "test_stubs" / "client.py").is_file():
    STUBS = HERE / "test_stubs"
elif (HERE / "client.py").is_file():
    STUBS = HERE
else:
    STUBS = None
os.environ.setdefault("RULE_AGENT_ROOT", str(ROOT))
if STUBS is not None:
    os.environ.setdefault("AGENT_SDK_PATH", str(STUBS))
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(PLAYER))
import rule_agent as ra
import mechanism

MODELS = Path(os.environ.get("RULE_MODELS_DIR", str(HERE / "_real_models")))
if not MODELS.is_dir():
    print("[SKIP] no _real_models dir")
    raise SystemExit(0)

class FakeClient:
    class R:
        status = 200
        data = {"worldEpoch": "e1", "actions": []}
    def actions(self, uid): return self.R()
    def prepare(self, r, b): return b
    def submit(self, p): return self.R()

p = ra.RulePlayer(FakeClient(), {}, {"mechGun": 600}, {}, Path(tempfile.mkdtemp()), volcano_trees=None)
p.player_id, p.epoch, p.nonce = 1, "e1", "n1"
units = [
    {"id": 1, "type": "commandCenter", "playerId": 1, "x": 1450, "y": 2550, "hp": 4000, "maxHp": 4000, "complete": 1, "productionQueue": [], "waypoints": []},
    {"id": 2, "type": "builder", "playerId": 1, "x": 1450, "y": 2450, "hp": 170, "maxHp": 170, "complete": 1, "productionQueue": [], "waypoints": []},
    {"id": 3, "type": "mechFactory", "playerId": 1, "x": 1500, "y": 2500, "hp": 1800, "maxHp": 1800, "complete": 1, "productionQueue": [], "waypoints": []},
    {"id": 4, "type": "extractorT1", "playerId": 1, "x": 1300, "y": 2450, "hp": 800, "maxHp": 800, "complete": 1, "productionQueue": [], "waypoints": []},
    {"id": 5, "type": "mechGun", "playerId": 1, "x": 1500, "y": 2350, "hp": 400, "maxHp": 500, "complete": 1, "productionQueue": [], "waypoints": []},
    {"id": 6, "type": "scout", "playerId": 1, "x": 2000, "y": 1200, "hp": 350, "maxHp": 350, "complete": 1, "productionQueue": [], "waypoints": []},
]
enemies = [
    {"id": 9, "type": "mechGun", "playerId": 2, "x": 1200, "y": 1400, "hp": 300, "maxHp": 500},
    {"id": 10, "type": "mechFactory", "playerId": 2, "x": 1000, "y": 1100, "hp": 1800, "maxHp": 1800},
]
obs = {"ownedUnits": units, "visibleEnemies": enemies, "visibleAllies": [], "resources": {"credits": 3000}, "gameTimeMs": 240000}
world = {"map": "assets/maps/skirmish/Volcano (8p).tmx"}
mp = {"width": 3000, "height": 3000, "metalSpots": [{"x": 1200, "y": 2300}]}
p.current_map = "Volcano (8p)"
x, so, se = p.build_features(obs, world, mp, units, enemies, [], "Volcano (8p)")
print("feature dict size", len(x), "old names all present:", all(n in x for n in ra.tt.FEATURE_NAMES))

for name in ("intent_tree", "choice_produce_tree", "choice_build_tree", "choice_upgrade_tree",
             "attack_target_tree", "opening_factory_tree", "opening_unit_tree"):
    fp = MODELS / (name + ".tree.json")
    if not fp.is_file():
        continue
    t = ra.Tree(fp)
    out = t.predict_probs(x)
    print("TREE", name, "features", len(t.features), "->", out[:3])
    assert out, name

for kname in ("knn_produce_112.json", "knn.json"):
    kd = json.load(open(MODELS / kname, encoding="utf-8"))
    for task in ("produce", "build", "upgrade", "attack_target"):
        if task in (kd.get("tasks") or {}):
            kt = ra.KnnTree(kd, task)
            out = kt.predict_probs(x)
            print("KNN", kname, task, "dims", len(kt.features), "->", out[:3])
            assert out, (kname, task)
print("MODEL COMPAT OK")
