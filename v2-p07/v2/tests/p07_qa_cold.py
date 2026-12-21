"""G2. Repeat H01 and exchange edits on that same scene between CLI and GUI.

Requires a new synthetic QA home, local developer Playwright, and no network.
Every reopen uses a new service process, launch entry and browser profile.
"""
from __future__ import annotations

import json
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from p07_qa_lab import Lab, options, require, sha, wire, write
from p07_qa_holdout import geometry, history, load
from p07_qa_walk import Walk, compact_history, fixed_cli


def fields(row):
    return [person["height"] for person in row["doc"]["people"]]


def check_cli(app, project, revision, heights):
    lab = app.lab
    fixed_cli(app, "scene-read", ["云台雨棚", revision, "frame-1"])
    row = load(lab.root, f"show-r{revision}.json")
    compiled = load(lab.root, f"estimate-r{revision}.json")["scenePlan"]
    require(row["rev"] == compiled["rev"] == revision and row["id"] == project and
            row["digest"] == compiled["digest"] and fields(row) == heights, "Unexpected edit")
    require([p["heightCm"] for p in compiled["compiled"]["geometry"]["people"]] == heights,
            "Preview uses the wrong height")
    return {"revision": revision, "digest": row["digest"], "heightCm": heights}


def show_people(app, rev, values):
    app.sequence([
        ["click", ["role", "button", "场景"]],
        ["wait", 610],
        ["click", ["role", "button", "云台雨棚", True]],
        ["wait", 610],
        ["visible", ["role", "button", f"r{rev}"]],
        ["click", ["role", "button", "人物"]],
        ["wait", 670],
    ])
    for index, number in enumerate(values):
        app.ui("value", ["nth", ["role", "spinbutton", "标称身高"], index], str(number))


def exchange(walk):
    lab, app = walk.lab, walk.app
    original = load(lab.root, "show-r6.json")
    project = original["id"]
    previous = load(lab.proof, "history-rereview.json")["items"]
    edits = [{"revision": 6, "digest": original["digest"], "heightCm": fields(original)}]
    require(fields(original) == [167.75, 152.5], "H01 scene is inconsistent")
    app.size = "wide"
    with app.session():
        before = lab.render("--capabilities")["capabilities"]["target"]
        # Read what was saved through the GUI. Edit the same project in the author CLI.
        fixed_cli(app, "project-height", [project, 6, 1, 154.75])
        edits.append(check_cli(app, project, 7, [167.75, 154.75]))
        show_people(app, 7, [167.75, 154.75])
        app.screen("43-cli-to-gui")
        app.sequence([
            ["type", ["nth", ["role", "spinbutton", "标称身高"], 0], "168.25"],
            ["wait", 620],
            ["click", ["role", "button", "差异"]],
            ["wait", 600],
            ["screen", "44-gui-diff"],
            ["click", ["role", "button", "关闭"]],
            ["click", ["role", "button", "保存修订"]],
            ["visible", ["role", "button", "r8"]],
            ["wait", 520],
        ])
        edits.append(check_cli(app, project, 8, [168.25, 154.75]))
    lab.stop()
    with app.session():
        after = lab.render("--capabilities")["capabilities"]["target"]
        require(before == after, "Changed public target")
        show_people(app, 8, [168.25, 154.75])
        app.screen("45-gui-after-reopen")
        for item in edits:
            back = lab.owner("scene", "show", project, "--rev", str(item["revision"]))
            require(back["ok"] and back["rev"] == item["revision"] and item["digest"] == back["digest"]
                    and fields(back) == item["heightCm"], "Revision modified after restart")
        compact_history(lab, "g2")
        current = load(lab.proof, "history-g2.json")["items"]
        require(previous == current, "Editing revisions changed past work")
    lab.stop()
    return dict(project=project, revisions=edits, stableTarget=True, targetSha=sha(wire(before)),
                originalHistorySha=sha(wire(previous)), finalHistorySha=sha(wire(current)))


def main():
    lab = Lab(options().parse_args())
    try:
        lab.preflight()
        require(not lab.home.exists(), "Cold check requires an empty workspace")
        walk = Walk(lab, "replay", "laptop")
        walk.replay("h01")
        initial = walk.run()
        require(not initial["errors"] and initial["profiles"] == 2 and not initial["page_errors"],
                "Initial guided replay incomplete")
        holdout = dict(geometry=geometry(lab.root), history=history(lab.proof),
                       owner="Independent agent", scope="Orthographic numbers, history and original bytes")
        write(lab.proof / "H01.json", holdout)
        extra = exchange(walk)
        started = [(i["service"], i["created"]) for i in lab.history if i["event"] == "started"]
        stopped = [(i["service"], i["created"]) for i in lab.history
                   if i["event"] == "stopped" and i["processExited"] and i["portReleased"]]
        require(len(set(started)) == walk.app.count == 4 and stopped == started, "Unverified cold restart")
    finally:
        lab.finish()
    result = dict(ok=True, elapsedSeconds=round(time.monotonic() - lab.start, 3),
                  productSha=sha(wire(lab.product_files)), entry="Start-Atelier.cmd --no-browser --json",
                  cli="atelier.cmd scene", profiles=walk.app.count, serviceStarts=started, serviceExits=stopped,
                  synthetic=True, firstTwoProfiles=initial, H01Sha=sha(wire(holdout)), exchange=extra,
                  operator="Independent agent replaying the recorded H01 walk and editing via CLI and GUI",
                  invalidRail="GUI refused -12.5 cm. Corrected to 114.5 cm and saved; see 20-negative-save.png",
                  humanAcceptance=False, externalActions=0)
    write(lab.proof / "G2.json", result)
    print(json.dumps(dict(ok=True, elapsed=result["elapsedSeconds"], profiles=result["profiles"],
                          productSha=result["productSha"], reportSha=sha(wire(result)))))


if __name__ == "__main__":
    main()
