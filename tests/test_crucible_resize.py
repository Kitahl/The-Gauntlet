"""Public CLI and scoring controls, with generated fixtures independent of ARC IDs."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from gauntlet_host.merged import solve
from scripts import joint_offline as offline


def control():
    source = [
        "1111122222",
        "1111122222",
        "1101122222",
        "1111122222",
        "1111122222",
        "0000000000",
        "0333004440",
        "0333004040",
        "0333004440",
    ]
    result = ["1111122222", "1444123332", "1414123332", "1444123332", "1111122222"]
    return source, result


class Resize(unittest.TestCase):
    def test_existing_structural_fallback(self):
        p = dict(domain="grid", examples=[dict(x=["12000"], y=["98765"])], query=["12000"])
        row = solve(p, crucible=True, slots=24)
        tried = [r["selected"] for r in row["history"]]
        for rule in ("path", "rays", "radial", "connected", "repair"):
            self.assertEqual(tried.count(rule), 1)
        self.assertEqual(row["attempts"], len(tried))
        self.assertLessEqual(len(tried), 24)
        for y in ("12000", "33333"):
            p["examples"][0]["y"] = [y]
            solved = solve(p, crucible=True, slots=24)
            self.assertEqual(solved["final"]["submission"], [y])
            self.assertFalse(any(r["selected"] in tried[-5:] for r in solved["history"]))

    def test_real_entry(self):
        with tempfile.TemporaryDirectory() as temp:
            f = Path(temp) / "trim.json"
            packet = dict(
                domain="grid",
                examples=[dict(x=["0000", "0120", "0000"], y=["12"])],
                query=["00000", "03450", "00000"],
            )
            f.write_text(json.dumps(packet))
            r = subprocess.run(
                [
                    sys.executable,
                    "-B",
                    "-m",
                    "gauntlet_host.cli",
                    "merged",
                    "--crucible",
                    "--trace",
                    "--input",
                    str(f),
                ],
                cwd=Path(__file__).resolve().parents[1],
                capture_output=True,
            )
            self.assertEqual(r.returncode, 0, r.stderr)
            row = json.loads(r.stdout)
            self.assertIn(["345"], [e["grid"] for e in row["final"]["candidates"]])
            self.assertFalse(
                row["can_clear_soul"]
                or row["can_execute"]
                or row["can_release"]
                or row["model_calls"]
            )

    def test_multi_input(self):
        tests = [dict(input=["00"], output=["1"]), dict(input=["21"], output=["21"])]
        result = offline.score_inputs(tests, [["1"], ["22"]])
        self.assertFalse(result["exact"])
        self.assertEqual(result["inputs"][0]["wrong_output_cells"], 0)
        self.assertEqual(result["inputs"][1]["missed"], 0)
        self.assertTrue(offline.score_inputs(tests, [["1"], ["21"]])["exact"])
        self.assertTrue(offline.grid_errors(["1"], ["0"], ["00"])["dimension_mismatch"])
        self.assertFalse(offline.score_inputs(tests, [["1"], None])["exact"])
        for p in ([], [["1"]], [["1"], ["21"], ["21"]]):
            with self.assertRaises(ValueError):
                offline.score_inputs(tests, p)

    def test_matching(self):
        a, b = control()

        def change(g):
            return [s.translate(str.maketrans("01234", "69378")) for s in g[::-1]]

        p = dict(domain="grid", examples=[dict(x=a, y=b)], query=change(a))
        r = solve(p, crucible=True)
        self.assertEqual(r["final"]["submission"], change(b))
        self.assertFalse(r["final"]["verified"])
        self.assertEqual(r["final"]["scope"], "DEMOS_ONLY")
        self.assertEqual(r["final"]["candidates"][0]["rules"], ["match-regions"])
        self.assertEqual(
            solve(dict(p, incumbent=["4"]), crucible=True)["final"]["submission"], ["4"]
        )
        self.assertRaises(ValueError, solve, p)
        p["examples"].append(dict(x=a, y=["9"]))
        self.assertIsNone(solve(p, crucible=True)["final"]["submission"])
        with self.assertRaises(ValueError):
            solve(dict(p, expected=b), crucible=True)

    def test_nonunique_or_missing_match(self):
        a, b = control()
        for g in [a[:2] + ["1111122222"] + a[3:], a[:7] + ["0303004040"] + a[8:]]:
            p = dict(domain="grid", examples=[dict(x=a, y=b)], query=g)
            r = solve(p, crucible=True)
            self.assertIsNone(r["final"]["submission"])
            self.assertTrue(r["final"]["unresolved"])
