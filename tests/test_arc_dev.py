import unittest
from random import Random

from gauntlet_host.arc_dev import Inapplicable, Programs, execute, residual, solve
from gauntlet_host.merged import solve as previous


class ArcChecks(unittest.TestCase):
    def test_resize_only_in_new_route(self):
        examples = [{"x": ["0000", "0120", "0000"], "y": ["12"]}]
        q = ["00000", "04560", "00000"]
        with self.assertRaises(ValueError):
            previous({"domain": "grid", "examples": examples, "query": q})
        self.assertEqual(execute(q, "trim"), ["456"])
        self.assertEqual(Programs(examples, q).check("trim", 1)["prediction"], ["456"])

    def test_disagreement_withheld(self):
        r = solve([{"x": ["11", "11"], "y": ["11", "11"]}], ["12", "34"])
        self.assertIsNone(r["final"]["submission"])
        self.assertTrue(r["final"]["candidate_disagreement"])

    def test_actual_budget_and_seal(self):
        q = ["121", "343"]
        r = solve([{"x": q, "y": q}], q, slots=1)
        self.assertEqual(r["attempts"], 1)
        self.assertEqual(r["final"]["submission"], q)
        self.assertEqual(r["model_calls"], 0)
        self.assertEqual(len(r["decisions"]), 1)
        self.assertFalse(any(r[k] for k in ["can_execute", "can_release", "can_clear_soul"]))

    def test_reject_test_answer(self):
        with self.assertRaises(ValueError):
            solve([{"x": ["3"], "y": ["1"], "gold": ["9"]}], ["3"])

    def test_final_demo_refutes_candidate(self):
        e = [
            {"x": ["000", "010", "000"], "y": ["1"]},
            {"x": ["000", "020", "000"], "y": ["4"]},
        ]
        self.assertIsNone(Programs(e, ["3"]).check("trim", 1)["prediction"])
        self.assertGreater(residual(["321"], ["3", "2", "1"]), 0)

    def test_draft_survives(self):
        draft = ["000", "020", "000"]
        r = solve([{"x": draft, "y": ["2"]}], draft, incumbent=draft)
        self.assertIs(r["final"]["submission"], draft)

    def test_compose(self):
        e = [
            {"x": ["0000", "0230", "0000"], "y": ["56"]},
            {"x": ["0000", "0320", "0000"], "y": ["65"]},
        ]
        q = ["00000", "02330", "00000"]
        self.assertEqual(Programs(e, q).check("trim|recolor:25,36", 1)["prediction"], ["566"])
        self.assertIn("trim|recolor:25,36", [h["selected"] for h in solve(e, q)["history"]])

    def test_resize_and_translation(self):
        self.assertEqual(execute(["01", "32"], "repeat:2,2"), ["0101", "3232"] * 2)
        self.assertEqual(execute(["01", "32"], "expand:2,1"), ["01", "01", "32", "32"])
        self.assertEqual(execute(["102"], "translate:1,0"), ["010"])
        with self.assertRaises(Inapplicable):
            execute(["3" * 30], "expand:1,2")

    def test_renamed_circuit(self):
        self.assertEqual(
            execute(["00000", "02200", "20021", "20021", "02201", "00007"], "connected"),
            ["00000", "02200", "27721", "27721", "02201", "00007"],
        )

    def test_rotated_regions(self):
        rng = Random(709)
        for _ in range(12):
            h, w = rng.randrange(1, 8), rng.randrange(1, 8)
            q = ["".join(str(rng.randrange(10)) for _ in range(w)) for _ in range(h)]
            self.assertEqual(execute(q, "rot1|rot3"), q)
            r = solve([{"x": q, "y": q}], q)
            self.assertEqual(r["final"]["submission"], q)
            self.assertEqual(r["attempts"], len({x["selected"] for x in r["history"]}))
