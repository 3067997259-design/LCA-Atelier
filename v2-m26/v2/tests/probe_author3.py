"""Black-box author CLI and independent HTTPS peer. Only synthetic data.

The probe creates a private Windows console for the hidden-input check. It
never writes to an existing console. Start with two NEW directories as in CLI.md.
"""
from __future__ import annotations

import argparse
import ctypes as C
from ctypes import wintypes as W
import hashlib
import json
import os
from pathlib import Path
import re
import struct
import subprocess
import sys
import time

HERE = Path(__file__).resolve()
V2 = HERE.parents[1]
CLI = V2 / "atelier.cmd"
sys.path.insert(0, str(HERE.parent))
from provider_lab import Lab  # noqa: E402


def require(ok, reason):
    if not ok:
        raise AssertionError(reason)


def save(file, obj):
    file.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def hidden_console():
    """Read a lab-only test fixture via a pipe. Enter it only in this new console."""
    host = C.WinDLL("kernel32", use_last_error=True)
    pids = (W.DWORD * 16)()
    require(host.GetConsoleProcessList(pids, len(pids)) == 1 and pids[0] == os.getpid(), "not a new console")
    cfg = json.loads(sys.stdin.buffer.read())
    key, base = cfg["key"], cfg["base"]
    require(os.environ.get("ATELIER_TEST_CA") and re.fullmatch(r"lab-[0-9a-f]{32}", key)
            and re.fullmatch(r"https://127\.0\.0\.1:\d+/lab/v1", base), "lab only")
    host.CreateFileW.restype = W.HANDLE
    host.CreateFileW.argtypes = [W.LPCWSTR, W.DWORD, W.DWORD, W.LPVOID, W.DWORD, W.DWORD, W.HANDLE]
    handles = [W.HANDLE(host.CreateFileW(n, 0xc0000000, 3, None, 3, 0, None)) for n in ("CONIN$", "CONOUT$")]

    def visible():
        chars = C.create_unicode_buffer(4096)
        copied = W.DWORD()
        require(host.ReadConsoleOutputCharacterW(handles[1], chars, 4096, 0, C.byref(copied)), "console unavailable")
        return chars[:copied.value]

    try:
        with open("CONIN$", "rb", buffering=0) as cin:
            child = subprocess.Popen([str(CLI), "connection", "add", "owner", "--base", base, "--ask-key", "--json"],
                                     stdin=cin, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            try:
                deadline = time.monotonic() + 8
                while "API Key" not in visible():
                    require(child.poll() is None and time.monotonic() < deadline, "missing hidden prompt")
                    time.sleep(.03)
                # KEY_EVENT down/up pairs are scoped to the private console above.
                packet = b"".join(struct.pack("<H2xIHHHHI", 1, down, 1, ord(c.upper()), 0, ord(c), 0)
                                  for c in key + "\r" for down in (1, 0))
                count = W.DWORD()
                n = len(packet) // 20
                require(host.WriteConsoleInputW(handles[0], packet, n, C.byref(count)) and count.value == n,
                        "cannot supply synthetic input")
                out, err = child.communicate(timeout=12)
                require(key not in visible() and key.encode() not in out + err, "credential echoed")
                require(not child.returncode and not err, "hidden input failed")
                result = json.loads(out)
                require(result.get("ok") and result.get("configured") and result.get("test"), "not bound in lab")
                print(json.dumps(dict(prompt=True, echoed=False, configured=True, rev=result["rev"])))
            finally:
                if child.poll() is None:
                    child.kill()
                    child.wait(3)
    finally:
        for handle in handles:
            host.CloseHandle(handle)


class Probe:
    def __init__(self, temp, out, lab, port):
        self.temp, self.out, self.lab = temp, out, lab
        self.env = {k: os.environ[k] for k in ("SystemRoot", "WINDIR", "COMSPEC", "PATHEXT", "SystemDrive",
                                             "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE") if k in os.environ}
        self.env.update(TEMP=str(temp), TMP=str(temp), ATELIER_V2_HOME=str(temp / "work"),
                        ATELIER_TEST_CA=str(lab.ca), ATELIER_V2_PORT=str(port))
        self.running = False
        self.commands = []
        self.checks = {}
        sources = [HERE, CLI, V2 / "atelier.py", V2 / "render.py", *sorted((V2 / "atelier2").rglob("*.py"))]
        self.report = dict(ok=False, kind="isolated synthetic HTTPS", commands=self.commands, results=self.checks,
                           production_calls=0, files={f.relative_to(V2).as_posix(): sha(f) for f in sources})
        self.text = "合成蓝帆远景 / 4038"
        self.body = ("蓝色纸舟停在岸边，灯塔位于画面右上角，横向构图。" * 8 + '\n第二行带有 "引号" 和反斜杠 \\。')
        (self.out / "request.txt").write_bytes(self.body.replace("\n", "\r\n").encode("utf-8-sig"))

    def cmd(self, *parts, reject=False, key_input=None, public=False, human=False, delta=0):
        exe = V2 / "Render.cmd" if public else CLI
        args = [str(part) for part in parts] + ([] if human else ["--json"])
        require(not any(self.lab.key in a for a in args), "secret in arguments")
        display = ["<approval>" if i > 0 and args[i - 1] == "--approval" else a for i, a in enumerate(args)]
        step = dict(argv=[exe.name, *display], expected_delta=delta)
        self.commands.append(step)
        before = self.lab.counts()["received"]
        started = time.monotonic()
        child = subprocess.run([str(exe), *args], input=key_input or b"", capture_output=True, env=self.env,
                               cwd=self.out, creationflags=subprocess.CREATE_NO_WINDOW, timeout=145)
        step.update(ms=round((time.monotonic() - started) * 1000), exit=child.returncode,
                    received_delta=self.lab.counts()["received"] - before)
        require(self.lab.key.encode() not in child.stdout + child.stderr, "credential in client output")
        require(not child.stderr, "unexpected stderr")
        if human:
            require(not child.returncode and child.stdout, "human-readable command failed")
            text = child.stdout.decode("utf-8")
            text = re.sub(r"[0-9]{10}\.[a-f0-9]{32}\.[a-f0-9]{64}", "<approval>", text)
            (self.out / f"human-{len(self.commands)}.txt").write_text(text, encoding="utf-8")
            obj = {}
        else:
            require(len(child.stdout.splitlines()) == 1, "expected one JSON line")
            if not public and parts[0] not in ("start", "stop"):
                require(child.stdout.isascii(), "JSON may be damaged by an OEM console code page")
            obj = json.loads(child.stdout)
        for k in ("ok", "pid", "stopped", "id", "rev", "state", "status", "code", "current", "active", "release",
                  "error", "epoch", "sha256", "file_sha256", "count", "images", "keyRef", "configured", "version"):
            if k in obj:
                step[k] = obj[k]
        require(step["received_delta"] == delta, "unexpected supplier count")
        if not human:
            require((child.returncode != 0) == reject and obj.get("ok") is not reject, "unexpected acceptance")
        return obj

    def start(self):
        start = self.cmd("start", "--no-browser")
        self.running = True
        require(not start["opened"] and not start["reused"], "expected private service")
        require(self.cmd("connection", "list")["test"], "not the isolated profile")

    def stop(self):
        if self.running:
            require(self.cmd("stop")["stopped"], "app did not stop")
            self.running = False

    def configure(self):
        invalid = self.cmd("connection", "add", "owner", "--base", self.lab.base, "--ask-key",
                           key_input=(self.lab.key + "\n").encode(), reject=True)
        require(invalid["code"] == "key_input", "fallback to visible input")
        # The helper owns the only console receiving the synthetic keystrokes.
        window = subprocess.STARTUPINFO()
        window.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        window.wShowWindow = subprocess.SW_HIDE
        child = subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", str(HERE), "--private-console"],
                               cwd=self.out, env=self.env, startupinfo=window, creationflags=subprocess.CREATE_NEW_CONSOLE,
                               input=json.dumps({"base": self.lab.base, "key": self.lab.key}).encode("ascii"),
                               capture_output=True, timeout=25)
        require(not child.returncode and not child.stderr, "isolated console check failed")
        self.checks["hidden_input"] = json.loads(child.stdout)
        before = self.cmd("connection", "list")["connections"][0]
        self.lab.rotate()
        after = self.cmd("connection", "set", "owner", "--expect", before["rev"], "--key-stdin",
                         key_input=(self.lab.key + "\r\n").encode())
        require(before["keyRef"] != after["keyRef"] and after["configured"], "credential did not rotate")
        self.cmd("connection", "set", "owner", "--expect", after["rev"], "--base", self.lab.base + "/new",
                 reject=True)
        self.cmd("connection", "set", "owner", "--expect", before["rev"], "--disable", reject=True)
        for model, kind in (("paint", "image"), ("writer", "text"), ("editor", "edit")):
            opts = [] if kind == "text" else ["--sizes", "default,1024x1024,1536x1024,1024x1536",
                                               "--qualities", "default,medium,high"]
            self.cmd("model", "add", model, "--connection", "owner", "--model-id", "synthetic/" + model,
                     "--capability", kind, *opts)
            opts = [] if kind == "text" else ["--size", "1536x1024", "--quality", "medium"]
            self.cmd("preset", "add", model, "--model", model, *opts)
        require(all(m["declared"] == "manual" for m in self.cmd("model", "list")["models"]), "manual evidence")
        require(not self.lab.counts()["received"], "configuration contacted supplier")

    def blank(self):
        flow = "blankImage"
        self.cmd("flow", "new", "蓝色纸舟", "--id", flow, "--template", "blank")
        self.cmd("node", "add", flow, "Request", "--id", "start", "--expect", 1)
        self.cmd("node", "add", flow, "Generate", "--id", "paint", "--param", "preset=paint", "--expect", 2)
        self.cmd("node", "add", flow, "Output", "--id", "out", "--expect", 3)
        self.cmd("edge", "connect", flow, "start.text", "paint.text", "--id", "a", "--expect", 4)
        self.cmd("edge", "connect", flow, "paint.image", "out.image", "--id", "b", "--expect", 5)
        self.cmd("flow", "validate", flow, "--expect", 6)
        self.cmd("flow", "show", flow, "--out", "blank.json")
        doc = json.loads((self.out / "blank.json").read_bytes())
        require(set(doc) == {"id", "rev", "name", "graph"}, "non-graph fields exported")
        generate = next(n for n in doc["graph"]["nodes"] if n["id"] == "paint")
        require(self.lab.key not in str(doc) and self.lab.base not in str(doc), "configuration in graph")
        generate["data"]["preset"] = "missingProfile"
        save(self.out / "missing.json", doc)
        check = self.cmd("flow", "inspect", flow, "--file", "missing.json")
        require("missingProfile" in str(check["bindingWarnings"]), "missing binding did not warn")
        self.cmd("flow", "new", "导入核对", "--id", "copy")
        self.cmd("flow", "save", "copy", "--file", "missing.json", "--expect", 1, "--sha256", check["file_sha256"])
        self.cmd("run", "estimate", "copy", self.text, reject=True)

        inputs = (flow, "--request-file", "request.txt", "--expect", 6, "--context", "event_id=noTransfer")
        self.cmd("run", "estimate", *inputs, human=True)
        estimate = self.cmd("run", "estimate", *inputs)
        require(estimate["test"] and estimate["count"] == 1 and estimate["actions"][0]["prompt"] == self.body,
                "wrong preview")
        self.cmd("run", "preview", *inputs, reject=True)
        permit = ("--approval", estimate["approval"], "--accept-cost", "count")
        self.cmd("run", "preview", *inputs, "--approval", estimate["approval"], reject=True)
        self.cmd("run", "preview", flow, "改动后的输入", *permit, reject=True)
        result = self.cmd("run", "preview", *inputs, *permit, "--wait", 90, delta=1)
        require(result["state"] == "delivered", "image not delivered")
        self.cmd("run", "preview", *inputs, *permit, reject=True)
        row = self.lab.rows()[-1]
        require(row["prompt"] == self.body and row["model"] == "synthetic/paint" and row["n"] == 1,
                "wire differs from preview")
        action = self.cmd("run", "show", result["id"])["actions"][0]
        require(action["state"] == "confirmed" and action["original"] == row["image_sha256"], "wrong receipt")
        self.cmd("run", "show", result["id"], human=True)
        self.cmd("action", "show", action["id"], "--run", result["id"])
        self.cmd("action", "list", human=True)
        orig = self.cmd("action", "original", action["id"], "--out", "original")
        require(orig["original"] and orig["path"].endswith(".png") and sha(orig["path"]) == row["image_sha256"],
                "supplier bytes changed")
        self.cmd("action", "original", action["id"], "--out", "original", reject=True)
        self.cmd("action", "original", action["id"], "--out", "wrong.jpg", reject=True)
        self.checks["blank"] = dict(run=result["id"], action=action["id"], original=orig["sha256"],
                                    prompt_chars=len(self.body), prompt_bytes=len(self.body.encode("utf-8")),
                                    approval_replay="blocked")
        return result["id"]

    def publish(self, run):
        args = ("blankImage", "--expect", 6, "--probe-run", run)
        self.cmd("flow", "plan", *args, human=True)
        plan = self.cmd("flow", "plan", *args)
        require(plan["external"] and plan["canPublish"], "expected proof to match")
        publish = ("release", "publish", *args, "--approval", plan["approval"], "--epoch", plan["epoch"])
        self.cmd(*publish, reject=True)
        grant = ("--accept-cost", "count", "--cap", 2, "--parallel", 1, "--hours", 1)
        self.cmd(*publish, *grant, "--cap", 3, reject=True)
        live = self.cmd(*publish, *grant)
        new = self.cmd("灯塔另一面 7301", "--out", "published.png", public=True, delta=1)
        require(new["release"] == live["active"] and new["id"] != run, "public release mismatch")
        old = self.cmd("--id", new["id"], "--out", "again.png", public=True)
        require(sha(old["path"]) == sha(new["path"]), "redelivery changed")
        grants = self.cmd("action", "grants")
        api = next(g for g in grants["grants"] if g["scope"] == "api")
        require(api["remaining"] == 1 and api["confirmed"] == 1, "unexpected debit")
        self.cmd("action", "revoke", api["id"])
        self.cmd("不应出图", "--out", "denied.png", public=True, reject=True)
        self.cmd("--id", new["id"], "--out", "after-revoke.png", public=True)
        self.cmd("release", "rollback", plan["active"], "--epoch", live["epoch"])
        self.checks["publication"] = dict(release=live["active"], probe=run, order=new["id"],
                                          sha256=new["sha256"], balance_before_revoke=api["remaining"])
        preset = next(p for p in self.cmd("preset", "list")["presets"] if p["id"] == "paint")
        self.cmd("preset", "set", "paint", "--expect", preset["rev"], "--size", "1024x1024", "--quality", "high")
        self.cmd("preset", "set", "paint", "--expect", preset["rev"], "--quality", "medium", reject=True)
        self.cmd("flow", "plan", *args, reject=True)

    def fixed(self):
        self.cmd("flow", "new", "改写再固定", "--template", "rewrite", "--id", "compose")
        self.cmd("node", "set", "compose", "rewrite", "preset=writer", "field=prompt", "--expect", 1)
        self.cmd("node", "set", "compose", "paint", "preset=paint", "--expect", 2)
        inputs = ("compose", self.text, "--expect", 3, "--stop-at", "rewrite")
        self.lab.set("text_json")
        check = self.cmd("run", "estimate", *inputs)
        require(check["count"] == 1 and check["images"] == 0, "expected text only")
        partial = self.cmd("run", "preview", *inputs, "--approval", check["approval"],
                           "--accept-cost", "count", "--wait", 90, delta=1)
        require(partial["state"] == "partial", "partial completion missing")
        selected = json.loads(self.lab.rows()[-1]["text"])["prompt"]
        self.cmd("node", "freeze", "compose", "rewrite", "--run", partial["id"], "--id", "pinned", "--expect", 3)
        self.cmd("run", "estimate", "compose", "其他内容", reject=True)
        self.lab.set("ok")
        for rev in (4, 5):
            if rev == 5:
                self.cmd("node", "set", "compose", "paint", "size=1024x1536", "--expect", 4)
            args = ("compose", "--from", partial["id"], "--expect", rev)
            estimate = self.cmd("run", "estimate", *args)
            require(estimate["count"] == 1 and estimate["actions"][0]["prompt"] == selected,
                    "pinned text not exact")
            self.cmd("run", "preview", *args, "--approval", estimate["approval"],
                     "--accept-cost", "count", "--wait", 90, delta=1)
            require(self.lab.rows()[-1]["prompt"] == selected, "wrong text sent")
        last = self.lab.rows()[-2:]
        require(self.lab.counts()["chat"] == 1 and [r["size"] for r in last] == ["1024x1024", "1024x1536"],
                "unexpected model or size")
        self.checks["fixed"] = dict(source=partial["id"], selected="prompt", text_calls=1,
                                    image_seq=[r["seq"] for r in last])

    def assets(self):
        from PIL import Image

        for index, (name, version, purpose) in enumerate((("q", 1, "actor"), ("q", 2, "actor"), ("s", 1, "wide"))):
            path = self.out / f"{name}-{version}.png"
            Image.new("RGBA", (48, 30), (80, 30 + index * 50, 180, 100)).save(path)
            self.cmd("material", "import", name, "--file", path.name, "--expect", version - 1,
                     "--label", "合成" + name, "--purpose", purpose)
        listing = self.cmd("material", "list")
        hashes = {(m["id"], m["version"]): m["image"]["sha256"] for m in listing["materials"]}
        export = self.cmd("material", "export", "q", "--version", 2, "--out", "q-normalized")
        require(export["sha256"] == hashes["q", 2] != hashes["q", 1], "asset overwritten")
        self.cmd("flow", "new", "参考图", "--template", "reference", "--id", "twoRefs")
        self.cmd("node", "set", "twoRefs", "refs", "selection=q@2:actor,s@1:wide", "--expect", 1)
        self.cmd("node", "set", "twoRefs", "paint", "preset=editor", "--expect", 2)
        self.cmd("run", "estimate", "twoRefs", self.text, reject=True)
        owner = self.cmd("connection", "list")["connections"][0]
        require(owner["base"] == self.lab.base, "recipient changed")
        self.cmd("material", "permission", "q", "--version", 2, "--connection", "owner",
                 "--connection-rev", owner["rev"] - 1, "--expect", 0, "--allow", reject=True)
        for name, version in (("q", 2), ("s", 1)):
            self.cmd("material", "permission", name, "--version", version, "--connection", "owner",
                     "--connection-rev", owner["rev"], "--expect", 0, "--allow")
        expected = [hashes["q", 2], hashes["s", 1]]
        for rev in (3, 4):
            if rev == 4:
                self.cmd("node", "set", "twoRefs", "refs", "selection=s@1:wide,q@2:actor", "--expect", 3)
                expected.reverse()
            args = ("twoRefs", self.text, "--expect", rev)
            estimate = self.cmd("run", "estimate", *args)
            self.cmd("run", "preview", *args, "--approval", estimate["approval"],
                     "--accept-cost", "count", "--wait", 90, delta=1)
            require(self.lab.rows()[-1]["refs"] == expected, "wrong version or order")
        self.cmd("material", "permission", "q", "--version", 2, "--connection", "owner",
                 "--connection-rev", owner["rev"], "--expect", 1, "--deny")
        self.cmd("run", "estimate", "twoRefs", self.text, reject=True)
        self.checks["materials"] = dict(q1=hashes["q", 1], q2=hashes["q", 2], scene=hashes["s", 1],
                                        reversed=True, denial="blocked")

    def reconcile(self):
        args = ("blankImage", self.text, "--expect", 6)
        check = self.cmd("run", "estimate", *args)
        self.lab.set("drop")
        item = self.cmd("run", "preview", *args, "--approval", check["approval"], "--accept-cost", "count",
                        "--wait", 90, reject=True, delta=1)
        self.cmd("run", "show", item["id"], "--wait", 90)
        action = self.cmd("action", "list", "--run", item["id"])["actions"][0]
        require(action["state"] == "unknown", "drop was not pending verification")
        before = self.cmd("action", "grants")["usage"]
        self.cmd("action", "ack", action["id"], "--note", "合成供方确认已收到，保留占用")
        after = self.cmd("action", "grants")["usage"]
        require(before["unknown"] == after["unknown"] + 1 and before["confirmed"] + 1 == after["confirmed"],
                "manual settlement refunded a count")
        self.checks["manual_review"] = dict(action=action["id"], before=before, after=after)
        self.lab.set("ok")

    def exercise(self):
        self.start()
        self.configure()
        run = self.blank()
        self.publish(run)
        self.stop()
        self.start()
        conn = self.cmd("connection", "list")["connections"][0]
        require(conn["configured"], "credential not restored")
        self.cmd("action", "original", self.checks["blank"]["action"], "--out", "reopened")
        self.fixed()
        self.assets()
        self.reconcile()
        self.cmd("connection", "set", "owner", "--expect", conn["rev"], "--disable")
        self.cmd("run", "estimate", "blankImage", self.text, reject=True)
        self.cmd("connection", "set", "owner", "--expect", conn["rev"] + 1, "--forget")
        self.cmd("action", "original", self.checks["blank"]["action"], "--out", "archived")
        require(sha(self.out / "archived.png") == self.checks["blank"]["original"], "lost stored original")


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument("--temp", type=Path, required=True)
    cli.add_argument("--out", type=Path, required=True)
    cli.add_argument("--port", type=int, required=True)
    cli.add_argument("--peer-port", type=int, required=True)
    args = cli.parse_args()
    temp, out = args.temp.resolve(), args.out.resolve()
    if temp == out or temp in out.parents or out in temp.parents or temp.exists() or out.exists():
        cli.error("Use two new, separate directories")
    if args.port == args.peer_port or not all(1024 <= p <= 65535 for p in (args.port, args.peer_port)):
        cli.error("Use two separate non-privileged ports")
    for path in (temp, out):
        if (not re.fullmatch("[A-Za-z]:", path.drive) or path.is_relative_to(V2.parent / "data")
                or path.is_relative_to(V2)):
            cli.error("Use isolated local test directories")
        path.mkdir(parents=True)
    with Lab(temp / "certificates", out / "peer", port=args.peer_port) as lab:
        probe = Probe(temp, out, lab, args.port)
        try:
            try:
                probe.exercise()
            finally:
                probe.stop()
            probe.report["ok"] = True
        except Exception as error:
            probe.report["error"] = str(error) if isinstance(error, AssertionError) else type(error).__name__
        finally:
            probe.report["counts"] = lab.counts()
            require(lab.key not in str(probe.report), "credential in report")
            save(out / "author.json", probe.report)
        print(json.dumps(dict(ok=probe.report["ok"], commands=len(probe.commands),
                              error=probe.report.get("error"), counts=lab.counts())))
        return 0 if probe.report["ok"] else 1


if __name__ == "__main__":
    if sys.argv[1:] == ["--private-console"]:
        hidden_console()
    else:
        raise SystemExit(main())
