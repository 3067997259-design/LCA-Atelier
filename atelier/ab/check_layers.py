"""Check the standalone ORA reader on local files in a new, offline browser."""

import argparse
import hashlib
import shutil
import time

from .session import WORK, check, scoped, read, save, digest, seal, utc
from .offline import local_page, layout


def frame(p, expected=None):
    p.wait_for_selector('#frame[aria-busy="false"]')
    message = p.locator("#warning").text_content()
    check(not message, message)
    if expected:
        check(p.locator("#frame").get_attribute("data-source") == expected, "Wrong active file")


def screen(p):
    return p.evaluate("""async()=>{
      const c=document.getElementById("drawing");
      return StackReader.hash(c.getContext("2d").getImageData(0,0,c.width,c.height).data);
    }""")


def load_all(p, index, dest):
    paths = {s: id for id, v in index.items() for s in v["paths"]}
    actual = {f.relative_to(WORK).as_posix() for f in WORK.rglob("*.ora")}
    check(set(paths) == actual, "Viewer built for a different file set")
    names = sorted(paths)
    evidence = []
    for i, name in enumerate(names):
        expect = paths[name]
        file = scoped(WORK, name)
        check(digest(file) == expect, "Changed file before browser replay")
        p.locator("#file").set_input_files(file)
        frame(p, expect)
        n = p.locator("#stack .layer").count()
        verify = index[expect]["meta"]
        check(n == len(verify["layers"]), "Layer count drift " + name)
        check(p.locator("#record").inner_text() == "已核对像素", "Unchecked")
        evidence.append({"path": name, "archive": expect, "layers": n, "rgba": verify["merged"]})
        if (i + 1) % 40 == 0:
            print(i + 1, "archives", sum(e["layers"] for e in evidence), "layers verified", flush=True)
    save(dest / "opened.json", evidence)
    return dict(
        archives=len(evidence),
        unique=len(index),
        unique_default=len({s["rgba"] for s in evidence}),
        layers=sum(s["layers"] for s in evidence),
    )


def verify_examples(p, examples, dest):
    result = {}
    for ex in examples:
        code = ex["code"]
        p.locator('button[data-code="' + code + '"]').click()
        frame(p, ex["file"])
        parts = p.locator("#states button")
        check(parts.count() == len(ex["states"]), "Preset missing")
        outcomes = []
        for i, state in enumerate(ex["states"]):
            parts.nth(i).click()
            frame(p, ex["file"])
            got = screen(p)
            check(got == state["hash"], "Canvas mismatch " + code + " " + state["title"])
            check(parts.nth(i).get_attribute("aria-pressed") == "true", "Button did not select")
            check(state["title"] in p.locator("#info").inner_text(), "State name")
            outcomes.append(got)
        p.locator("#reset").click()
        expected = ex["states"][ex["active"]]["hash"]
        check(screen(p) == expected, "Cannot restore " + code)
        enable = p.locator("#stack input:not(:disabled)").first
        enable.uncheck()
        check(p.locator("#record").inner_text() == "临时查看", "Stale verification claim")
        after_hide = screen(p)
        enable.check()
        check(screen(p) == expected, "Hidden layer drift " + code)
        first = p.locator("#stack button").first
        first.click()
        check(p.locator("#unsolo").is_visible(), "Solo did not start")
        p.keyboard.press("Escape")
        check(screen(p) == expected and not p.locator("#unsolo").is_visible(), "Unable to leave solo")
        p.locator("#crop").click()
        dims = p.evaluate("()=>{const c=document.getElementById('drawing');return [c.width,c.height]}")
        check(dims == ex["window"][2:], "Wrong crop")
        if code in {"ah09", "book"}:
            p.screenshot(path=dest / (code + "-detail.png"))
        p.locator("#crop").click()
        check(screen(p) == expected, "Crop altered full frame")
        result[code] = dict(named=outcomes, reset=expected, hide=after_hide, solo=True, crop=dims)
    return result


def refuse(p):
    last = screen(p)
    info = p.locator("#filename").text_content()
    good = bytearray((WORK / "maquettes/sit.ora").read_bytes())
    good[len(good) // 2] ^= 1
    for data in [b"bad header", bytes(good), b""]:
        p.locator("#file").set_input_files(
            {"name": "sit.ora", "mimeType": "image/openraster", "buffer": data}
        )
        p.wait_for_selector('#frame[aria-busy="false"]')
        check(p.locator("#warning").is_visible() and screen(p) == last, "Unexpected file was accepted")
        check(p.locator("#filename").text_content() == info, "Changed file reference")
    p.locator("#reset").click()
    frame(p)
    return dict(refused=3, mutated_file=hashlib.sha256(good).hexdigest(), previous_preserved=True)


def prove(src, tag):
    started = time.monotonic()
    home = scoped(WORK / "layers", src)
    dest = scoped(WORK / "page-tests", tag)
    dest.mkdir(exist_ok=False, parents=True)
    shutil.copyfile(__file__, dest / "procedure.py")
    meta = read(home / "index.json")
    page = home / "layers.html"
    check(digest(page) == read(home / "build.json")["digest"], "Page changed")
    sizes = {}
    with local_page(page) as p:
        frame(p, meta["examples"][0]["file"])
        p.evaluate("document.fonts.ready")
        for w, h in [(1440, 940), (980, 738), (768, 1024), (390, 844), (320, 680)]:
            p.set_viewport_size(dict(width=w, height=h))
            sizes[w] = layout(p)
            if w in (1440, 390):
                p.screenshot(path=dest / f"at-{w}.png", full_page=True)
            p.locator("#zoom").click()
            layout(p)
            p.locator("#zoom").click()
        p.set_viewport_size(dict(width=1400, height=942))
        names = verify_examples(p, meta["examples"], dest)
        failed = refuse(p)
        p.evaluate("""() => {for (const tag of ['ah09','wash','book','tilt']){
           document.querySelector('[data-code="'+tag+'"]').click();
        }}""")
        frame(p, next(e["file"] for e in meta["examples"] if e["code"] == "tilt"))
        p.keyboard.press("ArrowRight")
        check(screen(p) == names["tilt"]["named"][1], "Keyboard did not change state")
        p.keyboard.press("ArrowLeft")
        check(screen(p) == names["tilt"]["reset"], "Unable to restore by keyboard")
        print(
            "Presets",
            sum(len(q["named"]) for q in names.values()),
            "rejects",
            failed["refused"],
            flush=True,
        )
        count = load_all(p, meta["index"], dest)
        count["states"] = sum(len(q["named"]) for q in names.values())
        check(count == meta["count"], "Coverage mismatch")
    result = dict(
        at=utc(),
        source=src,
        html=digest(page),
        count=count,
        examples=names,
        sizes=sizes,
        faults=failed,
        rapid_change=True,
        nonlocal_requests=[],
        seconds=time.monotonic() - started,
    )
    save(dest / "verified.json", result)
    seal(dest)
    print(count, round(result["seconds"], 2), "seconds")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("source")
    ap.add_argument("name")
    args = ap.parse_args()
    prove(args.source, args.name)
