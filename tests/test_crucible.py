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
        with patch("gauntlet_host.crucible_pairs.MAX_FREE", 4):
            self.assertEqual(pairs(39, [1, 3, 5, 7, 9, 15])["final"]["reason"], "DIMENSION_CAP")
        with patch("gauntlet_host.crucible_pairs.MAX_PROJECTIONS", 0):
            self.assertEqual(pairs(24, [3, 5, 7, 9])["final"]["reason"], "ELIMINATION_CAP")
        self.assertEqual(pairs(2, [2])["final"]["certificate"], "DEGREE")
        with patch("gauntlet_host.crucible_pairs.eliminate", side_effect=TimeoutError):
            self.assertEqual(pairs(12, [1, 2, 3, 6])["final"]["result"], "UNKNOWN")

    def test_projected_contradictions_replay_in_original_basis(self):
        for n, ds in [(24, [3, 5, 7, 9]), (25, [2, 3, 4, 6, 10]), (18, [1, 2, 3, 5, 7])]:
            f = pairs(n, ds)["final"]
            self.assertEqual(f["result"], "INFEASIBLE")
            t = f["trace"]
            self.assertGreater(t["free_coefficients"], t["projection"]["dimension"])
            self.assertEqual(len(t["inequalities"][0]), t["free_coefficients"] + 1)
            self.assertTrue(check_conflict(t["inequalities"], t["contradiction"]))
            self.assertFalse(check_conflict(t["inequalities"], t["contradiction"][:-1]))

    def test_projected_reconstruction(self):
        for n, ds in [(39, [1, 3, 5, 7, 9, 15]), (20, [1, 2, 3, 5, 9])]:
            f = pairs(n, ds, slots=1)["final"]
            self.assertEqual(f["result"], "EXISTS")
            p = f["trace"]["projection"]
            self.assertTrue(all(score < 0 for _, score in p["added"]))
            self.assertEqual(len(set(i for i, _ in p["added"])), len(p["added"]))
            self.assertEqual(p["columns"], p["columns"][::-1])
            self.assertGreater(p["pairs_processed"], 0)
            for d in ds:
                edges = f["lower_endpoints"][str(d)]
                for i in range(1, n + 1):
                    self.assertEqual(
                        f["witness"].get(str(i), 0), edges.get(str(i), 0) + edges.get(str(i - d), 0)
                    )
            self.assertEqual(f["witness"], pairs(n, ds[::-1])["final"]["witness"])

    def test_breaking_symmetry_is_out_of_scope(self):
        p = dict(domain="pairs", max_value=20, offsets=[1, 2, 3, 5, 9])
        for unsupported in (dict(distinct=True), dict(cardinality=13), dict(fixed_multiplicity=1)):
            with self.assertRaises(ValueError):
                run(dict(p, **unsupported))
        # Supplied asymmetric candidates are checked directly, without reflection.
        a = run(dict(domain="pairs", max_value=8, offsets=[1], candidate=[1, 2, 3, 4, 7, 8]))
        self.assertEqual(a["final"]["witness"], {str(i): 1 for i in [1, 2, 3, 4, 7, 8]})

    def test_bad_projection_cannot_certify(self):
        with patch("gauntlet_host.crucible_pairs.project", return_value=(None, [], [[0, -1, 1]])):
            with self.assertRaises(ArithmeticError):
                pairs(24, [3, 5, 7, 9])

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

    def test_layers(self):
        p = dict(
            domain="grid",
            examples=[dict(x=["10002"], y=["01020"]), dict(x=["110002"], y=["011020"])],
            query=["100002"],
        )
        r = run(p, slots=2)
        self.assertEqual(r["final"]["submission"], ["010020"])
        self.assertEqual(r["history"][1]["observation"]["errors"], [0, 0])
        self.assertFalse(r["final"]["verified"])
        for q, reason in [
            ("10200", "NONINJECTIVE"),
            ("20001", "OUT_OF_BOUNDS"),
            ("30000", "UNSEEN_LAYER"),
        ]:
            f = run(dict(p, query=[q]), slots=2)["final"]
            self.assertIsNone(f["submission"])
            self.assertEqual(f["unresolved"][0]["witness"]["kind"], reason)
        q = run(dict(p, query=["10200"], incumbent=["12345"]), slots=2)["final"]
        self.assertEqual(q["submission"], ["12345"])
        self.assertEqual(q["unresolved"][0]["witness"]["sources"], [[0, 0], [2, 0]])

    def test_layers_require_all_demonstrations(self):
        p = dict(
            domain="grid",
            examples=[dict(x=["10002"], y=["01020"]), dict(x=["10002"], y=["00120"])],
            query=["10002"],
        )
        self.assertFalse(any(r["selected"].startswith("layers:") for r in run(p)["history"]))

    def test_conflict(self):
        p = load("grid")
        p["examples"][1]["y"] = ["00340"]
        self.assertFalse(any("|" in row["selected"] for row in run(p)["history"]))

    def test_expired(self):
        with patch("gauntlet_host.joint.monotonic", side_effect=[0, 0, 0, 0, 0, 0, 2, 2]):
            r = run(load("grid"), slots=1, seconds=1)
            self.assertEqual(r["status"], "TIMEOUT")
            self.assertIsNone(r["final"]["submission"])
