"""Explicit reference limits for the two-peer historical test on P07.

The original suite is retained as --case dual. This independent adapter uses
the same actions and counts with two known, custom edit-capable models.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from p07_qa_lab import require
from p07_qa_scope import area, scoped
from model_fixture import TestStudio, options
from provider_lab import Lab
from probe_multimodal import Audit


class MultiAudit(Audit):
    def prepare(self):
        super().prepare()
        prompt_only = self.s.change("model", "imageModel", 1, max_refs=0)
        require(prompt_only["max_refs"] == 0, "Prompt-only control must reject references")
        for model in ("editModel", "otherEdit"):
            result = self.s.change("model", model, 1, max_refs=2)
            require(result["max_refs"] == 2 and result["capability"] == "edit", "Missing edit capability")
        self.evidence("explicitly declared two reference slots per edit model")

    def reject(self, title, path, data, *codes):
        # Current validation may reject the material grant or the number of references first.
        # The original assertion that neither peer was contacted still applies.
        if title == "wide cannot replace close":
            codes = (*codes, "material_denied")
        if title == "no text-only fallback":
            codes = (*codes, "provider_refs")
        return super().reject(title, path, data, *codes)


def run(args):
    with Lab(args.temp / "writer", args.out / "writer", args.port + 1) as writer, \
            Lab(args.temp / "painter", args.out / "painter", args.port + 2) as painter:
        require(writer.pid != painter.pid and writer.key != painter.key, "Unseparated test peers")
        bundle = args.temp / "test-ca-bundle.pem"
        bundle.write_bytes(writer.ca.read_bytes() + painter.ca.read_bytes())

        @contextmanager
        def isolated(settings):
            app = TestStudio(settings, painter)
            app.keys.append(writer.key)
            app.env["ATELIER_TEST_CA"] = str(bundle)
            try:
                app.start()
                yield app
            finally:
                app.stop()
                app.scan()

        with isolated(args) as app:
            audit = MultiAudit(app, writer)
            audit.prepare()
            audit.rewrite()
            doc = audit.freeze()
            audit.assets()
        fresh = argparse.Namespace(temp=args.temp / "fresh", out=args.out / "fresh", port=args.port)
        fresh.temp.mkdir()
        fresh.out.mkdir()
        before = audit.counts()
        with isolated(fresh) as fresh_app:
            fresh_app.change("connection", "painter", base=painter.base, key=painter.key, timeout=25)
            fresh_app.model(kind="image", ref="imageModel", profile="portrait", model="image-model",
                            connection="painter", size="1024x1536", quality="high")
            imported = fresh_app.api("new", dict(name="没有历史的工作区", graph=doc["graph"]))
            issue = fresh_app.deny("estimate", audit.request(imported), "action_missing", "fixed_input")
            require(before == audit.counts(), "Missing fixed source sent to a peer")
            audit.evidence("missing source after import into fresh workspace", code=issue["code"])
        require(all(r["auth"] and r["action"] == "chat" for r in writer.rows()), "Unexpected writer receipt")
        require(all(r["auth"] and r["action"] in ("generations", "edits") for r in painter.rows()),
                "Unexpected painter receipt")
        require(not any(audit.body["context"]["event_id"] in r["prompt"] for r in writer.rows() + painter.rows()),
                "Unselected context exposed")
        app.write("result.json", dict(ok=True, text=writer.counts(), image=painter.counts()))
        app.scan()


if __name__ == "__main__":
    base = area()
    require(Path.cwd() == base / "tmp" and not os.getenv("ATELIER_TEST_CA"), "Use the QA runner")
    args = options()
    require(scoped(args.temp) == base / "sandbox" and scoped(args.out) == base / "details" and
            args.port == int(os.environ["ATELIER_V2_PORT"]), "Confined workspace required")
    run(args)
