"""Order construction unit controls. Use the CLI for independent kernel replay."""

import unittest
from copy import deepcopy
from unittest.mock import patch

from gauntlet_host.crucible_order import SCHEMA, propose, unpack
from gauntlet_host.crucible_order_adapter import OrderBlueprint
from gauntlet_host.merged import solve


def cast(x):
    return ["Int.ofNat", x]


def mod(x, k):
    return ["%", x, k]


def rel(op, x, y):
    return [op, x, y]


def compare(op, x, y):
    return rel(op, cast(x), cast(y))


def make(n, facts, goal):
    return {
        "domain": "lean",
        "statement": dict(schema=SCHEMA, variables=n, assumptions=facts, goal=goal),
    }


x, m, y = "v0", "v1", "v2"
mixed = make(3, [["≤", x, m], compare("<", m, y)], compare("<", x, y))
bounded = make(2, [["≤", 4, x], ["<", m, 8], ["<", x, m]], compare("<", mod(x, 4), mod(m, 4)))
back = make(
    2,
    [["≤", 4, x], ["<", x, 8], ["≤", 4, m], ["<", m, 8], compare("≤", mod(x, 4), mod(m, 4))],
    ["≤", x, m],
)
shifted = make(
    2,
    [["≤", 4, x], ["<", x, 8], ["≤", 8, m], ["<", m, 12], ["≤", ["+", x, 4], m]],
    compare("≤", mod(x, 4), mod(m, 4)),
)
wrap = make(2, [["≤", 4, x], ["≤", m, 8], ["<", x, m]], bounded["statement"]["goal"])
wrong = make(4, [["≤", x, m], compare("<", "v3", y)], mixed["statement"]["goal"])
dual = make(
    3,
    [[op, a, b] for v in (x, m, y) for op, a, b in [("≤", 12, v), ("<", v, 15)]]
    + [compare("≤", mod(x, 4), mod(m, 4)), compare("<", mod(m, 3), mod(y, 3))],
    ["<", x, y],
)
native_case = make(2, [["≤", x, m]], ["≤", x, m])


def plan(packet):
    return propose(packet["statement"])


class OrderTests(unittest.TestCase):
    def test_native_first(self):
        b = OrderBlueprint(mixed["statement"], "unused")
        self.assertEqual(b.generate([], True), ["order_native"])
        self.assertIsNone(b.plan)
        h = [dict(selected="order_native", observation={"operands": mixed["statement"]})]
        self.assertEqual(b.generate(h, True), ["order_bridge"])
        self.assertEqual(b.plan["origin"], "GENERATED")
        h[0]["observation"]["operands"] = wrong["statement"]
        with self.assertRaises(ValueError):
            b.generate(h, True)

    def test_shape(self):
        for t in [mixed, dual, back, shifted, bounded]:
            self.assertTrue(plan(t))
        self.assertEqual(
            {(b["variable"], b["modulus"]) for b in plan(dual)["bindings"]},
            {("v0", 4), ("v1", 4), ("v1", 3), ("v2", 3)},
        )

    def test_bad_edges(self):
        for t in [
            wrap,
            wrong,
            make(2, [["≤", x, m]], ["<", x, m]),
            make(2, [["<", x, m], ["≤", m, x]], ["<", x, m]),
            make(2, [["<", x, m]], bounded["statement"]["goal"]),
            make(2, [["<", x, m]], ["<", m, x]),
        ]:
            self.assertIsNone(plan(t))

    def test_wrong_shift(self):
        t = deepcopy(shifted)
        t["statement"]["assumptions"][-1][1][-1] = 3
        self.assertIsNone(plan(t))

    def test_reject_injection_and_wrong_types(self):
        for a in [True, -1, "v100", "v0 := by sorry", mod(x, 0), cast(x), ["+", x, True]]:
            with self.assertRaises(ValueError):
                plan(make(2, [], ["<", a, m]))
        with self.assertRaises(ValueError):
            unpack(dict(mixed["statement"], tactic="rfl"))

    def test_unbound_and_timeout(self):
        for result in [
            dict(operand_read=None),
            dict(operand_read=wrong["statement"]),
            TimeoutError(),
        ]:
            with patch("gauntlet_host.joint_lean.Lean.check", side_effect=[result]):
                row = solve(mixed, lean="unused", crucible=True)
                self.assertIsNone(row["final"]["proof"])
                self.assertEqual(row["attempts"], 1)
                self.assertNotIn("lean_advice", row)
                self.assertFalse(row["can_clear_soul"] or row["can_release"] or row["can_execute"])
