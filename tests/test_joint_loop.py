import json
import sys
import unittest

from gauntlet_host.joint import run
from gauntlet_host.joint_lean import Lean


def comparison(rows):
    fixed, adaptive = rows
    if fixed["limits"] != adaptive["limits"] or fixed["input_digest"] != adaptive["input_digest"]:
        raise ValueError("unmatched trial")
    if any(r["status"] in ("TIMEOUT", "UNKNOWN") for r in rows):
        return "INCOMPLETE"
    if any(len(r["history"]) < 2 for r in rows):
        return "NO_SECOND_PAIR"
    return (
        "DIFFERENT"
        if fixed["history"][1]["selected"] != adaptive["history"][1]["selected"]
        else "SAME"
    )


def trial(compiler):
    target = ["∀", "A", "Prop", ["∀", "B", "Prop", ["→", ["→", "A", "B"], ["→", "A", "B"]]]]
    from gauntlet_host.merged import solve

    rows = [
        solve(
            dict(domain="lean", statement=target), lean=compiler, adaptive=a, slots=2, seconds=150
        )
        for a in [False, True]
    ]
    print(json.dumps(rows, indent=2))
    outcome = comparison(rows)
    print(outcome, file=sys.stderr)
    if outcome == "INCOMPLETE":
        raise SystemExit(2)
    if outcome == "NO_SECOND_PAIR":
        raise SystemExit(0 if all(r["final"]["proof"] for r in rows) else 2)
    assert rows[1]["final"]["proof"] and "⊢ B" in rows[1]["history"][0]["observation"]["diagnostic"]
    assert outcome == "DIFFERENT"


class Controls(unittest.TestCase):
    def test_comparison_requires_observations(self):
        row = dict(limits={}, input_digest="x", status="VERIFIED", history=[{}])
        self.assertEqual(comparison([dict(row, status="TIMEOUT"), row]), "INCOMPLETE")
        self.assertEqual(comparison([row, row]), "NO_SECOND_PAIR")
        with self.assertRaises(ValueError):
            comparison([row, dict(row, input_digest="y")])

    def test_timeout(self):
        import subprocess
        from unittest.mock import patch

        with patch("subprocess.run", side_effect=subprocess.TimeoutExpired("lean", 1)):
            r = run(Lean("True", "lean"), adaptive=True, slots=2, seconds=2)
        self.assertEqual(r["status"], "TIMEOUT")
        self.assertIsNone(r["final"]["proof"])
        self.assertFalse(r["can_clear_soul"])


if __name__ == "__main__":
    trial(sys.argv[1])
