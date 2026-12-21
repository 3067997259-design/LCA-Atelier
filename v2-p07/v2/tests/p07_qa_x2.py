"""Independent X2 acceptance through the owner CLI and isolated GUI on the installed product."""

from pathlib import Path
import json
import re
import sys
import time

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
from p07_qa_lab import Lab, options, owned_paths, require, sha, wire, write


def png_file(path):
    owned_paths(path)
    data = path.read_bytes()
    require(data[:8] == b"\x89PNG\r\n\x1a\n", "Not PNG")
    i = 8
    chunks = []
    while i < len(data):
        length = int.from_bytes(data[i:i+4], "big")
        chunks.append(data[i+4:i+8].decode("ascii"))
        i += length + 12
    require(i == len(data) and chunks[-1] == "IEND" and not any(c in chunks for c in
            ("tEXt", "iTXt", "zTXt", "eXIf", "tIME")), "Anonymous image contains identifiers or trailing data")
    with Image.open(path) as image:
        image.load()
        return dict(fileSha=sha(data), pixelSha=sha(image.convert("RGB").tobytes()),
                    size=image.size, chunks=sorted(set(chunks)))


class TestDesk:
    def __init__(self, lab):
        self.lab = lab
        self.calls = []
        self.project = "sea-qa"
        self.work = "stand"
        self.routes = ("shot_card@1", "shot_relay@1", "shot_audit@1/fallback")

    def invoke(self, topic, action, *args, bad=False):
        lab = self.lab
        result = lab.child("atelier.cmd", [topic, action, *args, "--json"], cmd=True,
                           timeout=122, expected=tuple(range(1, 16)) if bad else (0,))
        mark = dict(i=len(self.calls), topic=topic, action=action,
                    resultSha=sha(wire(result)), keys=sorted(result.keys()),
                    code=result.get("code"), state=result.get("state"), exit=lab.last["exit"],
                    ms=lab.last["ms"])
        self.calls.append(mark)
        lab.log("cli", **mark)
        require(bool(result.get("ok")) != bad, (action, "Expected refusal" if bad else "Unexpected refusal"))
        return result

    def compare(self, action, *args, bad=False):
        return self.invoke("compare", action, *args, bad=bad)

    def create(self, project=None, name="roof"):
        return self.invoke("scene", "new", "--sample", name, "--id", project or self.project)

    def spec(self, routes=None, project=None, rev=1, shot=None, variant="C"):
        args = [project or self.project, "--rev", str(rev), "--shot", shot or self.work, "--variant", variant]
        for flow in routes or self.routes:
            args.extend(["--route", flow])
        return args

    def enroll(self, spec):
        plan = self.compare("plan", *spec)
        job = ["--round", plan["id"], "--approval", plan["approval"]]
        row = self.compare("new", *spec, *job)
        return plan, row, job

    def wait(self, row):
        return self.compare("show", row["id"], "--wait", "90")

    def summary(self, project=None):
        return self.compare("summary", "--project", project or self.project)

    def anonymous(self, row, label):
        files = {}
        for alias in row["aliases"]:
            require(alias in ("A", "B", "C"), "Unexpected alias")
            path = self.lab.root / (label + "-" + alias + ".png")
            self.compare("image", row["id"], "--alias", alias, "--file", str(path))
            files[alias] = png_file(path)
        return files

    def visibility(self, scene=None):
        project = scene or self.project
        return {"runs": self.invoke("run", "list"), "history": self.invoke("scene", "runs", project),
                "list": self.compare("list", "--project", project), "stats": self.summary(project)}

    def vote(self, row, choice, bad=False):
        return self.compare("vote", row["id"], "--expect", row["rev"], "--choice", choice,
                            "--source", "simulated", "--note", "QA", bad=bad)

    def basic(self):
        self.create()
        lab = self.lab
        plan, row, args = self.enroll(self.spec())
        write(lab.root / "plan.json", {k:v for k,v in plan.items() if k != "approval"})
        write(lab.root / "new.json", row)
        opened = self.wait(row)
        write(lab.root / "open.json", opened)
        hidden = self.visibility()
        write(lab.root / "hidden.json", hidden)
        files = self.anonymous(opened, "case")
        refused = self.compare("report", row["id"], bad=True)
        report = self.vote(opened, "A")
        write(lab.root / "voted.json", report)
        lookup = self.compare("report", row["id"])
        write(lab.root / "report.json", lookup)
        shown = self.visibility()
        write(lab.root / "revealed.json", shown)
        return dict(files=files, refusal=refused.get("code"), counts=len(self.calls), mode="diagnostic")

    def check_blind(self, row, planned, expected):
        require(set(row) <= {"ok", "aliases", "created", "id", "project", "rev", "revision", "shot", "size", "state"}
                and row["state"] == "open" and row["revision"] == planned["revision"] and
                row["shot"] == planned["shot"] and row["id"] == planned["id"] and
                row["size"] == len(planned["routes"]) and len(row["aliases"]) == expected, "Anonymous status")
        require(set(row["aliases"]) == set("ABC"[:expected]) and all(
            secret not in wire(row) for route in planned["routes"]
            for secret in (route["name"].encode(), route["flow"].encode(), route["seal"].encode())), "Route leaked")

    def check_vote(self, plan, row, images, choice):
        lab = self.lab
        vote = self.vote(row, choice)
        report = self.compare("report", row["id"])
        require(vote == report and report["vote"]["choice"] == choice and
                report["vote"]["source"] == "simulated" and report["state"] == "revealed" and
                report["measurement"] == "offline_synthetic" and not report["calls"] and
                report["realFee"] is None and report["frozen"] == plan["frozen"], "Reveal disagrees with vote")
        require(report["vote"]["anonymous"] == {alias: data["fileSha"] for alias, data in images.items()},
                "Anonymous image mismatch")
        prior = {c["flow"]:c for c in plan["routes"]}
        require(len(report["candidates"]) == len(prior) and
                len({c["run"] for c in report["candidates"]}) == len(prior), "Wrong number of candidates")
        reconstructions = {}
        for c in report["candidates"]:
            name = c["flow"]
            require(all(c[key] == prior[name][key] for key in ("name","rev","seal","outcome")) and
                    c["calls"] == 0 and c["realFee"] is None and c["selected"] == (c["alias"] == choice),
                    "Unexpected cost or changed route")
            if c["state"] != "delivered":
                require(c["state"] == "rejected" and not c["alias"] and not c["sha256"] and
                        c["adoption"] is None, "Rejected candidate should not have an adoption record")
                continue
            require(c["adoption"]["state"] == "unrated" and not c["adoption"]["seen"] and
                    c["adoption"]["adopted"] is None, "Unrequested adoption")
            digest = c["sha256"]
            require(re.fullmatch("[a-f0-9]{64}", digest), "PNG hash")
            original = lab.home / "objects" / digest[:2] / (digest + ".png")
            owned_paths(original)
            require(sha(original.read_bytes()) == digest, "Missing source image")
            item = images[c["alias"]]
            with Image.open(original) as source:
                w,h = source.size
                require(w == 1200 and h == 800 and item["size"] == (1024,683), "Wrong aspect ratio")
                pixels = source.convert("RGB").resize(item["size"], Image.Resampling.LANCZOS)
                converted = sha(pixels.tobytes())
                require(item["pixelSha"] == converted, "Anonymous rendition has wrong pixels")
            reconstructions[c["alias"]] = dict(source=digest, resizedRGB=converted, png=item["fileSha"])
        return dict(round=row["id"], revision=row["revision"], frozen=plan["frozen"],
                    vote=report["vote"]["choice"], images=reconstructions,
                    candidates=[{k:c[k] for k in ("alias","flow","rev","selected","state","elapsedMs",
                                                        "counts","calls","run")} for c in report["candidates"]])

    def extended(self):
        lab = self.lab
        self.create()
        self.create("remote-qa")
        self.invoke("flow","new","独立合成复核","--id","qa_jury","--source","shot_audit","--expect","1")
        before = self.visibility()
        require(before["runs"]["total"] == 1 and not before["history"]["runs"], "Dirty workspace")
        invalid = {}
        first = self.spec()
        plan = self.compare("plan", *first)
        args = ["--round", plan["id"], "--approval", plan["approval"]]
        for name, spec in (("different-project",self.spec(project="remote-qa")),
                           ("different-shot",self.spec(shot="lean")),
                           ("different-input",self.spec(variant="B")),
                           ("different-route",self.spec(routes=self.routes[:2]))):
            invalid[name] = self.compare("new", *spec, *args, bad=True)["code"]
        require(self.visibility() == before and not self.summary("remote-qa")["total"],
                "Rejected previews created a task")
        inspect = self.compare("new", *first, *args)
        row = self.wait(inspect)
        self.check_blind(row, plan, 3)
        invisible = self.visibility()
        require(invisible["runs"] == before["runs"] and invisible["history"] == before["history"] and
                invisible["stats"]["unrevealed"] == 1 and invisible["stats"]["runs"] == 0 and
                len(invisible["list"]["comparisons"]) == 1, "Unrevealed results appeared in history")
        self.check_blind(invisible["list"]["comparisons"][0], plan, 3)
        invalid["blind-report"] = self.compare("report",row["id"],bad=True)["code"]
        file_hidden = lab.root / "blind.json"
        invalid["blind-export"] = self.compare("report",row["id"],"--file",file_hidden,bad=True)["code"]
        require(not file_hidden.exists(), "Blind export wrote data")
        files = self.anonymous(row,"first")
        require(len({x["pixelSha"] for x in files.values()}) == 3, "Expected three visually different outputs")
        # A separate local edit must not alter a pending choice or its proposal.
        self.invoke("scene","edit",self.project,"--expect","1","--set","people.1.height=165.25")
        lab.stop()
        lab.start_service()
        reopened = self.compare("show",row["id"])
        require(reopened == row and self.anonymous(row,"reopened") == files, "Changed after cold restart")
        invalid["stale-vote"] = self.compare("vote",row["id"],"--expect","2","--choice","A",
                                              "--source","simulated",bad=True)["code"]
        rounds = [self.check_vote(plan,row,files,"B")]
        invalid["repeat-vote"] = self.vote(row,"A",bad=True)["code"]
        require(self.compare("report",row["id"])["vote"]["choice"] == "B", "Second vote changed first")
        revealed = self.visibility()
        require(revealed["runs"]["total"] == 4 and len(revealed["history"]["runs"]) == 3 and
                all(x["rev"] == 1 for x in revealed["history"]["runs"]), "Latest scene overwrote the old version")
        # Three more orders under the revised scene. Keep the last one unanswered.
        scenarios = (
            ("reject_all",("shot_card@1","shot_relay@1"),2),
            ("abstain",("shot_audit@1/reject","qa_jury@1/reject"),0),
            (None,("shot_card@1","shot_relay@1"),2)
        )
        for i,(choice,routes,count) in enumerate(scenarios):
            p, action, args = self.enroll(self.spec(routes=routes,rev=2))
            o = self.wait(action)
            self.check_blind(o,p,count)
            if choice is None:
                pending = o
                break
            images = self.anonymous(o,f"test{i}")
            if not count:
                invalid["absent-alias"] = self.vote(o,"A",bad=True)["code"]
            rounds.append(self.check_vote(p,o,images,choice))
        foreign = self.summary("remote-qa")
        visible = self.visibility()
        summary = visible["stats"]
        results = dict(rounds=rounds, pending=pending, invalid=invalid, summary=summary,
                       otherProject=foreign, calls=len(self.calls))
        write(lab.root / "audit.json", results)
        require(visible["runs"]["total"] == 8 and len(visible["history"]["runs"]) == 7 and
                len(visible["list"]["comparisons"]) == 4 and foreign["total"] == 0, "Project isolation")
        require(all(summary[k] == n for k,n in dict(total=4,revealed=3,unrevealed=1,
                delivered=5,runs=7,viewedByAuthor=0,adopted=0,adoptionDecisions=0,
                calls=0,measurement="offline_synthetic").items()), "Summary totals")
        require(abs(summary["deliveryRate"]-5/7) < 1e-5 and summary["rounds"]["simulated"] ==
                dict(selected=1, rejectedAll=1, abstained=1, decisions=2, selectionRate=0.5),
                "Selection or delivery denominator")
        require(summary["rounds"]["author"] ==
                dict(selected=0,rejectedAll=0,abstained=0,decisions=0,selectionRate=None) and
                summary["adoptionRate"] is summary["costPerAdoptedImage"] is summary["realFee"] is None,
                "Simulated answers must not count as human decisions")
        return results

    def ui(self):
        from p07_qa_browser import Workbench
        lab = self.lab
        app = Workbench(lab,"laptop",allow_download=True)
        def click(name):
            app.ui("click", ["role","button",name])
        def visible(name):
            app.by(["role","button",name]).wait_for(state="visible",timeout=55000)
        def view(name):
            app.ui("wait",450)
            app.screen(name)
        def hide_route():
            app.ui("never","shot_audit","shot_card","shot_relay","三席受审","直出构图","导演与精修",
                   "返修通过","兜底通过","作品与记录","书架间的相遇")

        with app.session():
            click("场景")
            app.ui("click", ["role","button","天台 · 护栏与身高",True])
            visible("路线对照")
            view("01-scene")
            click("路线对照")
            visible("核对新题")
            view("02-routes")
            click("核对新题")
            visible("开始本机对照")
            app.ui("must","0 外发","直出构图","导演与精修","三席受审","兜底通过")
            view("03-preview")
            click("开始本机对照")
            app.p.get_by_text("本机对照 · 运行中",exact=True).wait_for(state="visible",timeout=25000)
            hide_route()
            view("04-pending")
            visible("记录并揭示")
            hide_route()
            view("05-unanswered")
            app.ui("must","候选 A","候选 B","候选 C","弃权并查看路线","只记为模拟练习")
            app.ui("inside",["role","button","记录并揭示"])
            click("记录并揭示")
            app.ui("wait",400)
            app.ui("must","请明确选一张")
            view("06-prompt")
            click("关闭")
            click("作品与记录")
            view("07-no-history")
            app.ui("never","直出构图 已完成","导演与精修 已完成","三席受审 已完成")
            projects = self.invoke("scene","list")["scenes"]
            require(len(projects) == 1, "Unexpected second project")
            self.project = projects[0]["id"]
            untouched = self.visibility()
            require(untouched["runs"]["total"] == 1 and not untouched["history"]["runs"] and
                    untouched["stats"]["unrevealed"] == 1, "Anonymous history disclosure")
            row = untouched["list"]["comparisons"][0]
            files = self.anonymous(row,"ui")
        lab.stop()
        app.size = "wide"
        with app.session():
            click("场景")
            app.ui("click", ["role","button","天台 · 护栏与身高 3 幕",True])
            visible("路线对照")
            click("路线对照")
            visible("等待选择")
            click("等待选择")
            visible("记录并揭示")
            hide_route()
            view("08-reopened")
            app.ui("click",["role","checkbox","只记为模拟练习"])
            app.ui("click",["role","radio","候选 B"])
            app.ui("type",["role","textbox","选择理由",True],"QA 模拟选择，作者未评")
            view("09-selection")
            app.ui("must","只记为模拟练习")
            require(app.by(["role","checkbox","只记为模拟练习"]).is_checked(),
                    "Only an explicitly simulated vote is allowed")
            click("记录并揭示")
            visible("保存本题报告")
            view("10-revealed")
            app.ui("must","模拟选择","候选 B","直出构图","导演与精修","三席受审")
            app.ui("click","项目统计和分母")
            app.ui("wait",350)
            app.ui("must","作者明确采用 0/0","采用率 无定义")
            view("11-denominators")
            with app.p.expect_download(timeout=15000) as pending:
                click("保存本题报告")
            download = pending.value
            path = lab.root / "ui-export.json"
            owned_paths(path)
            require(download.suggested_filename.endswith(".json") and not path.exists(), "Unexpected report file")
            download.save_as(str(path))
            proof = json.loads(path.read_bytes())
            report = self.compare("report",row["id"])
            stats = self.summary()
            for key, result in (("report",report),("summary",stats)):
                require({k:v for k,v in result.items() if k != "ok"} ==
                        {k:v for k,v in proof[key].items() if k != "ok"}, "GUI / CLI report mismatch")
            require(report["vote"]["source"] == "simulated" and report["vote"]["choice"] == "B" and
                    report["vote"]["anonymous"] == {a:f["fileSha"] for a,f in files.items()} and
                    stats["revealed"] == 1 and not stats["adoptionDecisions"] and not stats["calls"] and
                    stats["rounds"]["author"]["decisions"] == 0 and stats["rounds"]["simulated"]["selected"] == 1,
                    "Incorrect attribution")
            require(len(self.invoke("scene","runs",self.project)["runs"]) == 3, "Missing revealed history")
            app.ui("click",["nth",["role","button","查看原记录"],0])
            visible("打开原镜头")
            view("12-open-original")
        return dict(simulation=True,profiles=app.count,images=files,summary=stats,exportSha=sha(path.read_bytes()),
                    aliasMap={c["alias"]:c["flow"] for c in report["candidates"]},
                    steps=len(app.actions),errors=app.errors,blocked=len(app.denied))


def main():
    parser = options()
    parser.add_argument("--case", choices=("basic", "extended", "ui"), required=True)
    args = parser.parse_args()
    lab = Lab(args)
    try:
        lab.preflight()
        desk = TestDesk(lab)
        if args.case != "ui":
            lab.start_service()
        result = getattr(desk, args.case)()
        write(lab.proof / "x2.json", result)
    finally:
        lab.finish()
    print(json.dumps(dict(ok=True, mode=args.case, calls=len(desk.calls), sha=sha(wire(result)))))


if __name__ == "__main__":
    main()

