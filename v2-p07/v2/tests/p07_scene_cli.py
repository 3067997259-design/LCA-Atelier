"""Scene / CLI / SQLite cold reopen. Narratives are synthetic. No provider is configured."""
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from p07_support import App, evidence_arg, hash_value, version, work, write_json


def test(temp, out):
    report = dict(version=version(), fixture="roof", checks=[], pairs=[])
    app = App(temp, 19265)
    run = app.cli
    try:
        with app:
            scene = run("scene","new","--id","terrace","--sample","roof","--title","傍晚 · 天台")
            base = scene["doc"]
            assert scene["rev"] == 1
            assert run("scene","list","--q","傍晚")["scenes"][0]["id"] == "terrace"
            args = ["terrace","--rev",1,"--shot","stand"]
            c = run("scene","compile",*args)
            assert c["ready"] and c["geometry"]["heightDifferenceCm"] == 6
            info = run("scene","estimate",*args,"--flow","shot_audit")
            assert info["count"] == 0 and info["scenePlan"]["delivery"] == "reviewed"
            report["checks"].append("scene-compile")
            changed = run("scene","edit","terrace","--expect",1,"--set","people.1.height=165.5",
                          "--set","place.railBase=curb","--set","place.rail=70")
            assert changed["rev"] == 2
            run("scene","edit","terrace","--expect",1,"--set","people.1.height=144",error="conflict")
            assert run("scene","show","terrace","--rev",1)["doc"] == base
            diff = run("scene","diff","terrace","--rev",1,"--other",2)
            report["checks"].append("optimistic-conflict")
            report.update(diff=diff["changes"],affected=diff["affected"])
            d2 = changed["doc"]
            assert d2["people"][1]["height"] == 165.5 and d2["place"]["railBase"] == "curb"
            for rev, unit in enumerate(("mm","cm","m","mm","cm"), 2):
                d = run("scene","edit","terrace","--expect",rev,"--unit",unit)
                assert d["rev"] == rev+1 and d["doc"]["unit"] == unit
                value = run("scene","compile","terrace","--rev",rev+1,"--shot","stand")
                g = value["geometry"]
                assert g["rail"]["topCm"] == 90 and g["people"][1]["nominalCm"] == 165.5
                report["pairs"].append(dict(unit=unit, rail=g["rail"]["topCm"], height=g["people"][1]["nominalCm"]))
            path = temp/"天台 合成资料.json"
            run("scene","export","terrace","--file",path)
            run("scene","export","terrace","--file",path,error="file")
            report["checks"].append("export-no-overwrite")
            snapshot = json.loads(path.read_bytes())
            assert snapshot["people"][1]["height"] == 165.5
            old = run("scene","show","terrace")
            child = run("scene","copy","terrace","--expect",7,"--branch","evening")
            assert child["parent"]["digest"] == old["digest"]
            app.restart()
            actual = run("scene","show","terrace")
            assert old == actual
            report["checks"].append("cold-reopen")
            assert run("scene","validate","terrace")["valid"]
            for flow in ("shot_card","shot_relay","shot_audit","shot_guided"):
                plan = run("scene","estimate",*args,"--flow",flow,
                           "--variant","D" if flow == "shot_guided" else "C")
                assert plan["count"] == 0 and plan["scenePlan"]["rev"] == 1
            run("scene","estimate",*args,"--flow","shot_audit","--variant","D",error="guide_required")
            report["checks"].append("four-routes-and-incompatible-guide")
        with App(temp,19266) as other:
            imported = other.cli("scene","import","--file",path)
            assert imported["doc"] == snapshot
            report["imported"] = hash_value(snapshot)
            assert other.cli("scene","show",imported["id"])["doc"] == snapshot
            report["checks"].append("new-workspace")
        report["otherCalls"] = other.calls
        report["pass"] = True
    finally:
        report["calls"] = app.calls
        report["serviceStopped"] = not app.pid
        if out:
            write_json(out/"cli.json",report)
    print("CLI",report["checks"])


if __name__ == "__main__":
    out = evidence_arg(sys.argv)
    with work() as t:
        test(t, out)
