"""Atelier 2 launcher. Windows private interpreter, isolated import path, no daemon manager."""
from __future__ import annotations

import os
import json
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import time

SCRIPT = Path(__file__).resolve()
sys.path.insert(0, str(SCRIPT.parent))

from atelier2.common import (LEGACY_PORTS, PORT, PRODUCT, ROOT, RUNTIME, Fault, atomic, check, directory, encode,  # noqa: E402
                             fail, home_path, mark_edition, parse, plain, uid)
from atelier2 import control  # noqa: E402


def _prepare_home():
    home = home_path()
    from atelier2.common import is_demo
    if any(k in os.environ for k in ("ATELIER_TEST_CA", "ATELIER_TEST_SLOW_MS")):
        check(not is_demo(home) and home.resolve() != (ROOT / "data" / "atelier-v2").resolve(),
              "测试环境变量不能用于常规库和演示库。请清除后重试。", "test_only", 409)
    if home.parent == ROOT / "data":
        directory(home.parent)
    check(home.parent.is_dir(), "独立工作区的上级目录不存在，请检查路径。", "location")
    directory(home)
    if not (home / "workspace.json").is_file() and not (home / "atelier.sqlite").is_file():
        known = {"edition.p07", "tmp", "instance.lock", "credentials", "launch", "instance.json"}
        if any(e.name not in known for e in home.iterdir()):
            # Another authenticated launcher can have finished opening SQLite
            # since the first two existence checks. Keep rejecting foreign data.
            check((home / "atelier.sqlite").is_file() and home_path() == home,
                  "已有未知文件，请先核对工作区。", "occupied", 409)
    # Stage the marker in the recognized scratch directory. Concurrent launchers
    # must not mistake an atomic writer's temporary file for a foreign workspace.
    scratch = directory(home / "tmp")
    mark_edition(home, scratch=scratch)
    return home


def _port():
    value = os.environ.get("ATELIER_V2_PORT", str(PORT))
    check(re.fullmatch("[0-9]{4,5}", value) and 1024 <= int(value) <= 65535, "端口配置无效。")
    check(int(value) not in LEGACY_PORTS, "端口被旧版画室占用，请改用其他端口。", "legacy_port", 409)
    return int(value)


def _spawn(home, *, retry_busy=True):
    env = {k: os.environ[k] for k in ("SystemRoot", "WINDIR", "SystemDrive", "ComSpec", "NUMBER_OF_PROCESSORS",
                                     "PROCESSOR_ARCHITECTURE", "HTTPS_PROXY", "HTTP_PROXY", "ALL_PROXY",
                                     "https_proxy", "http_proxy", "all_proxy", "NO_PROXY", "no_proxy")
           if k in os.environ}
    code = uid()
    response = home / "tmp" / (code + ".json")
    env.update(ATELIER_V2_HOME=str(home), ATELIER_V2_PORT=str(_port()),
               TEMP=str(home / "tmp"), TMP=str(home / "tmp"), PYTHONUTF8="1")
    if "ATELIER_TEST_CA" in os.environ:
        check(home.resolve() != (ROOT / "data" / "atelier-v2").resolve(),
              "测试证书仅限显式隔离工作区。", "test_only", 409)
        env["ATELIER_TEST_CA"] = os.environ["ATELIER_TEST_CA"]
    if "ATELIER_TEST_SLOW_MS" in os.environ:
        check(home.resolve() != (ROOT / "data" / "atelier-v2").resolve(),
              "慢单挂钟钩子仅限显式隔离工作区。", "test_only", 409)
        env["ATELIER_TEST_SLOW_MS"] = os.environ["ATELIER_TEST_SLOW_MS"]
    args = [str(RUNTIME / "python" / "pythonw.exe"), "-I", "-B", "-X", "utf8", str(SCRIPT), "_serve", code]
    process = subprocess.Popen(args, env=env, cwd=PRODUCT, stdin=subprocess.DEVNULL,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                               creationflags=subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP)
    deadline = time.monotonic() + 100
    while time.monotonic() < deadline:
        if response.is_file():
            problem = parse(plain(response).read_bytes())
            response.unlink(missing_ok=True)
            if problem.get("code") != "busy":
                fail(problem["error"], problem.get("code", "start"), 503)
        if (home / "instance.json").is_file():
            try:
                info = control.visit(home)
                return info, info["pid"] != process.pid
            except Fault:
                pass
        if process.poll() is not None:
            if process.returncode == 3 and retry_busy:
                # A simultaneous stop may release the workspace without ever
                # advertising a usable descriptor. Claim only after that release.
                from atelier2.identity import Exclusive
                try:
                    with Exclusive(home):
                        pass
                except Fault as issue:
                    if issue.code != "busy":
                        raise
                else:
                    return _spawn(home, retry_busy=False)
            if process.returncode == 3 and not retry_busy:
                fail("启动或停止仍在进行。请稍后重新双击启动，原工作区不受影响。", "busy", 409)
            if process.returncode not in (3, 4) and not response.is_file():
                fail("未能启动服务。请检查运行目录，关闭后运行 Diagnose.cmd。", "start", 503)
        time.sleep(.12)
    fail("画室尚未就绪。请核对空间和后台实例，再次启动将只复用已认证的画室。", "timeout", 503)


def _service(code):
    check(re.fullmatch("[0-9a-f]{32}", code), "参数无效")
    home = home_path()
    try:
        from atelier2.server import serve
        serve(home, _port())
        return 0
    except Fault as error:
        detail = error.body
    except sqlite3.Error:
        detail = dict(error="无法打开工作区数据库，请检查磁盘与备份。", code="database")
    except (ModuleNotFoundError, ImportError):
        detail = dict(error="本机依赖不完整，请阅读 v2/README.md 的恢复说明。", code="dependency")
    except Exception as exc:
        detail = dict(error=f"服务未能启动（{type(exc).__name__}）。请检查磁盘空间和运行目录。", code="bootstrap")
    if detail["code"] == "busy":
        return 3
    atomic(home / "tmp" / (code + ".json"), encode(detail).encode("utf-8"))
    return 4


def launch(browser=True, silent=False):
    _port()  # Reject a stale port override before creating a new workspace.
    home = _prepare_home()
    if not silent:
        print("  Atelier   正在核验本机画室，首次启动会绘制一张校验图…", flush=True)
    try:
        info = control.visit(home)
        reused = True
    except Fault:
        info, reused = _spawn(home)
    entry = control.visit(home, "/api/launch", {})["entry"]
    check(re.fullmatch(r"entry-[a-f0-9]{32}\.html", entry), "启动页不正确。", "invalid_entry")
    file = plain(home / "launch" / entry)
    url = "http://127.0.0.1:" + str(info["port"])
    opened = False
    if browser:
        try:
            os.startfile(str(file))
            opened = True
        except OSError:
            pass
    result = {"ok": True, "url": url, "reused": reused, "pid": info["pid"],
              "opened": opened, "alternate": info["preferred"] != info["port"]}
    if not opened:
        result["entry"] = str(file)
    if not silent:
        print("  " + ("已连接原有画室" if reused else "画室已就绪") + "   " + url, flush=True)
        if result["alternate"]:
            print("  默认端口被占用，已换用空闲端口。原进程不受影响。")
        if not opened:
            print("  请在两分钟内打开一次性启动页\n ", file)
        from atelier2.common import is_demo
        button = "Stop-Demo.cmd" if is_demo(home) else "Stop-Atelier.cmd"
        print(f"  关网页后服务仍在。请双击 {button} 停止。")
    return result


def _idle(home):
    """A missing descriptor alone does not establish a clean shutdown."""
    if not home.is_dir() or not plain(home / "instance.lock").exists():
        return True
    from atelier2.identity import Exclusive
    try:
        with Exclusive(home):
            return not (home / "instance.json").exists()
    except Fault as issue:
        if issue.code != "busy":
            raise
        return False


def _running(home):
    deadline = time.monotonic() + 3
    while True:
        try:
            return control.visit(home)
        except Fault as issue:
            if issue.code != "stopped":
                raise
            if _idle(home):
                return None
            if time.monotonic() >= deadline:
                fail("工作区正被使用，暂时无法核实服务状态。请稍后重试或重新双击启动。", "busy", 409)
        time.sleep(.15)


def stop():
    home = home_path()
    try:
        info = _running(home)
        if info is None:
            return {"ok": True, "stopped": True, "already": True}
    except Fault as issue:
        if issue.code == "busy":
            raise
        fail("未找到可验证的运行实例，没有终止任何进程。可重新双击启动进行恢复。", "not_running", 409)
    control.visit(home, "/api/stop", {})
    deadline = time.monotonic() + 150
    while time.monotonic() < deadline:
        try:
            if _idle(home) or ((home / "instance.json").is_file()
                               and control.descriptor(home)["instance"] != info["instance"]):
                return {"ok": True, "stopped": True, "pid": info["pid"]}
        except (FileNotFoundError, PermissionError, Fault):
            # Windows can transiently deny new opens of a file pending deletion.
            # Poll the authenticated instance only. Never re-submit the stop.
            pass
        time.sleep(.12)
    fail("仍在等待已受理的本地工作结束。请稍后使用诊断确认。", "draining", 503)


def diagnose():
    home = home_path()
    info = _running(home)
    if info is None:
        from atelier2.media import implementation, catalogue, material
        lock = implementation()
        for key in catalogue():
            material(key)
        return dict(ok=True, running=False, runtime=lock["node"], note="运行环境校验通过。请双击启动以检查数据库和当前版本。")
    state = control.visit(home, "/api/diagnose")
    return dict(state, running=True, url="http://127.0.0.1:" + str(info["port"]), pid=info["pid"])


def reset_demo():
    """Rotate the exact, stopped demo folder in place, retaining every byte."""
    from atelier2.common import DEMO
    from atelier2.identity import Exclusive
    from atelier2.backup import _inventory
    home = home_path()
    check(home == DEMO and home.resolve() == DEMO and DEMO.parent == ROOT / "data",
          "重置只适用于默认演示库。请双击 Reset-Demo.cmd。", "demo_only", 409)
    if not home.exists() or not any(home.iterdir()):
        return dict(ok=True, reset=False)
    check((home / "edition.p07").is_file() and (home / "workspace.json").is_file()
          and (home / "instance.lock").is_file(), "演示库标记不完整，未移动任何内容。", "demo_identity", 409)
    check(_idle(home), "请先双击 Stop-Demo.cmd 正常停止演示，再重置。", "demo_busy", 409)
    dest = plain(home.parent / ("demo-saved-" + time.strftime("%Y%m%d-%H%M%S") + "-" + uid()[:8]))
    check(dest.parent == home.parent and not dest.exists(), "保存位置冲突。请重试。", "demo_exists", 409)
    try:
        with Exclusive(home):
            counts, _, _ = _inventory(home)
        # The Windows exclusive file handle prevents a move during use. A
        # concurrent startup either wins before the rename or opens a new home.
        check(plain(home).resolve() == DEMO, "演示目录已变化。", "unsafe_path", 409)
        os.rename(home, dest)
    except OSError:
        fail("未能单独保存演示库。请关闭占用文件的窗口，检查目录后再试。", "demo_busy", 409)
    return dict(ok=True, reset=True, saved=str(dest), summary=counts)


def main(argv):
    machine = "--json" in argv
    quiet = "--no-browser" in argv
    args = [a for a in argv if a not in ("--json", "--no-browser")]
    try:
        if len(args) == 2 and args[0] == "_serve":
            return _service(args[1])
        if args == ["start"]:
            out = launch(not quiet, machine)
        elif args == ["stop"]:
            if not machine:
                print("  正在核对本机实例，等待已接任务完成…", flush=True)
            out = stop()
            if not machine:
                print("  画室已停止。草稿、版本和原图已保留。")
        elif args == ["backup"]:
            from atelier2.backup import backup
            out = backup(home_path())
            if not machine:
                print("  本机备份完成。请与当前的 v2 和专用运行环境配套保管。")
                print(" ", out["path"])
                print("  清单 SHA-256", out["manifestSha256"])
                print("  包含受保护的归档凭据与原图，请勿上传。恢复后重新签发调用凭据。见 BACKUP.md。")
        elif args in (["diagnose"], ["status"]):
            out = diagnose()
            if not machine:
                if out["running"]:
                    print(f'  本机画室可用    {out["url"]}    {out["active"]}    待核对 {out["unknown"]} 单')
                    print("  数据库、入口、运行图、私有依赖和发布校验图通过。")
                else:
                    print("  画室已停止。", out["note"])
        elif args == ["reset-demo"]:
            out = reset_demo()
            if not machine:
                if out["reset"]:
                    print("  原演示库完整保存在", out["saved"])
                print("  下次双击 Start-Demo.cmd 将从空演示库开始，常规库不变。")
        else:
            from atelier2 import cli
            return cli.main(argv)
        if machine:
            print(json.dumps(out, ensure_ascii=True, allow_nan=False, sort_keys=True, separators=(",", ":")))
        return 0
    except Fault as error:
        body = dict(error.body, ok=False, status=error.status)
    except (KeyboardInterrupt, EOFError):
        body = dict(ok=False, code="cancelled", error="已中止客户端操作，请先核对原单。")
    except Exception as error:
        body = dict(ok=False, code="local", error=f"本机操作未完成（{type(error).__name__}），请查看 v2/README.md。")
    print(json.dumps(body, ensure_ascii=True, allow_nan=False) if machine else "  " + body["error"],
          file=sys.stdout if machine else sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
