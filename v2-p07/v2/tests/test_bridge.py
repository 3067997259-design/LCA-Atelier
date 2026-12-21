"""Exercise the real offline NodeTool scheduler, including concurrency and fail-closed cases."""

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import sys
import threading
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from atelier2 import bridge  # noqa: E402


def actor(name, kind, **data):
    return {"id": name, "type": "atelier.local." + kind, "data": data,
            "ui_properties": {"position": {"x": -200 if name == "b" else 104, "y": 42}}}


def edge(eid, source, output, target, handle):
    return dict(id=eid, source=source, target=target, sourceHandle=output,
                targetHandle=handle, edge_type="data")


def fork():
    # Repeated class, fan-out and a different edge order from the desired pair order.
    return {
        "nodes": [actor("b", "Card", scene="sky"), actor("start", "Request"),
                  actor("pair", "Pair", reverse=False), actor("a", "Card", scene="coast"),
                  actor("out", "Output"), actor("pick", "Pick", index=1)],
        "edges": [edge("e2", "start", "text", "b", "text"),
                  edge("e3", "b", "image", "pair", "second"),
                  edge("e4", "a", "image", "pair", "first"),
                  edge("e1", "start", "text", "a", "text"),
                  edge("e5", "pair", "batch", "pick", "batch"),
                  edge("e6", "pick", "image", "out", "image")],
    }


TYPES = {
    "atelier.local.Request": {"inputs": [], "outputs": ["text"]},
    "atelier.local.Card": {"inputs": ["text"], "outputs": ["image"]},
    "atelier.local.Pair": {"inputs": ["first", "second"], "outputs": ["batch"]},
    "atelier.local.Pick": {"inputs": ["batch"], "outputs": ["image"]},
    "atelier.local.Output": {"inputs": ["image"], "outputs": ["png"]},
}


def execute(graph, callback, **kwargs):
    return bridge.run_graph(graph, TYPES, callback, job_id="job-1", workflow_id="work", **kwargs)


class BridgeTest(unittest.TestCase):
    def test_locked_runtime_and_roundtrip(self):
        self.assertRegex(bridge.verify_runtime(), r"^[0-9a-f]{64}$")
        graph = fork()
        frozen = deepcopy(graph)
        checked = bridge.verify_graph(graph, TYPES)
        self.assertEqual(graph, frozen)
        self.assertEqual(checked["graph"], graph)
        raw = json.dumps(graph, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()
        self.assertEqual(checked["digest"], hashlib.sha256(raw).hexdigest())
        graph["nodes"][0]["data"]["scene"] = "图书馆"
        self.assertNotEqual(bridge.verify_graph(graph, TYPES)["digest"], checked["digest"])
        self.assertEqual(checked["graph"], frozen)

    def _round(self, tag):
        graph = fork()
        expected = {
            "start": {},
            "a": {"text": "r"}, "b": {"text": "r"},
            "pair": {"first": "A", "second": "B"},
            "pick": {"batch": "ordered"}, "out": {"image": "chosen"},
        }
        send = {
            "start": {"text": "r"}, "a": {"image": "A"}, "b": {"image": "B"},
            "pair": {"batch": "ordered"}, "pick": {"image": "chosen"}, "out": {"png": "P"},
        }
        here = threading.get_ident()

        def local(nid, inputs):
            self.assertEqual(threading.get_ident(), here)
            self.assertEqual(inputs, {p: tag + v for p, v in expected.pop(nid).items()})
            return {p: tag + v for p, v in send[nid].items()}

        receipt = execute(graph, local)
        self.assertFalse(expected)
        self.assertEqual(receipt["status"], "completed")
        self.assertEqual(receipt["result"], {"out": [tag + "P"]})
        completed = [e["id"] for e in receipt["events"]
                     if e["type"] == "node_update" and e["status"] == "completed"]
        self.assertCountEqual(completed, send)
        return receipt["result"]["out"][0]

    def test_concurrent_graphs_no_handle_leaks(self):
        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(list(pool.map(self._round, ["x:", "y:"])), ["x:P", "y:P"])

    def test_callback_failure_is_not_retried_or_wrapped(self):
        self.assertCallbackFailureIs(OSError("storage"))
        self.assertCallbackFailureIs(ValueError("invalid"))

    def assertCallbackFailureIs(self, error):
        seen = []

        def local(nid, values):
            seen.append(nid)
            if nid == "start":
                return {"text": "source"}
            raise error

        with self.assertRaises(type(error)) as raised:
            execute(fork(), local)
        self.assertIs(raised.exception, error)
        self.assertEqual(seen[0], "start")
        self.assertEqual(len(seen), 2)

    def test_incorrect_handle_and_timeout(self):
        for bad in ({}, {"text": ""}, {"text": 1}, {"text": "k", "other": "q"}):
            with self.subTest(bad=bad), self.assertRaises(bridge.BridgeError):
                execute(fork(), lambda n, v: bad)
        with self.assertRaises(bridge.BridgeError):
            execute(fork(), lambda n, v: self.fail("unexpected callback"), timeout=0.001)

    def test_untrusted_fields_do_not_reach_callback(self):
        changes = [
            lambda g: g["nodes"][0].update(type="nodetool.http.Request"),
            lambda g: g["nodes"][0].update(type="atelier.local.Unknown"),
            lambda g: g["nodes"][0].update(id="constructor"),
            lambda g: g["nodes"][0].update(id="start"),
            lambda g: g["nodes"][0].update(dynamic_properties={"value": "hidden"}),
            lambda g: g["nodes"][0]["ui_properties"].update(bypassed=True),
            lambda g: g["nodes"][0]["data"].update(text="injected"),
            lambda g: g["nodes"][0]["data"].update(endpoint="any"),
            lambda g: g["nodes"][0]["data"].update(title="http://127.0.0.1/local"),
            lambda g: g["nodes"][0]["data"].update(label="D:\\other"),
            lambda g: g["edges"][0].update(targetHandle="other"),
            lambda g: g["edges"][0].update(sourceHandle="constructor"),
            lambda g: g["edges"][0].update(edge_type="control"),
            lambda g: g["edges"][0].update(target="start"),
            lambda g: g["edges"][0].update(id="e5"),
            lambda g: g["edges"][0].update(target="a"),
            lambda g: g["edges"][0].update(source="pick", sourceHandle="image"),
        ]
        for i, change in enumerate(changes):
            bad = fork()
            change(bad)
            with self.subTest(index=i), self.assertRaises(bridge.BridgeError):
                execute(bad, lambda n, v: self.fail("invalid graph reached execution"))


if __name__ == "__main__":
    unittest.main()
