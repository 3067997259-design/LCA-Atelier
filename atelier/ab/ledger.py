"""Debit on attempted submission, with fail-closed recovery from a stale job."""

from contextlib import contextmanager
import json
import os
import time

from .session import WORK, CUTOFF, check, line, utc, manifest


def journal(root=WORK):
    p = root / "events.jsonl"
    if not p.exists():
        return []
    return [json.loads(s) for s in p.read_text(encoding="utf8").splitlines()]


def append(phase, root=WORK, **kw):
    return line(root / "events.jsonl", dict(phase=phase, **kw))


def available(root=WORK, seconds=960):
    check(not any((root / k).exists() for k in ("STOP", "END", "SHA256.json")), "Closed or stopped session")
    check(time.time() + seconds <= CUTOFF, "Reserved for closeout")


def finished(root=WORK):
    return {r["key"]: r for r in journal(root) if r["phase"] == "success"}


def check_start(key, kind, sha, root=WORK, retry=False, seconds=960, plan=None):
    available(root, seconds)
    records = journal(root)
    if plan is None:
        plan = manifest()
    budget = plan["budget"]
    attempts = [r for r in records if r["phase"] == "debit"]
    sampled = [r for r in attempts if r["kind"] == "sample"]
    prior = [r for r in attempts if r["key"] == key]
    deaths = [r for r in records if r["phase"] in {"success", "failure"}]
    if len(deaths) >= 2:
        check(not all(r.get("resource_stop") for r in deaths[-2:]), "Two resource failures in a row")
    check(key not in finished(root), "Successful job already recorded")
    if kind == "sample":
        job = next((j for j in plan["jobs"] if j["id"] == key), None)
        check(job is not None, "Unknown job")
        check(all(dep in finished(root) for dep in job["after"]), "Unmet dependency")
        check(len(sampled) < budget["max_sampling_attempts"], "Sample limit")
        if prior:
            count = len(sampled) - len({r["key"] for r in sampled})
            check(count < budget["retries_total"], "No retry credit")
    else:
        check(kind == "encode", "Unknown request kind")
    if prior:
        check(len(prior) <= budget["retries_per_job"], "Already retried")
        check(retry, "Previous debit requires technical review")
        check(prior[-1]["sha"] == sha, "Recipe changed since debit")
        failure = [r for r in records if r["phase"] == "failure" and r["attempt"] == prior[-1]["attempt"]]
        check(
            len(failure) == 1 and failure[0].get("retry_safe"),
            "No proof of technical failure and empty output",
        )
    return len(prior) + 1


def debit(key, kind, sha, attempt, root=WORK, retry=False, plan=None):
    ordinal = check_start(key, kind, sha, root, retry, seconds=0, plan=plan)
    return append("debit", root, key=key, kind=kind, sha=sha, attempt=attempt, ordinal=ordinal)


@contextmanager
def exclusive(root=WORK):
    """A process crash releases the OS lock. Old debits remain closed."""
    import msvcrt

    available(root, 0)
    with (root / "worker.lock").open("a+b") as f:
        if f.tell() == 0:
            f.write(b"0")
            f.flush()
        f.seek(0)
        msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        try:
            yield
        finally:
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)


def mark_skip(key, why, root=WORK):
    check(key not in finished(root), "Completed")
    check(key in {j["id"] for j in manifest()["jobs"]}, "Unknown job")
    check(why.strip(), "Need an explicit reason")
    append("skip", root, key=key, reason=why, when=utc(), pid=os.getpid())
