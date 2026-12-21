"""One frozen private shot, two or three offline graphs, one sealed comparison.

The graph revision, input and acceptance are checked under the same journal transaction.
Only the presentation is anonymous. This is not anonymity against a database administrator.
"""
from __future__ import annotations

from datetime import datetime
import base64
import secrets

from . import graph, scene_records as records
from .catalog import PREFIX
from .common import Fault, check, digest, fields, identifier, sha, text_value, uid
from .review_guard import thumbnail
from .scene_patch import adoption

CATEGORY = "compare"
FINALS = ("delivered","rejected","failed","unknown")


def _ref(row):
    return {"id":row["id"],"rev":row["rev"]}


def _elapsed(run):
    elapsed=datetime.fromisoformat(run["updated"])-datetime.fromisoformat(run["created"])
    return max(0,round(elapsed.total_seconds()*1000))


def _rate(n,d):
    return round(n/d,6) if d else None


class Comparison:
    def __init__(self,studio):
        self.studio=studio
        self.db=studio.db

    def handlers(self):
        return {"/api/compare/"+key:getattr(self,key)
                for key in ("plan","new","show","list","image","vote","report","summary")}

    def _build(self,params):
        fields(params, ("id","rev","shot","variant","routes"), ("id","rev","shot","routes"))
        routes=params["routes"]
        check(type(routes) is list and 2<=len(routes)<=3,
              "同一镜头请选择两到三条离线画布路线。","compare_routes")
        prepared=[]
        seen=set()
        for route in routes:
            fields(route, ("flow","rev","outcome"), ("flow","rev"))
            code=identifier(route["flow"])
            check(code not in seen, "请指定不同的路线。","compare_routes")
            seen.add(code)
            doc=self.db.current(code,route["rev"])
            bundle=self.studio._prepare(doc)
            g=bundle["graph"]
            kinds={n["type"][len(PREFIX):] for n in g["nodes"]}
            check("ShotBrief" in kinds and kinds<=graph.WORKBENCH_COMPARISON and not bundle["lock"].get("providers")
                  and not graph.describe_graph(g)["hasExternalBranch"],
                  "匿名对照只支持从「镜头编译」出发的本机合成路线，不接受外发或独立素材输入。","compare_scope",409)
            spec=dict(id=params["id"],rev=params["rev"],shot=params["shot"],
                      variant=params.get("variant","C"),outcome=route.get("outcome","main"))
            body=self.studio.scenes.prepare(spec,bundle)
            snap=bundle["lock"]["scene"]["snapshot"]
            variant=digest(snap)
            if prepared:
                check(variant==prepared[0]["frozen"] and body==prepared[0]["body"],
                      "两条路线没有使用同一份冻结镜头。","compare_scope",409)
            prepared.append(dict(doc=doc,bundle=bundle,body=body,frozen=variant))
        plan=dict(scene=snap["id"],revision=snap["rev"],shot=snap["shot"],variant=snap["variant"],
                  frozen=variant, routes=[dict(flow=p["doc"]["id"],rev=p["doc"]["rev"],name=p["doc"]["name"],
                        seal=p["bundle"]["seal"],outcome=p["bundle"]["lock"]["scene"]["outcome"])
                        for p in prepared],count=0)
        return prepared,plan

    def plan(self,params):
        _,plan=self._build(params)
        key="trial_"+uid()[:24]
        return dict(plan,id=key,approval=self.db.sign("compare-plan",[key,plan]))

    def _read(self,tx,key):
        return records.read(self.db,tx,CATEGORY,identifier(key))

    def new(self,params):
        fields(params, ("id","approval","plan"),("id","approval","plan"))
        key=identifier(params["id"])
        check(key.startswith("trial_") and len(key)==30, "预演编号不符。","approval",409)
        with self.db.tx(False) as tx:
            old=records.read(self.db,tx,CATEGORY,key,optional=True)
            if old:
                check(old["data"]["request"]==digest(params), "该预演已用于其他参数。","conflict",409)
                return self._public(tx,old)
        prepared,plan=self._build(params["plan"])
        check(params["approval"]==self.db.sign("compare-plan",[key,plan]),
              "镜头、路线或修订已改变，请重新预演。","approval",409)
        # All runs and the key used to veil them commit together, or nothing is scheduled.
        jobs=[]
        with self.db._intake() as (tx,insert):
            old=records.read(self.db,tx,CATEGORY,key,optional=True)
            if old:
                check(old["data"]["request"]==digest(params), "预演已被使用。","conflict",409)
                return self._public(tx,old)
            members=[]
            for i,p in enumerate(prepared):
                doc=p["doc"]
                check(self.db._flow(tx,doc["id"],expect=doc["rev"])==doc, "草稿已变化，请重新预演。","conflict",409)
                self.studio.scenes.verify(p["bundle"],tx)
                job=insert("preview",doc["id"],doc["rev"],p["bundle"],p["body"])
                jobs.append(job)
                members.append(dict(run=job["id"],**plan["routes"][i]))
            secrets.SystemRandom().shuffle(members)
            data=dict(project=plan["scene"],revision=plan["revision"],shot=plan["shot"],variant=plan["variant"],
                      frozen=plan["frozen"],members=members,request=digest(params),workspace=self.db.workspace_id)
            records.append(self.db,tx,CATEGORY,key,data)
        for job in jobs:
            try:
                self.studio._schedule(job)
            except Fault:
                # The schedule failure records its own unknown. Never schedule it twice.
                self.db.reconcile(job["id"])
        return self.show({"id":key})

    def _rows(self,tx,row):
        data=row["data"]
        result=[]
        slot=0
        for m in data["members"]:
            run=self.db._item(tx,m["run"])
            bundle=run["bundle"]
            check(bundle["seal"]==m["seal"] and run["mode"]=="preview" and run["flow"]==m["flow"]
                  and run["rev"]==m["rev"] and not bundle["lock"].get("providers")
                  and digest(bundle["lock"]["scene"]["snapshot"])==data["frozen"],
                  "对照原件与冻结依据不符。","archive_mismatch",409)
            alias=None
            if run["state"]=="delivered":
                alias=chr(65+slot)
                slot+=1
            result.append((alias,m,run))
        return result

    def _public(self,tx,row):
        data=row["data"]
        rows=self._rows(tx,row)
        complete=all(r["state"] in FINALS for _,_,r in rows)
        state="revealed" if data.get("vote") else "open" if complete else "pending"
        # No per-arm timing, run IDs, images hashes, opinions, filenames or scores in a blind response.
        return dict(**_ref(row),state=state,project=data["project"],revision=data["revision"],
                    shot=data["shot"],created=row["created"],size=len(rows),
                    aliases=[a for a,_,_ in rows if a] if complete else [])

    def list(self,params):
        fields(params,("project",))
        with self.db.tx(False) as tx:
            return dict(comparisons=[self._public(tx,r) for r in records.latest(self.db,tx,CATEGORY)
                                     if "project" not in params or r["data"]["project"]==params["project"]])

    def show(self,params):
        fields(params,("id",),("id",))
        with self.db.tx(False) as tx:
            return self._public(tx,self._read(tx,params["id"]))

    def _png(self,run):
        ref=run["result"]["image"]
        with self.studio.archive.get(ref) as original:
            return thumbnail(original,1024)

    def image(self,params):
        fields(params,("id","alias"),("id","alias"))
        with self.db.tx(False) as tx:
            row=self._read(tx,params["id"])
            info=self._public(tx,row)
            name=params["alias"]
            check(name in info["aliases"], "没有可用的该匿名原件。","compare_candidate",409)
            run=next(r for alias,m,r in self._rows(tx,row) if alias==name)
            try:
                png=self._png(run)
            except (Fault,OSError):
                check(False, "候选文件缺失或摘要不符。请核实备份，或弃权结束本次对照。","compare_missing",409)
            return dict(alias=name,png=base64.b64encode(png).decode("ascii"))

    def vote(self,params):
        fields(params,("id","rev","choice","note","source"),("id","rev","choice","source"))
        choice=params["choice"]
        check(params["source"] in ("author","simulated"), "请明确本次决定由本人或模拟操作作出。")
        check(not self.studio.demo or params["source"]=="simulated", "演示库仅记录模拟选择。","demo_scope",409)
        note=text_value(params.get("note",""),512,"选择理由",empty=True,lines=True)
        with self.db.tx() as tx:
            row=self._read(tx,params["id"])
            data=row["data"]
            info=self._public(tx,row)
            check(info["state"]=="open" and type(params["rev"]) is int and params["rev"]==row["rev"],
                  "请等到所有路线返回后再选择，已揭示的题目不能再改。","compare_locked",409)
            check(choice=="abstain" or (info["aliases"] and (choice in info["aliases"] or choice=="reject_all")),
                  "请选择可用候选、全部不选或弃权。","compare_candidate",409)
            fingerprints={}
            if choice!="abstain":
                for alias,m,run in self._rows(tx,row):
                    if alias:
                        try:
                            fingerprints[alias]=sha(self._png(run))
                        except (Fault,OSError):
                            check(False, "原件缺失或摘要不符。仅允许弃权。","compare_missing",409)
            vote=dict(choice=choice,source=params["source"],note=note,anonymous=fingerprints)
            result=records.append(self.db,tx,CATEGORY,row["id"],dict(data,vote=vote),expected=row["rev"])
            return self._report(tx,result)

    def _report(self,tx,row):
        data=row["data"]
        vote=data.get("vote")
        check(vote,"请先记录选择或明确弃权，才能揭示路线。","compare_blind",409)
        candidates=[]
        for alias,m,r in self._rows(tx,row):
            res=r.get("result") or {}
            ref=res.get("image")
            choice=adoption(self.db,tx,r["id"]) if alias else None
            if alias and vote["choice"]!="abstain":
                check(sha(self._png(r))==vote["anonymous"].get(alias),"匿名图与当前原件不符。","compare_missing",409)
            calls=tx.execute("SELECT count(*) FROM external_actions WHERE run=?", (r["id"],)).fetchone()[0]
            check(not calls,"本机对照出现意外外发登记，请检查运行账本。","compare_scope",409)
            candidates.append(dict(**m,alias=alias,selected=bool(alias and alias==vote["choice"]),
                    state=r["state"],elapsedMs=_elapsed(r),counts=res.get("receipt",{}).get("counts",{}),
                    calls=calls,realFee=None,sha256=ref["sha256"] if ref else None,errorCode=res.get("code"),
                    adoption={k:choice[k] for k in ("state","source","adopted","seen","rev")} if choice else None))
        return dict(format="atelier.route-comparison/1",**self._public(tx,row),
                    vote=vote,variant=data["variant"],frozen=data["frozen"],candidates=candidates,
                    measurement="offline_synthetic",calls=sum(c["calls"] for c in candidates),realFee=None)

    def report(self,params):
        fields(params,("id",),("id",))
        with self.db.tx(False) as tx:
            return self._report(tx,self._read(tx,params["id"]))

    def summary(self,params):
        fields(params,("project",))
        with self.db.tx(False) as tx:
            rows=[r for r in records.latest(self.db,tx,CATEGORY)
                  if "project" not in params or params["project"]==r["data"]["project"]]
            visible=[self._report(tx,r) for r in rows if r["data"].get("vote")]
        counts={"author":dict(selected=0,rejectedAll=0,abstained=0),
                "simulated":dict(selected=0,rejectedAll=0,abstained=0)}
        delivered=seen=decided=adopted=0
        for report in visible:
            vote=report["vote"]
            bucket=counts[vote["source"]]
            bucket[{"reject_all":"rejectedAll","abstain":"abstained"}.get(vote["choice"],"selected")]+=1
            for arm in report["candidates"]:
                a=arm["adoption"]
                if a is not None:
                    delivered+=1
                    if a["source"]=="author":
                        seen+=int(a["seen"])
                        decided+=int(a["adopted"] is not None)
                        adopted+=int(a["adopted"] is True)
        for bucket in counts.values():
            denominator=bucket["selected"]+bucket["rejectedAll"]
            bucket.update(decisions=denominator,selectionRate=_rate(bucket["selected"],denominator))
        n=sum(r["size"] for r in visible)
        return dict(total=len(rows),unrevealed=len(rows)-len(visible),revealed=len(visible),rounds=counts,
                    runs=n,delivered=delivered,deliveryRate=_rate(delivered,n),
                    viewedByAuthor=seen,adoptionDecisions=decided,adopted=adopted,adoptionRate=_rate(adopted,decided),
                    realFee=None,costPerAdoptedImage=None,calls=sum(r["calls"] for r in visible),
                    measurement="offline_synthetic")
