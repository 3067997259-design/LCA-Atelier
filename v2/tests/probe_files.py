"""Interchange, offline recovery of unsaved work, and a pipe into the no-argument client.

Run with host Python and Playwright. Uses only a new disposable product copy.
"""
from __future__ import annotations

import argparse
from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys

from playwright.sync_api import expect

sys.path.insert(0, str(Path(__file__).resolve().parent))
from browser_accept import Walk, sha  # noqa: E402


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def probe(w):
    title = "草稿接力 " + w.tag
    request = "灯塔照着晚归的水手 " + w.tag
    with w.browser_page():
        flow = w.new(title)
        original = w.graph(flow)
        w.loc("#request").fill(request)
        w.loc("[data-color=jade]").click()
        expect(w.loc("#save")).to_be_enabled()
        w.stop()
        w.click("save")
        expect(w.loc("#serviceNotice")).to_contain_text("导出")
        w.click("file")
        expect(w.loc("#modal")).to_contain_text("未保存")
        w.screen("unsaved-offline")
        file = w.out / "before-restart.json"
        with w.p.expect_download() as data:
            w.click("save-file")
        data.value.save_as(file)
        assert data.value.suggested_filename.endswith("-draft.json")
        doc = read(file)
        expected = {k: deepcopy(original[k]) for k in ("id", "name", "rev", "graph")}
        next(n for n in expected["graph"]["nodes"] if n["id"] == "frame")["data"]["color"] = "jade"
        assert doc == expected and request not in file.read_text(encoding="utf-8")
        expect(w.loc("#save")).to_be_enabled()
        w.event("offline-json", name=flow, fields=list(doc), sha256=sha(file), unchanged=True)
    with w.browser_page():
        assert w.graph(flow) == original
        cli = w.cli("flow", "new", "终端接收", "--id", "fromGUI")
        inspect = w.cli("flow", "inspect", cli["id"], "--file", file)
        assert inspect["file_sha256"] == sha(file)
        saved = w.cli("flow", "save", cli["id"], "--file", file, "--sha256", sha(file), "--expect", cli["rev"])
        assert saved["graph"] == doc["graph"] and saved["rev"] == 2
        split = w.cli("edge", "insert", cli["id"], "e3", "Signature", "--param", "name=清风",
                      "--id", "finalMark", "--expect", 2)
        assert split["rev"] == 3
        added = [n["id"] for n in split["graph"]["nodes"] if n["id"] not in {"start", "paint", "frame", "out"}]
        assert added == ["finalMark"]
        assert w.cli("flow", "archive", cli["id"], "--expect", 3)["archived"]
        assert not w.cli("flow", "unarchive", cli["id"], "--expect", 3)["archived"]
        before = w.cli("run", "list")["total"]
        args = ("run", "preview", cli["id"], request, "--expect", 3)
        dup = w.cli(*args, "--context", "place=coast", "--context", "place=sky", ok=False)
        assert dup["code"] == "context"
        assert w.cli("run", "list")["total"] == before
        item = w.cli(*args, "--context", "place=coast", "--context", "encounter=2", "--wait")
        assert item["ready"] and item["context"] == {"place": "coast", "encounter": 2}
        assert item["counts"]["draws"] == 1
        w.detail(item["id"], "cli-trial")
        view = w.out / "from-cli.json"
        w.cli("flow", "show", cli["id"], "--out", view)
        w.event("GUI-to-CLI", name=cli["id"], source=sha(file), rev=3, result=sha(view), hash=item["hash"])

        before = w.cli("flow", "list")
        raw = view.read_text(encoding="utf-8")
        broken = deepcopy(doc)
        broken["graph"]["nodes"][1]["type"] = "not.available"
        for name, content, status in [
                ("unknown", json.dumps(broken), 422),
                ("duplicate-field", '{"id":"duplicate",' + raw.lstrip()[1:], 422),
                ("extra-scope", json.dumps({**doc, "release": "V1"}), 422),
                ("large", " " * (524288 + 1), None)]:
            bad = w.t / (name + ".json")
            bad.write_text(content, encoding="utf-8")
            w.click("file")
            w.loc('#modal input[type=file]').set_input_files(bad)
            if status:
                with w.p.expect_response(lambda resp: resp.url.endswith("/api/inspect-file")) as check:
                    w.loc("#modalForm button[type=submit]").click()
                assert check.value.status == status
            else:
                w.loc("#modalForm button[type=submit]").click()
            expect(w.loc(".modal-error")).to_be_visible()
            w.event("non-import", name=name, status=status, error=w.loc(".modal-error").inner_text())
            if name == "unknown":
                w.screen("import-denied")
            w.click("dismiss")
            assert w.cli("flow", "list") == before
        w.click("file")
        w.loc('#modal input[type=file]').set_input_files(view)
        w.loc("#modalForm button[type=submit]").click()
        expect(w.loc("#modal h2")).to_have_text("导入为新草稿")
        expect(w.loc("#modal")).to_contain_text("署名")
        assert w.cli("flow", "list") == before
        w.loc("#modal input[name=name]").fill("从终端来 " + w.tag)
        w.screen("inspect")
        w.accept()
        after = w.cli("flow", "list")
        assert after["active"] == before["active"] == "V1" and len(after["flows"]) == len(before["flows"]) + 1
        new = next(f for f in after["flows"] if f["name"] == "从终端来 " + w.tag)
        imported = w.graph(new["id"])
        assert new["id"] not in (flow, cli["id"]) and imported["rev"] == 1
        assert imported["graph"] == read(view)["graph"] == split["graph"]
        assert w.graph(flow) == original and w.graph(cli["id"])["rev"] == 3
        assert w.cli("run", "list")["total"] == before_count(before, w, item["id"])
        png = w.preview(request, "imported", True)
        assert sha(png) == item["sha256"] and item["hash"] == w.history["imported"]["hash"]
        w.event("CLI-to-GUI", name=new["id"], source=sha(view), hash=item["hash"], image=sha(png))

    # Run the same no-argument .cmd used by Explorer, with redirected stdin rather than a TTY.
    before_count_value = w.cli("run", "list")["total"]
    client = subprocess.run([str(w.product / "Render.cmd")], cwd=w.cwd, env=w.env, input=request+"\n",
                            encoding="utf-8", capture_output=True, timeout=60)
    assert client.returncode == 0
    rows = w.cli("run", "list")
    assert rows["total"] == before_count_value + 1
    last = rows["runs"][0]
    assert last["id"] in client.stdout and last["sha256"] in client.stdout
    assert last["request"] == request and last["release"] == "V1" and last["ready"]
    exported = next(x for x in (w.root / "data/atelier-v2/exports").glob("*.png") if str(x) in client.stdout)
    w.check_png(last, exported, "noarg")
    (w.out / "noarg.png").write_bytes(exported.read_bytes())
    w.event("stdin", name="Render.cmd", isatty=False, image=sha(exported), version="V1", id=last["id"])


def before_count(before, w, run):
    data = w.cli("run", "list")
    assert before["epoch"] == 1 and data["runs"][0]["id"] == run
    return 2  # initial publication probe + one explicitly requested CLI trial


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--temp", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--port", type=int, default=18766)
    parser.set_defaults(width=1366, height=768, cases="files")
    w = Walk(parser.parse_args())
    ok = False
    try:
        probe(w)
        ok = True
    finally:
        w.finish(ok)


if __name__ == "__main__":
    main()
