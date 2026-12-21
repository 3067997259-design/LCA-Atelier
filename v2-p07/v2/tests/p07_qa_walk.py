"""Interactive author verification over a fresh D: synthetic test library.

Only the visible UI, the documented Start/Stop-Atelier and author CLI are used.
The operator can submit one numbered checklist at a time from this run's scratch
directory. Rechecking a recorded walk uses the same user-facing actions.
"""
from __future__ import annotations

from pathlib import Path
import json
import os
import re
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from p07_qa_browser import Workbench, SHAPES, clean
from p07_qa_lab import Lab, PRODUCT, options, owned_paths, require, sha, utc, wire, write

UI = {"size", "key", "text", "clickat", "drag", "scroll", "prompt", "wait", "must", "never",
      "hidden", "click", "fill", "type", "choose", "option", "hover", "visible", "inside",
      "value", "ready", "disabled"}
KEYS = {"Tab", "Shift+Tab", "Escape", "Enter", "Space", "ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight",
        "Home", "End", "Backspace", "PageDown", "PageUp", "Control+a", "Control+s", "Control+z", "Control+y"}

# Fixed, synthetic action sequences shared with the offline replay card.
# Ignore Windows checkout newline conversion when comparing their contents.
FIXED = {
    "h01": "9dc03a1b51c9ef2f5568fb09311e8fb0a5785398ca9e8916bb574cfd541d6eef",
    "h02": "2bc44e5c5fe0dce2da6953f61c839c18aee8b8368194162f1cead151150aadd0",
}


def validate_step(step):
    require(isinstance(step, list) and step and step[0] in UI | {
        "screen", "restart", "finish", "scene-list", "scene-create", "scene-edit", "scene-diff",
        "scene-estimate", "scene-run", "scene-read", "ledger", "observe", "project-height"},
        "Unrecognized checklist operation")
    require(len(wire(step)) < 1400 and not any(t in wire(step).lower() for t in (
        b"http:", b"https:", b"file:", b"javascript:", b"script>", b"data:", b'"css"', b"@echo ")),
        "Only the visible app tools and text are supported")
    if step[0] == "key":
        require(step[1] in KEYS, "Unexpected shortcut")


def compact_history(lab, label):
    require(re.fullmatch("[a-z0-9-]{1,36}", label), "History tag")
    current = lab.owner("run", "list")
    details = []
    for item in reversed(current["runs"]):
        if item["mode"] == "check":
            continue
        row = lab.owner("run", "show", item["id"])
        trace = row.get("trace", [])
        images = set()
        votes = []

        def inspect(data):
            if isinstance(data, list):
                for x in data:
                    inspect(x)
            if isinstance(data, dict):
                if re.fullmatch("[a-f0-9]{64}", str(data.get("sha256"))) and "width" in data:
                    images.add(data["sha256"])
                if data.get("kind") == "ballots" or ("seats" in data and "batch" in data):
                    votes.append(sha(wire(data)))
                for value in data.values():
                    inspect(value)
        inspect(trace)
        disk = {}
        for digest in images:
            f = lab.home / "objects" / digest[:2] / (digest + ".png")
            owned_paths(f)
            disk[digest] = sha(f.read_bytes()) if f.is_file() else None
        record = {k: row.get(k) for k in ("id", "job", "flow", "rev", "parent", "state", "counts", "mode",
                                             "width", "height", "sha256", "code", "canReview")}
        record.update(traceSha=sha(wire(trace)), rawImages=disk, ballots=sorted(set(votes)),
                      actions=len(row.get("actions", [])), requestSha=sha(wire(row.get("request"))),
                      completed=[step.get("type") for step in trace if step.get("status") == "completed"])
        require(not record["actions"], "A local scene produced provider actions")
        details.append(record)
    write(lab.proof / ("history-" + label + ".json"), {"total": current["total"], "items": details})
    lab.log("history", label=label, total=current["total"], visible=len(details))


def fixed_cli(app, command, pieces):
    lab = app.lab
    if command == "scene-read":
        title, rev, shot = pieces
        require(type(rev) is int and rev > 0 and re.fullmatch("[a-zA-Z][a-zA-Z0-9_-]{0,45}", shot),
                "Invalid scene read")
        available = lab.owner("scene", "list")
        chosen = [x for x in available["scenes"] if x.get("title") == title]
        require(len(chosen) == 1 and chosen[0]["rev"] >= rev, "Missing or ambiguous project")
        project = chosen[0]["id"]
        require(re.fullmatch("[a-zA-Z][a-zA-Z0-9_-]{0,45}", project), "Invalid project id")
        for subcommand in ("show", "estimate"):
            args = ["scene", subcommand, project, "--rev", str(rev)]
            if subcommand == "estimate":
                args.extend(["--shot", shot, "--flow", "shot_card"])
            result = lab.child("atelier.cmd", [*args, "--json"], cmd=True)
            require(result["ok"] and not result.get("actions"), "Only local scene reads are supported")
            label = f"{subcommand}-r{rev}"
            write(lab.root / (label + ".json"), result)
            lab.log("cli", op=command, label=label, command=args, ok=True,
                    cliResultSha=sha(wire(result)), ms=lab.last["ms"], exit=lab.last["exit"])
        app.actions.append([command, *pieces])
        return
    cases = {
        "scene-list": ["list"],
        "scene-create": ["new", "--sample", "roof", "--id", "terrace"],
        "scene-edit": ["edit", "terrace", "--expect", "1", "--set", "people.1.height=165"],
        "scene-diff": ["diff", "terrace", "--rev", "1", "--other", "2"],
        "scene-estimate": ["estimate", "terrace", "--rev", "2", "--shot", "stand", "--flow", "shot_audit",
                           "--outcome", "fallback"],
        "scene-run": ["run", "terrace", "--rev", "2", "--shot", "stand", "--flow", "shot_audit",
                      "--outcome", "fallback", "--wait", "60"]
    }
    if command == "project-height":
        project, rev, index, value = pieces
        require(re.fullmatch("[a-zA-Z][a-zA-Z0-9_-]{0,45}", project) and
                type(rev) is int and rev >= 1 and index in (0, 1) and type(value) in (int, float) and
                120 < value < 190, "Invalid project height")
        args = ["edit", project, "--expect", str(rev), "--set", f"people.{index}.height={value}"]
    else:
        args = cases[command]
    result = lab.child("atelier.cmd", ["scene", *args, "--json"], cmd=True)
    label = f"cli-{len(app.actions):03d}-{command}"
    write(lab.root / (label + ".json"), result)
    app.actions.append([command, *pieces])
    lab.log("cli", op=command, label=label, command=args, ok=result.get("ok"), keys=sorted(result),
            cliResultSha=sha(wire(result)), ms=lab.last["ms"], exit=lab.last["exit"])


class Walk:
    def __init__(self, lab, mode, size):
        self.lab, self.mode = lab, mode
        self.app = Workbench(lab, size)
        self.seq = 0
        self.errors = []
        self.steps = []
        self.operator_started = None
        self.product_seconds = 0
        self.actions = lab.proof / "walk.jsonl"
        self.inbox = lab.root / "checklist"
        self.inbox.mkdir()
        self.recipe = None
        script = PRODUCT / "CARDS.md"
        require(script.exists(), "Author card")
        self.lab.log("card", sha256=sha(script.read_bytes()), card="CARDS.md",
                     isolation="Start-Atelier.cmd --no-browser plus empty test home, local flows only",
                     operator="agent not involved in page implementation")

    def replay(self, tag):
        require(re.fullmatch("[a-zA-Z0-9_-]{1,36}", tag), "Walk tag")
        if tag in FIXED:
            recipe = PRODUCT / "tests" / "p07_qa_recipes" / f"{tag}.jsonl"
        else:
            recipe = self.lab.proof.parent / tag / "walk.jsonl"
        owned_paths(recipe)
        require(recipe.is_file() and recipe.stat().st_size < 1_000_000, "Unknown or oversized recipe")
        rows = recipe.read_bytes().splitlines()
        digest = sha(b"\n".join(rows) + b"\n")
        if tag in FIXED:
            require(digest == FIXED[tag], "Packaged QA recipe changed")
        self.recipe = [json.loads(row) for row in rows]
        require(0 < len(self.recipe) <= 180, "Walk recipe too long")
        self.lab.log("recipe", name=tag, packaged=tag in FIXED, batches=len(rows), sha256=digest)

    def next_step(self):
        self.seq += 1
        require(self.seq <= 180, "Too many checklists")
        if self.recipe:
            return self.recipe[self.seq - 1]["steps"]
        inbox = self.inbox / f"{self.seq:03d}.json"
        owned_paths(inbox)
        end = time.monotonic() + 270
        while time.monotonic() < end:
            if inbox.is_file():
                owned_paths(inbox)
                require(inbox.stat().st_size <= 30000, "Checklist too long")
                try:
                    steps = json.loads(inbox.read_text(encoding="utf-8-sig"))
                    require(1 <= len(steps) <= 36, "Invalid checklist")
                    return steps
                except json.JSONDecodeError:
                    pass
            self.app.p.wait_for_timeout(240)
        raise TimeoutError("No checklist, stopping dedicated service")

    def note(self, status, steps, detail=None):
        record = dict(batch=self.seq, steps=steps, status=status)
        if detail is not None:
            record["error"] = detail
        with self.actions.open("ab") as stream:
            stream.write(wire(record) + b"\n")

    def session(self):
        app = self.app
        while True:
            if self.operator_started is None:
                self.operator_started = time.monotonic()
            steps = self.next_step()
            started = time.monotonic()
            passed, exit_ = [], None
            name = f"step-{self.seq:03d}"
            try:
                for step in steps:
                    validate_step(step)
                    op, *pieces = step
                    if op == "screen":
                        app.screen(*pieces)
                    elif op in UI:
                        app.ui(*step)
                    elif op == "ledger":
                        compact_history(self.lab, *pieces)
                    elif op == "observe":
                        pass
                    elif op in ("restart", "finish"):
                        require(step is steps[-1], "End the checklist here")
                        exit_ = op
                    else:
                        fixed_cli(app, op, pieces)
                    passed.append(step)
                self.note("ok", passed)
            except Exception as err:
                detail = clean(err)[:550]
                self.errors.append(dict(batch=self.seq, detail=detail))
                self.lab.log("blocked", batch=self.seq, operation=steps[len(passed)], detail=detail)
                self.note("blocked", passed, detail)
                if self.recipe:
                    raise
            self.product_seconds += time.monotonic() - started
            self.steps.extend(passed)
            if not self.recipe:
                app.view(name)
            self.lab.log("checklist", batch=self.seq, ok=len(passed) == len(steps), count=len(passed),
                         operator_s=round(time.monotonic() - self.operator_started, 3))
            if exit_:
                return exit_

    def run(self):
        lab, app = self.lab, self.app
        while True:
            with app.session():
                if not self.recipe:
                    app.view(f"initial-{app.count}")
                done = self.session()
            lab.stop()
            if done == "finish":
                break
        output = dict(agent="independent UI operator", mode=self.mode, profiles=app.count, steps=len(self.steps),
                      clicks=sum(s[0].startswith("click") for s in self.steps), errors=self.errors,
                      dialog_count=len(app.prompts), page_errors=app.errors, blocked_destinations=len(app.denied),
                      author=False, help="Cards and on-screen controls. Launcher isolation agreed with operator.",
                      wall_s=round(time.monotonic() - lab.start, 2), input_and_checks_s=round(self.product_seconds, 2))
        write(lab.proof / "walk.json", output)
        return output


def main():
    parser = options()
    parser.add_argument("--size", choices=SHAPES, default="laptop")
    parser.add_argument("--replay", help="Use packaged h01 or h02, or replay a walkthrough tag from the same run")
    args = parser.parse_args()
    lab = Lab(args)
    try:
        lab.preflight()
        walk = Walk(lab, "replay" if args.replay else "guided", args.size)
        if args.replay:
            walk.replay(args.replay)
        result = walk.run()
    finally:
        lab.finish()
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()

