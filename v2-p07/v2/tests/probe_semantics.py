"""Cross-check the visible canvas and history against the actual graph and downloaded PNG.

Run with Windows host Python, Playwright, Pillow and Chrome. Each invocation
needs new --temp and --out paths on D: and an unused --port. No database
access, real models, browser profile reuse or injected JavaScript.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import shutil
import socket
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from browser_accept import CHROME, Walk, expect, json_sha, sha


def record(w, case, checks, **details):
    """Keep all three observations even if an earlier UI assertion failed."""
    assert all(type(value) is bool for value in checks.values())
    w.event("semantics", name=case, ok=all(checks.values()), checks=checks, **details)


def context(w):
    w.new("上下文顺序 " + w.tag, "jury")
    body = dict(place="library", observer="桃子", subject="晴汐", encounter=2, outfit="q2")

    def enter(attrs):
        w.click("context")
        for key, value in attrs.items():
            w.loc(f'#modalForm [name="{key}"]').fill(str(value))
        w.accept()

    def observed():
        return {
            "last": w.loc("#last").inner_text(),
            "stale": w.loc(".node.Output.stale").count() > 0,
            "scores": w.loc(".Judge .score-cells:visible").count() == 1,
            "caption": w.loc(".References").inner_text(),
            "download": w.loc('.Output [data-act="download"]:visible').count() == 1,
        }

    text = "桃子看见晴汐在图书馆书架边找一张明信片 " + w.tag
    enter(body)
    start = len(w.receipts)
    with w.p.expect_request(lambda req: req.url == w.origin + "/api/preview") as sent:
        w.preview(text, "context", True)
    submitted = sent.value.post_data_json["context"]
    item = w.history["context"]
    assert submitted == item["context"] == body
    assert item["counts"] == {"draws": 3, "judges": 3, "aggregations": 1}
    assert any("缺少图书馆架间近景" in note for step in item["trace"] for note in step["detail"].get("notes", []))
    original = observed()
    enter({"encounter": 3})
    changed = observed()
    w.screen("context-edited")
    enter({"encounter": 2})
    restored = observed()
    w.screen("context-restored")
    posts = sum(e.get("path") == "/api/preview" for e in w.receipts[start:])
    record(w, "context", {
        "current_on_completion": not original["stale"] and "改动前" not in original["last"],
        "show_scores": original["scores"],
        "show_missing_ref_note": "缺少架间近景" in original["caption"],
        "direct_download": original["download"],
        "real_change_is_stale": changed["stale"] and not changed["scores"] and not changed["download"],
        "restored_current": not restored["stale"] and restored["scores"] and restored["download"],
        "no_resubmission": posts == 1,
    }, run=item["id"], input_keys=list(submitted), output_keys=list(item["context"]),
        original=original, changed=changed, restored=restored, preview_posts=posts)


def open_history(w, run):
    w.loc('#last button[data-job="' + run["id"] + '"]').click()
    w.loc('#detail button[data-act="download"][data-job="' + run["id"] + '"]').wait_for()
    w.loc("#detail .history-art img[src]").wait_for()
    expect(w.loc("#detail .run-text")).to_have_text(run["request"])


def branches(w):
    w.new("两面的端口 " + w.tag, "branch")
    for selected, sentence, drawing in (("miss", "山巅天文台升起启明星 ", "sky"), ("hit", "海风吹过白色灯塔 ", "coast")):
        text = sentence + w.tag
        label = "branch-" + selected
        path = w.preview(text, label)
        item = w.history[label]
        steps = {s["id"]: s for s in item["trace"]}
        split = steps["split"]
        other = "miss" if selected == "hit" else "hit"
        assert split["detail"]["selected"] == steps["join"]["detail"]["selected"] == selected
        assert split["outputs"][selected]["text"] == text
        assert split["outputs"][other]["kind"] == "skipped"
        assert steps["coast" if drawing == "sky" else "sky"]["status"] == "skipped"
        assert item["counts"]["draws"] == 1 and steps[drawing]["outputs"]["image"]["sha256"] == sha(path)
        open_history(w, item)
        step = w.loc('#detail .step:has(summary code:text-is("split"))')
        step.locator("summary").first.click()
        panel = step.locator(".step-body").first
        panel.scroll_into_view_if_needed()
        w.screen(label + "-detail")
        # Check author-facing text only. The raw JSON remains folded.
        assert panel.locator(".raw[open]").count() == 0
        summary = panel.inner_text()
        ports = {p.get_attribute("data-port"): p.inner_text() for p in panel.locator(".trace-port:visible").all()}
        record(w, label, {
            "active_text_visible": text in summary,
            "both_ports": set(ports) == {"hit", "miss"},
            "active_port_has_text": text in ports.get(selected, "") and "生效" in ports.get(selected, ""),
            "skipped_port_has_no_text": "跳过" in ports.get(other, "") and text not in ports.get(other, ""),
        }, run=item["id"], active=selected, summary=summary, ports=ports)
        w.tab("canvas")


def pairs(w):
    """Each panel chooses from its own batch. A final manual pick chooses between those winners."""
    name = "海岸组和星空组 " + w.tag
    doc = w.cli("flow", "new", name, "--template", "blank")
    flow = doc["id"]
    assert not doc["graph"]["nodes"] and not doc["graph"]["edges"]

    def edit(*args):
        nonlocal doc
        rev = doc["rev"]
        doc = w.cli(*args[:2], flow, *args[2:], "--expect", rev)
        assert doc["rev"] == rev + 1 and doc["id"] == flow

    for key, kind, params in (
        ("brief", "Request", []),
        ("coast_batch", "Paint", ["count=2", "scene=coast"]),
        ("sky_batch", "Paint", ["count=2", "scene=sky"]),
        ("coast_panel", "Judge", ["profile=color"]),
        ("sky_panel", "Judge", ["profile=light"]),
        ("coast_vote", "Select", ["threshold=0", "rule=mean"]),
        ("sky_vote", "Select", ["threshold=0", "rule=floor"]),
        ("shortlist", "Pair", []),
        ("manual", "Pick", ["index=2"]),
        ("print", "Output", []),
    ):
        fields = [entry for p in params for entry in ("--param", p)]
        edit("node", "add", kind, "--id", key, *fields)
    # Add the second input first so the edge array cannot stand in for a port.
    for left, right in (
        ("sky_vote.image", "shortlist.second"), ("coast_vote.image", "shortlist.first"),
        ("brief.text", "coast_batch.text"), ("brief.text", "sky_batch.text"),
        ("coast_batch.batch", "coast_panel.batch"), ("sky_batch.batch", "sky_panel.batch"),
        ("coast_panel.ballots", "coast_vote.ballots"), ("sky_panel.ballots", "sky_vote.ballots"),
        ("shortlist.batch", "manual.batch"), ("manual.image", "print.image"),
    ):
        edit("edge", "connect", left, right)
    w.load(flow, name)
    w.click("layout")
    w.click("save")
    w.wait_saved(doc["rev"])
    doc = w.graph(flow, "dual-graph")
    plan = w.cli("flow", "plan", flow, "--expect", doc["rev"])
    w.write("dual-plan", {k: v for k, v in plan.items() if k != "approval"})
    assert plan["hash"] == json_sha(doc["graph"]) and (plan["entry"], plan["exit"], plan["draws"]) == ("brief", "print", 4)
    text = "灯塔和天文台的约定 " + w.tag
    path = w.preview(text, "dual", True)
    run = w.history["dual"]
    assert run["hash"] == plan["hash"] and run["graph"] == doc["graph"]
    assert run["counts"] == {"draws": 4, "judges": 6, "aggregations": 2}
    assert run["canReview"] is False
    t = {step["id"]: step for step in run["trace"]}
    finalists = [t[f"{scene}_vote"]["outputs"]["image"] for scene in ("coast", "sky")]
    assert finalists[0]["sha256"] != finalists[1]["sha256"]
    assert t["shortlist"]["outputs"]["batch"]["items"] == finalists
    assert t["manual"]["outputs"]["image"] == t["print"]["outputs"]["png"] == finalists[1]
    assert sha(path) == finalists[1]["sha256"]
    open_history(w, run)
    groups = w.loc("#detail .decisions")
    groups.first.scroll_into_view_if_needed()
    w.screen("dual-first")
    checks = {"two_summaries": groups.count() == 2, "no_ambiguous_fork": w.loc('#detail [data-act="review"]').count() == 0}
    for scene in ("coast", "sky"):
        vote = t[scene + "_vote"]
        decision = vote["detail"]["decision"]
        batch = t[scene + "_batch"]["outputs"]["batch"]
        panel = t[scene + "_panel"]["outputs"]["ballots"]
        assert vote["inputs"]["ballots"] == panel and panel["batch"] == batch
        assert vote["outputs"]["image"] == batch["items"][decision["winner"] - 1]
        cards = w.loc(f'#detail .decisions[data-step="{scene}_vote"] article')
        okay = cards.count() == 2
        for i, card in enumerate(cards.all()):
            row = decision["results"][i]
            okay &= card.is_visible() and row["decision"] in card.inner_text()
            okay &= card.locator(".thumbnail").get_attribute("data-sha") == batch["items"][i]["sha256"]
            okay &= bool(card.locator(".tag.green").count()) == (i + 1 == decision["winner"])
        checks[scene + "_rows"] = okay
    picked = w.loc('#detail .picked[data-step="manual"]')
    pick_text = picked.inner_text() if picked.count() == 1 else ""
    checks["manual_source"] = all(part in pick_text for part in ("shortlist", "第 2 稿", "sky_batch", sha(path)[:8]))
    checks["manual_visible"] = picked.count() == 1 and picked.is_visible()
    (picked if picked.count() else groups.last).scroll_into_view_if_needed()
    w.screen("dual-final")
    visible = dict(groups=[{"id": g.get_attribute("data-step"), "text": g.inner_text()} for g in groups.all()],
                   picked=pick_text)
    w.tab("canvas")
    active = w.publish("dual")
    result = w.external(text, "dual-public", active)
    published = w.history["dual-public"]
    assert published["hash"] == plan["hash"] and published["graph"] == doc["graph"]
    assert published["counts"] == run["counts"] and sha(result) == sha(path)
    w.activate(plan["active"])
    record(w, "dual", checks, run=run["id"], visible=visible, sha256=sha(result),
           finalists=[p["sha256"] for p in finalists], public_run=published["id"], release=active,
           restored=plan["active"], graph=plan["hash"], counts=run["counts"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--temp", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--port", type=int, default=18765)
    settings = parser.parse_args()
    settings.cases = "semantics"
    settings.width, settings.height = 1536, 960
    assert sys.platform == "win32" and sys.flags.optimize == 0 and CHROME.is_file()
    assert 1024 < settings.port < 65536
    with socket.socket() as listener:
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        listener.bind(("127.0.0.1", settings.port))
    drives = {root: shutil.disk_usage(root).free for root in ("C:/", "D:/")}
    assert drives["D:/"] > 5 * 1024**3
    w = Walk(settings)
    passed = False
    try:
        w.event("preflight", free_bytes=drives, test_sha256=sha(Path(__file__)))
        with w.browser_page():
            context(w)
            branches(w)
            pairs(w)
        observations = [e for e in w.receipts if e["event"] == "semantics"]
        failures = {e["name"]: [key for key, ok in e["checks"].items() if not ok] for e in observations if not e["ok"]}
        assert len(observations) == 4
        passed = not failures
        print(json.dumps({"failed_checks": failures}, ensure_ascii=False), flush=True)
    finally:
        w.finish(passed)
    assert passed, "Visible UI mismatch. See the per-case checks in results.json."


if __name__ == "__main__":
    main()
