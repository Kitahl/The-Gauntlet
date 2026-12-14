import unittest
from gauntlet_host.merged import solve
from gauntlet_host.crucible_writer import artifact


def packet():
    return dict(
        domain="grid",
        writer="integrated",
        synthesize=True,
        evolve="guided",
        examples=[
            dict(x=["12", "21"], y=["12", "21"]),
            dict(x=["31", "13"], y=["31", "13"]),
        ],
        query=["10", "02"],
    )


class TestLoop(unittest.TestCase):
    def test_rival(self):
        p = packet()
        p["programs"] = [
            artifact("def solve(x):\n    return x"),
            artifact("def solve(x):\n    return clone(x)"),
        ]
        p["programs"][1] = artifact(
            "def solve(x):\n    y=clone(x)\n    y[1][1]=x[0][0]\n    return y"
        )
        r = solve(p, slots=2, crucible=True)
        self.assertIsNone(r["final"]["submission"])
        self.assertEqual(
            r["final"]["writer"]["distinguishing_test"]["cell"], [1, 1, "2", "1"]
        )
        self.assertFalse(r["can_clear_soul"])
        self.assertFalse(r["can_execute"])
        self.assertFalse(r["can_release"])

    def test_library(self):
        p = packet()
        p["library"] = [artifact("def solve(x):\n    return x")]
        r = solve(p, crucible=True, slots=1)
        self.assertEqual(r["final"]["submission"], p["query"])
        p["examples"][0]["y"] = ["00", "00"]
        self.assertIsNone(solve(p, crucible=True, slots=1)["final"]["submission"])
        p["library"][0]["source"] += " "
        with self.assertRaises(ValueError):
            solve(p, crucible=True)

    def test_feedback(self):
        calls = []

        def propose(req, seconds):
            calls.append(req)
            return (
                "def solve(x):\n    return matrix(2,2,0)"
                if len(calls) == 1
                else "def solve(x):\n    return x"
            )

        r = solve(packet(), proposer=propose, crucible=True, slots=4)
        self.assertEqual(len(calls), 2)
        self.assertTrue(calls[1]["attempts"][0]["exact"])
        self.assertGreaterEqual(len(r["final"]["writer"]["programs"]), 1)

    def test_composition(self):
        p = packet()
        p["examples"] = [
            dict(x=["12", "21"], y=["13", "31"]),
            dict(x=["21", "12"], y=["31", "13"]),
        ]
        p["query"] = ["22", "11"]
        r = solve(p, crucible=True, slots=2)
        self.assertEqual(r["final"]["submission"], ["33", "11"])
        self.assertEqual(r["history"][1]["observation"]["proposal"]["kind"], "compose")
