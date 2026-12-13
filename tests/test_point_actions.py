import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from gauntlet_host import advice, cli
from gauntlet_host.diagnose.actions import from_feedback, propose, run_actions
from gauntlet_host.diagnose.feedback import run_observed
from gauntlet_host.specialist import digest


def frame():
    return dict(grid=["0000000", "0110000", "0110020", "0000000"], state="ACTIVE", levels=0)


def spec():
    return dict(
        frame=frame(),
        rules={"large": {"color": "1"}, "small": {"size": [1, 1]}},
        remaining_budget=3,
        excluded=[],
    )


class PointTests(unittest.TestCase):
    def test_real_advisory_integration(self):
        with TemporaryDirectory() as tmp:
            p = Path(tmp) / "p"
            p.write_text(json.dumps(dict(action_search=spec())))
            args = cli._run_parser().parse_args(
                [
                    "--specialist-input",
                    str(p),
                    "--advice-log",
                    str(p.with_suffix(".log")),
                    "--compact-advice",
                    "Task",
                ]
            )
            with self.assertRaises(ValueError):
                advice.prepare(args, "q", "q")
            args.construct_actions = True
            msg, finish = advice.prepare(args, "q", "q")
            self.assertIsNone(finish)
            self.assertIn("DISCRIMINATE", msg)
            ev = json.loads(args.advice_log.read_text())["receipt"]["evidence"]
            self.assertEqual(ev["state"], "PROPOSED")
            self.assertFalse(any(ev[k] for k in ["can_execute", "can_release", "can_clear_soul"]))

    def test_construct_and_replan(self):
        seen = []

        def env(x, y):
            seen.append((x, y))
            if len(seen) == 1:
                return dict(frame(), grid=["0000000", "0110200", "0110000", "0000000"])
            return dict(frame(), levels=int((x, y) == (4, 1)))

        result = run_actions(spec(), env, steps=3)
        self.assertEqual(seen, [(1, 1), (4, 1)])
        self.assertEqual(result["status"], "LEVEL_ADVANCED")
        self.assertEqual(result["surviving"], ["small"])
        self.assertEqual(result["remaining"], 1)

    def test_tied_uncovered(self):
        r = propose(dict(spec(), rules=dict(a={"color": "1"}, b={"color": "1"}, c=None)))
        self.assertEqual(r["need_distinction"], ["a", "b"])
        self.assertEqual(r["choice"]["separated_pairs"], 0)
        self.assertEqual(r["choice"]["predictions"]["c"], "UNKNOWN")

    def test_no_progress_and_errors(self):
        def fail(x, y):
            raise TimeoutError

        for fn, status in [
            (lambda x, y: frame(), "NO_VISIBLE_CHANGE"),
            (fail, "OBSERVATION_UNKNOWN"),
        ]:
            result = run_actions(spec(), fn, steps=4)
            self.assertEqual(result["status"], status)
            self.assertEqual(result["remaining"], 2)
            if fn == fail:
                self.assertEqual(result["surviving"], ["large", "small"])
        for kwargs in (dict(remaining_budget=0), dict(frame=dict(frame(), state="WIN"))):
            self.assertFalse(run_actions(dict(spec(), **kwargs), fail, steps=1)["history"])

    def test_feedback_bound(self):
        source = dict(
            contrast_plan=dict(
                hypotheses=["left", "right"],
                remaining_budget=2,
                probes=[
                    dict(
                        id="x",
                        predictions=dict(left="MET", right="NOT_MET"),
                        applicable=True,
                        cost=1,
                    )
                ],
                observations=[],
            ),
            feedback=dict(events=[], features=[], initial=digest(frame()), actions={"x": "probe"}),
        )
        packet, _ = run_observed(source, frame(), lambda p: ("NOT_MET", frame()), steps=1)
        rules = {"right": {"color": "2"}}
        action = from_feedback(packet, frame(), rules, [[1, 1]])
        self.assertEqual(action["remaining_budget"], 1)
        self.assertEqual(propose(action)["choice"]["point"], [5, 2])
        for f, r in [(dict(frame(), levels=1), rules), (frame(), {"left": None})]:
            with self.assertRaises(ValueError):
                from_feedback(packet, f, r, [])

    def test_bounded_closed_input(self):
        for kwargs in [
            dict(remaining_budget=True),
            dict(command="run"),
            dict(frame=dict(frame(), grid=["0", "11"])),
            dict(rules={"x": {"goal": "x"}}),
        ]:
            with self.assertRaises(ValueError):
                propose(dict(spec(), **kwargs))
