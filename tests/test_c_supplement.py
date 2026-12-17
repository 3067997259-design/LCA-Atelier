import unittest
from copy import deepcopy

from atelier.c_supplement import PAIRS, reconcile


class IsolatedTrials(unittest.TestCase):
    def setUp(self):
        old = {}
        supplied = {}
        workers = []
        for pair in PAIRS:
            for key in pair:
                token, seed = key.split("_")
                item = dict(
                    seed=int(seed),
                    pose=token[-1],
                    condition="J",
                    mode=token[:-1],
                    denoise=1,
                    end=0.6,
                    receipt={"key": key},
                    run=key,
                )
                if key == pair[0]:
                    old[key] = deepcopy(item)
                supplied[key] = item
                workers.append(dict(run=key, n=1, partial=[]))
        self.args = old, supplied, workers

    def test_only_missing_views(self):
        reconcile(*self.args)
        del self.args[1]["zL_1729"]
        self.assertRaises(ValueError, reconcile, *self.args)

    def test_reject_wrong_seed(self):
        self.args[1]["zL_1729"]["seed"] = 2718
        self.assertRaises(ValueError, reconcile, *self.args)

    def test_reject_swapped_archive(self):
        self.args[1]["mapH_2718"]["receipt"]["key"] = "x"
        self.assertRaises(ValueError, reconcile, *self.args)

    def test_reject_batch(self):
        self.args[2][1]["n"] = 2
        self.assertRaises(ValueError, reconcile, *self.args)
