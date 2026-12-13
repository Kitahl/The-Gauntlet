import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from time import monotonic

from gauntlet_host.crucible_exchange import compact, reopen
from gauntlet_host.crucible_vm import Program
from gauntlet_host.crucible_writer import artifact
from gauntlet_host.merged import command, solve
from gauntlet_host.specialist import digest


def trial(packet, **opts):
    r = solve(packet, crucible=True, **opts)
    assert not (r["can_execute"] or r["can_release"] or r["can_clear_soul"])
    assert digest(r["final"]) == r["seal"]
    return r


def number(**kwargs):
    return dict(
        dict(
            domain="induction",
            writer="feedback",
            examples=[dict(x=i, y=3 * i + 7) for i in (1, 2, 4)],
            query=5,
        ),
        **kwargs,
    )


def grid(**kwargs):
    return dict(
        dict(
            domain="grid",
            writer="feedback",
            synthesize=True,
            evolve="guided",
            examples=[
                dict(x=["0000300", "0110110", "0000000"], y=["0000300", "0220110", "0000000"])
            ],
            query=["0300000", "0110011", "0000000"],
        ),
        **kwargs,
    )


def transition(**kwargs):
    return dict(
        dict(
            domain="transition",
            writer="feedback",
            states=[[0], [1], [2], [1], [0]],
            actions=[1, 1, -1, -1],
            moves=[-1, 1],
            depth=4,
            goal=[3],
        ),
        **kwargs,
    )


class Programs(unittest.TestCase):
    def test_unavailable_features(self):
        for expr in (
            'open("f")',
            "x.name",
            '__import__("os")',
            "[i for i in x]",
            "1.2",
            "lambda: 2",
            "True",
        ):
            with self.assertRaises(ValueError):
                Program("def solve(x): return " + expr)

    def test_resource_bounds(self):
        for src in (
            "return x[-1]",
            "return matrix(99999,5,1)",
            "return solve(x)",
            "return 999999999*999999999",
            "for i in range(5000000):\n        y = i",
        ):
            with self.assertRaises(ValueError):
                Program("def solve(x):\n    " + src).run([1], monotonic() + 2, limit=1000)
        with self.assertRaises(TimeoutError):
            Program("def solve(x): return x").run(1, monotonic() - 1)

    def test_pure_helpers(self):
        obj = [[1, 2], [3, 4]]
        src = (
            "def square(x): return x*x\ndef solve(x):\n    x[0][0] = square(x[1][1])\n    return x"
        )
        self.assertEqual(Program(src).run(obj, monotonic() + 2), [[16, 2], [3, 4]])
        self.assertEqual(obj[0][0], 1)

    def test_generated_numerical(self):
        r = trial(number())
        self.assertEqual((r["attempts"], r["final"]["submission"]), (1, 22))
        self.assertFalse(r["final"]["verified"])
        self.assertEqual(
            trial(number(query=11))["final"]["writer"]["programs"], r["final"]["writer"]["programs"]
        )

    def test_no_label_or_forged_result(self):
        for key in ("gold", "test_output", "is_correct", "approval"):
            with self.assertRaises(ValueError):
                trial(number(**{key: 1}))
        with self.assertRaises(ValueError):
            trial(number(programs=[{**artifact("x"), "source": "y"}]))

    def test_dynamic_repair(self):
        r = trial(grid(), slots=30)
        steps = [v for v in r["history"] if v["selected"].startswith("write:")]
        self.assertGreater(sum(steps[0]["observation"]["errors"]), 0)
        repair = steps[1]["observation"]
        self.assertEqual(repair["proposal"]["parent"], steps[0]["selected"])
        self.assertEqual(repair["proposal"]["kind"], "guard_repair")
        self.assertEqual(repair["errors"], [0])
        self.assertEqual(repair["prediction"], ["0300000", "0110022", "0000000"])
        self.assertEqual(trial(grid(writer="plain"), slots=30)["final"]["writer"]["revisions"], 0)

    def test_reuse_and_ambiguity(self):
        saved = trial(number())["final"]["writer"]["programs"]
        self.assertEqual(
            trial(number(writer="external", programs=saved, query=10))["final"]["submission"], 37
        )
        self.assertIsNone(
            trial(number(writer="external", programs=saved, examples=[dict(x=3, y=99)]))["final"][
                "submission"
            ]
        )
        candidates = [artifact("def solve(x): return x"), artifact("def solve(x): return x*x")]
        packet = number(writer="external", programs=candidates, examples=[dict(x=1, y=1)])
        self.assertIsNone(trial(packet, slots=1)["final"]["submission"])
        r = trial(packet)
        self.assertIsNone(r["final"]["submission"])
        self.assertEqual(r["final"]["candidates"], [5, 25])

    def test_external_turns(self):
        def respond(request, remaining):
            if not request["previous"]:
                return "def solve(x): return x"
            if request["attempt"] == 2:
                self.assertEqual(request["previous"]["first_failure"], [0, 1, 10])
                return "def solve(x): return 3*x+7"
            return None

        r = trial(number(writer="external"), proposer=respond, slots=2)
        self.assertEqual(r["final"]["submission"], 22)
        self.assertIsNone(r["model_calls"])
        self.assertEqual(r["attempts"], 2)

    def test_transition(self):
        r = trial(transition())["final"]
        self.assertEqual(r["predicted_plans"], [[1, 1, 1]])
        self.assertEqual(
            (r["next_move"], r["actions_executed"], r["real_progress"]), (1, 0, "UNKNOWN")
        )
        self.assertIsNone(trial(transition(depth=1))["final"]["next_move"])
        self.assertIsNone(
            trial(transition(states=[[0], [1], [2], [1], [0], [3]], actions=[1, 1, -1, -1, 1]))[
                "final"
            ]["next_move"]
        )

    def test_compact_and_reopen(self):
        with tempfile.TemporaryDirectory() as tmp:
            task = Path(tmp) / "packet.json"
            receipt = Path(tmp) / "saved.json"
            task.write_text(json.dumps(number()))

            def invoke(flag):
                output = io.StringIO()
                with contextlib.redirect_stdout(output):
                    command(["--crucible", "--input", str(task), flag, str(receipt)])
                return json.loads(output.getvalue())

            r = invoke("--save")
            raw = reopen(receipt, number())
            self.assertEqual(compact(raw), r)
            task.write_text(json.dumps(number(writer="external", query=11)))
            self.assertEqual(invoke("--reopen")["final"]["submission"], 40)
            raw["history"][0]["observation"]["source"] = "invalid"
            receipt.write_text(json.dumps(raw))
            with self.assertRaises(ValueError):
                reopen(receipt, number())

    def test_grid_conflict_keeps_incumbent(self):
        src = "def solve(x): return x"
        alt = "def solve(x):\n    if x[0][0]==1:\n        x[0][0]=3\n    return x"
        r = trial(
            grid(
                examples=[dict(x=["0"], y=["0"])],
                query=["1"],
                incumbent=["2"],
                writer="external",
                programs=[artifact(src), artifact(alt)],
            )
        )
        self.assertEqual(r["final"]["submission"], ["2"])
        self.assertTrue(r["final"]["candidate_disagreement"])

    def test_project(self):
        from gauntlet_host.crucible_induction import projections

        ex = [dict(x=["1234", "5678"], y=["34", "78"]), dict(x=["012345"], y=["345"])]
        src, _ = next(projections(ex, monotonic() + 3))
        self.assertEqual(Program(src).run([[0, 4, 8, 9]], monotonic() + 2), [[8, 9]])

    def test_rejected_source_is_charged(self):
        def bad(request, seconds):
            request["examples"][0]["y"] = 88
            return "def solve(x): return open(x)"

        packet = number(writer="external")
        r = trial(packet, proposer=bad, slots=2)
        self.assertEqual(packet["examples"][0]["y"], 10)
        self.assertEqual(r["attempts"], 2)
        self.assertTrue(all(h["observation"].get("failure") for h in r["history"]))
        self.assertIsNone(r["final"]["submission"])

    def test_simulators_disagree(self):
        programs = [
            artifact("def solve(x):\n    a=array(1,0)\n    a[0]=x[0]" + op + "x[1]\n    return a")
            for op in ("+", "-")
        ]
        r = trial(
            transition(
                writer="external",
                states=[[0], [0]],
                actions=[0],
                moves=[-1, 0, 1],
                goal=[1],
                programs=programs,
            )
        )
        self.assertIsNone(r["final"]["next_move"])
        self.assertEqual(r["final"]["predicted_plans"], [[1], [-1]])
