import unittest

from gauntlet_host.diagnose.contrast_plan import plan
from gauntlet_host.diagnose.revise import revise
from gauntlet_host.foundry.goals import expression
from gauntlet_host.specialist import schedule


class SpecialistTests(unittest.TestCase):
    def test_compound_and_budget(self):
        model = dict(components=list("abc"), detects=dict(x=["a"], y=["b", "c"], z=["c"]))
        params = dict(
            hypotheses=["one", "two"],
            probes=[
                dict(id=k, applicable=True, cost=2, predictions=dict(one="NOT_MET", two="NOT_MET"))
                for k in "xyz"
            ],
            observations=[dict(id=k, outcome="MET") for k in "xy"],
            remaining_budget=2,
        )
        self.assertEqual(plan(params)["status"], "MODEL_MISSPECIFIED")
        r = revise(params, model)
        self.assertEqual(list(r["proposed"].values()), [("a", "b"), ("a", "c")])
        self.assertEqual(r["next_probe"]["id"], "z")
        self.assertIsNone(revise(dict(params, remaining_budget=1), model)["next_probe"])
        params["observations"].append(dict(id="z", outcome="TIMEOUT"))
        self.assertEqual(revise(params, model)["proposed"], r["proposed"])
        self.assertIsNone(revise(params, model)["next_probe"])

    def test_charge_retry(self):
        calls = [dict(id="slow", cost=4, change_ppm=500000)] + [
            dict(id="cheap", cost=2, change_ppm=400000)
        ] * 2

        def fail(_):
            raise TimeoutError

        for fixed, count in ((True, 1), (False, 2)):
            r = schedule(calls, 4, fail, fixed=fixed)
            self.assertEqual(len(r["attempts"]), count)
            self.assertEqual(r["remaining"], 0)
            self.assertTrue(all(a["result"]["state"] == "UNKNOWN" for a in r["attempts"]))

    def test_closed_goal(self):
        for bad in ("sorry", "originalGoal", "x := by sorry", "axiom X : False"):
            with self.assertRaises(ValueError):
                expression(bad)
