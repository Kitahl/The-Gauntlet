import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from gauntlet_host.cli import main
from gauntlet_host.merged import solve
from gauntlet_host.specialist import digest


def grid(x, y, q):
    return dict(domain="grid", examples=[dict(x=x, y=y)], query=q)


def frame(middle, level=0):
    return dict(grid=["0" * len(middle), middle, "0" * len(middle)], levels=level, state="ACTIVE")


class Merged(unittest.TestCase):
    def test_real_entry(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "request.json"
            args = ["merged", "--input", str(path)]
            packet = grid(["101"], ["111"], ["202"])
            self.assertIsNone(solve(packet)["final"]["submission"])
            packet["examples"].append(dict(x=["303"], y=["333"]))
            path.write_text(json.dumps(packet))
            with contextlib.redirect_stdout(io.StringIO()) as out:
                self.assertEqual(main(args), 0)
            r = json.loads(out.getvalue())
            self.assertNotIn("history", r)
            self.assertEqual(r["final"]["submission"], ["222"])
            self.assertFalse(r["can_execute"] or r["can_clear_soul"] or r["can_release"])
            self.assertEqual(r["model_calls"], 0)
            path.write_text('{"domain":"lean","domain":"grid"}')
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                main(args)

    def test_closed_input(self):
        p = grid(["101"], ["111"], ["202"])
        for q in [
            dict(p, gold=[]),
            dict(p, query="123"),
            dict(p, incumbent=["x"]),
            dict(p, examples=[dict(p["examples"][0], gold=1)]),
            dict(domain="lean", statement="True", lean="program"),
            dict(domain="game", frame=frame("010"), moves=[]),
        ]:
            with self.assertRaises(ValueError):
                solve(q)
        with self.assertRaises(ValueError):
            solve(dict(domain="lean", statement="True := by sorry"), lean="lean")

    def test_general_translation(self):
        p = grid(["10200"], ["01020"], ["00530"])
        fixed = solve(p, adaptive=False)
        active = solve(p)
        self.assertEqual(fixed["limits"], active["limits"])
        self.assertIsNone(fixed["final"]["submission"])
        self.assertEqual(active["final"]["submission"], ["00053"])
        self.assertNotIn("translate:1,0", active["history"][0]["generated"])
        self.assertIn("translate:1,0", [r["selected"] for r in active["history"]])
        self.assertEqual(active.pop("receipt_digest"), digest(active))
        self.assertEqual(active["seal"], digest(active["final"]))

    def test_all_demos_and_budget(self):
        p = grid(["11"], ["22"], ["111"])
        self.assertEqual(solve(p)["final"]["submission"], ["222"])
        self.assertIsNone(solve(p, slots=1)["final"]["submission"])
        p["examples"].append(dict(x=["11"], y=["33"]))
        r = solve(p)
        self.assertIsNone(r["final"]["submission"])
        self.assertTrue(all(len(t["observation"]["errors"]) == 2 for t in r["history"]))

    def test_conditional_legend(self):
        p = grid(
            ["12000", "34000", "00000", "00111", "00101", "00111"],
            ["12000", "34000", "00000", "00111", "00131", "00111"],
            ["00111", "00101", "00111", "00000", "34000", "12000"],
        )
        default = solve(p, slots=24)["final"]
        self.assertTrue(default["candidate_disagreement"])
        self.assertIsNone(default["submission"])
        trial = solve(p, slots=24, symmetry=True)["final"]
        self.assertEqual(trial["source"], "CONDITIONAL_REFLECTION")
        self.assertEqual(trial["contrast"]["selected_test"]["id"], "rows")
        self.assertEqual(trial["submission"][1], "00131")
        self.assertFalse(trial["verified"])
        draft = p["query"]
        kept = solve(dict(p, incumbent=draft), slots=24, symmetry=True)
        self.assertEqual(kept["final"]["submission"], draft)
        self.assertTrue(kept["final"]["conflicts_with_incumbent"])

    def test_game_replan(self):
        p = dict(domain="game", frame=frame("0110022000"), moves=[])
        moves = []

        def step(x, y):
            moves.append([x, y])
            return frame("0110022030", int(x == 8))

        r = solve(p, step=step)
        self.assertEqual(moves, [[1, 1], [8, 1]])
        self.assertEqual(r["final"]["levels"], 1)
        self.assertEqual(r["final"]["actions"], 2)

    def test_no_progress_and_errors(self):
        p = dict(domain="game", frame=frame("010"), moves=[])
        for obs, status in [
            (p["frame"], "NO_VISIBLE_CHANGE"),
            (None, "INVALID_OBSERVATION"),
            (TimeoutError(), "TIMEOUT"),
        ]:

            def step(x, y):
                if isinstance(obs, Exception):
                    raise obs
                return obs

            r = solve(p, step=step)
            self.assertEqual(r["status"], status)
            self.assertEqual(r["final"]["actions"], 1)
            self.assertEqual(r["final"]["hidden_state"], "UNKNOWN")
            self.assertEqual(r["final"]["levels"], 0)

    def test_late_reward_is_unknown(self):
        p = dict(domain="game", frame=frame("010"), moves=[])
        with patch("gauntlet_host.joint.monotonic", side_effect=[0, 0, 0, 3, 3, 3]):
            r = solve(p, seconds=2, step=lambda x, y: frame("030", 1))
        self.assertEqual(r["status"], "TIMEOUT")
        self.assertEqual(r["final"]["levels"], 0)
        self.assertEqual(r["final"]["actions"], 1)

    def test_many_matches(self):
        r = solve(grid(["000"], ["000"], ["123"]), slots=32, symmetry=True)
        self.assertGreater(r["final"]["exact_rules"], 16)
        self.assertEqual(r["final"]["submission"], ["123"])

    def test_lean_timeout(self):
        with patch("subprocess.run", side_effect=TimeoutError):
            r = solve(dict(domain="lean", statement="True"), lean="lean")
        self.assertEqual(r["history"][0]["observation"]["state"], "UNKNOWN")
        self.assertIsNone(r["final"]["proof"])
