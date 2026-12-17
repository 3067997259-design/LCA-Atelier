import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch

from atelier.ab import ledger


class AdmissionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.plan = dict(
            budget=dict(max_sampling_attempts=4, retries_total=1, retries_per_job=1),
            jobs=[dict(id=x, after=["a"] if x == "b" else []) for x in "abcd"],
        )
        now = patch("atelier.ab.ledger.CUTOFF", 9e12)
        now.start()
        self.addCleanup(now.stop)

    def start(self, name="a", retry=False, sha="f"):
        idx = len(ledger.journal(self.root))
        return ledger.debit(name, "sample", sha, str(idx), self.root, retry=retry, plan=self.plan)

    def finish(self, r, success=True, safe=False, pressure=False):
        ledger.append(
            "success" if success else "failure",
            self.root,
            key=r["key"],
            attempt=r["attempt"],
            retry_safe=safe,
            resource_stop=pressure,
        )

    def test_crash_after_debit(self):
        self.start()
        with self.assertRaises(RuntimeError):
            self.start(retry=True)

    def test_done_and_dependencies(self):
        with self.assertRaises(RuntimeError):
            self.start("b")
        self.finish(self.start())
        self.finish(self.start("b"))
        with self.assertRaises(RuntimeError):
            self.start("a", True)

    def test_limit_and_retry(self):
        self.finish(self.start(), False, True)
        with self.assertRaises(RuntimeError):
            self.start("a", True, "changed")
        self.finish(self.start("a", True))
        self.finish(self.start("c"))
        self.finish(self.start("b"))
        with self.assertRaises(RuntimeError):
            self.start("d")

    def test_unconfirmed(self):
        self.finish(self.start(), False)
        with self.assertRaises(RuntimeError):
            self.start("a", True)

    def test_pressure(self):
        for x in ["a", "d"]:
            self.finish(self.start(x), False, True, True)
        with self.assertRaises(RuntimeError):
            self.start("c")

    def test_stop(self):
        (self.root / "STOP").touch()
        with self.assertRaises(RuntimeError):
            self.start()

    def test_retry_credit(self):
        self.finish(self.start(), False, True)
        self.finish(self.start("a", True), False, True)
        self.finish(self.start("c"), False, True)
        with self.assertRaises(RuntimeError):
            self.start("c", True)

    def test_reentry(self):
        import sys

        if sys.platform != "win32":
            self.skipTest("Uses Windows locking")
        with ledger.exclusive(self.root):
            with self.assertRaises(OSError):
                with ledger.exclusive(self.root):
                    self.start()
        with ledger.exclusive(self.root):
            self.finish(self.start())

    def test_cutoff(self):
        with patch("atelier.ab.ledger.CUTOFF", 0):
            with self.assertRaises(RuntimeError):
                self.start()
