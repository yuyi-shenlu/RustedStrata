"""Read-only local research queries; not a game command bridge or execution API."""
from __future__ import annotations
import argparse
import json
from pathlib import Path
from query_relations import Catalog,table

ROOT=Path(__file__).resolve().parents[1]

class Abilities:
    def __init__(self,root=ROOT):
        self.catalog=Catalog(root)
        self.definitions={d["能力ID"]:d for d in table(root/"data/abilities.csv")}
        self.bindings=table(root/"data/ability_applicability.csv")
        self.audit={d["对象ID"]:d for d in table(root/"data/ability_object_audit.csv")}
    def query(self,actor=None,kind=None,native=None,state=None,active=False,full=False):
        oid=self.catalog.object_id(actor) if actor else None
        result=[]
        if state and state not in self.catalog.by_state:
            if not actor:raise ValueError("A short state needs --object")
            state=self.catalog.node(actor+"@"+state)
        for b in self.bindings:
            d=self.definitions[b["能力ID"]]
            if oid and b["对象ID"]!=oid:continue
            if kind and kind not in [d["语义种类"],d["能力类别"]]:continue
            if native is not None and b["原生动作标识"]!=native:continue
            if state and state not in json.loads(b["来源状态ID_JSON"]):continue
            if active and (d["角色"]!="主动指令" or b["适用结论"]=="玩家不可取消"):continue
            if full:result.append({"definition":d,"applicability":b})
            else:result.append({"ability_id":d["能力ID"],"kind":d["语义种类"],"role":d["角色"],"name":d["操作名称"],"object_id":b["对象ID"],"state_ids":json.loads(b["来源状态ID_JSON"]),"native":b["原生动作标识"],"context":json.loads(b["状态上下文JSON"]),"finding":b["适用结论"],"visible_snapshot":b["快照可见"],"available_snapshot":b["快照可执行"],"related_relations":json.loads(b["关联关系ID_JSON"]),"completion":d["完成判据"],"evidence":json.loads(b["证据ID_JSON"])})
        return result

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode",choices=["object","kind","native","audit"])
    parser.add_argument("value")
    parser.add_argument("--object",dest="actor")
    parser.add_argument("--state")
    parser.add_argument("--active",action="store_true",help="Active operation definitions, not a claim of current availability")
    parser.add_argument("--full",action="store_true")
    args=parser.parse_args();db=Abilities()
    if args.mode=="audit":result=db.audit[db.catalog.object_id(args.value)]
    else:result=db.query(actor=args.value if args.mode=="object" else args.actor,kind=args.value if args.mode=="kind" else None,native=args.value if args.mode=="native" else None,state=args.state,active=args.active,full=args.full)
    print(json.dumps(result,ensure_ascii=False,indent=2))

if __name__=="__main__":main()
