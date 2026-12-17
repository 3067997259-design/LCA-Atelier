"""Read-only delivery checks, except for explicit receipt creation.

The source pictures are not copied again. Recompute the static catalogue's
association between each local original, its thumbnail and its editable peer.
Cross-check the report JSON with the actual HTML, trial and review locks.
"""

import argparse
import base64
import hashlib
import io
from collections import Counter
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import time
from urllib.parse import unquote, urlsplit

from PIL import Image

from ..common import verify
from .atlas import entries
from .display import data_paths, WEB, EXT
from .holdproof import barrier
from .lock_art import verify_art
from .plates import thumbnail
from .session import WORK, ROOT, check, digest, scoped, read, save, seal, utc


def local(url):
    sep = urlsplit(url)
    raw = unquote(sep.path)
    check(
        not (sep.scheme or sep.netloc or sep.query)
        and not raw.startswith(("/", "\\"))
        and ":" not in raw
        and "\\" not in raw
        and ".." not in raw.split("/")
        and "\x00" not in raw,
        "External or ambiguous path",
    )
    return raw


class Tags(HTMLParser):
    def __init__(self):
        super().__init__()
        self.resources = []
        self.ids = set()
        self.figures = []
        self.active = None
        self.record = False
        self.body = []

    def handle_starttag(self, tag, attrs):
        data = dict(attrs)
        if "id" in data:
            check(data["id"] not in self.ids, "Duplicate id")
            self.ids.add(data["id"])
        if tag == "script" and data.get("id") == "record":
            self.record = True
        if tag == "figure":
            check(self.active is None, "Nested plates")
            self.active = []
        for k in ("href", "src"):
            if k in data:
                item = (tag, local(data[k]), data.get("alt", ""))
                self.resources.append(item)
                if self.active is not None:
                    self.active.append(item)

    def handle_endtag(self, tag):
        if tag == "figure":
            check(self.active is not None, "Orphan plate")
            self.figures.append(self.active)
            self.active = None
        if tag == "script":
            self.record = False

    def handle_data(self, data):
        if self.record:
            self.body.append(data)


def parse(path):
    tags = Tags()
    tags.feed(path.read_text(encoding="utf8"))
    tags.close()
    check(not tags.record and tags.active is None, "Incomplete HTML")
    for t, p, _ in tags.resources:
        if p:
            check(scoped(WORK, p).is_file(), "Broken link " + t + " " + p)
    return tags


def catalog(full):
    doc = parse(WORK / "catalog.html")
    listed = []
    kinds = Counter()
    thumbs = set()
    hashes = set()
    linked = 0
    for frame in doc.figures:
        check(
            len(frame) in (3, 4) and frame[0] == frame[2] and frame[1][0] == "img" and frame[0][0] == "a",
            "Bad plate links",
        )
        rel = Path(frame[0][1])
        dest = WORK / rel
        check(rel.suffix.lower() in EXT and frame[1][2] == rel.as_posix(), "Incorrect caption")
        listed.append(rel)
        h = digest(dest)
        hashes.add(h)
        thumb = "review/thumb/" + h[:24] + ".png"
        check(frame[1][1] == thumb, "Wrong preview file")
        thumbs.add(thumb)
        if full:
            with Image.open(dest) as src, Image.open(WORK / thumb) as t:
                src.load()
                t.load()
                expect = thumbnail(src, 260).convert("RGBA")
                check(
                    t.size == expect.size and expect.tobytes() == t.convert("RGBA").tobytes(),
                    "Stale preview " + rel.as_posix(),
                )
        kinds[rel.suffix.lower()] += 1
        if len(frame) == 4:
            check(
                frame[3][0] == "a" and frame[3][1] == rel.with_suffix(".ora").as_posix(), "Wrong ORA pair"
            )
            listed.append(rel.with_suffix(".ora"))
            linked += 1
    check(sorted(listed) == entries(WORK), "Full catalogue drift")
    check(len(thumbs) == len(hashes), "Thumbnail collision")
    return dict(
        pictures=len(doc.figures),
        source_files=len(set(listed)),
        unique_content=len(hashes),
        layered=linked,
        types=dict(kinds),
        thumbnails=len(thumbs),
        decoded_with_pixel_comparison=full,
        catalog=digest(WORK / "catalog.html"),
    )


def guards():
    verify_art()
    b = read(WORK / "post-b-seal.json")
    a = read(WORK / "post-a-seal.json")
    note = read(WORK / "feedback-01.json")
    old = read(WORK / "held/admission.json")
    check(
        old["frozen"] == digest(WORK / "post-a-seal.json")
        and old["reference"] == a["reference_sha256"] == digest(WORK / "held/painted.jpg"),
        "Unexpected held file",
    )
    check(
        not a["opened_by_trial"]
        and a["at"] < old["at"] < read(WORK / "review/held-01/evidence.json")["at"],
        "Premature historical reference",
    )
    check(not b["history_read"] and all(b[k] == v for k, v in barrier().items()), "B record changed")
    check(
        b["at"]
        < min(
            read(WORK / "history-coverage/counts.json")["at"], read(WORK / "continuity/results.json")["at"]
        ),
        "B chronology",
    )
    for root, data in ((WORK / "exploration", b["extras"]), (WORK, note["sealed"])):
        for k, expected in data.items():
            d = scoped(root, k)
            check(digest(d / "SHA256.json") == expected, "Registration mismatch " + k)
            verify(d)
    first = read(WORK / "verdict/screening.json")
    check(
        first["at"]
        == note["registered"]
        < note["at"]
        < read(WORK / "exploration/cast-01-proof/proof.json")["at"]
        < a["at"],
        "Feedback history",
    )
    check(first["author"] is None and first["independent"] is False, "Unexpected verdict")
    for k in ("md", "json"):
        check(
            digest(ROOT / ("docs/02d-ab-persist-01." + k)) == digest(WORK / ("frozen/plan." + k)),
            "Plan changed",
        )
    return dict(
        a=a["at"],
        a_count=len(a["entries"]),
        a_open=old["at"],
        b=b["at"],
        b_extras=len(b["extras"]),
        qualification=first["at"],
        author_note=note["at"],
        prior_locks=len(note["sealed"]),
    )


def gallery(final):
    base = parse(WORK / "index.html")
    contents = json.loads("".join(base.body))
    if final:
        check(contents == read(WORK / "review/contents.json"), "Published data mismatch")
    urls = set(data_paths(contents))
    targets = {p: scoped(WORK, local(p)) for p in urls}
    check(all(v.is_file() for v in targets.values()), "Missing slide resource")
    rasters = {k: v for k, v in targets.items() if v.suffix.lower() in EXT}
    check(rasters.keys() == contents["sizes"].keys(), "Not all display dimensions are registered")
    for k, p in rasters.items():
        with Image.open(p) as im:
            check(list(im.size) == contents["sizes"][k], "Image size drift")
    for file in ("atelier.js", "catalog.js", "paper.css"):
        check(digest(WEB / file) == digest(WORK / "review" / file), "Wrong asset version")
    return dict(
        data_links=len(urls),
        static_links=len(base.resources),
        rasters=len(rasters),
        sections=len(contents["sections"]),
        sha=digest(WORK / "index.html"),
    )


def additional():
    cards = read(WORK / "showcase/five/manifest.json")
    check(len(cards["rows"]) == 5, "Five pictures missing")
    page = WORK / "showcase/five/five.html"
    check(digest(page) == cards["sha"], "Selection file changed")
    images = re.findall('src="data:image/png;base64,([A-Za-z0-9+/=]+)"', page.read_text(encoding="utf8"))
    for r, payload in zip(cards["rows"], images, strict=True):
        data = base64.b64decode(payload, validate=True)
        check(hashlib.sha256(data).hexdigest() == r["png_hash"], "Different embedded PNG")
        with (
            Image.open(io.BytesIO(data)) as dst,
            Image.open(scoped(WORK / "exploration", r["source"])) as src,
        ):
            check(
                not dst.info
                and dst.size == src.size
                and dst.convert("RGBA").tobytes() == src.convert("RGBA").tobytes(),
                "Selection pixel drift",
            )
    pairs = [
        ("showcase/five/five.html", "showcase/verification-01/check.json", "sha"),
        ("native/pack-01/Atelier-five.zip", "native/pack-01/delivery.json", "sha256"),
        ("native/studio-01/verified.json", "native/pack-01/delivery.json", "grid"),
        ("rehearsal/mix-01/rehearsal.html", "rehearsal/verify-01/verified.json", "sha"),
        ("layers/read-01/layers.html", "page-tests/check-layers-01/verified.json", "html"),
        ("exports/kit-01/qingxi.zip", "exports/proof-01/summary.json", "source"),
        ("revision-test/inspect-01/inspect.html", "revision-test/inspect-01/manifest.json", "page"),
    ]
    saved = {}
    for url, receipt, field in pairs:
        check(digest(WORK / url) == read(WORK / receipt)[field], "Differing release: " + url)
        saved[url] = digest(WORK / url)
    unique = set(read(WORK / "layers/read-01/index.json")["index"])
    check({digest(p) for p in WORK.rglob("*.ora")} == unique, "ORA inventory changed")
    return saved


def mdlinks(md, folder):
    refs = re.findall(r"\]\(([^)\s]+)\)", md)
    check(len(refs) > 4, "Empty review")
    for url in refs:
        p = local(url)
        if p:
            check(scoped(folder, p).is_file(), "Wrong report file: " + p)
    return len(refs)


def finalize(qa, tests, catalog_proof):
    proof = read(WORK / "page-tests" / qa / "verified.json")
    check(not proof["quick"] and not proof["nonlocal_requests"], "Not an offline acceptance")
    for key, p in (
        ("source", "index.html"),
        ("js", "review/atelier.js"),
        ("css", "review/paper.css"),
        ("catalog", "catalog.html"),
        ("catalog_js", "review/catalog.js"),
    ):
        check(proof[key] == digest(WORK / p), "Page changed after test")
    for info in proof["status"].values():
        check(not info["errors"] and not info["requests_failed"] and info["scales"] == 179, "Page fault")
    run = read(WORK / "verification" / tests / "results.json")
    check(all(r["result"] == 0 for r in run["ran"]), "Failed test command")
    for path, expected in run["inputs"].items():
        check(
            digest(scoped(ROOT, path)) == expected == digest(scoped(WORK / "source-code", path)),
            "Source changed " + path,
        )
    shutdown = read(WORK / "shutdown.json")
    for key in ("machine", "events"):
        check(digest(WORK / (key + ".jsonl")) == shutdown[key], "Changed trail")
    checks = read(WORK / "audit.json")
    check(
        checks["workers"] == checks["closed"] == len(shutdown["workers"]) and not checks["remaining"],
        "Open trial",
    )
    check(
        sum(t["layers"] for t in checks["oras"])
        == read(WORK / "page-tests/check-layers-01/verified.json")["count"]["layers"],
        "Layer count changed",
    )
    previous = read(WORK / "verification" / catalog_proof / "inspection.json")
    check(
        previous["catalog"]["decoded_with_pixel_comparison"]
        and previous["catalog"]["catalog"] == proof["catalog"],
        "Missing catalogue decode proof",
    )
    for path in previous["catalog"]["types"]:
        check(path in EXT, "Unknown picture type")
    check(
        digest(WORK / "verify_trial.py") == digest(Path(__file__).with_name("portable.py")),
        "Portable copy drift",
    )
    text = (WORK / "report.md").read_text(encoding="utf8")
    docs = (ROOT / "docs/02d-ab-persist-01-results.md").read_text(encoding="utf8")
    check(text.replace("](./", "](../runs/" + WORK.name + "/") == docs, "Report copies diverged")
    refs = mdlinks(text, WORK)
    return dict(
        source_files=len(run["inputs"]),
        tests=tests,
        test_receipt=digest(WORK / "verification" / tests / "results.json"),
        browser=qa,
        report_links=refs,
        checksum=digest(WORK / "report.md"),
    )


def validate(opts):
    t0 = time.monotonic()
    data = dict(
        guards=guards(), releases=additional(), gallery=gallery(opts.final), catalog=catalog(opts.decode)
    )
    if opts.final:
        data["release"] = finalize(opts.browser, opts.suite, opts.catalog_proof)
    data["at"] = utc()
    data["seconds"] = time.monotonic() - t0
    print({k: v for k, v in data.items() if k != "releases"})
    if opts.save:
        target = scoped(WORK / "verification", opts.save)
        target.mkdir(exist_ok=False)
        save(target / "inspection.json", data)
        seal(target)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--final", action="store_true")
    p.add_argument("--decode", action="store_true")
    p.add_argument("--save")
    p.add_argument("--browser", default="trial-final")
    p.add_argument("--suite", default="suite-03")
    p.add_argument("--catalog-proof", default="pictures-01")
    validate(p.parse_args())
