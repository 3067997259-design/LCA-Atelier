"""Black-box Render.cmd checks. No service, database or provider imports.

Running this file directly exercises only a fresh offline workspace. The
isolated integration harness can supply a published test workspace to World.
"""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import time


PRODUCT = Path(__file__).resolve().parents[1]


def require(test, label):
    if not test:
        raise AssertionError(label)


def encoded(data):
    return json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def read_json(path):
    return json.loads(path.read_bytes())


class Caller:
    """A caller only knows the client program, an isolated home, and its own output."""

    def __init__(self, home, work, out):
        self.home, self.work, self.out = map(Path.resolve, (home, work, out))
        protected = [root / "data" / "atelier-v2" for root in (PRODUCT.parent, PRODUCT.parent.parent)]
        for path in (self.home, self.work, self.out):
            require(path.is_absolute() and not any(path.is_relative_to(root) for root in protected),
                    "refusing an author workspace")
        self.work.mkdir(parents=True, exist_ok=False)
        self.out.mkdir(parents=True, exist_ok=False)
        self.env = {name: os.environ[name] for name in ("SYSTEMROOT", "WINDIR", "LOCALAPPDATA",
                                                       "APPDATA", "USERPROFILE", "COMSPEC") if name in os.environ}
        self.env.update(TEMP=str(self.work), TMP=str(self.work), ATELIER_V2_HOME=str(self.home))
        self.start = time.monotonic()
        self.calls = []

    def invoke(self, case, *args, body=None, expect=0):
        command = [str(PRODUCT / "Render.cmd"), *args, "--json"]
        if body is not None:
            command.append("--body-stdin")
        before = time.monotonic()
        result = subprocess.run(command, cwd=self.work, env=self.env, creationflags=subprocess.CREATE_NO_WINDOW,
                                input=body if isinstance(body, bytes) else encoded(body) if body is not None else b"",
                                capture_output=True, timeout=20)
        end = time.monotonic()
        require(not result.stderr and len(result.stdout.splitlines()) == 1 and result.stdout.isascii(),
                case + " one line, safe on Windows console code pages")
        receipt = json.loads(result.stdout)
        record = dict(case=case, exit=result.returncode, start_ms=round((before - self.start) * 1000),
                      elapsed_ms=round((end - before) * 1000))
        for field in ("ok", "id", "release", "state", "http", "ready", "width", "height", "sha256",
                      "recordedState", "code", "cause"):
            if field in receipt:
                record[field] = receipt[field]
        self.calls.append(record)
        with (self.out / "client.jsonl").open("ab") as log:
            log.write(encoded(record) + b"\n")
        require(result.returncode == expect and receipt["ok"] == (expect == 0), case + " exit")
        return receipt


class World:
    """Synthetic events only. An old image can never replace the active scene."""

    def __init__(self, caller):
        self.cli = caller
        self.active = None
        self.current_image = None
        self.events = []

    def advance(self, event_id, revision):
        self.active = (event_id, revision)
        self.current_image = None
        self.events.append({"advance": self.active})

    def submit(self, request, *, expect=0):
        event, revision = self.active
        folder = self.cli.work / ("order-" + secrets.token_hex(6))
        context = dict(event_id=event, scene_revision=revision)
        body = dict(request=request, context=context)
        reply = self.cli.invoke("submit", "--submit-only", "--save", str(folder), "--timeout", "8",
                                body=body, expect=expect)
        order = read_json(folder / "order.json")
        require(order == {"key": reply["key"], "body": body}, "local order before submission")
        require(reply["saved"] == str(folder) and "path" not in reply, "no image on submit")
        self.events.append(dict(submit=self.active, accepted="id" in reply, http=reply.get("http")))
        if "id" not in reply:
            require(expect != 0 and not (folder / "accepted.json").exists(), "no synthetic acceptance")
            return folder
        accepted = read_json(folder / "accepted.json")
        require(accepted == {k: reply[k] for k in ("id", "release", "key", "http", "state")}, "saved reply")
        require(re.fullmatch(r"[a-f0-9]{32}", accepted["id"]) and accepted["http"] == 202, "new run")
        return folder

    def status(self, folder, *, expect=0):
        accepted = read_json(folder / "accepted.json")
        reply = self.cli.invoke("status", "--status", accepted["id"], "--timeout", "5", expect=expect)
        require("path" not in reply and "key" not in reply and reply["id"] == accepted["id"], "one lookup")
        if expect == 0:
            require(reply["release"] == accepted["release"] and reply["ready"] == (reply["state"] == "delivered"),
                    "status identity")
        return reply

    def collect(self, folder):
        order = read_json(folder / "order.json")
        accepted = read_json(folder / "accepted.json")
        require(accepted["key"] == order["key"], "local order association")
        context = order["body"]["context"]
        event = (context["event_id"], context["scene_revision"])
        reply = self.cli.invoke("download", "--id", accepted["id"], "--timeout", "8",
                                "--out", str(folder / "candidate.png"))
        require(reply["id"] == accepted["id"] and reply["release"] == accepted["release"], "download identity")
        data = (folder / "candidate.png").read_bytes()
        require(hashlib.sha256(data).hexdigest() == reply["sha256"], "download bytes")
        if event == self.active:
            self.current_image = reply["sha256"]
        self.events.append(dict(image_for=event, current=self.active, attached=event == self.active,
                                id=reply["id"], sha256=reply["sha256"]))
        (self.cli.out / (reply["id"] + ".png")).write_bytes(data)
        return reply

    def report(self):
        (self.cli.out / "events.json").write_bytes(encoded(self.events) + b"\n")


def offline(temp, out):
    # A new directory cannot discover any existing port, token or live artist data.
    temp.mkdir(parents=True, exist_ok=False)
    cli = Caller(temp / "empty-home", temp / "client", out)
    world = World(cli)
    world.advance("synthetic-event", 1)
    folder = world.submit("下雪的月台，蓝色路牌", expect=3)
    order = (folder / "order.json").read_bytes()
    require(cli.calls[-1]["code"] == "offline", "unavailable service")
    world.advance("synthetic-event", 2)
    cli.invoke("reuse save path", "--submit-only", "--save", str(folder),
               body={"request": "第二幕"}, expect=2)
    require((folder / "order.json").read_bytes() == order, "saved order untouched")
    for name, data in (
        ("valid-long-prompt", {"request": "“首次”\n" + "海岸线与纸风筝。" * 80}),
        ("valid-max-chars-bytes", {"request": "🟩" * 8192}),
        ("valid-max-lines", {"request": "雪\n" * 127 + "终"}),
        ("valid-max-fields", {"request": "色样", "context": {f"x{i}": "雪" * 160 for i in range(16)}}),
        ("valid-max-body", b'{"request":"ok"}'.ljust(512 * 1024)),
    ):
        result = cli.invoke(name, "--submit-only", body=data, expect=3)
        require(result["code"] == "offline", name)
    for name, data in (
        ("empty", {"request": " "}),
        ("8193-chars", {"request": "色" * 8193}),
        ("129-lines", {"request": "色\n" * 128 + "终"}),
        ("17-fields", {"request": "色", "context": {f"x{i}": 1 for i in range(17)}}),
        ("nested", {"request": "色", "context": {"nested": {}}}),
        ("bad-target", {"request": "色", "base": "off"}),
        ("bad-identity", {"request": "色", "workflow": "other"}),
        ("duplicate", b'{"request":"a","request":"b"}'),
        ("unpaired", b'{"request":"\\udc00"}'),
        ("invalid-utf8", b'{"request":"\xff"}'),
        ("oversize", b'{"request":"ok"}'.ljust(512 * 1024 + 1)),
    ):
        result = cli.invoke(name, "--submit-only", body=data, expect=2)
        require(result["code"] == "body", name)
    for name, args in (
        ("status-repost", ("--status", "a" * 32, "--submit-only")),
        ("id-key", ("--id", "a" * 32, "--key", "same")),
        ("invalid-id", ("--status", "bad")),
        ("status-out", ("--status", "a" * 32, "--out", "forbidden.png")),
    ):
        cli.invoke(name, *args, expect=2)
    require(not cli.home.exists() and not list(cli.work.rglob("*.png")), "no invented workspace or image")
    world.report()
    print(json.dumps({"ok": True, "offline_checks": len(cli.calls), "service": False}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--temp", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    options = parser.parse_args()
    offline(options.temp.resolve(), options.out.resolve())
