import unittest

from gauntlet_host.diagnose.feedback import feedback, run_observed
from gauntlet_host.diagnose.progress import guarded_batch
from gauntlet_host.specialist import digest


def make():
    probes = [
        dict(
            id=k,
            cost=1,
            applicable=True,
            predictions={h: "MET" if h == k else "NOT_MET" for h in "abcd"},
        )
        for k in "ac"
    ]
    return dict(
        contrast_plan=dict(
            hypotheses=list("abcd"), observations=[], probes=probes, remaining_budget=2
        ),
        feedback=dict(
            actions={"a": "left", "c": "right"},
            features=[dict(id="size", values=dict(a=1, b=2, c=3, d=4), cost=1)],
            events=[],
            initial=digest(0),
        ),
    )


class AdaptiveTests(unittest.TestCase):
    def test_tie_weak_and_no_split(self):
        data = make()
        for expected in ("TIE", "WEAK", "NO_SPLIT"):
            r = feedback(data)
            self.assertEqual(r["trigger"], expected)
            self.assertEqual(r["next_probe"]["test"], dict(feature="size", at_least=3))
            self.assertEqual(r["next_probe"]["separated_pairs"], 4)
            data["contrast_plan"]["probes"][0 if expected == "TIE" else 1]["applicable"] = False

    def test_complementary_duplicates_identify_missing_pair(self):
        data = make()
        data["feedback"]["features"] = []
        probes = data["contrast_plan"]["probes"]
        probes[1]["predictions"] = {
            k: ("MET" if v == "NOT_MET" else "NOT_MET") for k, v in probes[0]["predictions"].items()
        }
        r = feedback(data)
        self.assertEqual(r["trigger"], "TIE")
        self.assertEqual(r["need_distinction"], ["b", "c"])
        self.assertFalse(r["alternatives"])
        data["contrast_plan"]["remaining_budget"] = 0
        self.assertIsNone(feedback(data)["need_distinction"])

    def test_not_worth_cost(self):
        data = make()
        for cost in [2, 3]:
            data["feedback"]["features"][0]["cost"] = cost
            self.assertEqual(feedback(data)["next_probe"]["id"], "a")
        data["contrast_plan"]["remaining_budget"] = 0
        self.assertIsNone(feedback(data)["next_probe"])

    def test_measured_replan_for_all_hidden_cases(self):
        for hidden in "abcd":
            data = make()
            seen = []

            def observe(probe):
                seen.append(probe["action"])
                if "test" in probe:
                    return "abcd".index(hidden) + 1, len(seen)
                return ("MET" if hidden == probe["id"] else "NOT_MET"), len(seen)

            packet, r = run_observed(data, 0, observe, steps=4)
            self.assertEqual(seen, ["size", "left" if hidden in "ab" else "right"])
            self.assertEqual(r["surviving_hypotheses"], [hidden])
            self.assertEqual(r["spent"], 2)
            self.assertEqual(r["status"], "ONE_SURVIVOR_NOT_PROVEN")
            self.assertEqual(feedback(packet), r)
            self.assertFalse(data["feedback"]["events"])

    def test_duplicate_stale_and_invalid_observations(self):
        for bad in ["duplicate", "value", "cost", "ref", "order"]:
            packet, _ = run_observed(make(), 0, lambda c: (4 if "test" in c else "MET", 1), steps=2)
            events = packet["feedback"]["events"]
            if bad == "duplicate":
                events.append(events[0])
            if bad == "value":
                events[0]["reading"] = True
            if bad == "cost":
                packet["contrast_plan"]["remaining_budget"] = 4
            if bad == "ref":
                events[-1]["reference"] = "0" * 64
            if bad == "order":
                events.reverse()
            with self.assertRaises(ValueError):
                feedback(packet)

    def test_no_signal_is_not_refutation(self):
        for err, state in [(TimeoutError, "TIMEOUT"), (ValueError, "ERROR")]:

            def fail(_):
                raise err

            _, r = run_observed(make(), 0, fail, steps=2)
            self.assertEqual(r["surviving_hypotheses"], list("abcd"))
            self.assertEqual(r["history"][0]["outcome"], state)
            self.assertIsNone(r["next_probe"])
            self.assertEqual(r["remaining_budget"], 1)

    def test_unknown_prediction_survives(self):
        data = make()
        data["feedback"]["features"][0]["values"]["a"] = None
        for p in data["contrast_plan"]["probes"]:
            p["applicable"] = False
        _, r = run_observed(data, 0, lambda c: (4, 1), steps=1)
        self.assertIn("a", r["surviving_hypotheses"])

    def test_aliased_no_op(self):
        data = make()
        data["feedback"].update(features=[], actions={"a": "same", "c": "same"})
        _, r = run_observed(data, 0, lambda c: ("NOT_MEASURED", 0), steps=4)
        self.assertEqual(r["stalled"], ["same"])
        self.assertEqual(r["spent"], 1)
        self.assertEqual(r["surviving_hypotheses"], list("abcd"))
        self.assertIsNone(r["next_probe"])

    def test_contradiction(self):
        data = make()
        data["contrast_plan"]["observations"] = [
            dict(id="a", outcome="MET"),
            dict(id="c", outcome="MET"),
        ]
        r = feedback(data)
        self.assertEqual(r["status"], "MODEL_MISSPECIFIED")
        self.assertIsNone(r["next_probe"])

    def test_guard_prevents_dispatch(self):
        calls = []

        def click(x):
            calls.append(x)
            return 0

        r = guarded_batch(["a", "b", "a"], 0, click, budget=3)
        self.assertEqual(calls, ["a", "b"])
        self.assertEqual(r["status"], "REPLAN_NO_PROGRESS")
        self.assertEqual(r["remaining"], 1)

    def test_replan_replaces_tail(self):
        calls = []

        def observe(x):
            calls.append(x)
            return len(calls)

        r = guarded_batch(
            ["a", "bad"], 0, observe, budget=3, replan=lambda row, b, a, n: ["a"] if a < 3 else []
        )
        self.assertEqual(calls, ["a"] * 3)
        self.assertEqual(r["remaining"], 0)
        r = guarded_batch(["one", "two"], 0, lambda x: None, budget=2)
        self.assertEqual(r["status"], "OBSERVATION_UNKNOWN")
        self.assertEqual(r["remaining"], 1)
