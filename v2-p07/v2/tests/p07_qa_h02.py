"""QA holdout H02, independent image and record checks. No service or network required."""
from __future__ import annotations

from pathlib import Path
import json
import re
import sys

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
from p07_qa_lab import ROOT, options, owned_paths, require, sha, wire, write
from p07_qa_holdout import load


def projected(root, rev):
    doc = load(root, f"show-r{rev}.json")
    result = load(root, f"estimate-r{rev}.json")
    plan = result["scenePlan"]
    compiled = plan["compiled"]
    shot = doc["doc"]["shots"][0]
    require(doc["doc"]["world"] == "harborWest" and doc["rev"] == plan["rev"] == rev and
            doc["digest"] == plan["digest"] and doc["id"] == plan["id"], "Wrong scene revision")
    require(not result["actions"] and compiled["ready"], "Expected a local ready scene")
    if rev in (4, 5):
        observer, invisible, outfit, subject = "observer-w", "良辰", "雾海私印", "良晨"
    else:
        observer, invisible, outfit, subject = "archive-w", "良晨", "浅米白短袖", "良辰"
    require(shot["observer"] == observer and shot["view"] == "first_person", "Observer not explicitly swapped")
    hidden = next(row for row in shot["cast"] if row["id"] == observer)
    require(not hidden["visible"] and outfit in hidden["outfit"], "Invalid observer control")
    sections = {}
    for part in ("selection", "geometry", "draw", "judge", "director"):
        material = wire(compiled[part])
        require(all(key.encode() not in material for key in (invisible, outfit, observer)), "Observer leak")
        require(subject.encode() in material, "Visible actor missing")
        sections[part] = sha(material)
    people = compiled["geometry"]["people"]
    require(len(people) == 1 and people[0]["name"] == subject, "Wrong number or identity of subjects")
    reach = people[0]["reach"]
    if rev in (4, 5):
        require(reach["attempted"] and not reach["held"] and reach["status"] == "short" and
                reach["maxCm"] == 185.5 + 3.25 and reach["gapCm"] == 191.5 - (185.5 + 3.25),
                "Confused reaching with holding")
    else:
        require(reach["attempted"] and not reach["held"] and reach["status"] == "unknown" and
                reach["gapCm"] is None, "Assumed missing dimensions")
    require(("第七格" in compiled["judge"]) == (rev == 5), "Hard requirement visibility")
    props = compiled["geometry"]["props"]
    require(len(props) == (0 if rev == 7 else 2) and all(p["location"] == "shelf" and p["holder"] is None
            and p["cover"].lower() == "#3366aa" and not p["held"] for p in props), "Wrong folder relation")
    return dict(revision=rev, digest=doc["digest"], observer=observer, actor=subject, maxReach=reach,
                props=[dict(id=p["id"], centre=p["centrePx"]) for p in props],
                compiledSections=sections, hiddenObserverDataAbsent=True, requireSpecificShelf=(rev == 5))


def pixel_control(root, digest, props):
    path = root / "work" / "objects" / digest[:2] / (digest + ".png")
    owned_paths(path)
    require(sha(path.read_bytes()) == digest, "PNG does not match author record")
    with Image.open(path) as image:
        require(image.format == "PNG" and image.size == (1200, 800), "Wrong test asset")
        rgb = image.convert("RGB")
        boxes = []
        for prop in props:
            x, y = map(round, prop["centre"])
            window = rgb.crop((x-14, y-22, x+14, y+22))
            samples = window.get_flattened_data()
            exact = sum(c == (51, 102, 170) for c in samples)
            # Allow for the independently verified local finishing tint; reject grey shelf textures.
            blue = sum(r < 105 and b-g >= 32 and b-r >= 72 for (r,g,b) in samples)
            boxes.append(dict(id=prop["id"], centre=[x,y], pixels=28*44, exact=exact, blue=blue))
    return dict(sha256=digest, boxes=boxes)


def inspect(root, proof):
    def history(label):
        return load(proof, "history-" + label + ".json")["items"]
    core = [projected(root, rev) for rev in (4, 5, 6, 7)]
    require(not history("refused") and not history("blocked"), "Invalid first person created a run")
    before = history("control")
    require(len(before) == 5, "Unexpected number of test orders")
    status = []
    for i, label in enumerate(("first", "rechecked", "unknown", "swapped")):
        interim = history(label)
        require(len(interim) == i + 1 and interim[:i] == before[:i], "An older original, ballot or trace changed")
        # The first guided walk recorded the new review while its worker was still running.
        # Check all previously terminal records exactly and match its immutable ID until the next poll.
        require(interim[i] == before[i] or
                (interim[i]["state"] == "running" and interim[i]["id"] == before[i]["id"] and
                 interim[i]["parent"] == before[i]["parent"]), "Unexpected new record mutation")
        status.append([label, interim[i]["state"], before[i]["state"]])
    for run in before:
        require(not run["actions"] and all(x == y for x, y in run["rawImages"].items()), "Invalid raw images")
    general, rereview, hard, swapped, off = before
    require(general["state"] == swapped["state"] == off["state"] == "delivered" and
            hard["state"] == "rejected" and not hard["sha256"], "Positive or negative gate failed")
    require(len(general["rawImages"]) == 2 and set(general["rawImages"]) < set(hard["rawImages"]),
            "The original was not reused for the controlled test")
    require(len(hard["ballots"]) == 3 and hard["counts"] ==
            {"draws":5, "directors":1, "judges":9, "aggregations":3}, "Review route incomplete")
    require(rereview["mode"] == "review" and rereview["parent"] == general["id"] and
            rereview["counts"] == {"draws":0, "judges":3, "aggregations":1} and
            set(rereview["rawImages"]) == {general["sha256"]} and
            not set(rereview["ballots"]).intersection(general["ballots"]), "Incorrect rereview")
    require(history("after-vote") == before, "Anonymous votes changed a previous original run")
    # Independent source snapshots verify that only the two visibility switches changed.
    previous = load(root, "show-r6.json")["doc"]
    later = load(root, "show-r7.json")["doc"]
    for prop in previous["shots"][0]["props"]:
        require(prop["visible"], "Wrong visibility control")
        prop["visible"] = False
    require(previous == later, "Other source properties changed")
    checks = {}
    for label, run, geometry in (("ordinary",general,core[0]),("swapped",swapped,core[2]),("hidden",off,core[2])):
        origin = next(key for key in run["rawImages"] if key != run["sha256"])
        checks[label] = dict(draft=pixel_control(root, origin, geometry["props"]),
                             finish=pixel_control(root, run["sha256"], geometry["props"]))
    visible = all(row["blue"] >= 50 for key in ("ordinary","swapped")
                  for layer in checks[key].values() for row in layer["boxes"])
    clear = all(row["blue"] < 10 for layer in checks["hidden"].values() for row in layer["boxes"])
    require(clear, "Unexpected colored area at the absent-object control locations")
    original = load(root, "show-r3.json")
    copy = load(root, "show-r1.json")
    require(original["id"] == "terrace" and original["doc"]["people"][1]["height"] == 166.75 and
            original["id"] != copy["id"] and copy["doc"]["people"][1]["height"] == 166.25,
            "Editor conflict lost one version")
    return dict(scope="independent offline checks of local compiled records, ballots and PNG rectangles",
                subjects=core, refusedOrderCount=0, sharedOriginal=general["sha256"],
                protectedHistorySha=sha(wire(before)), noDrawRereview=True, polls=status,
                general=general["state"], mandatoryUnknown=hard["state"], hiddenPropControls=checks,
                propColourVisible=visible, negativeControl=clear,
                concurrentEdit={"original":166.75,"copy":166.25},
                simulatedJudgmentsOnly=True, humanEvaluation=False)


def main():
    parser = options()
    args = parser.parse_args()
    require(re.fullmatch(r"[0-9]{8}T[0-9]{6}Z-atelier-v2-p07-[0-9a-f]{8}", args.run) and
            re.fullmatch("[a-zA-Z0-9_-]{1,36}", args.tag), "Unexpected evidence name")
    root = ROOT / ".local" / args.run / "qa" / args.tag
    proof = ROOT / "runs" / args.run / "qa" / args.tag
    for path in root, proof:
        owned_paths(path)
    result = inspect(root, proof)
    write(proof / "H02.json", result)
    print(json.dumps(dict(ok=result["propColourVisible"], independentComparison="general versus specific",
                          propColourVisible=result["propColourVisible"], sha=sha(wire(result)))))
    if not result["propColourVisible"]:
        raise SystemExit(2)


if __name__ == "__main__":
    main()

