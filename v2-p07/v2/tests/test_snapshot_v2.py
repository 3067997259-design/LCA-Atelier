"""Unit tests for open-world `visual-snapshot/2` import without disturbing frozen W1/RC1."""
from __future__ import annotations

from copy import deepcopy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from atelier2.common import Fault
from atelier2.scenelab_exchange import import_project, import_snapshot_v2


def _hanaikada_qingxi_v2():
    return {
        "format": "visual-snapshot/2",
        "snapshot_id": "snap_hanaikada_1312_qingxi",
        "scope": {"world": "river-bend-town", "branch": "main", "epoch": 1},
        "moment": {
            "event": "hanaikada_spring",
            "step": 12,
            "day": 13,
            "local_time": "13:12",
            "history_revision": 4,
        },
        "scene": {
            "id": "west_bank_1312",
            "revision": 1,
            "place": "west-bank",
            "weather": "breeze",
            "daypart": "day",
        },
        "view": {
            "mode": "first_person",
            "observer": "qingxi",
            "intent": "event",
        },
        "request": "晴汐从河湾西岸望见回水弯聚集起一片樱花花筏。",
        "entities": [
            {
                "id": "west-bank",
                "role": "place",
                "archetype": "river_bank",
                "state": 1,
                "name": "河湾西岸",
                "visible": True,
                "surfaces": {"railingHeightCm": 105},
            },
            {
                "id": "qingxi",
                "role": "person",
                "archetype": "resident",
                "state": 1,
                "name": "晴汐",
                "visible": True,
                "standingHeightCm": 155,
                "reachCm": 189,
            },
            {
                "id": "paper-bag",
                "role": "prop",
                "archetype": "paper_bag",
                "state": 1,
                "name": "牛皮纸袋",
                "visible": True,
                "holder": "qingxi",
                "owner": "qingxi",
                "opacity": "opaque",
                "continuity": "same",
                "visualTraits": ["厚牛皮纸"],
            },
            {
                "id": "petal_raft_slow_bend",
                "role": "phenomenon",
                "archetype": "petal_raft",
                "state": 2,
                "name": "回水弯花筏",
                "visible": True,
                "visualTraits": ["浅粉樱花带贴水缓旋"],
            },
        ],
        "facts": [],
        "shot": {
            "must_show": ["qingxi", "paper-bag"],
            "must_not_show": ["现代化高楼"],
            "may_occlude": ["岸边柳影"],
            "performance": ["安静写生"],
            "artistic_freedom": ["保留春风碎光"],
        },
        "distribution": "atelier_rc1_eligible",
    }


class TestSnapshotV2Import(unittest.TestCase):
    def test_imports_hanaikada_first_person_and_hides_observer(self):
        doc = import_project(_hanaikada_qingxi_v2())
        self.assertEqual(doc["distribution"], "local_only")
        self.assertEqual(doc["place"]["id"], "west-bank")
        self.assertEqual(doc["place"]["rail"], 105)
        shot = doc["shots"][0]
        self.assertEqual(shot["view"], "first_person")
        self.assertEqual(shot["observer"], "qingxi")
        cast_map = {a["id"]: a for a in shot["cast"]}
        self.assertFalse(cast_map["qingxi"]["visible"])
        self.assertNotIn("qingxi", shot["mustShow"])
        self.assertIn("paper-bag", shot["mustShow"])
        self.assertTrue(any("花筏" in item for item in shot["must"]))
        bag = next(o for o in doc["objects"] if o["id"] == "paper-bag")
        self.assertEqual(bag["model"], "paper_bag")
        self.assertIn("不透明容器", bag["appearance"])

    def test_required_visible_phenomenon_becomes_text_constraint(self):
        src = _hanaikada_qingxi_v2()
        raft_id = "petal_raft_slow_bend"
        src["shot"]["must_show"].append(raft_id)
        shot = import_snapshot_v2(src)["shots"][0]
        self.assertNotIn(raft_id, shot["mustShow"])
        self.assertIn("paper-bag", shot["mustShow"])
        self.assertTrue(any("花筏" in item for item in shot["must"]))

    def test_required_hidden_phenomenon_still_rejected(self):
        src = _hanaikada_qingxi_v2()
        raft = src["entities"][-1]
        raft["visible"] = False
        src["shot"]["must_show"].append(raft["id"])
        with self.assertRaises(Fault) as ctx:
            import_snapshot_v2(src)
        self.assertEqual(ctx.exception.code, "must_hidden")

    def test_imports_open_world_archetypes_without_enum_changes(self):
        src = _hanaikada_qingxi_v2()
        src["view"] = {"mode": "third_person", "intent": "event"}
        src["entities"].extend([
            {
                "id": "stray_cat_1",
                "role": "prop",
                "archetype": "stray_cat",
                "state": 1,
                "name": "书店门口的三花猫",
                "visible": True,
                "location": "west-bank",
            },
            {
                "id": "lighthouse_1",
                "role": "prop",
                "archetype": "lighthouse",
                "state": 1,
                "name": "石砌灯塔",
                "visible": True,
                "onSupport": "cliff",
            },
        ])
        doc = import_snapshot_v2(src)
        models = {o["id"]: o.get("model") for o in doc["objects"]}
        self.assertEqual(models["stray_cat_1"], "stray_cat")
        self.assertEqual(models["lighthouse_1"], "lighthouse")

    def test_rejects_bad_role_and_missing_observer(self):
        bad_role = deepcopy(_hanaikada_qingxi_v2())
        bad_role["entities"][2]["role"] = "unknown_role"
        with self.assertRaises(Fault) as ctx:
            import_snapshot_v2(bad_role)
        self.assertEqual(ctx.exception.code, "snapshot_role")

        bad_view = deepcopy(_hanaikada_qingxi_v2())
        bad_view["view"] = {"mode": "first_person", "intent": "event"}
        with self.assertRaises(Fault) as ctx2:
            import_snapshot_v2(bad_view)
        self.assertEqual(ctx2.exception.code, "snapshot_view")


if __name__ == "__main__":
    unittest.main()
