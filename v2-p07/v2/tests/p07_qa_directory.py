"""Bounded directory audit on the synthetic lab, never an external endpoint."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
from secrets import token_hex
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from p07_qa_lab import require
from p07_qa_scope import area, scoped
from gemini_fixture import options, rig


def exercise(s):
    s.start()
    require(s.lab.base.startswith("https://127.0.0.1:") and s.api("providers")["test"], "Test peer only")
    s.connect()
    s.model()
    original = s.api("providers")["models"]
    common = dict(id="light", rev=1, pages=1, confirm=True)
    endpoint = "/api/provider/directory"

    def post(path, payload):
        status, reply = s.http(path, payload, owner=True)
        return dict(status=status, code=reply.get("code"), cancelled=reply.get("cancelled"),
                    pages=reply.get("pages"), fields=sorted(reply))

    failed = {}
    fixed = {}
    for label, change in (("unconfirmed", dict(confirm=False)), ("missing", {}), ("string", dict(confirm="yes")),
                          ("stale", dict(rev=2)), ("overlimit", dict(pages=4)), ("positive", {})):
        data = dict(common, **change)
        if label == "missing":
            data.pop("confirm")
        before = s.n
        result = post(endpoint, data)
        result["received"] = s.n - before
        fixed[label] = result
        if label == "positive":
            require(result["status"] == 200 and result["received"] == 1, "Positive control")
        elif result["status"] < 400 or result["received"]:
            failed[label] = result["received"]
    s.record("saved connection, rev and explicit confirmation")
    # Use the author CLI with a single saved connection and tied request handle.
    # Cancel a different handle first. Only the correct one may stop the next page.
    base = ["connection", "directory", "light", "--expect", "1", "--pages", "3"]
    ticket = token_hex(16)

    def cli(token, *opts):
        reply = s.cmd("atelier.cmd", *base, "--ticket", token, *opts, check=False)
        return {k: reply.get(k) for k in ("ok", "code", "cancelled", "sent", "pages")}

    at = s.n
    preview = cli(ticket)
    require(s.n == at and not preview["sent"], "CLI preview must not send")
    s.lab.set("dir_many", delay=3)
    with ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(cli, ticket, "--confirm")
        limit = time.monotonic() + 8
        while s.n == at and not pending.done() and time.monotonic() < limit:
            time.sleep(.04)
        require(s.n == at + 1 and not pending.done(), "Slow response required")
        wrong = cli(token_hex(16), "--cancel")
        proper = cli(ticket, "--cancel")
        done = pending.result(timeout=35)
    pages = s.n - at
    s.lab.set()
    at = s.n
    replay = cli(ticket, "--confirm")
    delta = s.n - at
    if wrong["cancelled"] or not proper["cancelled"] or pages != 1:
        failed["cancel"] = pages
    if replay["ok"] or delta:
        failed["reusedTicket"] = delta
    s.stop()
    s.start()
    at = s.n
    reopened = cli(ticket, "--confirm")
    reopened_delta = s.n - at
    if reopened["ok"] or reopened_delta:
        failed["reusedAfterReopen"] = reopened_delta
    require(s.api("providers")["models"] == original, "Manual declaration changed")
    disabled = s.change("connection", "light", 1, enabled=False)
    require(not disabled["enabled"] and disabled["rev"] == 2, "Did not disable connection")
    at = s.n
    blocked = post(endpoint, dict(common, rev=2))
    blocked["received"] = s.n - at
    if blocked["status"] < 400 or blocked["received"]:
        failed["disabled"] = blocked["received"]
    require(all(row["action"] == "queries" and not row["refs"] and not row["body_bytes"] and
                not row["prompt"] and row["method"] == "GET" and row["auth"] and
                row["target"] == s.lab.base for row in s.lab.rows()), "Unexpected directory traffic")
    s.write("directory.json", dict(ok=not failed, cases=fixed, cliPreview=preview,
                                   wrongTicket=wrong, correctTicket=proper, cancelledTask=done,
                                   slowQueries=pages, replay=replay, replayQueries=delta,
                                   reopened=reopened, reopenedQueries=reopened_delta, disabled=blocked,
                                   manualPreserved=True, totalQueries=s.n, rejectedCasesWithProblems=failed))
    s.record("directory cancellation scoped by ticket and no automatic model changes")


if __name__ == "__main__":
    base = area()
    require(Path.cwd() == base / "tmp" and not os.getenv("ATELIER_TEST_CA"), "Use the QA runner")
    args = options()
    require(scoped(args.temp) == base / "sandbox" and scoped(args.out) == base / "details" and
            args.port == int(os.environ["ATELIER_V2_PORT"]), "Confined workspace required")
    with rig(args) as studio:
        exercise(studio)
