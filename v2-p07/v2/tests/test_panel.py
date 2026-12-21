"""Independent, offline M1 panel checks. No web server, model or database writes outside the product.

Run: bundled python.exe -I -B -X utf8 v2/tests/test_panel.py [--group GROUP]
Only creates brand new synthetic workspaces and evidence below .local/GROUP/qa/TAG and runs/GROUP/qa/TAG.
"""

from collections import Counter
from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
from itertools import permutations
import json
import os
from pathlib import Path
import re
import secrets
import sys
import time
import unittest
from unittest.mock import patch

from PIL import Image

PRODUCT = Path(__file__).resolve().parents[1]
ROOT = PRODUCT.parents[1]
QA_TAG = os.environ.get("ATELIER_QA_TAG", "unit")
if not re.fullmatch(r"[A-Za-z0-9_-]{1,36}", QA_TAG):
    raise ValueError("Invalid P07 QA tag")
QA = Path("qa") / QA_TAG
sys.path.insert(0, str(PRODUCT))
from atelier2 import VERSION, drawing, engine, media, review  # noqa: E402
from atelier2.common import Fault, RUNTIME, digest, plain, uid  # noqa: E402
from atelier2.identity import Exclusive, Identity  # noqa: E402
from atelier2.studio import Studio  # noqa: E402

GROUP = None
TARGETS = ((153, 68, 101), (142, 57, 121), (168, 75, 85))
WEIGHTS = {"balanced": (32, 28, 40), "light": (65, 25, 10), "color": (15, 10, 75)}
INK = (
    ((255, 85, 85), (85, 255, 255)),
    ((0, 0, 0), (255, 255, 255)),
    ((126, 126, 126), (126, 126, 126)),
)
# Hand-calculated luminance mean, population SD, mean HSV saturation.
METRICS = ((170, 34, 170), (128, 128, 0), (126, 0, 0))


def scores(index, profile):
    return [
        round(
            max(
                0,
                98
                - 0.0091 * sum(abs(v - t) * w for v, t, w in zip(METRICS[index], targets, WEIGHTS[profile])),
            ),
            1,
        )
        for targets in TARGETS
    ]


def sha(data):
    return hashlib.sha256(data).hexdigest()


def stamp():
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def locations():
    if not (
        sys.flags.dont_write_bytecode
        and sys.flags.isolated
        and sys.flags.utf8_mode
        and Path(sys.executable).resolve() == RUNTIME / "python" / "python.exe"
    ):
        raise RuntimeError("请使用画室私有 Python -I -B -X utf8")
    suffix = secrets.token_hex(4)
    group = GROUP or stamp() + "-atelier-v2-panel-" + suffix
    if not re.fullmatch(r"\d{8}T\d{6}Z-atelier-v2-[A-Za-z0-9-]{3,40}", group):
        raise ValueError("无效验收组")
    if GROUP and not (ROOT / "runs" / group).is_dir():
        raise ValueError("请省略 --group 以创建独立验收组")
    targets = [ROOT / area / group / QA / "panel" / (stamp() + "-" + suffix) for area in (".local", "runs")]
    for path in targets:
        for parent in [*reversed(path.parents), path]:
            plain(parent)
        path.mkdir(parents=True, exist_ok=False)
    os.environ["TMP"] = os.environ["TEMP"] = str(targets[0])
    return targets


class Exhibits:
    """Inject synthetic pixel pairs and metadata no seat should see."""

    def __init__(self):
        self.pages = []
        for a, b in INK:
            im = Image.new("RGB", (128, 80), a)
            im.paste(b, (64, 0, 128, 80))
            im.info = {"model": "fake", "comment": "non-public draft note"}
            im.filename = "synthetic.png"
            im.format = "PNG"
            self.pages.append(im)

    def get(self, record):
        return self.pages[record["i"]]


@contextmanager
def session(home):
    with Exclusive(home):
        app = Studio(home, Identity(home).stamp)
        try:
            yield app
        finally:
            app.close()


def select(run):
    return next(step for step in run["trace"] if step["type"].endswith(".Select"))


class ReorderSteps:
    """Inject read-side faults after SELECT. Original database is never edited by the test."""

    def __init__(self, db, mode):
        self.db, self.mode = db, mode

    def execute(self, sql, bindings):
        rows = self.db.execute(sql, bindings)
        if "FROM events" not in sql:
            return rows
        data = [dict(row) for row in rows]
        if self.mode == "reorder":
            data[0], data[-1] = data[-1], data[0]
        elif self.mode == "missing":
            data.pop(-2)
        elif self.mode == "rewrite":
            row = data[-2]
            payload = json.loads(row["payload"])
            payload["inputs"]["ballots"]["panel"][0]["rows"][0]["score"] = 999
            row["payload"] = json.dumps(payload)
        return data


class TestPanel(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.home, cls.out = locations()
        cls.events = []
        cls.files = {
            name: sha((PRODUCT / "atelier2" / name).read_bytes())
            for name in ("engine.py", "review.py", "media.py", "operations.py", "journal.py", "studio.py")
        }
        cls.files["test_panel.py"] = sha(Path(__file__).read_bytes())
        print("panel", cls.out.relative_to(ROOT), flush=True)

    @classmethod
    def tearDownClass(cls):
        with (cls.out / "observations.json").open("x", encoding="utf8") as out:
            json.dump(
                dict(product=VERSION, sourceSHA=cls.files, records=cls.events),
                out,
                ensure_ascii=False,
                indent=2,
            )

    def note(self, kind, **data):
        self.events.append({"kind": kind, **data})

    def test_blind_pixels_and_order(self):
        source = Exhibits()
        original = review._seat
        observed = []
        aliases = set()
        orderings = Counter()

        def seat(number, profile, exhibits):
            self.assertEqual(number, len(observed) % 3)
            self.assertIn(profile, WEIGHTS)
            shown = []
            for alias, image in exhibits:
                self.assertRegex(alias, r"^[a-f0-9]{12}$")
                self.assertNotIn(alias, aliases)
                aliases.add(alias)
                self.assertEqual(
                    (image.mode, image.size, image.info, image.format), ("RGB", (128, 80), {}, None)
                )
                self.assertFalse(getattr(image, "filename", None))
                self.assertTrue(all(image is not other for other in source.pages))
                shown.append(dict(alias=alias, rgb=sha(image.tobytes())))
            observed.append(dict(seat=number + 1, profile=profile, shown=shown))
            return original(number, profile, exhibits)

        reductions = {"mean": lambda vs: sum(vs) / 3, "median": lambda vs: sorted(vs)[1], "floor": min}
        decisions = 0
        with patch.object(review, "_seat", seat):
            for count in (2, 3):
                for order in permutations(range(count)):
                    for profile in WEIGHTS:
                        # Deliberately unusable duplicate owner/producer labels, distinct pixels.
                        batch = {
                            "id": uid(),
                            "items": [dict(i=i, owner="duplicate", source="ignored") for i in order],
                        }
                        votes = review.judge(source, batch, profile, uid(), uid(), "tester")
                        positions = [list(p["assignments"].values()) for p in votes["panel"]]
                        orderings[str(count)] += 1
                        for i, seat_votes in enumerate(votes["panel"]):
                            rotation = i % count
                            self.assertEqual(positions[i], positions[0][rotation:] + positions[0][:rotation])
                            self.assertEqual(sorted(positions[i]), list(range(count)))
                            for v, shown in zip(seat_votes["rows"], observed[-3 + i]["shown"], strict=True):
                                j = order[seat_votes["assignments"][v["alias"]]]
                                self.assertEqual(
                                    shown, dict(alias=v["alias"], rgb=sha(source.pages[j].tobytes()))
                                )
                                self.assertEqual(tuple(v["metrics"]), METRICS[j])
                                self.assertEqual(tuple(v["targets"]), TARGETS[i])
                                self.assertEqual(v["score"], scores(j, profile)[i])
                                self.assertTrue(v["reason"] and v["concern"])
                        for rule, reduce in reductions.items():
                            expected = [round(reduce(scores(j, profile)), 2) for j in order]
                            for threshold in (0, 50, 100):
                                out = review.aggregate(votes, rule, threshold)
                                winner = (
                                    expected.index(max(expected)) + 1 if max(expected) >= threshold else None
                                )
                                self.assertEqual(out["winner"], winner)
                                self.assertEqual([r["score"] for r in out["results"]], expected)
                                self.assertTrue(all(r["decision"] for r in out["results"]))
                                decisions += 1
        self.note(
            "blind",
            orders=orderings,
            scoring=decisions,
            aliases=len(aliases),
            seats=len(observed),
            sample=observed[-3:],
            expected={p: [scores(i, p) for i in range(3)] for p in WEIGHTS},
        )

    def test_ties_rejections_and_unsigned_boundary(self):
        same = {"id": uid(), "items": [{"i": 0, "source": "a"}, {"i": 0, "source": "b"}]}
        source = Exhibits()
        votes = review.judge(source, same, "balanced", uid(), uid(), "tester")
        answer = review.aggregate(votes, "mean", 0)
        self.assertEqual(answer["winner"], 1)
        self.assertIn("同分", answer["results"][1]["decision"])
        self.assertIsNone(review.aggregate(votes, "mean", 100)["winner"])
        # This image's lowest of three scores is exactly 56.0.
        on_cut = review.aggregate(votes, "floor", 56)
        self.assertEqual([r["score"] for r in on_cut["results"]], [56.0, 56.0])
        self.assertEqual(on_cut["winner"], 1)
        self.assertIsNone(review.aggregate(votes, "floor", 57)["winner"])
        for case in ("order", "seat", "mapping", "row", "omit"):
            bad = deepcopy(votes)
            first = bad["panel"][0]
            if case == "order":
                bad["batch"]["items"].reverse()
            elif case == "seat":
                bad["panel"].reverse()
            elif case == "mapping":
                first["assignments"][first["rows"][1]["alias"]] = first["assignments"][
                    first["rows"][0]["alias"]
                ]
            elif case == "row":
                first["rows"][0]["alias"] = "invalid"
            else:
                bad["panel"].pop()
            with self.assertRaises(Fault) as rejected:
                review.aggregate(bad, "mean", 0)
            self.assertEqual((rejected.exception.code, rejected.exception.status), ("bad_votes", 409))
        # Arithmetic helper, not the API. No signed receipt is supplied here.
        untrusted = deepcopy(votes)
        untrusted["job"] = uid()
        raw = review.aggregate(untrusted, "mean", 0)
        self.assertEqual(raw["results"], answer["results"])
        self.assertNotEqual(raw["ticketsHash"], answer["ticketsHash"])
        self.note(
            "tie",
            answer=answer,
            cutoff=on_cut,
            rejected_above_cutoff=True,
            invalid_structures=5,
            unsigned_helper_recomputes_hash=True,
        )

    def execute_one(self, app, params, expect=(3, 3, 1), state="delivered"):
        with (
            patch.object(drawing, "render_card", wraps=drawing.render_card) as image,
            patch.object(review, "_seat", wraps=review._seat) as seats,
            patch.object(review, "aggregate", wraps=review.aggregate) as agg,
        ):
            result = app.fork(params) if "mode" in params else app.preview(params)
            deadline = time.monotonic() + 80
            while result["pending"] and time.monotonic() < deadline:
                time.sleep(0.05)
                result = app.status(result["id"])
            self.assertEqual(result["state"], state, result.get("error"))
            calls = (image.call_count, seats.call_count, agg.call_count)
            self.assertEqual(calls, expect)
            self.assertEqual(result["counts"], dict(zip(("draws", "judges", "aggregations"), calls)))
        pick = select(result)
        tickets = pick["inputs"]["ballots"]
        batch = tickets["batch"]
        decision = pick["detail"]["decision"]
        self.assertEqual((digest(tickets), digest(batch)), (decision["ticketsHash"], tickets["batchHash"]))
        self.assertEqual(digest(result["trace"]), result["receipt"]["traceHash"])
        if state == "delivered":
            chosen = batch["items"][decision["winner"] - 1]
            self.assertEqual(sha(app.image(result["id"])), chosen["sha256"])
        else:
            with self.assertRaises(Fault) as denied:
                app.image(result["id"])
            self.assertEqual((denied.exception.status, denied.exception.code), (409, "not_ready"))
            self.assertNotIn("sha256", result)
        self.note(
            "run",
            run=result["id"],
            job=result["job"],
            parent=result["parent"],
            mode=result["mode"],
            state=state,
            receipt=result["receipt"],
            observed=calls,
            decision=decision,
            png=result.get("sha256"),
            tickets=tickets,
        )
        return result, tickets

    def refused(self, app, params, reason, code):
        total = app.runs()["total"]
        with self.assertRaises(Fault) as denied:
            app.fork(params)
        self.assertEqual(denied.exception.code, code)
        self.assertEqual(app.runs()["total"], total)
        self.note("denied", case=reason, status=denied.exception.status, code=code, unchanged=total)

    def test_studio_forks_and_history(self):
        request = dict(request="桃子在图书馆看见晴汐，第二次相遇 " + uid()[:6], flow="jury", rev=1)
        with session(self.home) as app:
            a, ta = self.execute_one(app, request)
            b, tb = self.execute_one(app, request)
            self.assertNotEqual((a["id"], a["job"]), (b["id"], b["job"]))
            self.assertNotEqual(digest(ta), digest(tb))
            self.assertNotEqual(ta["batchHash"], tb["batchHash"])
            self.assertEqual(
                [p["sha256"] for p in ta["batch"]["items"]], [p["sha256"] for p in tb["batch"]["items"]]
            )
            for k, p in enumerate(ta["batch"]["items"]):
                (self.out / f"original-{k + 1}.png").write_bytes(app.archive.data(p))

            again = {"id": a["id"], "mode": "aggregate"}
            for key, value in [
                ("ballots", tb),
                ("batch", tb["batch"]),
                ("job", b["job"]),
                ("items", ta["batch"]["items"][::-1]),
            ]:
                self.refused(app, {**again, key: value}, "caller-" + key, "extra_field")
            self.refused(app, {**again, "profile": "light"}, "profile-override", "invalid")
            for key, value in (
                ("threshold", True),
                ("threshold", 101),
                ("threshold", -1),
                ("rule", "fake"),
                ("profile", "fake"),
            ):
                self.refused(
                    app, {"id": a["id"], "mode": "review", key: value}, f"invalid-{key}-{value}", "invalid"
                )

            for case, code in (
                ("reorder", "trace_mismatch"),
                ("missing", "trace_mismatch"),
                ("rewrite", "archive_mismatch"),
            ):
                with app.db.tx(False) as tx, self.assertRaises(Fault) as denied:
                    app.db._item(ReorderSteps(tx, case), a["id"], trace=True)
                self.assertEqual((denied.exception.status, denied.exception.code), (409, code))
                self.note("read_injection", case=case, code=code)

            # Even if a caller bypassed the signed reader, a crossed panel is not this job.
            forged = deepcopy(app.db.item(a["id"], trace=True))
            vote = select(forged)
            vote["inputs"]["ballots"] = tb
            vote["detail"]["decision"]["ticketsHash"] = digest(tb)
            judge = next(t for t in forged["trace"] if t["type"].endswith(".Judge"))
            judge["outputs"]["ballots"] = tb
            judge["inputs"]["batch"] = tb["batch"]
            with self.assertRaises(Fault) as denied:
                engine.review_plan(forged, again, app.archive, app.implementation)
            self.assertEqual(denied.exception.code, "reuse")
            self.note("cross_job", status=denied.exception.status, code=denied.exception.code)

            # Work solely with a new partial object tree. Do not touch author or test originals.
            cut = self.home / "partial"
            cut.mkdir()
            partial = media.Archive(cut)
            missing = next(p for p in ta["batch"]["items"] if p["sha256"] != a["sha256"])
            for photo in ta["batch"]["items"]:
                dest = partial.path(photo["sha256"])
                dest.parent.mkdir(exist_ok=True)
                if photo != missing:
                    dest.write_bytes(app.archive.data(photo))
            original = app.archive.data(missing)
            with patch.object(app, "archive", partial):
                for mode in ("review", "aggregate"):
                    self.refused(app, {"id": a["id"], "mode": mode}, mode + "-missing-loser", "file_missing")
                partial.path(missing["sha256"]).write_bytes(original[:-1] + bytes([original[-1] ^ 1]))
                for mode in ("review", "aggregate"):
                    self.refused(app, {"id": a["id"], "mode": mode}, mode + "-damaged-loser", "file_mismatch")

            reject, original_votes = self.execute_one(app, {**again, "threshold": 100}, (0, 0, 1), "rejected")
            self.assertEqual(original_votes, ta)
            child, reviewed = self.execute_one(
                app, {"id": reject["id"], "mode": "review", "profile": "light", "threshold": 0}, (0, 3, 1)
            )
            self.assertEqual(reviewed["batch"], ta["batch"])
            self.assertEqual((reviewed["run"], reviewed["job"]), (child["id"], child["job"]))
            self.assertNotEqual(reviewed["id"], ta["id"])

        with session(self.home) as app:
            second, reused = self.execute_one(
                app, {"id": child["id"], "mode": "aggregate", "rule": "median"}, (0, 0, 1)
            )
            third, third_votes = self.execute_one(
                app, {"id": second["id"], "mode": "aggregate", "rule": "floor"}, (0, 0, 1)
            )
            last, last_votes = self.execute_one(
                app,
                {"id": third["id"], "mode": "review", "profile": "balanced", "rule": "mean", "threshold": 50},
                (0, 3, 1),
            )
            self.assertEqual(reused, reviewed)
            self.assertEqual(third_votes, reviewed)
            self.assertEqual(last_votes["batch"], ta["batch"])
            self.assertEqual(a["sha256"], last["sha256"])
            self.assertEqual(app.status(a["id"])["trace"], a["trace"])
            self.assertEqual(app.status(b["id"])["trace"], b["trace"])
            self.assertEqual(app.status(reject["id"])["state"], "rejected")
            self.note(
                "reopen",
                original_preserved=True,
                two_jobs_different_batches=True,
                unchanged=app.runs()["total"],
            )


if __name__ == "__main__":
    if len(sys.argv) > 2 and sys.argv[1] == "--group":
        GROUP = sys.argv[2]
        del sys.argv[1:3]
    unittest.main(verbosity=2)
