"""S01–S06 structured controls and deliberate counterexamples, without a draw or a provider.

Some alternative scenes are internally possible. An independent task-specific predicate must
notice the mismatch even when the general-purpose workbench correctly accepts the new scene.
"""
from __future__ import annotations

import argparse
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from atelier2.scenelab import compile_scene, sample


def fingerprint(value):
    return sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False,
                             separators=(",", ":")).encode()).hexdigest()


def save(file, value):
    file.write_text(json.dumps(value, ensure_ascii=False, allow_nan=False, indent=2)+"\n", encoding="utf-8")


def require(value, note):
    if not value:
        raise AssertionError(note)


def examples():
    # Fixed statements are independent of the compiler and of the normal positive fixture values.
    def scale(geometry):
        return dict(heights=[p["nominalCm"] for p in geometry["people"]],
                    topCm=geometry["rail"]["topCm"], above=[p["aboveRailCm"] for p in geometry["people"]])

    base = sample("roof")
    alternative = deepcopy(base)
    alternative["place"]["railBase"] = "curb"
    yield ("S01", "stand", base, alternative, "change railBase from floor to curb with rail still 110",
           lambda c: scale(c["geometry"]), dict(heights=[161,155], topCm=110, above=[51,45]), None)

    base = sample("library")
    alternative = deepcopy(base)
    alternative["shots"][0]["cast"][1]["unassisted"] = True
    alternative["shots"][0]["props"][0].update(holder="qingxi", location="hand")
    def reach(c):
        g = c["geometry"]
        r = g["people"][0]["reach"]
        return dict(attempt=r["attempted"], held=r["held"], gap=r["gapCm"],
                    people=[a["id"] for a in c["selection"] if a["kind"] == "person"])
    yield ("S02", "reach", base, alternative, "claim unassisted possession during a short reach", reach,
           dict(attempt=True, held=False, gap=5, people=["qingxi"]), "reach_conflict")

    base = sample("library")
    alternative = deepcopy(base)
    alternative["shots"][2]["props"][0]["holder"] = "taozi"
    alternative["shots"][2]["facts"] = [dict(id="holder-source", subject="copy-a", property="held_by",
                                                value="qingxi", status="confirmed", use="visible")]
    def holder(c):
        item = c["geometry"]["props"][0]
        return dict(id=item["id"], holder=item["holder"], location=item["location"],
                    visible=[p["id"] for p in c["selection"] if p["kind"] == "person"])
    yield ("S03", "offer", base, alternative, "assign the book to the receiver while the source still names the giver",
           holder, dict(id="copy-a", holder="qingxi", location="hand", visible=["taozi", "qingxi"]), "holder_conflict")

    base = sample("reverse")
    alternative = deepcopy(base)
    alternative["place"]["windowWall"] = "east"
    def orientation(c):
        wall = c["geometry"]["window"]
        return dict(wall=wall["wall"], screen=wall["screen"])
    yield ("S04", "back", base, alternative, "change the west window to the east wall instead of turning the camera",
           orientation, dict(wall="west", screen="right"), None)

    base = sample("bookmark")
    alternative = deepcopy(base)
    alternative["shots"][2]["props"][0].update(version=2, crease=True)
    alternative["shots"][2]["previous"] = "day64"
    def lookback(c):
        prop = c["geometry"]["props"][0]
        return dict(observedDay=c["asOfDay"], version=prop["version"], folded=prop["crease"])
    yield ("S05", "lookback", base, alternative, "apply the day-64 crease to the day-13 recollection",
           lookback, dict(observedDay=13, version=1, folded=False), "future_reference")

    base = sample("roof")
    alternative = deepcopy(base)
    del alternative["people"][1]["height"]
    alternative["place"]["rail"] = None
    alternative["shots"][0]["facts"].append(dict(id="disputed", subject="qingxi", property="standing_height_cm",
                                                   status="conflict", source="合成反例"))
    yield ("S06", "stand", base, alternative, "remove dimensions and add a conflicting measurement",
           lambda c:scale(c["geometry"]), dict(heights=[161,155], topCm=110, above=[51,45]), "fact_conflict")


def run(out):
    start = time.monotonic()
    source = {p.name: sha256(p.read_bytes()).hexdigest() for p in
              [Path(__file__), *sorted((ROOT/"atelier2").glob("scenelab*.py"))]}
    rows = []
    if out:
        out.mkdir(exist_ok=False)
    for name, shot, good, bad, change, inspect, expected, error in examples():
        compiled = [compile_scene(d, shot) for d in (good, bad)]
        positive, negative = map(inspect, compiled)
        require(positive == expected and compiled[0]["ready"], f"{name} wrong positive {positive}")
        require(negative != expected, f"{name} failed to distinguish counterexample")
        got = [issue["code"] for issue in compiled[1]["issues"] if issue["level"] == "error"]
        if error:
            require(error in got and not compiled[1]["ready"], f"{name} expected {error}, got {got}")
        else:
            require(not got and compiled[1]["ready"], f"{name} plausible alternative should remain editable")
        row = dict(test=name, shot=shot, version=good["format"], input=fingerprint(good), altered=fingerprint(bad),
                   mutation=change, expected=expected, observed=positive, counterexample=negative, errors=got,
                   generalCompilerReady=compiled[1]["ready"], independentPredicateRejects=True,
                   actions=0, delivered=None, authorAdoption=None)
        if name == "S06":
            partial = deepcopy(bad)
            partial["shots"][0]["facts"] = []
            c = compile_scene(partial, shot)
            issues = {i["code"] for i in c["issues"]}
            require(c["ready"] and issues >= {"height_unknown", "rail_unknown"} and
                    all(s not in c["draw"] for s in ("155 cm", "110 cm")), "missing dimensions invented")
            partial["people"][1]["height"] = 155
            partial["place"]["rail"] = 110
            require(inspect(compile_scene(partial, shot)) == expected, "failed to recover all fields")
            row["partial"] = dict(warnings=sorted(issues), noFabricatedMeasurements=True, recovered=True)
        if out:
            save(out/(name+"-ok.json"), good)
            save(out/(name+"-deliberate-error.json"), bad)
        rows.append(row)
    report = dict(status="pass", seconds=round(time.monotonic()-start, 4), source=source, cases=rows,
                  scope="Compiler and independent structured oracle only. No generated order or model score.")
    if out:
        save(out/"records.json", report)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    def network_off(event, _):
        if event in ("socket.getaddrinfo", "socket.connect", "socket.bind", "socket.sendto"):
            raise PermissionError("offline structure controls")
    sys.addaudithook(network_off)
    report = run(args.out)
    print(json.dumps(dict(status=report["status"], tests=len(report["cases"]), seconds=report["seconds"])))
