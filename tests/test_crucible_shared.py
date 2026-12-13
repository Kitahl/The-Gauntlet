"""Scope and selection controls. Actual Lean receipts are produced separately."""

import json
import unittest
from pathlib import Path

from gauntlet_host.crucible import Blueprint, horn, shared_input_tactic


class SharedTests(unittest.TestCase):
    def setUp(self):
        self.statement = json.loads(
            (Path(__file__).resolve().parents[1] / "examples/crucible/shared.json").read_bytes()
        )["statement"]
        self.inputs = self.statement[3][3][3][3]

    def test_selects_native_after_first_failure(self):
        self.assertIsNone(horn(self.statement))
        b = Blueprint(self.statement, "unused")
        self.assertEqual(b.generate([], True)[0], "assumption")
        h = [dict(selected="assumption", observation=dict(state="OBSERVED"))]
        self.assertEqual(b.generate(h, True)[0], "compose")
        self.assertEqual(b.plan["method"], "native_shared_input")
        self.assertIn("apply premise2", b.declaration("compose"))
        self.assertIn("constructor <;> solve_by_elim", b.declaration("compose"))
        self.assertNotIn("compose", b.generate(h + [dict(selected="compose")], True))

    def test_wrong_input_and_consumer(self):
        self.inputs[2][1][1] = "B"
        self.assertIsNone(shared_input_tactic(self.statement))
        self.inputs[2][1][1] = "A"
        self.inputs[2][2][1][2] = "C"
        self.assertIsNone(shared_input_tactic(self.statement))

    def test_consumer_is_type_selected(self):
        self.inputs[1], self.inputs[2][2][1] = self.inputs[2][2][1], self.inputs[1]
        self.assertIn("apply premise0", shared_input_tactic(self.statement))
        self.inputs[2][2][2] = ["→", self.inputs[1], "D"]
        self.assertIsNone(shared_input_tactic(self.statement))

    def test_outside_fragment(self):
        self.assertIsNone(shared_input_tactic(["∀", "A", "Prop", ["→", "A", "A"]]))
        self.statement[3][1] = "A"
        self.assertIsNone(shared_input_tactic(self.statement))
