"""Query A-02 incoming/outgoing edges and conditional acquisition paths."""
from __future__ import annotations
import argparse
import csv
import json
from collections import defaultdict, deque
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]


def table(path):
    with path.open(encoding="utf-8-sig",newline="") as f:
        return list(csv.DictReader(f))


class Catalog:
    def __init__(self,root=ROOT):
        self.objects=table(root/"data/objects.csv")
        self.states=table(root/"data/states.csv")
        self.relations=table(root/"data/relations.csv")
        self.by_id={o["对象ID"]:o for o in self.objects}
        self.names={}
        for o in self.objects:
            for name in [o["对象ID"],o["内部标识"],o["注册标识"]]:
                if name:
                    self.names[name.casefold()]=o["对象ID"]
        for o in self.objects:
            if o["内部标识"]=="heavyArtillery":
                self.names["heavy_artillery"]=o["对象ID"]
        self.by_state={s["状态ID"]:s for s in self.states}
        self.default={s["对象ID"]:s["状态ID"] for s in self.states if s["默认构造状态"]=="true"}
        self.out=defaultdict(list)
        for r in self.relations:
            if r["规划可用"]=="true":
                self.out[r["来源状态ID"]].append(r)

    def object_id(self,value):
        oid=self.names[value.casefold()]
        if value.upper() in self.by_id:
            return oid
        return self.by_id[oid]["默认解析目标对象ID"] or oid

    def node(self,value):
        if value.startswith("START:") or value in self.by_state:
            return value
        if "@" in value:
            name,state=value.rsplit("@",1)
            oid=self.object_id(name)
            key="S-"+oid+"-"+state
            if key not in self.by_state:
                raise ValueError("No evidenced state: "+key)
            return key
        oid=self.object_id(value)
        if oid not in self.default:
            raise ValueError("No evidenced default acquisition state for "+value)
        return self.default[oid]

    def outgoing(self,node):
        edges=list(self.out[node])
        state=self.by_state.get(node,{})
        # Mode nodes describe request overlays, not replacement types or exclusive tech levels.
        if state.get("对象ID") in {"OBJ-037","OBJ-039"} and node.endswith(("-mode_151","-mode_152")):
            base=self.default[state["对象ID"]]
            for edge in self.out[base]:
                if edge["目标状态ID"]==node:
                    continue
                inherited=dict(edge)
                inherited["查询应用来源状态ID"]=node
                inherited["查询状态语义"]="mode_request_overlay_inherits_base_actions; evaluate original predicates; physical completion not asserted"
                edges.append(inherited)
        return edges

    def closure(self,initial):
        visited={self.node(v) for v in initial}
        queue=deque(visited)
        while queue:
            for edge in self.outgoing(queue.popleft()):
                target=edge["目标状态ID"]
                if target not in visited:
                    visited.add(target);queue.append(target)
        return visited

    def path(self,initial,target):
        starts=[self.node(v) for v in initial]
        exact=target in self.by_state or "@" in target
        destination=self.node(target) if exact else self.object_id(target)
        queue=deque(starts);previous={s:None for s in starts}

        def reached(node):
            return node==destination if exact else self.by_state.get(node,{}).get("对象ID")==destination

        end=None
        while queue:
            node=queue.popleft()
            if reached(node):
                end=node;break
            for edge in self.outgoing(node):
                nxt=edge["目标状态ID"]
                if nxt not in previous:
                    previous[nxt]=(node,edge);queue.append(nxt)
        path=[]
        while end is not None and previous[end] is not None:
            before,edge=previous[end];path.append(edge);end=before
        path.reverse()
        credits=[]
        for edge in path:
            cost=json.loads(edge["费用资源JSON"])
            credits.append(cost.get("credits") if isinstance(cost,dict) else None)
        return {"found":end is not None,"initial":initial,"target":target,"search":"unweighted_conditional_dependency_path",
                "boundary":"附条件路径；不求解资金时间、地形位置、并行库存/消耗及整局可执行性；所有条件与证据必须继续检查",
                "step_count":len(path),"listed_action_credits_sum":sum(credits) if end is not None and all(v is not None for v in credits) else None,
                "steps":path}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest="command",required=True)
    path=sub.add_parser("path")
    path.add_argument("--initial",required=True,help="Comma-separated internal names, OBJ IDs, @T2 states or START:103")
    path.add_argument("--target",required=True)
    path.add_argument("--output",type=Path)
    for command in ["incoming","outgoing"]:
        p=sub.add_parser(command);p.add_argument("object")
    args=parser.parse_args();catalog=Catalog()
    if args.command=="path":
        result=catalog.path(args.initial.split(","),args.target)
        text=json.dumps(result,ensure_ascii=False,indent=2)
        if args.output:
            args.output.write_text(text+"\n",encoding="utf-8")
            print(json.dumps({k:v for k,v in result.items() if k!="steps"},ensure_ascii=False))
        else:
            print(text)
    else:
        oid=catalog.object_id(args.object)
        key="目标对象ID" if args.command=="incoming" else "来源对象ID"
        print(json.dumps([r for r in catalog.relations if r[key]==oid],ensure_ascii=False,indent=2))


if __name__=="__main__":
    main()
