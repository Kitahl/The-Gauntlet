import unittest

from gauntlet_host.crucible_evolution import contrast, discover, objects, render, replay
from gauntlet_host.merged import solve


class EvolutionTest(unittest.TestCase):
    g = ["000000", "011000", "010030", "000000"]

    def run_grid(self, policy):
        return solve(
            dict(
                domain="grid",
                examples=[dict(x=self.g, y=["01", "11"])],
                query=self.g,
                synthesize=True,
                evolve=policy,
            ),
            crucible=True,
            slots=24,
            seconds=15,
        )

    def test_partition(self):
        self.assertEqual(len(objects(["120", "000"], "mono4")), 2)
        self.assertEqual(len(objects(["120", "000"], "mixed4")), 1)
        self.assertEqual(len(objects(["100", "020", "000"], "mixed8")), 1)
        self.assertEqual(render(self.g, "evo:mono4:large:crop:rotate"), ["11", "01"])

    def test_origin(self):
        b, c = [self.run_grid(v) for v in ("independent", "guided")]
        for r in (b, c):
            self.assertEqual(r["attempts"], 24)
            self.assertFalse(
                r["can_clear_soul"] or r["can_execute"] or r["can_release"] or r["model_calls"]
            )
            self.assertTrue(r["final"]["evolution"]["entered"])
        self.assertEqual(
            [h["selected"] for h in b["history"][:20]], [h["selected"] for h in c["history"][:20]]
        )
        self.assertIsNone(b["history"][-1]["observation"]["parent"])
        self.assertTrue(c["history"][-1]["observation"]["parent"])
        self.assertTrue(c["history"][-1]["observation"]["failures"])

    def test_multicolor_fill_declines(self):
        g = ["120", "000"]
        v = replay([dict(x=g,y=g)],g,"evo:mixed4:large:fill:same")
        self.assertIsNone(v["prediction"])
        self.assertEqual(v["failures"][0]["reason"], "INAPPLICABLE")

    def test_counterexample(self):
        rules = ["evo:mono4:large:crop:same", "evo:mono4:left:crop:same"]
        examples = [dict(x=self.g, y=["11", "10"])]
        self.assertTrue(all(not any(replay(examples, self.g, r)["errors"]) for r in rules))
        test = contrast(examples, rules)
        self.assertEqual(test["status"], "UNLABELLED_DIFFERENCE")
        self.assertNotEqual(*(render(test["input"], r) for r in rules))
        self.assertEqual(contrast(examples, [rules[0]] * 2)["status"], "UNKNOWN")

    def test_negative(self):
        self.assertFalse(discover([dict(x=["0"], y=["2"])]))
        with self.assertRaises(ValueError):
            self.run_grid("guess")
        r = replay(
            [dict(x=self.g, y=["11", "10"]), dict(x=self.g, y=["11", "11"])],
            self.g,
            "evo:mono4:large:crop:same",
        )
        self.assertIsNone(r["prediction"])
        self.assertEqual(r["errors"], [0, 1])
