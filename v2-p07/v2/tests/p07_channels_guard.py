"""C3. Change actual scene graphs via CLI, including permitted and incompatible wiring."""
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from p07_support import App, V, work, evidence_arg, write_json, version, hash_value
sys.path.insert(0, str(V))
from atelier2 import graph


def change(mode):
    g = graph.template("shot-audit" if mode in ("panel", "retry") else "shot-relay")

    def inlet(node, port="text"):
        return next(w for w in g["edges"] if w["target"] == node and w["targetHandle"] == port)

    if mode == "repeat":
        next(n for n in g["nodes"] if n["id"] == "director")["data"]["adviceOnly"] = False
    elif mode == "miswire":
        inlet("draft", "brief")["sourceHandle"] = "direction"
    elif mode in ("wrap", "allowed"):
        g["nodes"].append(graph.node("Template", "wrap", 700, 400))
        g["edges"].append(graph.edge("custom", "brief", "direction" if mode == "wrap" else "text", "wrap", "text"))
        inlet("draft", "brief").update(source="wrap")
    elif mode == "joined":
        g["nodes"].append(graph.node("PromptFormat", "joined", 700, 400))
        g["edges"].extend([graph.edge("one", "brief", "text", "joined", "in1"),
                           graph.edge("two", "brief", "checks", "joined", "in2")])
        inlet("draft", "brief").update(source="joined")
    elif mode == "panel":
        inlet("fallback_jury")["sourceHandle"] = "text"
    elif mode == "retry":
        inlet("repair_gate")["sourceHandle"] = "checks"
    else:
        raise AssertionError(mode)
    return graph.normalize(g, complete=True)


def facts(shared=False):
    return [dict(id="note"+str(i), subject="qingxi", property="肩带装饰"+str(i),
                 status="confirmed", use="nodes", value="细节"+str(i),
                 nodes=["director", "draw"] if shared and i < 2 else [role])
            for i, role in enumerate(("director", "draw", "judge"))]


def test(root, out):
    app = App(root, 19273)
    cli = app.cli
    report = dict(version=version(), calls=app.calls, results=[])
    def save():
        if out:
            write_json(out/"channels.json", report)

    def edit(rev, shared):
        cli("scene", "edit", "slice", "--expect", rev, "--set",
            "shots.0.facts="+json.dumps(facts(shared), ensure_ascii=False, separators=(",", ":")))

    def install(mode):
        flow = "probe_"+mode
        cli("flow", "new", mode, "--id", flow)
        file = root/(mode+".json")
        write_json(file, change(mode))
        check = cli("flow", "inspect", flow, "--file", file)
        cli("flow", "save", flow, "--file", file, "--sha256", check["file_sha256"], "--expect", 1)
        return check["file_sha256"]

    def attempt(mode, rev, allow, refusal="scene_scope"):
        args = ("slice", "--rev", rev, "--shot", "stand", "--flow", "probe_"+mode, "--flow-rev", 2)
        before = cli("scene", "runs", "slice")["runs"]
        item = dict(flow=mode, rev=rev, expected="delivered" if allow else refusal, before=len(before))
        report["results"].append(item)
        err = None if allow else refusal
        plan = cli("scene", "estimate", *args, error=err)
        run = cli("scene", "run", *args, error=err)
        if allow:
            comp = plan["scenePlan"]["compiled"]
            assert not comp["externalAllowed"]
            detail = cli("run", "show", run["id"], "--wait", 35)
            assert detail["state"] == "delivered" and not detail["actions"]
            item.update(actual=detail["state"], job=run["id"], counts=detail["counts"],
                        input=hash_value(comp["restrictedTo"]), image=detail["sha256"], paid=0)
        else:
            item.update(actual=run["code"], estimate=plan["code"])
        after = cli("scene", "runs", "slice")["runs"]
        assert (after[1:] if allow else after) == before and len(after) == len(before)+allow
        item.update(after=len(after))
        save()

    try:
        with app:
            cli("scene", "new", "--sample", "roof", "--id", "slice")
            edit(1, False)
            report["graphs"] = {}
            for mode in ("repeat", "miswire", "wrap", "joined", "panel", "retry", "allowed"):
                report["graphs"][mode] = install(mode)
                attempt(mode, 2, mode == "allowed")
            edit(2, True)
            app.restart()
            attempt("repeat", 3, True)
            attempt("joined", 3, False)
            # The historical scope also has to pass the current-revision check.
            attempt("repeat", 2, False, "scene_revoked")
            report["passed"] = True
    finally:
        report["stopped"] = app.pid is None
        save()
        print("channels", len(report["results"]), report.get("passed", False))


if __name__ == "__main__":
    target = evidence_arg(sys.argv)
    with work() as root:
        test(root, target)
