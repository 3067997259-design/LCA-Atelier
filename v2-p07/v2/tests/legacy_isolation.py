"""Drive M2 + M2.4 side by side. Requires fresh copies staged by legacy_run."""
from __future__ import annotations

# P07 keeps this historical source for comparison only.
if __name__ == "__main__":
    raise SystemExit("此历史测试依赖旧程序和运行库。P07 已停用此入口，请按 TESTING.md 在新测试目录复核。")


import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import sys
from unittest.mock import patch

from playwright.sync_api import expect, sync_playwright

HERE = Path(__file__).resolve()
NEW = HERE.parents[1]
ROOT = NEW.parent.parent
OLD = ROOT / "v2-m2/v2"
NEW_HOME = NEW.parent / "data/atelier-v2"
OLD_HOME = OLD.parent / "data/atelier-v2"
EARLY_HOME = ROOT / "data/atelier-v2"
CHROME = Path(os.environ["ProgramFiles"]) / "Google/Chrome/Application/chrome.exe"
PRIVATE = ".local/atelier-v2/runtime/python/python.exe"


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def tree(path):
    return {f.relative_to(path).as_posix(): sha(f.read_bytes()) for f in sorted(path.rglob("*")) if f.is_file()}


def save(path, doc):
    path.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")


def fresh():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--temp", type=Path, required=True)
    parser.add_argument("--port", type=int, required=True)
    args = parser.parse_args()
    assert sys.flags.optimize == 0 and args.port == 19100
    assert ROOT.parent.name == "legacy" and ROOT.parents[2].name == ".local"
    assert NEW.parent.name == "v2-m24" and (OLD / "atelier.py").is_file()
    assert ROOT / "sandbox" == args.temp and not args.temp.exists() and not args.out.exists()
    assert not any(home.exists() for home in (NEW_HOME, OLD_HOME, EARLY_HOME))
    assert not any(p.is_symlink() or p.is_junction() for p in (*ROOT.parents, ROOT))
    args.temp.mkdir()
    args.out.mkdir()
    return args


class Pair:
    def __init__(self, args):
        self.temp, self.out, self.port = args.temp, args.out, args.port
        self.calls, self.running, self.blocked = [], {}, []
        self.env = {k: os.environ[k] for k in ("SYSTEMROOT", "WINDIR", "COMSPEC", "SYSTEMDRIVE", "PATHEXT",
                                               "PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMDATA",
                                               "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE") if k in os.environ}
        self.env.update(PATH=self.env["SYSTEMROOT"] + r"\System32", TEMP=str(self.temp), TMP=str(self.temp))
        self.keys = []

    def note(self, case, **details):
        row = dict(case=case, time=datetime.now(timezone.utc).isoformat(timespec="milliseconds"), **details)
        assert not any(k in json.dumps(row) for k in self.keys)
        self.calls.append(row)
        save(self.out / "checks.json", self.calls)

    def command(self, product, name, *params, port=None, home=None, errors=(), stdin=None, ca=None):
        assert product in (NEW, OLD)
        env = dict(self.env)
        if home is not None:
            assert home.is_relative_to(ROOT) and ".." not in home.parts
            env["ATELIER_V2_HOME"] = str(home)
        if ca is not None:
            assert ca.is_relative_to(ROOT) and ca.is_file() and home is not None
            env["ATELIER_TEST_CA"] = str(ca)
        if port is None:
            port = self.port
        assert 19100 <= port <= 19118
        env["ATELIER_V2_PORT"] = str(port)
        if name == "migrate":
            cmd = [str(product.parent / PRIVATE), "-I", "-B", "-X", "utf8",
                   str(product / "atelier2/migration.py")]
        else:
            cmd = [str(product / (name + ".cmd"))]
        result = subprocess.run([*cmd, *map(str, params), "--json"], input=stdin, env=env, cwd=self.temp,
                                capture_output=True, timeout=180, creationflags=subprocess.CREATE_NO_WINDOW)
        assert not any(k.encode() in result.stdout + result.stderr for k in self.keys)
        assert result.stdout, (name, result.returncode, len(result.stderr))
        body = json.loads(result.stdout)
        detail = dict(product=product.parent.name, cmd=name, rc=result.returncode,
                      home=home.relative_to(ROOT).as_posix() if home else "default",
                      code=body.get("code"), status=body.get("status"), pid=body.get("pid"))
        self.note("cmd", **detail)
        if errors:
            assert result.returncode != 0 and body.get("code") in errors, detail
        else:
            assert result.returncode == 0 and body.get("ok", True), detail
        return body

    def start(self, product, *, home=None, ca=None, alternate=False):
        assert product not in self.running
        info = self.command(product, "Start-Atelier", "--no-browser", home=home, ca=ca)
        self.running[product] = (home, ca, info["pid"])
        root = home or product.parent / "data/atelier-v2"
        assert Path(info["entry"]).is_relative_to(root / "launch")
        actual = int(info["url"].split(":")[-1])
        assert info["alternate"] == alternate == (self.port != actual)
        assert not info["reused"] and actual not in (18740, 18840)
        self.note("started", product=product.parent.name, pid=info["pid"], actualPort=actual,
                  preferred=self.port, alternate=alternate)
        return info

    def stop(self, product):
        if product not in self.running:
            return
        home, ca, pid = self.running[product]
        result = self.command(product, "Stop-Atelier", home=home, ca=ca)
        assert result["stopped"] and result["pid"] == pid
        del self.running[product]
        self.note("stopped", pid=pid)

    def current(self, product):
        home, ca, pid = self.running[product]
        result = self.command(product, "Diagnose", home=home, ca=ca)
        assert result["pid"] == pid and result["running"]
        return result

    def render(self, product, key, request, *, again=None):
        home, ca, pid = self.running[product]
        received = self.command(product, "Render", request, "--key", key, home=home, ca=ca)
        file = Path(received["path"])
        assert file.is_relative_to((home or product.parent / "data/atelier-v2") / "exports")
        assert sha(file.read_bytes()) == received["sha256"] and received["http"] == (202 if not again else 200)
        item = (received["id"], received["sha256"])
        if again:
            assert item == again
        else:
            shutil.copyfile(file, self.out / (product.parent.name + ".png"))
        self.note("delivery", pid=pid, product=product.parent.name, http=received["http"],
                  id=item[0], sha256=item[1])
        return item

    def wrong_home(self, home):
        for name, args in (("Start-Atelier", ("--no-browser",)), ("Stop-Atelier", ()), ("Diagnose", ()),
                           ("Backup-Atelier", ()), ("atelier", ("flow", "list")),
                           ("Render", ("不应提交", "--key", "blocked-case", "--submit-only"))):
            self.command(NEW, name, *args, home=home, errors=("legacy_home",))
        self.note("override-rejected", location=home.relative_to(ROOT).as_posix(), commands=6)

    def reserved(self):
        """No listener, DNS or connection allowed. Exercise only local config decoders."""
        sys.path.insert(0, str(NEW))
        import atelier
        import render
        from atelier2 import control
        case = self.temp / "descriptor"
        case.mkdir()
        with patch("socket.socket", side_effect=AssertionError("network forbidden")), \
             patch("socket.getaddrinfo", side_effect=AssertionError("DNS forbidden")):
            for port in (18740, 18840):
                save(case / "instance.json", dict(port=port, pid=1, instance="a" * 32))
                with patch.dict(os.environ, ATELIER_V2_PORT=str(port)):
                    for operation, error in ((atelier._port, "legacy_port"),
                                             (lambda: control.descriptor(case), "bad_instance"),
                                             (lambda: render.render_identity(case), "offline")):
                        try:
                            operation()
                        except (atelier.Fault, render.Problem) as problem:
                            assert problem.code == error, problem.code
                        else:
                            raise AssertionError("reserved port accepted")
                self.note("offline-reserved-port", port=port, blocked=3, sockets=0)

    def crossed_instance(self):
        current = NEW_HOME / "instance.json"
        previous = current.read_bytes()
        current.write_bytes((OLD_HOME / "instance.json").read_bytes())
        try:
            self.command(NEW, "Stop-Atelier", errors=("not_running",))
            self.command(NEW, "Diagnose", errors=("foreign",))
            self.command(NEW, "Render", "不应提交", "--key", "crossed-case", "--submit-only", errors=("server",))
        finally:
            current.write_bytes(previous)
        self.current(OLD)
        self.current(NEW)
        self.note("crossed-instance-rejected", stillRunning=2)

    def open_tab(self, context, info):
        entry = Path(info["entry"])
        page = context.new_page()
        page.set_default_timeout(18000)
        try:
            page.goto(entry.as_uri(), wait_until="commit")
        except Exception:
            if entry.exists():
                raise
        expect(page.locator("#canvas .node").first).to_be_visible()
        expect(page.locator("#splash")).to_be_hidden()
        assert not entry.exists()
        page.screenshot(path=self.out / ("page-" + str(info["pid"]) + ".png"))
        return page

    def stale(self, page, expected, pid):
        with page.expect_response(lambda r: r.url.endswith("/api/state")) as response:
            page.locator("#flowsBtn").click()
        assert response.value.status == expected
        if expected == 401:
            assert response.value.json()["code"] == "unauthorized"
        self.note("tab", originalPid=pid, stateHttp=expected)

    def tabs(self, old, new):
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True, executable_path=str(CHROME), env=self.env,
                                         downloads_path=self.temp / "downloads",
                                         args=["--disable-background-networking", "--disable-sync",
                                               "--disable-component-update", "--disable-default-apps",
                                               "--disable-extensions", "--disable-breakpad", "--disable-gpu",
                                               "--no-first-run", "--disable-quic", "--disk-cache-size=8000000",
                                               "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1"])
            context = browser.new_context(service_workers="block", viewport={"width": 1366, "height": 820},
                                          locale="zh-CN")
            allowed = tuple(info["url"] + "/" for info in (old, new))
            entries = [Path(info["entry"]).as_uri() for info in (old, new)]

            def guard(route):
                url = route.request.url
                if url.startswith((*allowed, "data:", "blob:")) or url in entries:
                    route.continue_()
                else:
                    self.blocked.append(True)
                    route.abort()

            context.route("**/*", guard)
            try:
                old_tab, new_tab = self.open_tab(context, old), self.open_tab(context, new)
                self.note("active-tabs", browser=browser.version)
                self.stop(NEW)
                self.stale(old_tab, 200, old["pid"])
                self.stop(OLD)
                replacement = self.start(NEW)
                assert replacement["url"] == old["url"] and replacement["pid"] != old["pid"]
                self.stale(old_tab, 401, old["pid"])
                entries.append(Path(replacement["entry"]).as_uri())
                active = self.open_tab(context, replacement)
                self.stop(NEW)
                again = self.start(OLD)
                assert again["url"] == replacement["url"]
                self.stale(active, 401, replacement["pid"])
                self.current(OLD)
                assert not self.blocked and not new_tab.is_closed()
                self.stop(OLD)
            finally:
                context.close()
                browser.close()

    def isolation(self):
        self.reserved()
        EARLY_HOME.mkdir(parents=True)
        (EARLY_HOME / "synthetic").write_bytes(secrets.token_bytes(38))
        sentinel = tree(EARLY_HOME)
        old = self.start(OLD)
        key = secrets.token_hex(8)
        old_request, new_request = "橙色帆船 · 旧稿", "蓝色纸舟 · 新稿"
        one = self.render(OLD, key, old_request)
        new = self.start(NEW, alternate=True)
        two = self.render(NEW, key, new_request)
        assert one[0] != two[0] and one[1] != two[1]
        assert old["pid"] != new["pid"] and old["url"] != new["url"]
        self.note("same-key-private-homes", independent=True, pngDifferent=True)
        self.wrong_home(EARLY_HOME)
        self.wrong_home(OLD_HOME)
        for path in (EARLY_HOME, OLD_HOME):
            self.command(NEW, "Start-Atelier", "--no-browser", home=path / "nested", errors=("legacy_home",))
            self.command(NEW, "Diagnose", home=Path(str(path).upper()), errors=("legacy_home",))
            assert not (path / "nested").exists()
        self.crossed_instance()
        self.tabs(old, new)
        self.start(NEW)
        self.render(NEW, key, new_request, again=two)
        self.stop(NEW)
        self.start(OLD)
        self.render(OLD, key, old_request, again=one)
        self.stop(OLD)
        backup = self.command(NEW, "Backup-Atelier")
        for path in (EARLY_HOME, OLD_HOME):
            for target in (path, path / "should-not-exist"):
                error = "restore_exists" if target == path else "restore_path"
                self.command(NEW, "migrate", "--backup", backup["path"], "--to", target,
                             "--apply", "--sha256", backup["manifestSha256"], errors=(error,))
            assert not (path / "should-not-exist").exists()
        assert tree(EARLY_HOME) == sentinel
        self.note("restore-blocked", targets=4, protectedSentinelUnchanged=True)
        save(self.out / "summary.json", dict(ok=True, sameKeyDifferentHomes=True, samePortStaleTabs=[401, 401],
                                             overridesRejected=16, wrongDescriptorRejected=3,
                                             wrongRestoreRejected=4, replayHttp=[200, 200], blocked=len(self.blocked)))


def main():
    pair = Pair(fresh())
    try:
        pair.isolation()
    finally:
        try:
            pair.stop(NEW)
        finally:
            pair.stop(OLD)
    print("PASS, side by side and stale tabs")


if __name__ == "__main__":
    main()
