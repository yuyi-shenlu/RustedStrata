"""Read-only contract query; it does not evaluate or submit live game commands."""
import argparse
import json
from query_relations import Catalog,table,ROOT

def query(actor=None,native=None,role=None,state=None,kind=None,full=False):
    cat=Catalog();oid=cat.object_id(actor) if actor else None
    definitions={r["能力ID"]:r for r in table(ROOT/"data/abilities.csv")}
    legacy={r["适用ID"]:r for r in table(ROOT/"data/ability_applicability.csv")} if full else {}
    result=[]
    for r in table(ROOT/"data/ability_applicability_v2.csv"):
        if oid and r["对象ID"]!=oid:continue
        if native is not None and r["原生动作标识"]!=native:continue
        if role and r["操作角色"]!=role:continue
        if state and state not in json.loads(r["来源状态ID_JSON"]):continue
        if kind and definitions[r["能力ID"]]["语义种类"]!=kind:continue
        result.append({"applicability":r,"definition":definitions[r["能力ID"]],"historical_record":legacy[r["适用ID"]]} if full else r)
    return result

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    for name in ["object","native","role","state","kind"]:p.add_argument("--"+name)
    p.add_argument("--full",action="store_true");a=p.parse_args()
    print(json.dumps(query(a.object,a.native,a.role,a.state,a.kind,a.full),ensure_ascii=False,indent=2))
