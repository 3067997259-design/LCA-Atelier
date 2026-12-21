"""Process-local socket allowlist. Run only in the P07 private synthetic lab."""
from __future__ import annotations

from collections import Counter
import json
import os
from pathlib import Path
import sys

PRODUCT = Path(__file__).resolve().parents[1]


def check_ports(port):
    assert sys.flags.optimize == 0 and sys.flags.isolated and 19300 <= port <= 19338
    assert not [k for k in os.environ if k.casefold().endswith("_proxy")]


def restrict(*, connect=(), bind=(), gui_loop=False):
    counts = Counter()
    wake_sockets = set()

    def guard(event, args):
        if event in ("socket.bind", "socket.connect", "socket.sendto", "socket.getaddrinfo"):
            addr = args[:2] if event == "socket.getaddrinfo" else args[-1]
            # CPython on Windows creates a private loopback pair for Playwright's asyncio wakeups.
            # This applies only to the UI driver. Neither service nor TLS peer permits these binds.
            if gui_loop and sys._getframe(1).f_code.co_name == "_fallback_socketpair":
                if event == "socket.bind" and addr == ("127.0.0.1", 0):
                    wake_sockets.add(args[0])
                    counts["guiWakeBind"] += 1
                    return
                if event == "socket.connect":
                    receiver = next((s for s in wake_sockets if s.getsockname() == addr), None)
                    if receiver:
                        wake_sockets.remove(receiver)
                        counts["guiWakeConnect"] += 1
                        return
            ports = bind if event == "socket.bind" else connect
            if event == "socket.sendto" or not (isinstance(addr, tuple) and len(addr) == 2
                                                 and addr[0] == "127.0.0.1" and addr[1] in ports):
                counts["blocked"] += 1
                raise PermissionError("Only the process's own fixture port is available.")
            counts[event] += 1
        if event in ("socket.gethostbyaddr", "socket.gethostbyname", "socket.getservbyname"):
            raise OSError("DNS disabled for this fixture")

    sys.addaudithook(guard)
    return counts


def serve():
    app_port = int(os.environ["ATELIER_V2_PORT"])
    peer_port = app_port + 1
    check_ports(app_port)
    tmp = Path(os.environ["TEMP"]).resolve()
    assert tmp.drive.casefold() == "d:" and "review" in tmp.parts and tmp.parent != tmp
    home = Path(os.environ["ATELIER_V2_HOME"])
    ca = Path(os.environ["ATELIER_TEST_CA"])
    assert home == tmp / "workspace" and ca == tmp / "peer.pem" and ca.is_file()
    assert os.environ["P07_LAB_CHILD"] == "review-service"
    guard = restrict(connect=(peer_port,), bind=(app_port,))
    if os.environ.get("P07_REVIEW_PAUSE") == "before_final_gate":
        # Test rendezvous only. Pause after the transaction and before transport's
        # final permission check. Nothing here changes the request or its outcome.
        import time
        assert tmp.name.startswith("scope")
        def pause(event, args):
            if event != "atelier.external_send" or not (tmp / "pause-here").exists():
                return
            with (tmp / "paused-run").open("x", encoding="ascii") as f:
                f.write(args[0])
            deadline = time.monotonic() + 30
            while not (tmp / "resume").exists():
                assert time.monotonic() < deadline, "scope probe timed out"
                time.sleep(0.03)
        sys.addaudithook(pause)
    sys.path.insert(0, str(PRODUCT))
    import atelier
    from atelier2 import net_proxy, server, transport

    # Exercise both denial paths without opening or resolving a remote destination.
    for dest in (("192.0.2.1", 443), ("127.0.0.1", 1)):
        try:
            sys.audit("socket.connect", None, dest)
        except PermissionError:
            pass
        else:
            raise AssertionError("socket allowlist is not active")
    try:
        transport.normalize_base("https://provider.invalid/v1", ca=ca)
    except transport.TransportError as e:
        assert e.code == "provider_target"
    else:
        raise AssertionError("CA lab accepted a non-loopback target")
    assert net_proxy.resolve_proxy("direct", ca=ca) is None and guard == {"blocked": 2}
    safety = {"pid": os.getpid(), "bind": ["127.0.0.1", app_port], "connect": ["127.0.0.1", peer_port],
              "nonLoopbackAccepted": False, "proxy": "direct", "inheritedProxies": 0,
              "simulatedDenyChecks": guard.pop("blocked")}
    (tmp / "guard.json").write_text(json.dumps(safety), encoding="utf-8")
    try:
        server.serve(atelier._prepare_home(), app_port)
    finally:
        (tmp / "guard-end.json").write_text(json.dumps({**safety, "actual": guard}), encoding="utf-8")


if __name__ == "__main__":
    serve()
