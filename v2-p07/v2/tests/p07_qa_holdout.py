"""Independent numeric and history checks against the visible operator's CLI records."""
from __future__ import annotations

from pathlib import Path
import json
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from p07_qa_lab import ROOT, options, owned_paths, require, sha, wire, write


def load(base, filename):
    path = base / filename
    owned_paths(path)
    return json.loads(path.read_text(encoding="utf-8-sig"))


def geometry(root):
    scenes = []
    for i, elevation in enumerate((103.25, 114.5, 103.25)):
        revision = 4 + i
        source = load(root, f"show-r{revision}.json")
        result = load(root, f"estimate-r{revision}.json")
        plan = result["scenePlan"]
        compiled = plan["compiled"]
        geo = compiled["geometry"]
        place = source["doc"]["place"]
        height = (167.75, 152.5)
        ids = ("wei-one", "wei-two")
        require(source["ok"] and result["ok"] and not result["actions"], "Unexpected cost")
        require(source["rev"] == plan["rev"] == revision and source["id"] == plan["id"] and
                source["digest"] == plan["digest"], "Wrong revision")
        require(place["name"] == "云台雨棚" and place["revision"] == revision - 1 and
                place["rail"] == geo["rail"]["topCm"] == elevation, "Wrong place")
        require(geo["nominalDifferenceCm"] == geo["heightDifferenceCm"] == height[0] - height[1],
                "Unexpected same-plane height difference")
        require(geo["mode"] == "ortho" and geo["camera"]["verticalSpanCm"] == 260 and
                geo["height"] == 800 and geo["width"] == 1200, "Incorrect preconditions")
        # Independent, same-plane upright orthographic projection. Absolute elevation of lens = 98 cm.
        def y(level):
            return 400 + (98 - level) * 800 / 260
        errors = [abs(geo["rail"]["topPx"] - y(elevation))]
        rows = []
        for j, person in enumerate(geo["people"]):
            require(person["heightCm"] == height[j] and person["id"] == ids[j] and
                    person["name"] == ("苇影", "苇 影")[j], "Wrong entity or height")
            require(person["aboveRailCm"] == height[j] - elevation and
                    abs(person["railRatio"] - elevation / height[j]) < 1e-12, "Above rail or fraction")
            errors += [abs(person["headPx"][1] - y(height[j])), abs(person["footPx"][1] - y(0))]
            rows.append({k: person[k] for k in ("id", "name", "heightCm", "aboveRailCm", "railRatio",
                                               "headPx", "footPx")})
        require(len(rows) == 2 and max(errors) < 1e-8, "Orthographic mapping failed")
        scenes.append(dict(id=source["id"], revision=revision, placeRevision=place["revision"],
                           digest=source["digest"], rail=geo["rail"], people=rows,
                           gapCm=height[0] - height[1], maxAnalyticalPxError=max(errors),
                           geometrySha=sha(wire(geo))))
    require(scenes[0]["geometrySha"] == scenes[2]["geometrySha"] != scenes[1]["geometrySha"],
            "Disabled or lossy reverse edit")
    for j in (0, 1):
        for field in ("headPx", "footPx"):
            require(scenes[0]["people"][j][field] == scenes[1]["people"][j][field], "Moved subject")
    return scenes


def history(proof):
    series = [load(proof, f"history-{label}.json")["items"]
              for label in ("baseline", "after", "cold", "rereview")]
    original, after, cold, final = series
    require(list(map(len, series)) == [2, 4, 4, 5], "Unexpected runs")
    require(original == after[:2] and after == cold == final[:4], "Original runs changed")
    direct, audit, vote, count, restarted = final
    require(direct["counts"] == {"draws": 1, "aggregations": 0, "judges": 0} and
            direct["state"] == audit["state"] == "delivered" and audit["counts"] ==
            {"draws": 5, "directors": 1, "judges": 9, "aggregations": 3}, "Source order")
    require(len(audit["rawImages"]) == 5 and len(audit["ballots"]) == 3, "Missing originals")
    for item in final:
        require(not item["actions"] and item["rawImages"] and
                all(a == b for a, b in item["rawImages"].items()), "Image changed or any provider action")
    for child in final[2:]:
        judges = 0 if child is count else 3
        require(not child["sha256"] and child["state"] == "rejected" and
                child["parent"] == audit["id"] and child["counts"] ==
                {"draws": 0, "judges": judges, "aggregations": 1}, "Incorrect review or recount")
        require(len(child["ballots"]) == len(child["rawImages"]) == 1 and
                set(child["rawImages"]).issubset(audit["rawImages"]), "Missing reference")
        require((child["ballots"][0] in audit["ballots"]) == (child is count), "Ballot reuse")
    require(vote["rawImages"] == count["rawImages"] != restarted["rawImages"] and
            next(iter(count["rawImages"])) == audit["sha256"], "Incorrect gate selection")
    return dict(series=[sha(wire(s)) for s in series], sourceTrace=audit["traceSha"],
                originals=list(audit["rawImages"]), originalBallots=audit["ballots"],
                newDecisions=[{k: row[k] for k in ("id", "parent", "counts", "state", "mode", "ballots")}
                              for row in final[2:]])


def main():
    parser = options()
    args = parser.parse_args()
    require(re.fullmatch(r"[0-9]{8}T[0-9]{6}Z-atelier-v2-p07-[0-9a-f]{8}", args.run) and
            re.fullmatch("[a-zA-Z0-9_-]{1,36}", args.tag), "Unexpected evidence name")
    root = ROOT / ".local" / args.run / "qa" / args.tag
    proof = ROOT / "runs" / args.run / "qa" / args.tag
    for path in root, proof:
        owned_paths(path)
    result = dict(geometry=geometry(root), history=history(proof), owner="independent QA, not human",
                  scope="CLI compiled dimensions and raw PNG hashes, not pixel segmentation or artistic approval")
    write(proof / "H01.json", result)
    print(json.dumps({"ok": True, "sha": sha(wire(result))}))


if __name__ == "__main__":
    main()

