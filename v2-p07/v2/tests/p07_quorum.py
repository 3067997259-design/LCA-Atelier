"""B1: combine one returned valid judgement with a separately malformed second seat.
An unguarded graph may combine optional seats with a stricter aggregation rule.
Reusing its votes must not turn an original abstention into unrequested approval.
"""
import argparse
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from p07_review_lab import Lab
from p07_review_baseline import graph
from p07_support import version,hash_value


def doc(required):
    nodes=[graph.node("Request","input"),graph.node("Card","card",340),
           graph.node("Pair","pair",680,count=1),graph.node("BlindAnonymize","blind",1020),
           graph.node("VisionJudge","jury",1360,judgeMode="model",model="blueText",model2="greenText",
                      useRefs=False,usePrompt=False,minimumSeats=2,requireAllSeats=False),
           graph.node("BoundedRepair","gate",1700,threshold=40,enableRepair=False,useRefs=False,
                      requireAllSeats=required),graph.node("Output","out",2040)]
    wires=[("input","text","card","text"),("card","image","pair","first"),("pair","batch","blind","batch"),
           ("blind","batch","jury","batch"),("jury","ballots","gate","ballots"),
           ("input","text","gate","text"),("gate","image","out","image")]
    return graph.normalize(dict(nodes=nodes,edges=[graph.edge("e"+str(i),*w) for i,w in enumerate(wires)]),complete=True)


def test(lab):
    report=dict(version=version(),cases=[])
    lab.setup()
    for key,required in (("optional",False),("strict",True)):
        lab.case(key,"main",invalidProtocol="google")
        g = lab.api("new",dict(id=key,name="单席缺席·"+key,graph=doc(required)))
        est, parent=lab.preview(dict(flow=key,rev=g["rev"],request="树影与花窗"))
        rows=lab.rows()
        lab.save(key+".json",rows)
        assert est["count"] == len(rows) == 2 and all(r["kind"]=="judge" for r in rows)
        assert [r.get("injected") for r in rows].count("invalid_alias")==1
        b=parent["reviewBatches"][0]
        assert [seat["status"] for seat in b["seats"]]==["ok","abstained"]
        assert parent["state"] == ("rejected" if required else "delivered")
        lab.stop()
        lab.start()
        params=dict(id=parent["id"],mode="aggregate",batchNode=b["id"],batchId=b["batchId"])
        preview=lab.api("fork/estimate",params)
        assert preview["count"] == preview["images"] == 0
        child=lab.wait(lab.api("fork",params))
        result=child["reviewBatches"][0]
        check=lab.api("runs/"+parent["id"])
        report["cases"].append(dict(expected=parent["state"],parent=parent["id"],child=child["id"],
              required=required,initial=b["settings"],after=result["settings"],
              before=b["decision"]["outcome"],afterOutcome=result["decision"]["outcome"],
              seats=[s["status"] for s in b["seats"]],actual=child["state"],receipts=len(rows),
              votes=b["ticketsHash"],childCounts=child["counts"],childReceipts=len(lab.rows())-len(rows),
              sameVotes=b["ticketsHash"]==result["ticketsHash"],
              immutable=hash_value(parent["reviewBatches"])==hash_value(check["reviewBatches"])))
        lab.save("quorum.json",report)
        assert report["cases"][-1]["sameVotes"] and report["cases"][-1]["immutable"]
        assert lab.rows()==rows and child["counts"]["draws"]==child["counts"]["judges"]==0
        assert child["state"]==parent["state"], (key,child["state"])
    lab.save("quorum.json",dict(report,passed=True))


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--temp",required=True,type=Path)
    parser.add_argument("--out",required=True,type=Path)
    parser.add_argument("--port",required=True,type=int)
    parser.set_defaults(mode="gui")
    with Lab(parser.parse_args()) as lab:
        test(lab)
