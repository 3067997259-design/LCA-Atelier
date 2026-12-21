"""Real disposable Chromium click-through. No adoption is submitted. Only synthetic local images."""
from __future__ import annotations

import argparse
import base64
import json
import os
from pathlib import Path
import secrets
import socket
import sys
import tempfile
import time

from PIL import ImageChops

sys.path.insert(0, str(Path(__file__).resolve().parent))
from p07_ui import browser, close, snap, submit
from p07_sequence_acceptance import (Server, V, PY, local_network, require, rgb, sha, source, visit, write)


def browser_loopback(event, args):
    # asyncio on Windows uses an ephemeral internal pair for its wake-up signal.
    # Permit that exact stdlib code path only. The app remains limited to its assigned ports.
    if event in ("socket.bind", "socket.connect") and args[-1][0] == "127.0.0.1":
        pair = getattr(socket, "_fallback_socketpair", None)
        if pair and sys._getframe(1).f_code is pair.__code__:
            return
    local_network(event, args)


def title(page, text):
    page.locator("#modal[open] #modalForm h2").filter(has_text=text).wait_for()


def click(page, name):
    page.locator(f'#modal[open] [data-patch="{name}"]').click()


def action(page, name):
    page.locator(f'#history [data-act="patch-{name}"]').click()


def history(page, run):
    page.locator("[data-tab=history]").click()
    page.locator(f'#runRows [data-job="{run}"]').click()
    page.locator(f'#runRows [data-job="{run}"].selected').wait_for()
    page.locator("#history .history-art img").evaluate("image => image.decode()")
    page.locator('#history [data-act="patch-decision"]').wait_for()
    page.locator('#history [data-act="patch-new"]').wait_for()


def revision(page, name, rev):
    title(page, name + " · r" + str(rev))
    page.locator("#modal .patch-result").evaluate("image => image.decode()")
    require(page.locator("#modal .modal-error").is_hidden(), "visual asset error")
    src = page.locator("#modal .patch-result").get_attribute("src")
    require(src.startswith("data:image/png;base64,"), "missing composited PNG")
    return base64.b64decode(src.split(",", 1)[1], validate=True)


def box_values(page):
    return [int(field.input_value()) for field in page.locator('#modal [name="coord"]').all()]


def crop(page, name, *, drag, out):
    action(page, "new")
    title(page, "框选局部")
    page.locator("#modal .patch-base img").evaluate("image => image.decode()")
    require(page.locator('#modal [name="target"]').input_value() == "copy-a", "book not selected by default")
    before = box_values(page)
    require(len(before) == 4 and min(before) > 0, "default target box missing")
    if drag:
        photo = page.locator("#modal .patch-base img")
        photo.scroll_into_view_if_needed()
        image, canvas = photo.bounding_box(), page.locator("#modal .patch-base").bounding_box()
        require(image and canvas, "image missing")
        require(abs(image["width"]/image["height"]-1.5) < .015, "incorrect image ratio")
        require(max(abs(image[k]-canvas[k]) for k in ("width","height","x","y")) < 1.5,
                "mouse coordinates and photo do not share bounds")
        def cursor(x, y):
            page.mouse.move(image["x"]+image["width"]*x/1200, image["y"]+image["height"]*y/800, steps=13)
        cursor(633, 437)
        page.mouse.down()
        cursor(565, 390)
        page.mouse.up()
        region = box_values(page)
        require(max(abs(n-v) for n, v in zip(region, (565, 390, 68, 47))) <= 3, f"reverse drag offset {region}")
        require(page.locator("#modal .patch-mask").is_visible(), "no active mask")
    else:
        region = before
    page.locator('#modal [name="name"]').fill(name)
    page.locator('#modal [name="note"]').fill("仅按本地合成原件标注")
    snap(page, out, "offer-box" if drag else "earlier-donor")
    submit(page)
    original = revision(page, name, 1)
    return dict(default=before, actual=region, source=sha(original))


def asset(page, row, name, rev):
    history(page, row["id"])
    action(page, "list")
    title(page, "本幕局部资产")
    page.locator('#modal [data-patch="view"]').filter(has_text=name+" · r"+str(rev)).click()
    return revision(page, name, rev)


def changed(original, composite, coords):
    with rgb(original) as before, rgb(composite) as after:
        require(before.size == after.size == (1200, 800), "wrong GUI image dimensions")
        delta = ImageChops.difference(before, after)
        bounds = delta.getbbox()
        x,y,w,h = coords
        require(bounds and bounds[0] >= x and bounds[1] >= y and bounds[2] <= x+w and bounds[3] <= y+h,
                "protected pixel changed")
        return dict(bounds=bounds, protectedPixels=before.width*before.height-w*h, differencesOutside=0,
                    original=sha(original), composite=sha(composite))


def old_version(page, name, rev, current):
    page.locator(f'#modal [data-rev="{rev}"]').click()
    previous = revision(page, name, rev)
    require("历史只读" in page.locator("#modal h2").inner_text(), "old version not labelled")
    click(page, "switch")
    title(page, "恢复历史视觉版本")
    submit(page)
    blob = revision(page, name, current+1)
    require(blob == previous, "restored image differs from selected content")
    return blob


def withdraw(page, name, next_rev):
    click(page, "revoke")
    title(page, "撤回局部复用")
    submit(page)
    revision(page, name, next_rev)
    require("这一版已撤回" in page.locator("#modal").inner_text(), "withdrawal not announced")
    require(page.locator('#modal [data-patch="proposal"]').count() == 0, "withdrawn proposal enabled")


def prefill(app, report):
    scene = app.cli("scene", "new", "--id", "books", "--sample", "library")
    results = {}
    for shot in ("take", "offer"):
        order = app.cli("scene", "run", "books", "--shot", shot, "--rev", scene["rev"], "--flow", "shot_card")
        result = app.cli("run", "show", order["id"], "--wait", 60)
        require(result["state"] == "delivered" and not result["actions"], "not a synthetic local image")
        results[shot] = dict(id=result["id"], sha256=result["sha256"], shot=shot)
    report["runs"] = results
    return results


def inspect_layout(page):
    data = page.locator("#modal").evaluate("""d => {
      const body = d.querySelector('.modal-body'), f = d.querySelector('footer');
      return {horizontalOverflow: body.scrollWidth - body.clientWidth,
        modalOverflow: d.scrollWidth - d.clientWidth, footerBottom: f?.getBoundingClientRect().bottom,
        viewportHeight: innerHeight, scrollable: body.scrollHeight > body.clientHeight};
    }""")
    require(data["horizontalOverflow"] < 4 and data["modalOverflow"] < 4 and
            (not data.get("footerBottom") or data["footerBottom"] <= data["viewportHeight"]+1),
            f"content overflow {data}")
    return data


def run(root, out):
    (root/"ownership").write_text(secrets.token_hex(12), encoding="ascii")
    report = dict(type="agent browser exercise against throwaway local Studio with synthetic scene runs",
                  source=source(), web={name:sha((V/"web"/name).read_bytes()) for name in
                                      ("app.js", "views.js", "patch.js", "proof.css", "proof_view.js")},
                  services=[], cli=[], http=[], cases={}, layouts=[])
    cases = report["cases"]
    app = Server(root, "studio", report)
    start = time.monotonic()
    try:
        app.start(19345)
        results = prefill(app, report)
        opening = app.ledger()
        take, offer = results["take"], results["offer"]
        source_blob, _ = visit(app.home, "/api/runs/"+offer["id"]+"/image")
        require(sha(source_blob) == offer["sha256"], "wrong original")
        donor, target = "取下镜头的青瓷书封", "递书镜头的局部试色"
        with browser(app, root/"1366", report, out, width=1366, height=768) as page:
            history(page, take["id"])
            cases["earlier"] = crop(page, donor, drag=False, out=out)
            require(cases["earlier"]["source"] == take["sha256"], "donor source drift")
            close(page)
            history(page, offer["id"])
            cases["offer"] = crop(page, target, drag=True, out=out)
            require(cases["offer"]["source"] == offer["sha256"], "wrong selected run")
            report["layouts"].append(inspect_layout(page))
            page.locator('#modal [name="strength"]').fill("0.45")
            page.locator('#modal [name="note"]').fill("暖色预演，未改变镜头和原件")
            submit(page)
            tinted = revision(page, target, 2)
            cases["tinted"] = changed(source_blob, tinted, cases["offer"]["actual"])
            snap(page, out, "tinted")
            report["layouts"].append(inspect_layout(page))
            with page.expect_download() as received:
                click(page, "download")
            file = root/"tinted.png"
            received.value.save_as(file)
            require(file.read_bytes() == tinted, "downloaded a different PNG")
            before_proposal = app.ledger()
            click(page, "proposal")
            title(page, "未提交")
            page.locator('#modal [name="description"]').fill("书封局部试色，等待作者确认")
            with page.expect_download() as received:
                submit(page)
            file = root/"proposal.json"
            received.value.save_as(file)
            proposal = json.loads(file.read_bytes())
            require(proposal["state"] == "unsubmitted" and not proposal["submitted"] and
                    not proposal["worldWrite"] and proposal["basis"]["version"] == 2 and
                    proposal["scope"]["shot"] == "offer" and proposal["scope"]["target"] == "copy-a",
                    "proposal scope mismatch")
            require(before_proposal == app.ledger(), "proposal exported a database mutation")
            cases["proposal"] = dict(sha256=sha(file.read_bytes()), state=proposal["state"], writes=0)
            if out:
                (out/"downloaded-proposal.json").write_bytes(file.read_bytes())
            require(revision(page, target, 2) == tinted, "proposal altered local colour")
            choices = page.locator('#modal [name="replacement"]')
            require(donor in choices.inner_text(), "earlier crop unavailable")
            choices.select_option("0")
            require(page.locator("#patch-tint").is_hidden(), "tint controls still active")
            page.locator('#modal [name="note"]').fill("以前一幕原框替换")
            submit(page)
            replacement = revision(page, target, 3)
            require(replacement != tinted, "replacement did not change the tint")
            cases["replaced"] = changed(source_blob, replacement, cases["offer"]["actual"])
            snap(page, out, "replaced")
            close(page)
            require(not report["sessions"][-1]["http"], "browser HTTP errors")
        app.stop()
        app.start(19346)
        with browser(app, root/"large", report, out, width=1600, height=900) as page:
            require(asset(page, offer, target, 3) == replacement, "rerendered after reopen")
            close(page)
            asset(page, take, donor, 1)
            withdraw(page, donor, 2)
            close(page)
            require(asset(page, offer, target, 3) == replacement, "withdrawal erased historical image")
            require(page.locator('#modal [data-patch="proposal"]').count() == 0 and
                    page.locator('#modal [name="replacement"]').count() == 0 and
                    "重新选用" in page.locator("#modal").inner_text(), "invalid donor accepted")
            report["layouts"].append(inspect_layout(page))
            snap(page, out, "withdrawn-source")
            require(old_version(page, target, 2, 3) == tinted, "tint not recovered")
            withdraw(page, target, 5)
            snap(page, out, "revoked")
            restored = old_version(page, target, 1, 5)
            require(restored == source_blob, "r6 did not restore original")
            report["layouts"].append(inspect_layout(page))
            snap(page, out, "restored")
            close(page)
            require(not report["sessions"][-1]["http"], "browser restore HTTP error")
        require(all(visit(app.home, "/api/patch/adoption", dict(run=e["id"]))["state"] == "unrated"
                    for e in (take, offer)), "UI implicitly adopted a drawing")
        final = app.ledger()
        require(opening["runs"] == final["runs"] and final["external_actions"] == 0 and
                opening["scene_revisions"] == final["scene_revisions"] and
                final["scene_records"] == opening["scene_records"]+8, "unexpected record changes")
        cases["restore"] = dict(original=sha(source_blob), result=sha(restored), restoredRevision=6,
                                withdrawn=5, adopted=False, untouchedAdoptionState="unrated")
        report.update(status="pass", before=opening, after=final,
                      limits="Agent-only synthetic exercise. No author choice, network provider, world write or real image.")
    except BaseException as err:
        report.update(status="failed", error=type(err).__name__)
        raise
    finally:
        app.stop()
        report.update(seconds=round(time.monotonic()-start, 3),
                      stopped=all(i.get("stopped") for i in report["services"]))
        if out:
            write(out/"records.json", report)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    require(Path(sys.executable).resolve() == PY.resolve(), "use adjacent private Python")
    scratch = Path(os.environ["TEMP"]).resolve()
    require(scratch.drive.lower() == "d:" and scratch == Path(os.environ["TMP"]).resolve(),
            "please provide a dedicated TEMP and TMP on D:")
    sys.addaudithook(browser_loopback)
    if args.out:
        args.out.mkdir(exist_ok=False)
    with tempfile.TemporaryDirectory(dir=scratch, prefix="p07-sequence-") as temp:
        result = run(Path(temp).resolve(), args.out)
    print(json.dumps(dict(status=result["status"], cases=len(result["cases"]), seconds=result["seconds"])))
