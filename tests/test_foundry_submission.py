import itertools
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from gauntlet_host.foundry.goals import prove
from gauntlet_host.foundry.ordering import solve


def packet(*rows):
    return dict(ordering=dict(items=list("abcd"), constraints=list(rows), query={"at": 2}))


class FiniteTests(unittest.TestCase):
    def test_exhaustive_subsets(self):
        constraints = [
            ("The c is to the right of the a", lambda p: p.index("c") > p.index("a")),
            (["offset", "b", "a", -2], lambda p: p.index("a") == p.index("b") - 2),
            (["distance", "a", "d", 1], lambda p: abs(p.index("a") - p.index("d")) == 1),
            ("The c is the leftmost", lambda p: p[0] == "c"),
            ("The d is the third from the right", lambda p: p[1] == "d"),
            ("The b is next to the c", lambda p: abs(p.index("b") - p.index("c")) == 1),
        ]
        for mask in itertools.product([False, True], repeat=len(constraints)):
            subset = list(itertools.compress(constraints, mask))
            orders = [p for p in itertools.permutations("abcd") if all(fn(p) for _, fn in subset)]
            data = packet(*(r for r, _ in subset))
            for query, values in [
                ({"at": 2}, {p[1] for p in orders}),
                ({"position": "b"}, {p.index("b") + 1 for p in orders}),
            ]:
                data["ordering"]["query"] = query
                out = solve(data)
                self.assertEqual(out["orders"], len(orders))
                self.assertEqual(out["answer"], next(iter(values)) if len(values) == 1 else None)
                self.assertEqual({w["value"] for w in out["witnesses"]}, values)

    def test_complete_controlled_questions(self):
        def run(header, facts, options):
            text = (
                header
                + ". "
                + ". ".join(facts)
                + ".\nOptions:\n"
                + "\n".join(f"({chr(65 + i)}) {x}" for i, x in enumerate(options))
            )
            return solve(dict(ordering=dict(question=text)))

        title = "There are three runners: Jo, Bo, and Li"
        clues = ["Li finished above Jo", "Bo finished last"]
        choices = [x + " finished second" for x in ["Bo", "Li", "Jo"]]
        self.assertEqual(run(title, clues, choices)["option"], "C")
        for bad in [
            clues + ["Rain"],
            ["The Jo is the oldest"],
            ["Li finished above Jo only sometimes"],
        ]:
            with self.assertRaises(ValueError):
                run(title, bad, choices)
        for bad in [
            choices[:-1],
            choices[:2] + ["Bo finished second"],
            choices[:2] + ["Jo finished last"],
        ]:
            with self.assertRaises(ValueError):
                run(title, clues, bad)
        for relation, query in [("older than", "oldest"), ("to the left of", "leftmost")]:
            r = run(
                "There are three signs: a red flag, a cube, and a disc",
                [f"The disc is {relation} the cube", f"The cube is {relation} the red flag"],
                [f"The {x} is the {query}" for x in ["cube", "disc", "red flag"]],
            )
            self.assertEqual(r["option"], "B")

    def test_no_guess(self):
        self.assertEqual(solve(packet())["status"], "AMBIGUOUS")
        self.assertEqual(solve(packet(["before", "a", "a"]))["status"], "UNSAT")
        partial = solve(packet(), limit=5)
        self.assertTrue(partial["witnesses"])
        self.assertIsNone(partial["answer"])
        for bad in ("The a is the leftmost unless b", ["at", "b", True], ["before", "b", "e"]):
            with self.assertRaises(ValueError):
                solve(packet(bad))

    def test_require_second_replay(self):
        data = dict(statement="True", lemmas=[])
        with self.assertRaises(ValueError):
            prove(data, "lean", export=True)
        stdout = "theorem originalGoal : True :=\nTrue.intro\n'originalGoal' does not depend on any axioms\nFOUNDRY_REPLAY_OK"
        good = SimpleNamespace(returncode=0, stdout=stdout, stderr="")
        bad = SimpleNamespace(returncode=0, stdout="", stderr="")
        with patch("gauntlet_host.foundry.goals.subprocess.run", side_effect=[good, bad]):
            result = prove(data, "lean", export=True, replay=True)
        self.assertEqual(result["status"], "UNKNOWN")
        self.assertIsNone(result["proof"])
