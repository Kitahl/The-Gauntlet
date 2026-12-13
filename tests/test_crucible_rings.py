"""Integration controls for bounded stripe projection."""

import unittest

from gauntlet_host.merged import solve


class RingTest(unittest.TestCase):
    def packet(self):
        return dict(
            domain="grid",
            examples=[
                dict(x=["11", "22", "33"], y=["1111", "1221", "1221", "1111"]),
                dict(x=["00", "11", "11", "44"], y=["000000"] + ["011110"] * 4 + ["000000"]),
            ],
            query=["99", "55", "77"],
        )

    def test_shared_projection(self):
        r = solve(self.packet(), slots=24, seconds=15, crucible=True)
        self.assertEqual(r["final"]["submission"], ["9999", "9559", "9559", "9999"])
        self.assertLessEqual(r["attempts"], 24)
        self.assertEqual(r["model_calls"], 0)
        self.assertFalse(r["final"].get("verified"))
        self.assertFalse(r["can_clear_soul"])

    def test_inconsistent_demo(self):
        p = self.packet()
        p["examples"][1]["y"][1] = "011120"
        r = solve(p, slots=24, seconds=15, crucible=True)
        self.assertIsNone(r["final"]["submission"])
        self.assertTrue(any(h["selected"].startswith("rings:") for h in r["history"]))

    def test_inapplicable_query(self):
        for q in (["12", "34", "56"], ["00"], ["11", "22"] * 9):
            p = self.packet()
            p["query"] = q
            r = solve(p, slots=24, seconds=15, crucible=True)
            self.assertIsNone(r["final"]["submission"])

    def test_reversed_tie(self):
        p = self.packet()
        p["examples"] = [dict(x=["11", "22", "11"], y=["1111", "1221", "1221", "1111"])]
        r = solve(p, slots=24, seconds=15, crucible=True)
        self.assertIsNone(r["final"]["submission"])
        self.assertEqual(len(r["final"]["candidates"]), 2)

    def test_fixed_single_slot(self):
        r = solve(self.packet(), slots=1, seconds=15, crucible=True, adaptive=False)
        self.assertEqual(r["attempts"], 1)
        self.assertEqual(r["history"][0]["selected"], "match-regions")
        self.assertIsNone(r["final"]["submission"])
