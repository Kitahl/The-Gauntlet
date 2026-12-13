"""Offline integration and adversarial controls. No providers or network."""

import contextlib
import io
import json
import unittest
from collections import Counter
from itertools import combinations, combinations_with_replacement
from pathlib import Path
from unittest.mock import patch

from gauntlet_host.cli import main
from gauntlet_host.crucible import horn
from gauntlet_host.crucible_pairs import check_conflict
from gauntlet_host.merged import solve
from gauntlet_host.specialist import digest

ROOT = Path(__file__).resolve().parents[1] / "examples" / "crucible"


def load(case):
    return json.loads((ROOT / f"{case}.json").read_bytes())


def run(p, **kw):
    r = solve(p, crucible=True, **kw)
    assert not any(r[k] for k in ("can_release", "can_execute", "can_clear_soul", "model_calls"))
    assert r["seal"] == digest(r["final"])
    assert r["receipt_digest"] == digest({k: v for k, v in r.items() if k != "receipt_digest"})
    return r


def pairs(top, steps, **kw):
    return run(dict(domain="pairs", offsets=steps, max_value=top), **kw)


def independently_possible(values, d):
    if not values:
        return True
    return any(
        abs(x - values[0]) == d and independently_possible(values[1:i] + values[i + 1 :], d)
        for i, x in enumerate(values)
        if i
    )


class Tests(unittest.TestCase):
    def test_cli(self):
        for key in ("grid", "pairs"):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(
                    0,
                    main(["merged", "--crucible", "--input", str(ROOT / f"{key}.json"), "--trace"]),
                )
            result = json.loads(out.getvalue())
            self.assertEqual(result["schema"], "crucible.v1")
            self.assertTrue(result["history"])
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(
                    0, main(["merged", "--crucible", "--input", str(ROOT / f"{key}.json")])
                )
            compact = json.loads(out.getvalue())
            self.assertNotIn("history", compact)
            self.assertEqual(compact.pop("receipt_digest"), digest(compact))
            self.assertEqual(compact["seal"], result["seal"])
        with self.assertRaises(ValueError):
            solve(load("pairs"))

    def test_family_exclusion(self):
        r = run(load("pairs"))
        self.assertEqual(r["final"]["candidate_gap"]["offset"], 1)
        self.assertEqual(r["final"]["result"], "INFEASIBLE")
        self.assertEqual(r["history"][0]["observation"]["state"], "OBSERVED")
        self.assertEqual(r["history"][1]["selected"], "quotient_cone")
        self.assertEqual(pairs(19, list(range(1, 6)))["final"]["result"], "EXISTS")

    def test_conflict_certificate(self):
        f = pairs(15, [1, 2, 3, 4, 5])["final"]["trace"]
        self.assertTrue(check_conflict(f["inequalities"], f["contradiction"]))
        self.assertFalse(check_conflict(f["inequalities"], f["contradiction"][:1]))
        self.assertFalse(check_conflict(f["inequalities"], [[2, -1, 1]]))

    def test_construct_after_rejection(self):
        p = dict(domain="pairs", candidate=[1, 2, 3, 4], offsets=[1, 2, 3, 6], max_value=12)
        r = run(p)
        self.assertEqual(r["final"]["result"], "EXISTS")
        self.assertTrue(r["final"]["candidate_gap"])
        self.assertIn("multiplier", r["final"]["trace"])
        for step, lower in r["final"]["lower_endpoints"].items():
            check = Counter()
            for k, n in lower.items():
                check[k] += n
                check[str(int(k) + int(step))] += n
            self.assertEqual(dict(check), r["final"]["witness"])

    def test_fixed_same_routes(self):
        a = pairs(12, [1, 2, 3, 6], slots=1)
        b = pairs(12, [1, 2, 3, 6], slots=1, adaptive=False)
        self.assertEqual(a["history"][0]["generated"], b["history"][0]["generated"])
        self.assertEqual(a["final"]["result"], "EXISTS")
        self.assertEqual(b["final"]["result"], "UNKNOWN")

    def test_limits(self):
        self.assertEqual(run(load("pairs"), slots=1)["final"]["result"], "UNKNOWN")
        self.assertEqual(pairs(48, list(range(1, 10)))["final"]["result"], "EXISTS")
        self.assertEqual(pairs(39, [1, 3, 5, 7, 9, 15])["final"]["reason"], "DIMENSION_CAP")
        self.assertEqual(pairs(2, [2])["final"]["certificate"], "DEGREE")
        with patch("gauntlet_host.crucible_pairs.eliminate", side_effect=TimeoutError):
            self.assertEqual(pairs(12, [1, 2, 3, 6])["final"]["result"], "UNKNOWN")

    def test_small_witness_oracle(self):
        # Independent matching enumerator, including duplicates. A finite negative
        # here says nothing about unbounded multiplicity.
        for top in range(2, 6):
            for k in (1, 2):
                for steps in combinations(range(1, top + 1), k):
                    for vals in combinations_with_replacement(range(1, top + 1), 4):
                        r = run(
                            dict(
                                domain="pairs",
                                candidate=list(vals),
                                offsets=list(steps),
                                max_value=top,
                            ),
                            slots=1,
                        )
                        self.assertEqual(
                            r["final"]["result"] == "EXISTS",
                            all(independently_possible(vals, d) for d in steps),
                        )
                        self.assertNotEqual(r["final"]["result"], "INFEASIBLE")

    def test_invalid(self):
        for key, v in [
            ("candidate", []),
            ("candidate", [True]),
            ("gold", 2),
            ("offsets", [1, 1]),
            ("offsets", []),
            ("offsets", [0]),
            ("max_value", False),
            ("max_value", 49),
        ]:
            with self.assertRaises(ValueError):
                run(dict(load("pairs"), **{key: v}))
        with self.assertRaises(ValueError):
            run(dict(load("grid"), expected=[]))

    def test_chains(self):
        p = horn(load("lean")["statement"])
        self.assertEqual(len(p["pieces"]), 7)
        self.assertIn("And.intro", p["tactic"])
        self.assertEqual(p["missing_atoms"], [])
        self.assertIsNone(horn(["∀", "A", "Prop", ["∨", "A", "A"]]))
        x = [
            "∀",
            "A",
            "Prop",
            ["∀", "B", "Prop", ["→", ["→", "A", "B"], ["→", ["→", "B", "A"], "B"]]],
        ]
        self.assertIsNone(horn(x)["tactic"])
        self.assertEqual(horn(x)["missing_atoms"], ["B"])

    def test_grid(self):
        p = load("grid")
        self.assertIsNone(solve(p)["final"]["submission"])
        r = run(p, slots=2)
        self.assertEqual(r["final"]["submission"], ["00034"])
        self.assertFalse(r["final"]["verified"])
        self.assertTrue(r["final"]["candidates"])
        self.assertEqual(run(dict(p, incumbent=p["query"]))["final"]["submission"], p["query"])
        for q in (["00001"], ["07000"]):
            self.assertIsNone(run(dict(p, query=q), slots=2)["final"]["submission"])

    def test_conflict(self):
        p = load("grid")
        p["examples"][1]["y"] = ["00340"]
        self.assertFalse(any("|" in row["selected"] for row in run(p)["history"]))

    def test_expired(self):
        with patch("gauntlet_host.joint.monotonic", side_effect=[0, 0, 0, 0, 0, 0, 2, 2]):
            r = run(load("grid"), slots=1, seconds=1)
            self.assertEqual(r["status"], "TIMEOUT")
            self.assertIsNone(r["final"]["submission"])
