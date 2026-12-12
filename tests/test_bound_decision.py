import json
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path

from gauntlet_host.cli import main


def invoke(data, *argv, proposal=None):
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp) / "task.json"
        p.write_text(json.dumps(data))
        args = [*argv, "--input", str(p)]
        if proposal is not None:
            f = p.with_name("proposal.json")
            f.write_text(json.dumps(proposal))
            args.extend(["--proposal", str(f)])
        out = StringIO()
        with redirect_stdout(out):
            code = main(args)
        if code != 0:
            raise AssertionError(code)
        return json.loads(out.getvalue())


def packet():
    hs = list("abcdefgh")

    def probe(k, n, cost):
        return dict(
            id=k,
            cost=cost,
            applicable=True,
            predictions={x: "MET" if i < n else "NOT_MET" for i, x in enumerate(hs)},
        )

    return dict(
        contrast_plan=dict(
            hypotheses=hs,
            remaining_budget=2,
            observations=[],
            probes=[probe("R", 2, 1), probe("S", 4, 2)],
        )
    )


class DecisionTests(unittest.TestCase):
    def test_MM01_MM02(self):
        data = packet()

        def go(proposal=None):
            return invoke(data, "diagnose", "--consistent", proposal=proposal)

        result = go()
        r = result["final_answer"]["choice"]
        self.assertEqual((r["id"], r["separated_pairs"], r["cost"]), ("R", 12, 1))
        self.assertEqual(go(r)["final_answer"]["status"], "MATCH")
        self.assertEqual(result["decision"]["choices"][1]["ratio"], [16, 2])
        for bad in (
            dict(r, id="S"),
            dict(r, separated_pairs=16),
            dict(r, input_digest="stale"),
            dict(r, authority="release"),
        ):
            answer = go(bad)["final_answer"]
            self.assertEqual(answer["status"], "DISAGREEMENT")
            self.assertEqual(answer["choice"], r)
            self.assertNotIn("16", answer["text"])
        data["contrast_plan"]["probes"][0]["cost"] = 2
        fresh = go(r)
        self.assertEqual(fresh["final_answer"]["choice"]["id"], "S")
        self.assertNotEqual(fresh["decision"]["source"], result["decision"]["source"])

    def test_MM03(self):
        data = packet()
        data["contrast_plan"].update(
            observations=[dict(id="R", outcome="TIMEOUT")], remaining_budget=1
        )
        r = invoke(data, "diagnose", "--consistent")
        self.assertEqual(r["decision"]["spent"], 1)
        self.assertEqual(r["decision"]["unknown"], ["R"])
        self.assertEqual(len(r["advice"]["contrast_plan"]["surviving_hypotheses"]), 8)
        self.assertIsNone(r["final_answer"]["choice"])

    def test_MM04(self):
        data = packet()
        data["contrast_plan"]["probes"][0]["predictions"] = dict.fromkeys("abcdefgh", "NOT_MET")
        data["contrast_plan"]["observations"] = [dict(id="R", outcome="MET")]
        data["fault_model"] = dict(components=["x", "y"], detects=dict(R=["x", "y"], S=["x"]))
        r = invoke(data, "diagnose", "--consistent")
        self.assertEqual(r["advice"]["contrast_plan"]["status"], "MODEL_MISSPECIFIED")
        self.assertEqual(
            set(r["advice"]["revision_plan"]["predictions"].values()), {"MET", "NOT_MET"}
        )
        self.assertEqual(r["final_answer"]["choice"]["id"], "S")
        self.assertFalse(r["evidence"]["can_release"])
