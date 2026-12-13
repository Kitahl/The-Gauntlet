"""The production dispatcher must retain the denominator through certification."""

import json
import subprocess
import sys
import unittest
from pathlib import Path

from gauntlet_host.merged import solve

ROOT = Path(__file__).resolve().parents[1]
GUARD = ROOT / "examples/crucible/guard.json"


def packet(n, d, rhs=0):
    return dict(domain="rational_equation", numerator=n, denominator=d, rhs=rhs)


class RationalTests(unittest.TestCase):
    def test_guard_cli(self):
        proc = subprocess.run(
            [
                sys.executable,
                "-B",
                "-X",
                "utf8",
                "-m",
                "gauntlet_host.cli",
                "merged",
                "--crucible",
                "--trace",
                "--input",
                str(GUARD),
            ],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        row = json.loads(proc.stdout)
        self.assertEqual(row["schema"], "crucible.v1")
        self.assertEqual(row["status"], "VERIFIED_RATIONAL_SOLUTION_SET")
        self.assertFalse(
            any(row[k] for k in ("model_calls", "can_clear_soul", "can_execute", "can_release"))
        )
        cert = row["final"]["certificate"]
        self.assertEqual(cert["input_digest"], row["input_digest"])
        self.assertEqual(cert["solutions"], [])
        self.assertEqual(cert["excluded_by_guard"], ["1"])

    def test_invalid_guard_certificate(self):
        from gauntlet_host.crucible_rational import verify

        p = json.loads(GUARD.read_bytes())
        cert = solve(p, crucible=True)["final"]["certificate"]
        self.assertTrue(verify(p, cert))
        self.assertFalse(verify(p, dict(cert, solutions=["1"], excluded_by_guard=[])))
        self.assertFalse(verify(p, dict(cert, excluded_by_guard=[])))
        self.assertFalse(verify(p, dict(cert, candidates=["1"])))
        self.assertFalse(verify(p, dict(cert, candidates=["1e999999999", "1"])))
        self.assertFalse(verify(dict(p, rhs=3), cert))

    def test_domains(self):
        for request, expected in [
            (packet([-1, 0, 1], [-1, 1]), ["-1"]),
            (packet([-2, 0, 1], [1]), []),
            (packet([-1, 2], [1]), ["1/2"]),
            (packet([1, -2, 1], [1]), ["1"]),
            (packet([1], [0]), []),
            (packet([2], [1]), []),
            (packet([0], [0, 0, 1]), None),
        ]:
            f = solve(request, crucible=True)["final"]
            if expected is None:
                self.assertIsNone(f["certificate"])
                self.assertEqual(f["outcome"], "UNKNOWN")
            else:
                self.assertEqual(f["certificate"]["solutions"], expected)
        with self.assertRaises(ValueError):
            solve(packet([1], [1]))
        for bad in (
            dict(gold=0),
            dict(numerator=[1, 2, 3, 4]),
            dict(denominator=[]),
            dict(rhs=False),
        ):
            with self.assertRaises(ValueError):
                solve(dict(packet([1], [1]), **bad), crucible=True)
