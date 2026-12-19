"""Drive only atelier.cmd and Render.cmd in an explicitly isolated acceptance workspace.

Default mode creates new drafts and previews only. --publish also tests activation,
public delivery and rollback. Both modes require ATELIER_V2_HOME and a new folder.
"""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import time

V2 = Path(__file__).resolve().parents[1]


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def save(folder, name, data):
    (folder / name).write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


class Session:
    def __init__(self, home, folder, publish):
        self.folder = folder
        self.env = {k: os.environ[k] for k in ("SystemRoot", "WINDIR", "COMSPEC", "PATHEXT", "TEMP", "TMP")
                    if k in os.environ}
        self.env["ATELIER_V2_HOME"] = str(home)
        self.suffix = secrets.token_hex(4)
        self.publish = publish
        self.calls = []
        self.report = {"ok": False, "publish": publish, "tag": self.suffix, "calls": self.calls}
        self.original = None
        self.current = None
        self.release_no = 0
        self.subject = "从桃子的视角看晴汐在图书馆书架间踮脚取书 " + self.suffix

    def invoke(self, *tokens, reject=None, client=False):
        executable = V2 / ("Render.cmd" if client else "atelier.cmd")
        arguments = [str(t) for t in tokens] + ["--json"]
        command = [str(executable), *arguments]
        redacted = [executable.name, *arguments]
        if "--approval" in redacted:
            redacted[redacted.index("--approval") + 1] = "<plan>"
        entry = {"command": redacted}
        self.calls.append(entry)
        started = time.monotonic()
        p = subprocess.run(command, cwd=self.folder, env=self.env, capture_output=True,
                           creationflags=subprocess.CREATE_NO_WINDOW, timeout=165)
        entry["ms"] = round(1000 * (time.monotonic() - started))
        entry["exit"] = p.returncode
        require(not p.stderr and len(p.stdout.splitlines()) == 1, "预期仅一行 JSON 输出")
        response = json.loads(p.stdout)
        for key in ("ok", "id", "rev", "epoch", "active", "release", "mode", "state",
                    "status", "code", "error", "width", "height", "sha256", "file_sha256"):
            if key in response:
                entry[key] = response[key]
        if reject is not None:
            require(p.returncode != 0 and response.get("ok") is False
                    and response.get("status") == reject and response.get("code"),
                    f"预期拒绝并返回 {reject}")
        else:
            require(not p.returncode and response.get("ok") is True, "命令未成功")
        return response

    def run(self, label, *args):
        result = self.invoke("run", *args, "--wait", 90)
        require(result["state"] == "delivered", "试跑应交付图片")
        details = self.invoke("run", "show", result["id"])
        require(details["state"] == "delivered" and details["sha256"] == result["sha256"], "查单不一致")
        save(self.folder, label + ".run.json", details)
        return details

    def switch(self, draft):
        plan = self.invoke("flow", "plan", draft.id, "--expect", draft.rev)
        require(plan["epoch"] == self.current["epoch"] and plan["active"] == self.current["active"],
                "预演不应改变发布版")
        if not self.publish:
            return None
        args = ("release", "publish", draft.id, "--expect", draft.rev, "--epoch", plan["epoch"])
        self.invoke(*args, "--approval", "0"*64, reject=409)
        result = self.invoke(*args, "--approval", plan["approval"])
        self.current = result
        self.release_no += 1
        require(result["epoch"] > plan["epoch"] and result["active"] != plan["active"], "发布入口未切换")
        output = self.invoke(self.subject, "--out", f"route-{self.release_no}.png", client=True)
        require(output["release"] == result["active"], "独立调用疑似串版")
        require(hashlib.sha256(Path(output["path"]).read_bytes()).hexdigest() == output["sha256"], "PNG 摘要不符")
        return output

    def rollback(self, release):
        before = self.invoke("release", "list")
        require(before["active"] == self.current["active"] and before["epoch"] == self.current["epoch"],
                "发布入口已被其他使用者切换，停止回滚")
        self.current = self.invoke("release", "rollback", release, "--epoch", before["epoch"])
        require(self.current["active"] == release and self.current["epoch"] > before["epoch"], "回切失败")

    def exercise(self):
        self.original = self.current = self.invoke("release", "list")
        self.report["starting_release"] = self.original["active"]
        catalog = self.invoke("node", "list")["catalog"]
        require(len(catalog) > 8 and self.invoke("node", "describe", "Frame")["key"] == "Frame", "节点目录有误")
        self.invoke("flow", "list")
        simple(self)
        jury(self)
        recent = self.invoke("run", "list")
        second = self.invoke("run", "list", "--offset", 1)
        require(second["runs"][0]["id"] == recent["runs"][1]["id"], "运行分页错位")


class Draft:
    def __init__(self, session, prefix):
        self.session = session
        self.id = prefix + session.suffix
        self.cmd = session.invoke
        self.doc = self.cmd("flow", "new", "验收 " + self.id, "--id", self.id, "--template", "blank")
        require(self.doc["graph"] == {"nodes": [], "edges": []}, "应从空图开始")

    @property
    def rev(self):
        return self.doc["rev"]

    def write(self, group, action, *args):
        result = self.cmd(group, action, self.id, *args, "--expect", self.rev)
        require(result["id"] == self.id and result["rev"] > self.rev, "草稿没有生成新修订")
        self.doc = result

    def add(self, name, kind, *params):
        attrs = [a for pair in params for a in ("--param", pair)]
        self.write("node", "add", kind, "--id", name, "--x", 258 * len(self.doc["graph"]["nodes"]),
                   "--y", 42, *attrs)

    def wire(self, name, source, target):
        self.write("edge", "connect", source, target, "--id", name)

    def check_graph(self, label):
        saved = self.cmd("flow", "show", self.id)
        require(self.doc["rev"] == saved["rev"] and self.doc["graph"] == saved["graph"], "重读草稿不一致")
        self.cmd("flow", "validate", self.id, "--expect", self.rev)
        save(self.session.folder, label + ".graph.json", saved)
        return saved["graph"]


def simple(session):
    cmd = session.invoke
    f = Draft(session, "simple")
    f.add("start", "Request")
    f.add("paint", "Card", "scene=coast")
    f.add("frame", "Frame", "width=12", "color=paper")
    f.add("out", "Output")
    f.wire("a", "start.text", "paint.text")
    f.wire("b", "paint.image", "frame.image")
    f.wire("c", "frame.image", "out.image")
    base = f.check_graph("simple")
    old = f.rev
    text = "海边白浪和蓝色风筝 " + session.suffix
    first = session.run("simple", "preview", f.id, text, "--expect", old)
    require(first["request"] == text, "临时中文输入没有透传")
    args = ("node", "set", f.id, "frame", "width=33")
    cmd(*args, reject=422)
    cmd(*args, "--expect", "", reject=422)
    cmd(*args, "--expect", old-1, reject=409)
    cmd(*args, "--expect", old-1, "--expect", old, reject=422)
    cmd("node", "set", f.id, "frame", "width=65", "--expect", old, reject=422)
    cmd("node", "set", f.id, "frame", "width=20", "width=25", "--expect", old, reject=422)
    cmd("node", "add", f.id, "Template", "--param", "pattern=http://127.0.0.1:9/{text}",
        "--expect", old, reject=422)
    cmd("edge", "connect", f.id, "start.text", "out.image", "--expect", old, reject=422)
    cmd("edge", "connect", f.id, "start.missing", "out.image", "--expect", old, reject=422)
    cmd("release", "publish", f.id, "--expect", old, reject=422)
    f.check_graph("after-negatives")

    file = "中文 导出.json"
    exported = cmd("flow", "show", f.id, "--out", file)
    cmd("flow", "show", f.id, "--out", file, reject=422)
    imported = Draft(session, "imported")
    check = cmd("flow", "inspect", imported.id, "--file", file)
    require(check["file_sha256"] == exported["file_sha256"], "预审摘要不一致")
    cmd("flow", "save", imported.id, "--file", file, "--sha256", "0"*64, "--expect", imported.rev, reject=409)
    imported.write("flow", "save", "--file", file, "--sha256", check["file_sha256"])
    require(imported.check_graph("imported") == base, "导出再导入导致图变化")

    f.write("node", "move", "paint", -50, 230)
    f.write("node", "set", "frame", "width=37", "color=ink")
    cmd("flow", "save", f.id, "--file", file, "--expect", f.rev, reject=409)
    changes = cmd("flow", "diff", f.id, "--rev", old)["change"]
    require(changes["moved"] == ["paint"] and changes["changed"] == ["frame"], "草稿差异不准确")
    require(cmd("flow", "show", f.id, "--rev", old)["graph"] == base, "旧修订被覆盖")
    changed = session.run("thick", "preview", f.id, "--from", first["id"])
    require(changed["request"] == text and changed["width"] == first["width"] + 50, "旧请求换画法不符")
    f.write("flow", "replace", "frame", "--with", "bypass")
    bypass = session.run("bypass", "preview", f.id, text)
    require(bypass["width"] == first["width"] - 24, "旁路后的原图尺寸不符")
    f.write("flow", "restore", "--rev", old)
    require(f.check_graph("restored") == base, "恢复原图有差异")
    f.write("edge", "disconnect", "c")
    cmd("flow", "validate", f.id, reject=422)
    f.add("other", "Frame", "width=7")
    f.wire("d", "frame.image", "other.image")
    f.wire("e", "other.image", "out.image")
    f.check_graph("two-frames")
    double = session.run("two-frames", "preview", f.id, text)
    require(double["width"] == first["width"] + 14, "同类节点没有独立执行")
    f.write("node", "remove", "other")
    require(len(cmd("edge", "list", f.id)["edges"]) == 2, "删除节点未清理关联线")
    f.wire("c", "frame.image", "out.image")
    require(cmd("node", "list", f.id)["nodes"] == base["nodes"], "剩余节点被修改")
    f.write("flow", "rename", "另一张图 " + session.suffix)
    duplicate = cmd("flow", "new", "副本 " + session.suffix, "--source", f.id, "--expect", f.rev)
    require(duplicate["graph"] == base and duplicate["id"] != f.id, "复制草稿不符")


def jury(session):
    cmd = session.invoke
    f = Draft(session, "jury")
    f.add("start", "Request")
    f.add("refs", "References", "order=place-first", "use=both", "exact=false")
    f.add("shot", "Template", "pattern=书页间·{text}")
    f.add("paint", "Paint", "count=3", "palette=mint")
    f.add("judge", "Judge", "profile=light")
    f.add("select", "Select", "threshold=0")
    f.add("out", "Output")
    f.wire("w1", "start.text", "refs.text")
    f.wire("w2", "refs.text", "shot.text")
    f.wire("w3", "shot.text", "paint.text")
    f.wire("w4", "paint.batch", "judge.batch")
    f.wire("w5", "judge.ballots", "select.ballots")
    f.wire("w6", "select.image", "out.image")
    initial = f.check_graph("route1")
    first = session.run("jury", "preview", f.id, session.subject)
    review = session.run("review", "rereview", first["id"], "--profile", "color", "--threshold", 0)
    aggregate = session.run("aggregate", "aggregate", first["id"], "--rule", "median", "--threshold", 0)
    require(len({first["id"], review["id"], aggregate["id"]}) == 3, "历史试验必须另开")
    ticket = next(step["outputs"]["ballots"] for step in first["trace"] if step["id"] == "judge")
    require(len(ticket["batch"]["items"]) == 3 and len(ticket["panel"]) == 3, "应有三张候选和三席程序评审")
    for seat in ticket["panel"]:
        require(len(seat["rows"]) == 3 and all(v["reason"] and v["concern"] for v in seat["rows"]),
                "每张候选都应有入选和落选依据")
    for job, field, pinned, counts in (
        (review, "batch", ticket["batch"], {"draws": 0, "judges": 3, "aggregations": 1}),
        (aggregate, "ballots", ticket, {"draws": 0, "judges": 0, "aggregations": 1}),
    ):
        frozen = next(step for step in job["trace"] if step["type"].endswith(".Frozen"))
        require(frozen["outputs"][field] == pinned, "冻结输入与原件不一致")
        require(job["trace"][-1]["counts"] == counts, "历史重评或重汇总意外触发额外执行")
    rejected = cmd("run", "aggregate", first["id"], "--threshold", 100, "--wait", reject=409)
    require(rejected["code"] == "run_rejected", "全拒时不应交图")
    require(cmd("run", "show", first["id"])["sha256"] == first["sha256"], "原运行被覆盖")
    first_release = session.switch(f)
    r1 = f.rev
    f.write("flow", "replace", "refs", "shot", "paint", "--with", "Agent", "--id", "agent")
    swapped = f.check_graph("route2")
    require([n for n in initial["nodes"] if n["id"] not in ("refs", "shot", "paint")] ==
            [n for n in swapped["nodes"] if n["id"] != "agent"], "换段改变了保留节点或布局")
    require([e for e in initial["edges"] if e["id"] in ("w5", "w6")] ==
            [e for e in swapped["edges"] if e["id"] in ("w5", "w6")], "保留连线发生变化")
    agent = next(n for n in swapped["nodes"] if n["id"] == "agent")
    for key, value in (("order", "place-first"), ("pattern", "书页间·{text}"), ("palette", "mint")):
        require(agent["data"][key] == value, "替换丢失原节点参数")
    r2 = f.rev
    f.write("flow", "restore", "--rev", r1)
    require(f.check_graph("undo") == initial, "换段撤销不完整")
    f.write("flow", "restore", "--rev", r2)
    require(f.check_graph("redo") == swapped, "换段重做不完整")
    unchanged = session.run("agent", "preview", f.id, session.subject)
    require(unchanged["sha256"] == first["sha256"], "本地 Agent 未保留原参数对应的画面")
    f.write("node", "set", "agent", "palette=twilight")
    f.check_graph("route2-twilight")
    recolored = session.run("agent-twilight", "preview", f.id, session.subject)
    require(recolored["sha256"] != unchanged["sha256"], "参数修改没有反映到原图")
    second_release = session.switch(f)
    if session.publish:
        require(first_release["sha256"] == first["sha256"]
                and second_release["sha256"] == recolored["sha256"], "正式入口与预览效果不一致")
        old = cmd(session.subject, "--key", first_release["key"], "--out", "route-1-during-2.png", client=True)
        require(old["http"] == 200 and old["id"] == first_release["id"] and
                old["sha256"] == first_release["sha256"], "跨版旧键被误发为新请求")
    f.write("edge", "disconnect", "w6")
    f.add("signed", "Signature", "name=试稿", "corner=left")
    f.wire("w7", "select.image", "signed.image")
    f.wire("w8", "signed.image", "out.image")
    f.check_graph("post-sign")
    session.run("signed", "preview", f.id, session.subject)
    f.write("flow", "restore", "--rev", r2)
    f.write("flow", "replace", "agent", "judge", "select", "--with", "Card", "--id", "direct")
    direct = f.check_graph("route3")
    require([n["id"] for n in direct["nodes"]] == ["start", "direct", "out"], "直出仍保留额外节点")
    session.run("direct", "preview", f.id, session.subject)
    session.switch(f)
    if session.publish:
        cmd("release", "rollback", first_release["release"], "--epoch", session.original["epoch"], reject=409)
        session.rollback(first_release["release"])
        again = cmd(session.subject, "--out", "route-1-again.png", client=True)
        require(again["release"] == first_release["release"] and again["sha256"] == first_release["sha256"],
                "回切后同一请求未取得原版效果")


def main():
    parser = argparse.ArgumentParser(description="用独立工作区验收作者 CLI。")
    parser.add_argument("--out-dir", required=True, help="新的绝对路径")
    parser.add_argument("--publish", action="store_true", help="额外发布三个版本、调用和回切，仅用于验收副本")
    args = parser.parse_args()
    if not os.getenv("ATELIER_V2_HOME"):
        parser.error("必须显式提供独立 ATELIER_V2_HOME。")
    home = Path(os.environ["ATELIER_V2_HOME"])
    out = Path(args.out_dir)
    for path in (home, out):
        if not path.is_absolute() or not re.fullmatch("[A-Za-z]:", path.drive):
            parser.error("需要本机绝对路径。")
    author = (V2.parent / "data" / "atelier-v2").resolve()
    home, out = home.resolve(), out.resolve()
    if home.is_relative_to(author) or out.is_relative_to(author) or out.exists() or not home.is_dir():
        parser.error("拒绝作者空间、已有输出目录或不存在的测试工作区。")
    out.mkdir(parents=True)
    session = Session(home, out, args.publish)
    started = time.monotonic()
    try:
        try:
            session.exercise()
        finally:
            if args.publish and session.original and session.current["active"] != session.original["active"]:
                session.rollback(session.original["active"])
            if session.current:
                session.report["ending_release"] = session.current["active"]
        session.report["ok"] = True
    except Exception as exc:
        session.report["error"] = str(exc) if isinstance(exc, AssertionError) else type(exc).__name__
        print(f"验收中止。请检查第 {len(session.calls)} 条命令及回执 {out}。", file=sys.stderr)
        return 1
    finally:
        session.report["seconds"] = round(time.monotonic() - started, 3)
        save(out, "cli.json", session.report)
    print(json.dumps({"ok": True, "calls": len(session.calls), "publish": args.publish,
                      "report": str(out / "cli.json")}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
