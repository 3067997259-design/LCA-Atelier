"""Offline graph invariants and real NodeTool branch execution on synthetic inputs."""
from __future__ import annotations

from collections import Counter
from copy import deepcopy
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from atelier2 import bridge, drawing, engine, graph, media, operations
from atelier2.catalog import bindings
from atelier2.common import MAX_SIDE, Fault, digest, uid


def branched(side="hit", second_source="same", index=2, pattern="{text}"):
    """One guarded pair and a single image on the other side, in non-topological order."""
    opposite = "miss" if side == "hit" else "hit"
    source, handle = {"same": ("gate", side), "unconditional": ("input", "text"),
                      "opposite": ("gate", opposite)}[second_source]
    nodes = [graph.node("Output", "out"), graph.node("Pair", "pair"),
             graph.node("Switch", "gate", keyword="海"), graph.node("Card", "single", scene="sky"),
             graph.node("Pick", "pick", index=index), graph.node("Request", "input"),
             graph.node("Card", "second", scene="coast", variant=2),
             graph.node("Template", "title", pattern=pattern), graph.node("Merge", "join"),
             graph.node("References", "refs", use="actor"), graph.node("Card", "first", scene="coast")]
    links = [("join", "image", "out", "image"), ("pick", "image", "join", side),
             ("single", "image", "join", opposite), ("pair", "batch", "pick", "batch"),
             ("second", "image", "pair", "second"), ("first", "image", "pair", "first"),
             ("refs", "text", "second", "text"), ("title", "text", "refs", "text"),
             (source, handle, "title", "text"), ("gate", side, "first", "text"),
             ("gate", opposite, "single", "text"), ("input", "text", "gate", "text")]
    return {"nodes": nodes, "edges": [graph.edge("e" + str(i), *link) for i, link in enumerate(links)]}


def ordered(kind, count, index):
    nodes = [graph.node("Request", "input"), graph.node(kind, "batch", count=count),
             graph.node("Pick", "pick", index=index), graph.node("Output", "out")]
    links = [("input", "text", "batch", "text"), ("batch", "batch", "pick", "batch"),
             ("pick", "image", "out", "image")]
    return {"nodes": nodes, "edges": [graph.edge("e" + str(i), *link) for i, link in enumerate(links)]}


def execute_branch(document, text, home):
    """Count local operator entries separately from native events and the product receipt."""
    bundle = media.prepare(document)
    item = {"id": uid(), "job": uid(), "flow": "test_branch", "mode": "preview",
            "bundle": bundle, "body": {"request": text}}
    archive = media.Archive(home)
    entries, steps = [], []

    def observed(fn):
        def call(ctx, data, values):
            entries.append(ctx.current)
            return fn(ctx, data, values)
        return call

    def record(event, step):
        if event == "step":
            steps.append(deepcopy(step))

    observed_tools = {name: observed(fn) for name, fn in engine.TOOLS.items()}
    with patch.dict(engine.TOOLS, observed_tools), \
            patch.object(drawing, "render_card", wraps=drawing.render_card) as draw, \
            patch.object(operations, "material", wraps=operations.material) as material:
        result = engine.execute(item, archive, bundle["lock"]["implementation"], record)
    raw = archive.data(result["image"])
    receipt = result["receipt"]
    return dict(text=text, job=item["job"], graph=receipt["graph"], exit=receipt["exit"],
                state=result["state"], sha256=result["image"]["sha256"], bytes=len(raw),
                tools=entries, draws=[call.args[0] for call in draw.call_args_list],
                references=[call.args[0] for call in material.call_args_list],
                steps=steps, receipt=receipt), raw


class TopologyTest(unittest.TestCase):
    def test_capacity_on_inactive_paths(self):
        # The default publication sample never takes the "海" side. The full
        # graph must still reject an impossible path without rendering it.
        frame_limit = (MAX_SIDE - 1280) // 128 + 1
        for template, wire, count, data, code in [
                ("Frame", "e4", frame_limit, dict(width=64), "image_size"),
                ("Template", "e2", 4, dict(pattern="云" * 30 + "{text}"), "text_capacity")]:
            with self.subTest(node=template):
                draft = graph.template("branch")
                for i in range(count):
                    draft = graph.edit(draft, dict(op="insert", wire=wire, type=template,
                                                   id=f"extra{i}", data=data))["graph"]
                    if i + 1 < count:
                        self.assertEqual(graph.normalize(draft, complete=True), draft)
                self.assertEqual(graph.normalize(draft), draft)  # repairs are still possible
                self.rejected(draft, code, f"extra{count-1}")

    def rejected(self, document, expected, node):
        with self.assertRaises(Fault) as raised:
            graph.normalize(document, complete=True)
        error = raised.exception
        self.assertEqual((error.status, error.code, error.body["node"]), (422, expected, node))

    def test_preflight_both_sides_before_any_runner(self):
        with patch.object(bridge, "_spawn", side_effect=AssertionError("unexpected native job")):
            for side in ("hit", "miss"):
                for source in ("unconditional", "opposite"):
                    with self.subTest(side=side, source=source):
                        document = branched(side, source)
                        self.assertEqual(graph.normalize(document), document)
                        self.rejected(document, "branch_shape", "pair")
                        with self.assertRaises(Fault) as err:
                            media.prepare(document)
                        self.assertEqual(err.exception.code, "branch_shape")

    def test_pick_checks_actual_source_size_and_allows_draft_repairs(self):
        for kind in ("Paint", "Agent"):
            for size in (2, 3):
                with self.subTest(kind=kind, size=size):
                    doc = ordered(kind, size, size)
                    self.assertEqual(graph.normalize(doc, complete=True), doc)
        for document in (ordered("Paint", 2, 3), ordered("Agent", 2, 3),
                         branched("hit", index=3), branched("miss", index=3)):
            with self.subTest(source=document["nodes"][1]["type"]):
                self.assertEqual(graph.normalize(document), document)
                self.rejected(document, "candidate_missing", "pick")
                repaired = graph.edit(document, {"op": "set", "id": "pick", "data": {"index": 2}})
                self.assertEqual(repaired["change"]["changed"], ["pick"])
                self.assertEqual(graph.normalize(repaired["graph"], complete=True), repaired["graph"])

    def test_parameter_text_agrees_with_bridge(self):
        doc = branched()
        node_types = bindings(n["type"] for n in doc["nodes"])
        title = next(n for n in doc["nodes"] if n["id"] == "title")
        for pattern in ("画室 / {text}", "{text} / 海风", "日/夜 · {text}"):
            with self.subTest(pattern=pattern):
                title["data"]["pattern"] = pattern
                self.assertEqual(graph.normalize(doc, complete=True), doc)
                bridge._check_graph(doc, node_types)
        for pattern in ("http://127.0.0.1:9/{text}", "file:{text}", "data:{text}", "javascript:{text}",
                        "/目录/{text}", "画室 /目录/{text}", "../{text}", r"D:\画室\{text}", r"\\共享\{text}"):
            with self.subTest(pattern=pattern):
                title["data"]["pattern"] = pattern
                self.rejected(doc, "unsafe_field", "title")
                with self.assertRaises(bridge.BridgeError):
                    bridge._check_graph(doc, node_types)

    def test_native_branch_only_enters_selected_local_operations(self):
        document = branched(pattern="画室 / {text}")
        with tempfile.TemporaryDirectory(prefix="atelier-topology-") as folder:
            for text, chosen in (("海岸灯塔 0731", "hit"), ("星空望远镜 0619", "miss")):
                with self.subTest(chosen=chosen):
                    seen, raw = execute_branch(document, text, Path(folder))
                    self.assertEqual(seen["state"], "delivered")
                    self.assertEqual((seen["graph"], seen["exit"]), (digest(document), "out"))
                    self.assertTrue(raw.startswith(b"\x89PNG\r\n\x1a\n"))
                    steps = {s["id"]: s for s in seen["steps"]}
                    self.assertEqual(seen["receipt"]["traceHash"], digest(seen["steps"]))
                    native = [e["id"] for e in seen["receipt"]["events"]
                              if e["type"] == "node_update" and e["status"] == "completed"]
                    self.assertCountEqual(native, [n["id"] for n in document["nodes"]])
                    self.assertEqual(steps["gate"]["detail"]["selected"], chosen)
                    self.assertEqual(steps["join"]["detail"]["selected"], chosen)
                    pair = {"title", "refs", "first", "second", "pair", "pick"}
                    selected, skipped = (pair, {"single"}) if chosen == "hit" else ({"single"}, pair)
                    self.assertCountEqual(seen["tools"], {"input", "gate", "join", "out"} | selected)
                    self.assertEqual({k for k, s in steps.items() if s["status"] == "skipped"}, skipped)
                    for name in skipped:
                        self.assertEqual(steps[name]["detail"]["why"],
                                         {"kind": "skipped", "branch": "gate", "selected": chosen})
                    expected = [text, "画室 / " + text] if chosen == "hit" else [text]
                    self.assertCountEqual(seen["draws"], expected)
                    self.assertEqual(seen["receipt"]["counts"]["draws"], len(expected))
                    self.assertEqual(Counter(seen["references"]), Counter({"qingxi-q2": 2}) if chosen == "hit" else Counter())
                    winner = "second" if chosen == "hit" else "single"
                    self.assertEqual(seen["sha256"], steps[winner]["outputs"]["image"]["sha256"])
                    self.assertEqual(seen["sha256"], steps["out"]["outputs"]["png"]["sha256"])


if __name__ == "__main__":
    unittest.main()
