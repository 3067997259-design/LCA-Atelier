"""A bounded, author-driven strip of local runs with an explicit durable cursor."""
from __future__ import annotations

from . import scene_records
from .common import check, digest, fields, identifier, uid

CATEGORY = "strip"


class Strip:
    def __init__(self, studio):
        self.studio = studio
        self.db = studio.db

    def handlers(self):
        return {"/api/scene/strip/"+key: getattr(self,key)
                for key in ("plan","create","next","show","list")}

    def plan(self, params):
        fields(params, ["id","rev","shots","flow","flowRev","variant","outcome","cases"],
               ["id","rev","shots","flow","flowRev"])
        shots = params["shots"]
        check(type(shots) is list and 1 <= len(shots) <= 12 and
              all(type(s) is str for s in shots) and len(set(shots)) == len(shots),
              "请勾选 1 至 12 个不同镜头。")
        cases = params.get("cases", {})
        check(type(cases) is dict and set(cases).issubset(shots), "模拟条件与选中镜头不符。")
        project = self.studio.scenes.lab.get({"id":params["id"], "rev":params["rev"]})
        order = [s["id"] for s in project["doc"]["shots"] if s["id"] in shots]
        check(len(order)==len(shots), "部分镜头不在此版场景中。", "scene_scope", 409)
        items = []
        titles = {s["id"]:s["title"] for s in project["doc"]["shots"]}
        for shot in order:
            spec = dict(id=project["id"], rev=project["rev"], shot=shot, variant=params.get("variant","C"),
                        outcome=cases.get(shot,params.get("outcome","main")))
            args = {"flow":params["flow"],"rev":params["flowRev"],"scene":spec}
            estimate = self.studio.estimate(args)
            check(estimate["count"]==0 and not estimate["actions"], "连续试跑只支持本机路线。外发请逐幕预演。",
                  "offline", 403)
            items.append(dict(args=args,seal=estimate["seal"],shot=shot,shotTitle=titles[shot]))
        data = dict(scene=project["id"], revision=project["rev"], digest=project["digest"],
                    flow=params["flow"], flowRev=params["flowRev"], items=items, count=0)
        return dict(data, approval=digest(data))

    def create(self, params):
        fields(params, ("plan","approval"), ("plan","approval"))
        plan = self.plan(params["plan"])
        check(plan["approval"] == params["approval"], "选中镜头、画布或选材已变化。请重新预演。",
              "approval",409)
        with self.db.tx() as tx:
            row=scene_records.append(self.db,tx,CATEGORY,"strip_"+uid()[:20],plan)
            return self._read(tx,row)

    def _read(self, tx, row):
        d=row["data"]
        items=[]
        for x in d["items"]:
            info = dict(shot=x["shot"], shotTitle=x.get("shotTitle", x["shot"]),
                        state="not_started", outcome=x["args"]["scene"]["outcome"])
            if x.get("run"):
                run = self.db._item(tx,x["run"])
                check(run["bundle"]["seal"]==x["seal"],"镜头运行封印与原计划不符。","archive_mismatch",409)
                info.update(run=run["id"],state=run["state"],updated=run["updated"])
                result=run.get("result") or {}
                if result.get("error"):
                    info.update(error=result["error"])
                if run["state"]=="delivered":
                    info.update(sha256=result["image"]["sha256"])
            items.append(info)
        index=next((i for i,x in enumerate(items) if x["state"]!="delivered"),len(items))
        state="completed" if index==len(items) else (
            "ready" if items[index]["state"]=="not_started" else items[index]["state"])
        return dict(id=row["id"],rev=row["rev"],created=row["created"],scene=d["scene"],revision=d["revision"],
                    flow=d["flow"],flowRev=d["flowRev"],state=state,items=items,
                    next=index if state=="ready" else None)

    def show(self, params):
        fields(params, ["id"], ["id"])
        with self.db.tx(False) as tx:
            return self._read(tx,scene_records.read(self.db,tx,CATEGORY,identifier(params["id"])))

    def list(self, params):
        fields(params, ["id"])
        with self.db.tx(False) as tx:
            rows=scene_records.latest(self.db,tx,CATEGORY)
            return {"strips":[self._read(tx,r) for r in rows if r["data"]["scene"]==params.get("id",r["data"]["scene"])][:32]}

    def next(self, params):
        fields(params, ["id","rev","index"], ["id","rev","index"])
        key=identifier(params["id"])
        with self.db.tx(False) as tx:
            row=scene_records.read(self.db,tx,CATEGORY,key)
            status=self._read(tx,row)
        i=status["next"]
        check(type(params["rev"]) is int and row["rev"]==params["rev"] and
              i is not None and type(params["index"]) is int and params["index"]==i,
              "游标已变化或前一幕尚未通过，请核对原任务。不会重复执行。", "conflict",409)
        data=row["data"]
        item=data["items"][i]
        # The journal writes both the accepted run and its cursor in one transaction.
        # A second client cannot schedule the same row, even after a lost response.
        def mark(tx, run):
            check(not run["bundle"]["lock"].get("providers") and run["bundle"]["seal"]==item["seal"],
                  "路线、依据或运行环境已改变，保留已完成的镜头。", "changed",409)
            item["run"]=run["id"]
            scene_records.append(self.db,tx,CATEGORY,key,data,expected=row["rev"])
        self.studio.preview(item["args"],on_accept=mark)
        return self.show({"id":key})
