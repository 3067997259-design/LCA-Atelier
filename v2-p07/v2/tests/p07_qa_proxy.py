"""Author CLI route round trips in a loopback lab. No provider requests or proxy daemon."""
from __future__ import annotations

import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from p07_qa_lab import require
from p07_qa_scope import area, scoped
from gemini_fixture import options, rig


def exercise(s):
    s.start()
    require(s.lab.base.startswith("https://127.0.0.1:") and s.api("providers")["test"], "Test peer only")
    port = s.port + 1
    rows = []
    for label, protocol in (("g", "gemini-v1beta/1"), ("o", "openai-v1-inline/1")):
        for action in ("manual", "direct"):
            ident = label + action
            initial = {"proxyMode": "manual", "proxyHost": "127.0.0.1", "proxyPort": port} if action == "direct" else {}
            s.connect(ident, protocol=protocol, **initial)
            opts = ["--proxy-port", str(port)] if action == "manual" else ["--direct"]
            changed = s.cmd("atelier.cmd", "connection", "set", ident, "--expect", "1", *opts, check=False)
            cfg = next(row for row in s.api("providers")["connections"] if row["id"] == ident)
            require(cfg["protocol"] == protocol and cfg["configured"], "Expected same configured connection")
            preview = s.cmd("atelier.cmd", "connection", "directory", ident, "--expect", str(cfg["rev"]), check=False)
            expected = action == "manual"
            correct = (changed["ok"] and cfg["rev"] == 2 and cfg["proxyMode"] == action and
                       (cfg.get("proxyHost"), cfg.get("proxyPort")) == (("127.0.0.1", port) if expected else (None, None))
                       and preview["ok"] and ((str(port) in preview["route"]) == expected))
            rows.append(dict(protocol=protocol, requested=action, ok=correct, revision=cfg["rev"],
                             actual=cfg["proxyMode"], code=changed.get("code"), preview=preview.get("route"),
                             previewCode=preview.get("code")))
    require(s.n == 0, "Configuration and preview contacted provider")
    s.write("proxy.json", dict(ok=all(row["ok"] for row in rows), rows=rows, received=s.n))
    s.record("CLI route transitions and read-only directory preview")


if __name__ == "__main__":
    base = area()
    require(Path.cwd() == base / "tmp" and not os.getenv("ATELIER_TEST_CA"), "Use the QA runner")
    args = options()
    require(scoped(args.temp) == base / "sandbox" and scoped(args.out) == base / "details" and
            args.port == int(os.environ["ATELIER_V2_PORT"]), "Confined workspace required")
    with rig(args) as studio:
        exercise(studio)
