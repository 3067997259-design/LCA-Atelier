"""P07 F1–F3 acceptance through a real CLI, author loopback HTTP, and independent material checks.

Only the test worker adds a one-shot failure at the application's dispatch audit event.
It may terminate itself, never a PID supplied by another process. All workspaces are throwaway.
"""
from __future__ import annotations

import argparse
import base64
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from copy import deepcopy
import ctypes
from hashlib import sha256
from html.parser import HTMLParser
from io import BytesIO
import json
import os
from pathlib import Path
import secrets
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time

from PIL import Image, ImageChops

V = Path(__file__).resolve().parents[1]
PY = V.parent / ".local" / "atelier-v2" / "runtime" / "python" / "python.exe"
sys.path.insert(0, str(V))
from atelier2.common import Fault
from atelier2.control import visit


def require(value, note):
    if not value:
        raise AssertionError(note)


def sha(data):
    return sha256(data).hexdigest()


def canonical(obj):
    return json.dumps(obj, allow_nan=False, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()


def digest(obj):
    return sha(canonical(obj))


def source():
    paths = [V/"atelier.py", *(V/"atelier2").rglob("*.py"), *(V/"runtime").rglob("*"), Path(__file__)]
    manifest = {path.relative_to(V).as_posix(): sha(path.read_bytes())
                for path in sorted(paths) if path.is_file() and path.suffix != ".pyc"}
    return dict(all=digest(manifest), files={k: v for k, v in manifest.items()
                if "scene" in k or k.endswith(("studio.py", "server.py", "common.py", "journal.py",
                                              "proof_nodes.py", "p07_sequence_acceptance.py"))})


def write(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2)+"\n", encoding="utf-8")


def started(pid):
    """Windows FILETIME guards PID reuse in this test's own child processes."""
    lib = ctypes.WinDLL("kernel32", use_last_error=True)
    lib.OpenProcess.restype = ctypes.c_void_p
    handle = lib.OpenProcess(0x1000, 0, pid)
    if not handle:
        return None
    handle = ctypes.c_void_p(handle)
    try:
        times = [ctypes.c_uint64() for _ in range(4)]
        require(lib.GetProcessTimes(handle, *(ctypes.byref(t) for t in times)), "cannot inspect child start time")
        return times[0].value
    finally:
        lib.CloseHandle(handle)


def local_network(event, args):
    if event in ("socket.bind", "socket.connect", "socket.sendto"):
        host, port = args[-1][:2]
        if host != "127.0.0.1" or not 19340 <= port <= 19359:
            raise PermissionError("sequence test uses only its own loopback ports")
    if event == "socket.getaddrinfo" and args[0] != "127.0.0.1":
        raise PermissionError("DNS is not needed for this test")


def worker():
    """Runs in an isolated child only, against the exact fresh home used by the CLI."""
    from atelier2.server import serve
    home = Path(os.environ["ATELIER_V2_HOME"]).resolve()
    prefix = os.environ["P07_SEQUENCE_MARKER"]
    require(home.is_absolute() and home.parent.name.startswith("p07-sequence-") and home.name == "studio" and
            len(prefix) == 24 and (home.parent / "ownership").read_text("ascii") == prefix, "wrong injection home")
    port = int(os.environ["ATELIER_V2_PORT"])
    require(19340 <= port <= 19359 and home.drive.lower() == "d:", "wrong test coordinates")
    pid = os.getpid()
    born = started(pid)
    require(born is not None, "test child start time missing")
    arm = home.parent / "inject.json"

    def trip(event, args):
        if event != "atelier.dispatch" or not arm.is_file():
            return
        spec = json.loads(arm.read_bytes())
        live = json.loads((home / "instance.json").read_bytes())
        require(spec["marker"] == prefix and spec["home"] == str(home) and started(pid) == born and
                spec["pid"] == pid == live["pid"] and spec["started"] == born and
                spec["port"] == port == live["port"], "test worker identity changed")
        arm.unlink()
        kind = spec["kind"]
        write(home.parent / f"{kind}-receipt.json", dict(run=args[0], pid=pid, started=born,
              stage="atelier.dispatch after acceptance, before engine execution", injection=kind))
        if kind == "failed":
            raise Fault(503, "synthetic_failure", "本机验收子进程在执行前注入一次失败。")
        if kind == "interrupted":
            os._exit(87)
        raise AssertionError("unknown injection")

    sys.addaudithook(trip)
    serve(home, port)


class Server:
    def __init__(self, folder, label, report):
        self.folder, self.home = folder, folder/label
        self.report, self.process, self.live = report, None, None
        self.marker = (folder/"ownership").read_text("ascii")
        self.env = {k: os.environ[k] for k in ("SystemRoot", "WINDIR", "SystemDrive", "ComSpec", "NUMBER_OF_PROCESSORS",
                                                "PROCESSOR_ARCHITECTURE", "PATH", "PATHEXT", "TMP", "TEMP")
                    if k in os.environ}
        self.env.update(ATELIER_V2_HOME=str(self.home), P07_SEQUENCE_MARKER=self.marker,
                        NO_PROXY="127.0.0.1,localhost", PYTHONUTF8="1")

    def cli(self, *words, refused=None):
        args = list(map(str, words))
        command = [str(PY), "-I", "-B", "-X", "utf8", str(V/"atelier.py"), *args, "--json"]
        before = time.monotonic()
        cp = subprocess.run(command, cwd=V, env=self.env, capture_output=True, timeout=180,
                            creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            value = json.loads(cp.stdout)
        except ValueError:
            raise AssertionError(f"invalid CLI reply {args[:2]} rc={cp.returncode}") from None
        self.report["cli"].append(dict(action=" ".join(args[:2]), elapsedMs=round(1000*(time.monotonic()-before)),
                                       exit=cp.returncode, code=value.get("code")))
        if refused is not None:
            require(cp.returncode and not value.get("ok") and value.get("code") == refused,
                    f"{args[:2]} should fail with {refused}, got {value.get('code')}")
        else:
            require(not cp.returncode and value.get("ok"),
                    f"CLI {args[:2]} failed {value.get('code')} {value.get('error')}")
        return value

    def start(self, port, *, inject=False):
        require(self.live is None and self.process is None and 19340 <= port <= 19359, "bad service lifecycle")
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", port))
        self.env["ATELIER_V2_PORT"] = str(port)
        began = time.monotonic()
        if inject:
            require((self.home/"edition.p07").is_file() and not (self.home/"instance.json").exists(), "not stopped")
            self.process = subprocess.Popen([str(PY), "-I", "-B", "-X", "utf8", str(Path(__file__).resolve()),
                                             "--dispatch-test-worker"], cwd=V, env=self.env,
                                             stdin=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
            pid = self.process.pid
            while time.monotonic()-began < 80 and not (self.home/"instance.json").is_file():
                require(self.process.poll() is None, "injection child ended before serving")
                time.sleep(.08)
        else:
            self.info = self.cli("start", "--no-browser")
            self.url = "http://127.0.0.1:"+str(port)
            pid = self.info["pid"]
        info = visit(self.home)
        born = started(pid)
        require(info["pid"] == pid and born and info["port"] == port, "wrong authenticated test instance")
        self.live = dict(pid=pid, started=born, port=port, worker=inject, startupMs=round(1000*(time.monotonic()-began)))
        self.report["services"].append(self.live)

    def verify_owner(self):
        require(self.home.parent == self.folder and self.home.resolve() == self.home and
                self.folder.name.startswith("p07-sequence-") and
                (self.folder/"ownership").read_text("ascii") == self.marker, "test workspace marker changed")
        info = visit(self.home)
        require(self.live and info["pid"] == self.live["pid"] and info["port"] == self.live["port"] and
                started(info["pid"]) == self.live["started"], "unowned process")

    def arm(self, kind):
        self.verify_owner()
        require(self.process is not None and self.process.pid == self.live["pid"], "not an injection child")
        write(self.folder/"inject.json", dict(self.live, home=str(self.home), marker=self.marker, kind=kind))

    def interrupted(self):
        require(self.live and self.process and self.process.wait(timeout=25) == 87, "self-termination did not complete")
        self.live.update(exit=87, stopped=True)
        self.live, self.process = None, None

    def stop(self):
        if self.live is None:
            return
        if self.process is not None and self.process.poll() == 87:
            return self.interrupted()
        self.verify_owner()
        start = time.monotonic()
        result = self.cli("stop")
        require(result["pid"] == self.live["pid"] and result["stopped"], "wrong stop receipt")
        if self.process is not None:
            require(self.process.wait(timeout=20) == 0, "worker did not stop")
        while time.monotonic()-start < 20 and started(self.live["pid"]) == self.live["started"]:
            time.sleep(.04)
        require(started(self.live["pid"]) != self.live["started"] and not (self.home/"instance.json").exists(),
                "test service still alive")
        self.live.update(stopped=True, stopMs=round(1000*(time.monotonic()-start)))
        self.live, self.process = None, None

    def post(self, route, data, refused=None):
        path = "/api/scene/" + route
        start = time.monotonic()
        code = None
        try:
            result = visit(self.home, path, data)
        except Fault as err:
            code = err.code
            if not refused or err.code != refused:
                raise
            return dict(code=err.code, status=err.status)
        finally:
            if route != "strip/show":
                self.report["http"].append(dict(route=route, ms=round((time.monotonic()-start)*1000), code=code))
        require(refused is None, f"{route} expected refusal {refused}")
        return result

    def ledger(self):
        with closing(sqlite3.connect((self.home/"atelier.sqlite").as_uri()+"?mode=ro", uri=True, timeout=5)) as db:
            db.execute("PRAGMA query_only=ON")
            return {name: db.execute("SELECT COUNT(*) FROM "+name).fetchone()[0] for name in
                    ("runs", "external_actions", "scene_records", "scene_projects", "scene_revisions")}

    def strip(self, project, shots, *, flow="shot_card", cases=None, challenge=False):
        args = dict(id=project["id"], rev=project["rev"], shots=shots, flow=flow, flowRev=1, variant="C",
                    cases=cases or {})
        before = self.ledger()
        plan = self.post("strip/plan", args)
        expected_order = [s["id"] for s in project["doc"]["shots"] if s["id"] in shots]
        require(plan["count"] == 0 and plan["digest"] == project["digest"] and
                [i["shot"] for i in plan["items"]] == expected_order, "strip was not sorted by storyboard")
        require(all(i["args"]["scene"]["id"] == project["id"] and
                    i["args"]["scene"]["rev"] == project["rev"] for i in plan["items"]), "selection drift")
        if challenge:
            self.post("strip/create", dict(plan=args, approval="bad"), refused="approval")
        require(self.ledger() == before, "preflight wrote to ledger")
        state = self.post("strip/create", dict(plan=args, approval=plan["approval"]))
        require(state["next"] == 0 and all(i["state"] == "not_started" for i in state["items"]),
                "creating the strip started a drawing")
        self.report["plans"].append(dict(project=project["id"], rev=project["rev"], strip=state["id"],
                                         requested=shots, ordered=expected_order, flow=flow, cost=plan["count"],
                                         approval=plan["approval"], seals=[s["seal"] for s in plan["items"]]))
        return state

    def advance(self, strip, *, race=False):
        index = strip["next"]
        before = self.ledger()
        args = dict(id=strip["id"], rev=strip["rev"], index=index)
        require(type(index) is int, "strip unexpectedly terminal")
        started_at = time.monotonic()
        if race:
            def client(_):
                try:
                    return self.post("strip/next", args)
                except Fault as e:
                    return dict(code=e.code)
            with ThreadPoolExecutor(max_workers=2) as pool:
                replies = list(pool.map(client, range(2)))
            require(sum(r.get("code") == "conflict" for r in replies) == 1 and
                    sum(r.get("rev") == strip["rev"]+1 for r in replies) == 1,
                    f"race status {[s.get('code') for s in replies]}")
            self.report["cases"]["cursorRace"] = dict(clients=2, accepted=1, conflict=1)
        else:
            self.post("strip/next", args)
        while True:
            updated = self.post("strip/show", dict(id=strip["id"]))
            status = updated["items"][index]["state"]
            if status not in ("queued", "running"):
                break
            require(time.monotonic()-started_at < 95, "local strip timeout")
            time.sleep(.12)
        require(updated["rev"] == strip["rev"]+1, "accepted twice")
        require(all(i["state"] == "not_started" for i in updated["items"][index+1:]), "unexpected auto-run")
        after = self.ledger()
        require(after["runs"] == before["runs"]+1 and after["scene_records"] == before["scene_records"]+1 and
                not after["external_actions"], "wrong run/ledger delta")
        self.post("strip/next", args, refused="conflict")
        require(self.ledger() == after, "cursor replay inserted another run")
        self.report["steps"].append(dict(strip=strip["id"], index=index, state=status,
                                          shot=updated["items"][index]["shot"], run=updated["items"][index]["run"],
                                          elapsedMs=round(1000*(time.monotonic()-started_at)), ledger=after))
        return updated

    def snapshot(self, item, *, png=True):
        key = item["run"]
        detail = visit(self.home, "/api/runs/"+key)
        snap = detail["sceneBinding"]["snapshot"]
        require(detail["id"] == key and item["state"] == detail["state"] and
                item["shot"] == snap["shot"] and not detail["actions"], "wrong run or unexpected actions")
        if png:
            blob, mime = visit(self.home, "/api/runs/"+key+"/image")
            require(mime == "image/png" and sha(blob) == item["sha256"] == detail["sha256"], "wrong image")
        else:
            blob = b""
        return snap, blob, detail


class Pages(HTMLParser):
    """Read data URLs and visible text without opening a browser or running scripts."""
    def __init__(self):
        super().__init__()
        self.docs, self.plates, self.rows = [], [], []
        self.csp, self.active = "", False

    def handle_starttag(self, tag, attrs):
        require(tag not in ("script", "iframe", "object", "embed", "form", "link"), "active HTML in report")
        attrs = dict(attrs)
        require(not any(k.startswith("on") for k in attrs), "event handler in report")
        if tag == "meta" and attrs.get("http-equiv") == "Content-Security-Policy":
            self.csp = attrs["content"]
        if tag == "article":
            self.active = True
            self.rows.append([])
        for key in ("src", "href"):
            if key not in attrs:
                continue
            prefix, _, raw = attrs[key].partition(",")
            require(prefix in ("data:application/json;base64", "data:image/png;base64"), "external URL")
            blob = base64.b64decode(raw, validate=True)
            if prefix.startswith("data:image"):
                self.plates.append(blob)
            else:
                self.docs.append(json.loads(blob))

    def handle_endtag(self, tag):
        if tag == "article":
            self.active = False

    def handle_data(self, value):
        if self.active and value.strip():
            self.rows[-1].append(value.strip())


def rgb(blob):
    with Image.open(BytesIO(blob)) as im:
        require(im.format == "PNG", "PNG required")
        return im.convert("RGB")


def montage(app, project, folder):
    key, rev = project["id"], project["rev"]
    result = app.post("montage", dict(id=key, rev=rev))
    output = folder/(key+".json")
    info = app.cli("scene", "export", key, "--rev", rev, "--file", output)
    doc = json.loads(output.read_bytes())
    require(info["file_sha256"] == sha(output.read_bytes()), "CLI export hash drift")
    parse = Pages()
    parse.feed(result["html"])
    parse.close()
    require(len(parse.docs) == 1 and digest(parse.docs[0]) == result["digest"] == digest(doc),
            "offline embedded JSON differs from CLI export")
    require(len(parse.rows) == len(parse.plates) == result["count"] == len(doc["shots"]), "missing montage row")
    require("default-src 'none'" in parse.csp and "img-src data:" in parse.csp, "report CSP missing")
    for plate, shot, rows in zip(parse.plates, doc["shots"], parse.rows):
        with rgb(plate) as im:
            require(im.size == (900, 600), "unexpected offline image size")
        text = " ".join(rows)
        require(shot["id"] in text and sha(plate)[:20] in text and shot["request"] in text,
                "wrong or mislabeled plate")
    page = folder/(key+".html")
    page.write_bytes(result["html"].encode())
    app.report["montages"].append(dict(project=key, count=result["count"], file=page.name, bytes=page.stat().st_size,
                                        json=output.name, htmlSHA=sha(page.read_bytes()), content=result["digest"],
                                        plates=[sha(raw) for raw in parse.plates]))
    return doc, parse


def projection(blob):
    with rgb(blob) as im:
        scale = im.width/1200
        left, right = [], []
        for x in (223, 1075):
            points = [im.getpixel((round((x+dx)*scale), round((145+dy)*scale)))
                      for dx in range(-11, 12) for dy in range(-9, 10)]
            (left if x == 223 else right).extend(points)
        return [sum(r > 245 and 234 <= g <= 250 and 180 <= b <= 201 for r, g, b in side)
                for side in (left, right)]


def crease(earlier, later):
    with rgb(earlier) as a, rgb(later) as b:
        bounds = ImageChops.difference(a, b).getbbox()
        require(bounds and a.size == b.size, "crease not changed or inconsistent frame sizes")
        x0, y0, x1, y1 = [round(v*1200/a.width) for v in bounds]
        require(554 < x0 < 640 and 120 < y0 < 210 and x1 < 670 and y1 < 252, "change outside crease")
        return bounds


def establish(app, folder):
    cases = app.report["cases"]
    row = app.cli("scene", "new", "--id", "aisle", "--sample", "library", "--title", "藏书楼 · 四幕")
    before = row["doc"]
    original = digest(before)
    require([s["step"] for s in before["shots"]] == [1, 2, 3, 4] and
            [s.get("previous") for s in before["shots"]] == [None, "reach", "take", "offer"] and
            set(s["view"] for s in before["shots"]) == {"first_person", "third_person"}, "bad source chronology")
    augmented = deepcopy(before)
    extra = deepcopy(augmented["shots"][1])
    extra.update(id="inspect", title="看一眼封面", request="她停了一下，看了看海鸟纹样。", previous="take", step=3)
    augmented["shots"][2].update(previous="inspect", step=4)
    augmented["shots"][3]["step"] = 5
    augmented["shots"].insert(2, extra)
    modified = app.post("save", dict(id="aisle", rev=1, doc=augmented))
    require(modified["rev"] == 2 and app.cli("scene", "validate", "aisle")["valid"], "insert did not validate")
    check = app.cli("scene", "show", "aisle")
    require(digest(check["doc"]) == digest(augmented), "HTTP/CLI disagreement")
    app.cli("scene", "edit", "aisle", "--expect", 1, "--set", "title=过期修订", refused="conflict")
    active = deepcopy(before)
    active["shots"][3]["locked"] = True
    active["shots"][0]["facts"].append(dict(id="secret", subject="copy-a", property="作者专用",
                                            status="confirmed", use="local_only", value="UNPUBLISHED_NOTE"))
    base = app.post("save", dict(id="aisle", rev=2, doc=active))
    require(base["rev"] == 3 and digest(app.post("get", dict(id="aisle", rev=1))["doc"]) == original,
            "editing overwrote r1")
    app.cli("scene", "edit", "aisle", "--expect", 3, "--set", "shots.3.request=改写锁定幕", refused="scene_locked")
    app.post("strip/plan", dict(id="aisle", rev=3, shots=["offer", "offer"], flow="shot_card", flowRev=1),
             refused="invalid")
    app.post("strip/plan", dict(id="aisle", rev=3, shots=["unknown"], flow="shot_card", flowRev=1),
             refused="scene_scope")
    cases["editing"] = dict(versions=[1, 2, 3], counts=[4, 5, 4], inserted=digest(augmented), first=original,
                            current=base["digest"], staleWrite="conflict", locked="scene_locked")
    main = app.strip(base, ["offer", "catch", "take", "reach"], challenge=True)
    print("F1 initial four-shot plan", flush=True)
    original_frames = []
    for idx, (shot, owner, version) in enumerate(zip(("reach", "take", "offer", "catch"),
                                                     (None, "qingxi", "qingxi", "taozi"), (1, 2, 2, 3))):
        main = app.advance(main, race=idx == 0)
        entry = main["items"][idx]
        snap, png, run = app.snapshot(entry)
        compiled = snap["compiled"]
        require(snap["id"] == "aisle" and snap["rev"] == 3 and snap["step"] == idx+1 and
                snap["shot"] == shot and run["flow"] == "shot_card", "wrong strip order")
        require(snap["event"] == "visit-02" and snap["branch"] == "main" and snap["digest"] == base["digest"],
                "scene substitution")
        require("UNPUBLISHED_NOTE" not in str(run), "local-only fact reached workflow")
        prop = next(p for p in compiled["geometry"]["props"] if p["id"] == "copy-a")
        require(prop["holder"] == owner and prop["version"] == version and
                prop["location"] == ("shelf" if owner is None else "hand"), "holder/position drift")
        selected = [s["id"] for s in compiled["selection"]]
        require(("taozi" in selected) == (idx >= 2) and selected[-2:] == ["library-a", "copy-a"],
                "selection order / hidden observer")
        require(snap["previous"] == active["shots"][idx]["previous"] and run["counts"]["draws"] == 1,
                "wrong predecessor or draw count")
        original_frames.append(dict(run=entry["run"], shot=shot, sha256=sha(png), trace=digest(run["trace"]),
                                    state=entry["state"], selected=selected, holder=owner, version=version))
        print("F1", shot, entry["state"], flush=True)
    require(main["state"] == "completed" and len(set(r["sha256"] for r in original_frames)) == 4,
            "four shots should be independently recognizable")
    cases["fourShots"] = original_frames
    exported, pages = montage(app, base, folder)
    require("UNPUBLISHED_NOTE" not in str(exported) and "UNPUBLISHED_NOTE" not in str(pages.rows),
            "local note in exported report")
    require(any("→" in word for word in pages.rows[2]+pages.rows[3]), "missing visual differences")
    cases["firstExport"] = dict(embeddedSame=True, onlyLocal=True, hiddenNoteAbsent=True)
    return base, original_frames


def branch(app, base, originals, folder):
    cases = app.report["cases"]
    prior = app.ledger()
    modified = deepcopy(base["doc"])
    modified["shots"][1]["props"][0]["cover"] = "#C44332"
    modified["shots"][1]["cast"][1]["outfit"] = "莓红雨衣"
    args = dict(id=base["id"], rev=base["rev"], branch="vermilion", doc=modified, fromShot="take")
    preview = app.post("propagate", args)
    require(preview["affected"] == ["take", "offer"] and preview["reused"] == ["reach", "catch"],
            "branch overran manual lock or prefix")
    require({(e["shot"], e["field"], e["code"]) for e in preview["choices"]} ==
            {("catch", "cover", "locked"), ("catch", "outfit", "locked")}, "conflict list inaccurate")
    require(app.ledger() == prior, "propagation auto-saved or reran")
    illegal = deepcopy(preview["doc"])
    illegal["shots"][0]["request"] += "改动前序"
    app.post("copy", dict(args, doc=illegal), refused="scene_prefix")
    illegal = deepcopy(preview["doc"])
    illegal["shots"][3]["props"][0]["cover"] = "#DEAD00"
    app.post("copy", dict(args, doc=illegal), refused="scene_locked")
    fork = app.post("copy", dict(args, doc=preview["doc"], newId="aside"))
    require(fork["parent"]["id"] == base["id"] and fork["parent"]["digest"] == base["digest"] and
            fork["parent"]["fromShot"] == "take", "parent revision lost")
    delta = [s["id"] for s, original in zip(fork["doc"]["shots"], base["doc"]["shots"])
             if canonical(s) != canonical(original)]
    require(delta == ["take", "offer"], "unexpected changes in fork")
    strip = app.strip(fork, ["take"])
    final = app.advance(strip)
    entry = final["items"][0]
    snap, png, run = app.snapshot(entry)
    require(snap["branch"] == "vermilion" and run["counts"]["draws"] == 1 and
            snap["previous"] == "reach" and snap["compiled"]["geometry"]["props"][0]["cover"] == "#C44332",
            "fork did not use chosen cover")
    require("莓红雨衣" in snap["compiled"]["draw"] and sha(png) != originals[1]["sha256"],
            "fork prompt or pixels did not change")
    with rgb(png) as image:
        changed = image.getcolors(maxcolors=image.width*image.height)
        changed = sum(n for n, colour in changed if colour == (196, 67, 50))
    require(changed > 100, "new cover pigment not present in delivered pixels")
    require(len(app.cli("scene", "runs", "aside")["runs"]) == 1 and app.ledger()["runs"] == prior["runs"]+1,
            "reran an unselected shot")
    require(app.post("get", dict(id=base["id"])) == {k: v for k, v in base.items() if k != "ok"},
            "fork altered original project")
    cases["branch"] = dict(affected=delta, unchanged=preview["reused"], choices=preview["choices"],
                           fork=fork["digest"], parent=fork["parent"], delivered=entry["sha256"],
                           original=originals[1]["sha256"], changedPigmentPixels=changed,
                           requested=["take"], actual=[entry["shot"]], noPrecedingImage=True,
                           externalBefore=prior["external_actions"], externalAfter=app.ledger()["external_actions"])
    montage(app, fork, folder)
    different = app.cli("scene", "new", "--sample", "other", "--id", "second_copy")
    c = app.cli("scene", "compile", different["id"], "--shot", "take")
    alt = {p["id"]: p for p in c["geometry"]["props"]}
    require(alt["copy-a"]["holder"] is None and alt["copy-b"]["holder"] == "qingxi" and
            alt["copy-b"]["identity"] == "different", "same-model books merged")
    cases["differentCopy"] = {k: dict(holder=p["holder"], identity=p["identity"]) for k, p in alt.items()}
    old = app.cli("scene", "show", base["id"], "--rev", base["rev"])
    require(digest(old["doc"]) == base["digest"], "cross-project write")
    print("F2 one selected rerun, prefix and lock preserved", flush=True)
    return fork


def stage_time(app, folder):
    cases = app.report["cases"]
    reverse = app.cli("scene", "new", "--sample", "reverse", "--id", "wall")
    offline, pages = montage(app, reverse, folder)
    walls = []
    strip = app.strip(reverse, ["back", "front"])
    for i, side in enumerate(("left", "right")):
        strip = app.advance(strip)
        snap, png, _ = app.snapshot(strip["items"][i])
        w = snap["compiled"]["geometry"]["window"]
        require(w["wall"] == "west" and w["screen"] == side, "window wall or screen side drifted")
        first, second = projection(png), projection(pages.plates[i])
        require(all(counts[i] > 300 and counts[1-i] < 15 for counts in (first, second)),
                f"wrong sun position: {first} vs {second}")
        walls.append(dict(shot=snap["shot"], wall=w["wall"], expected=side, image=sha(png),
                          sunSamples=first, offlineSunSamples=second))
    cases["reverse"] = walls
    require(offline["shots"][1]["previous"] == "front", "reverse predecessor missing")
    print("F3 reverse wall positions", flush=True)
    page = app.cli("scene", "new", "--sample", "bookmark", "--id", "pages")
    source_doc = page["doc"]
    defective = deepcopy(source_doc)
    defective["shots"][2]["previous"] = "day64"
    errors = app.post("validate", dict(doc=defective))["issues"]
    require(any(e["code"] == "future_reference" and e["shot"] == "lookback" for e in errors),
            "future visual state accepted in the earlier observation")
    preview = app.post("compile", dict(doc=defective, shot="lookback"))
    require(not preview["ready"], "lookback about to render despite future predecessor")
    edited = deepcopy(source_doc)
    edited["shots"][1]["props"][0]["cover"] = "#914A39"
    flow = app.post("propagate", dict(id="pages", rev=1, doc=edited, branch="later", fromShot="day64"))
    require(flow["affected"] == ["day64", "today"] and flow["reused"] == ["day13", "lookback"],
            "lookback reads later material")
    doc, history = montage(app, page, folder)
    require("day64" not in str(history.rows[2]) and "day13" in str(history.rows[2]), "wrong lookback predecessor")
    order = ("day13", "day64", "lookback", "today")
    timeline = app.strip(page, list(order))
    materials, dates = [], []
    for i, expected in enumerate(((13, 13, False, 1), (64, 64, True, 2), (100, 13, False, 1), (100, 100, True, 2))):
        timeline = app.advance(timeline)
        snap, png, _ = app.snapshot(timeline["items"][i])
        prop = snap["compiled"]["geometry"]["props"][0]
        actual = (snap["day"], snap["asOfDay"], prop["crease"], prop["version"])
        require(expected == actual and snap["shot"] == order[i] and prop["id"] == "bookmark-a",
                "date or bookmark appearance wrong")
        require(("有折痕" in snap["compiled"]["draw"]) == expected[2], "prompt differs from expected crease")
        materials.append(png)
        dates.append(dict(shot=snap["shot"], day=actual[0], asOfDay=actual[1], crease=actual[2],
                          version=actual[3], png=sha(png), earlier=snap["previous"]))
    for blobs in (materials, history.plates):
        require(blobs[0] == blobs[2] and blobs[1] == blobs[3] and blobs[0] != blobs[1], "timeline pixel drift")
    cases["bookmarks"] = dict(dates=dates, sourceBounds=crease(*materials[:2]), offlineBounds=crease(*history.plates[:2]),
                              changes=flow["affected"], unchanged=flow["reused"], futureReferenceDenied=True)
    require(doc == source_doc, "clean project export drift")
    print("F3 times, hashes and crease bounds", flush=True)
    return page


def review_failure(app, base):
    item = app.strip(base, ["take", "offer", "catch"], flow="shot_audit", cases={"offer": "reject"})
    item = app.advance(item)
    require(item["state"] == "ready" and item["next"] == 1, "next frame did not wait for a decision")
    item = app.advance(item)
    require(item["state"] == "rejected" and item["next"] is None and
            [i["state"] for i in item["items"]] == ["delivered", "rejected", "not_started"],
            "rejected image propagated")
    _, _, detail = app.snapshot(item["items"][1], png=False)
    groups = detail["reviewBatches"]
    require(len(groups) == 3 and all(not g["accepted"] for g in groups) and "sha256" not in detail,
            "unapproved final image delivered")
    app.post("strip/next", dict(id=item["id"], rev=item["rev"], index=2), refused="conflict")
    app.report["cases"]["allRejected"] = dict(strip=item["id"], states=[i["state"] for i in item["items"]],
        votes=[dict(stage=g["stage"], seats=g["seatCount"], accepted=g["accepted"]) for g in groups],
        counts=detail["counts"])
    print("F2 previous success and paused rejection", flush=True)
    return item


def recover(app, base, decision, originals):
    # These two groups deliberately share neither runs nor cursor state.
    one = app.strip(base, ["take", "offer", "catch"])
    two = app.strip(base, ["reach", "take", "offer"])
    one, two = app.advance(one), app.advance(two)
    before = app.ledger()
    app.stop()
    app.start(19341, inject=True)
    require(app.post("strip/show", dict(id=decision["id"])) == decision and app.ledger() == before,
            "reopening automatically advanced a stopped sequence")
    app.arm("failed")
    failed = app.advance(one)
    receipt1 = json.loads((app.folder/"failed-receipt.json").read_bytes())
    require(failed["state"] == "failed" and receipt1["run"] == failed["items"][1]["run"] and
            [i["state"] for i in failed["items"]] == ["delivered", "failed", "not_started"], "failure cursor drift")
    app.arm("interrupted")
    try:
        app.post("strip/next", dict(id=two["id"], rev=two["rev"], index=two["next"]))
    except Fault as err:
        require(err.code in ("unavailable", "bad_json"), f"unexpected interrupted response {err.code}")
    app.interrupted()
    receipt2 = json.loads((app.folder/"interrupted-receipt.json").read_bytes())
    app.start(19342)
    pending = app.post("strip/show", dict(id=two["id"]))
    require(receipt2["run"] == pending["items"][1]["run"] and pending["state"] == "unknown" and
            [i["state"] for i in pending["items"]] == ["delivered", "unknown", "not_started"],
            "aborted job silently retried or marked definitive")
    require(app.post("strip/show", dict(id=one["id"])) == failed, "failed strip changed after restart")
    rows = {k["id"]: k for k in app.post("strip/list", dict(id=base["id"]))["strips"]}
    for item in (failed, pending, decision):
        require(rows[item["id"]] == item, "history listing differs from status")
        app.post("strip/next", dict(id=item["id"], rev=item["rev"], index=2), refused="conflict")
    old = app.ledger()
    require(old["runs"] == before["runs"]+2 and old["scene_records"] == before["scene_records"]+2 and
            old["external_actions"] == 0, "extra job was accepted on recovery")
    for item in originals:
        _, png, detail = app.snapshot(item)
        require(sha(png) == item["sha256"] and digest(detail["trace"]) == item["trace"],
                "source image or trace changed after branch, failure or restart")
    require(app.post("get", dict(id=base["id"]))["digest"] == base["digest"], "old branch changed")
    require(app.ledger() == old, "read-only status changed ledger")
    app.report["cases"]["recovery"] = dict(injectionScope="self-only test server, no change to product code",
            failed=receipt1, interrupted=receipt2, before=before, after=old,
            failedStates=[i["state"] for i in failed["items"]], pendingStates=[i["state"] for i in pending["items"]],
            noRetries=True, originalTracesUnchanged=len(originals), originalPNGsUnchanged=len(originals))
    print("F2 registered failure and interrupted dispatch distinguished after restart", flush=True)


def reopen(app, folder, fork, page):
    imported = []
    for label in ("aisle", "aside", "wall", "pages"):
        file = folder/(label+".json")
        row = app.cli("scene", "import", "--file", file, "--id", label)
        expected = digest(json.loads(file.read_bytes()))
        require(row["digest"] == expected == digest(row["doc"]) and row["origin"] == "imported" and
                row["doc"]["distribution"] == "local_only" and row["rev"] == 1, "fresh import drift")
        require(not app.cli("scene", "runs", label)["runs"], "portable JSON silently transferred a run")
        imported.append(dict(id=label, digest=expected))
    reruns = []
    cases = app.report["cases"]
    for project, shot, expected in ((fork, "take", cases["branch"]["delivered"]),
                                    (page, "lookback", cases["bookmarks"]["dates"][0]["png"])):
        item = app.cli("scene", "run", project["id"], "--rev", 1, "--shot", shot, "--flow", "shot_card")
        result = app.cli("run", "show", item["id"], "--wait", "70")
        require(result["state"] == "delivered" and result["sha256"] == expected and not result["actions"],
                "fresh import changed pixels")
        reruns.append(dict(project=project["id"], shot=shot, original=expected, delivered=result["sha256"]))
    cases["newWorkspace"] = dict(imports=imported, replay=reruns, ledger=app.ledger())
    print("F3 four portable projects reopened and two scene PNGs reproduced", flush=True)


def bench_commands(app, folder):
    """Exercise the installed CLI's strip and local-patch families without doing an author adoption."""
    cli = app.cli
    cases = app.report["cases"]
    scene = cli("scene", "new", "--id", "bench", "--sample", "library")
    args = ["bench", "--rev", 1, "--shot", "offer", "--shot", "take", "--flow", "shot_card", "--flow-rev", 1]
    before = app.ledger()
    cli("strip", "plan", *args, "--case", "catch=main", refused="case")
    plan = cli("strip", "plan", *args)
    require(plan["count"] == 0 and [item["shot"] for item in plan["items"]] == ["take", "offer"],
            "CLI did not normalize script order")
    cli("strip", "create", *args, "--approval", "mismatch", refused="approval")
    require(before == app.ledger(), "preview or invalid approval wrote to ledger")
    row = cli("strip", "create", *args, "--approval", plan["approval"])
    require(row["next"] == 0 and len(cli("strip", "list", "--project", "bench")["strips"]) == 1,
            "CLI did not create the selected strip")
    cursor = row["id"]
    cli("strip", "next", cursor, "--expect", 1, "--index", 1, refused="conflict")
    for i in range(2):
        row = cli("strip", "next", cursor, "--expect", row["rev"], "--index", i, "--wait", 70)
        require(row["items"][i]["state"] == "delivered", "CLI cursor failed")
    require(row["state"] == "completed" and cli("strip", "show", cursor)["items"] == row["items"],
            "CLI cursor changed on inspection")
    cli("strip", "next", cursor, "--expect", 2, "--index", 1, refused="conflict")
    require(app.ledger()["runs"] == before["runs"]+2 and app.ledger()["external_actions"] == 0, "CLI duplicate run")
    cases["strip"] = dict(ordered=[x["shot"] for x in row["items"]], actual=[i["state"] for i in row["items"]],
                          approval=plan["approval"], cursorRev=row["rev"], zeroProviderActions=True)
    take, offer = row["items"]
    source, target = take["run"], offer["run"]
    cli("patch", "new", source, "--name", "错误", "--box", 0, 0, 1200, 800, refused="patch_box")
    prior, _, _ = app.snapshot(take)
    cx,cy = prior["compiled"]["geometry"]["props"][0]["centrePx"]
    donor = cli("patch", "new", source, "--name", "甲册 · 取下", "--box", round(cx)-28, round(cy)-18, 56, 36,
                "--target", "copy-a")
    entry = cli("patch", "new", target, "--name", "甲册 · 递出", "--box", 565, 390, 68, 47, "--target", "copy-a")
    key = entry["id"]
    require(len(cli("patch", "list", "--project", "bench")["patches"]) == 2, "wrong patch inventory")
    tinted = cli("patch", "revise", key, "--expect", 1, "--colour", "#b12740", "--strength", .5)
    cli("patch", "revise", key, "--expect", 1, "--colour", "#b12740", refused="conflict")
    cli("patch", "revise", donor["id"], "--expect", 1, "--replacement", key, "--source-rev", 2,
        refused="patch_time")
    replaced = cli("patch", "revise", key, "--expect", 2, "--replacement", donor["id"], "--source-rev", 1)
    snapshot = app.ledger()
    proposal = folder/"draft.json"
    result = cli("patch", "proposal", key, "--expect", 3, "--description", "纸质封面试色，等待作者决定",
                 "--file", proposal)
    require(not result["submitted"] and not result["worldWrite"] and app.ledger() == snapshot and
            json.loads(proposal.read_bytes())["state"] == "unsubmitted", "CLI committed proposal")
    require(cli("patch", "adoption", target)["state"] == "unrated", "implicit adoption")
    chosen = cli("patch", "adopt", target, "--expect", 0, "--state", "adopted", "--source", "simulated")
    require(chosen["adopted"] is True and chosen["source"] == "simulated", "decision source omitted")
    result = cli("patch", "adopt", target, "--expect", 1, "--state", "withdrawn", "--source", "simulated")
    require(result["adopted"] is None and result["state"] == "withdrawn", "withdrawal became negative decision")
    unavailable = cli("patch", "revoke", key, "--expect", 3)
    require(not unavailable["reusable"], "revoked an enabled asset without effect")
    restored = cli("patch", "switch", key, "--expect", 4, "--target-rev", 1)
    require(cli("patch", "show", key, "--rev", 2)["image"] == tinted["image"], "historical source lost")
    hashes = {}
    for asset in (entry, tinted, replaced, restored):
        revision = asset["rev"]
        dest = folder/f"visual-r{revision}.png"
        meta = cli("patch", "image", key, "--rev", revision, "--part", "result", "--file", dest)
        require(sha(dest.read_bytes()) == meta["file_sha256"] == asset["result"]["sha256"], "wrong CLI image")
        hashes[f"r{revision}"] = meta["file_sha256"]
    require(hashes["r1"] == hashes["r5"] == offer["sha256"] and len(set(hashes.values())) == 3, "restore failed")
    with rgb((folder/"visual-r1.png").read_bytes()) as original:
        for n in (2, 3):
            with rgb((folder/f"visual-r{n}.png").read_bytes()) as altered:
                delta = ImageChops.difference(original, altered).getbbox()
                require(delta and delta[0] >= 565 and delta[1] >= 390 and delta[2] <= 633 and delta[3] <= 437,
                        "CLI changed protected pixels")
    cases["patch"] = dict(outputs=hashes, current=restored["rev"], proposal="unsubmitted", localDecision="simulated",
                          finalDecision="withdrawn", authorDecisions=0, protectedPixels=956804)
    print("CLI strip and patch command families", flush=True)
    # Twenty-four individually embedded panels exceed the original 4 MiB response limit.
    large = deepcopy(scene["doc"])
    large["shots"] = []
    for i in range(24):
        item = deepcopy(scene["doc"]["shots"][i%4])
        item.update(id=f"page-{i:02}", step=i+1, previous=f"page-{i-1:02}" if i else None, time=f"17:{i:02}",
                    title=f"本地画册 · {i+1}", request=f"场景 {i+1} · 角度 < 45° & 风格保持。"+item["request"])
        large["shots"].append(item)
    file = app.folder/"large.json"
    write(file, large)
    cli("scene", "import", "--id", "large", "--file", file)
    before = app.ledger()
    page = app.folder/"24 幕画册.html"
    info = cli("strip", "export", "large", "--rev", 1, "--file", page)
    size = page.stat().st_size
    require(size > 4194304 and size == info["bytes"] and sha(page.read_bytes()) == info["file_sha256"],
            "24-frame report not complete or did not test large response")
    pages = Pages()
    pages.feed(page.read_text("utf-8"))
    pages.close()
    require(len(pages.docs) == 1 and pages.docs[0] == large and len(pages.rows) == len(pages.plates) == 24,
            "large report truncation")
    for i, rows in enumerate(pages.rows):
        require(large["shots"][i]["request"] in rows and sha(pages.plates[i])[:20] in str(rows),
                "24-frame plate or escaped request drift")
    require(before == app.ledger(), "export modified ledger")
    cases["largeExport"] = dict(count=info["count"], bytes=size, reportHash=info["file_sha256"],
                                contentHash=info["digest"], expected=digest(large), writes=0,
                                retained="metadata only to avoid duplicating 24 synthetic PNGs")
    too_many = deepcopy(large)
    too_many["shots"].append(dict(too_many["shots"][-1], id="last", step=25, previous="page-23"))
    app.post("save", dict(id="large", rev=1, doc=too_many))
    excess = app.folder/"25.html"
    cli("strip", "export", "large", "--rev", 2, "--file", excess, refused="limits")
    require(not excess.exists(), "oversize file left on disk")
    cases["largeExport"]["rejected25"] = "limits"
    print("CLI 24-frame report", size, flush=True)


def run(root, out, prefix_only, bench_only):
    marker = secrets.token_hex(12)
    (root/"ownership").write_text(marker, encoding="ascii")
    folder = root/"reports"
    folder.mkdir()
    manifest = source()
    report = dict(type="native CLI and authenticated local HTTP, read-only SQLite counts and PNG/HTML oracle",
                  source=manifest, services=[], cli=[], http=[], cases={}, plans=[], steps=[], montages=[])
    timestamp = time.monotonic()
    app = Server(root, "studio", report)
    other = Server(root, "reopened", report)
    try:
        if bench_only:
            app.start(19347)
            bench_commands(app, folder)
        else:
            app.start(19340)
            base, originals = establish(app, folder)
            fork = branch(app, base, originals, folder)
        if not bench_only and not prefix_only:
            page = stage_time(app, folder)
            decision = review_failure(app, base)
            recover(app, base, decision, originals)
            app.stop()
            other.start(19343)
            reopen(other, folder, fork, page)
            other.stop()
        require(manifest == source(), "sources changed during test, repeat against a stable candidate")
        report.update(status="prefix-only" if prefix_only else "pass",
                      limits="Synthetic, single-machine, local Studio and NodeTool. No model, world or author opinion.")
    except BaseException as issue:
        report.update(status="failed", error=type(issue).__name__,
                      code=issue.code if type(issue) is Fault else "assertion")
        raise
    finally:
        try:
            app.stop()
            other.stop()
        finally:
            report.update(seconds=round(time.monotonic()-timestamp, 3),
                          stopped=all(i.get("stopped") for i in report["services"]))
            if out:
                write(out/"records.json", report)
                if report.get("status") == "pass":
                    for path in folder.iterdir():
                        (out/path.name).write_bytes(path.read_bytes())
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--prefix-only", action="store_true")
    group.add_argument("--bench-only", action="store_true", help="exercise CLI strip and patch, including 24-frame export")
    parser.add_argument("--dispatch-test-worker", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    require(Path(sys.executable).resolve() == PY.resolve(), "use the adjacent private Python runtime")
    sys.addaudithook(local_network)
    if args.dispatch_test_worker:
        worker()
        return
    scratch = Path(os.environ["TEMP"]).resolve()
    require(scratch.drive.lower() == "d:" and scratch == Path(os.environ["TMP"]).resolve(),
            "use a dedicated D: TEMP/TMP folder for this local test")
    if args.out:
        args.out.mkdir(exist_ok=False)
    with tempfile.TemporaryDirectory(prefix="p07-sequence-", dir=scratch) as temp:
        result = run(Path(temp).resolve(), args.out, args.prefix_only, args.bench_only)
    print(json.dumps(dict(status=result["status"], seconds=result["seconds"], cases=len(result["cases"]),
                          stopped=result["stopped"])))


if __name__ == "__main__":
    main()
