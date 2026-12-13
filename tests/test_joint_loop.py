import json
import sys
import unittest

from gauntlet_host.joint import run
from gauntlet_host.joint_lean import Lean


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
    assert rows[1]["final"]["proof"] and "⊢ B" in rows[1]["history"][0]["observation"]["diagnostic"]
    assert rows[1]["history"][1]["selected"] != rows[0]["history"][1]["selected"]
    assert rows[0]["limits"] == rows[1]["limits"]


class Controls(unittest.TestCase):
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
