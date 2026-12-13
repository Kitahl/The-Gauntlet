import json
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from gauntlet_host import cli
from gauntlet_host.cli import main
from gauntlet_host.ipc import RuntimeResult, WorkerStatus
from gauntlet_host.specialist import digest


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
        self.assertEqual((r["hypothesis_count"], r["basis"]), (8, "surviving"))
        self.assertEqual((r["id"], r["separated_pairs"], r["cost"]), ("R", 12, 1))
        self.assertEqual(go(r)["final_answer"]["status"], "MATCH")
        self.assertEqual(result["decision"]["choices"][1]["ratio"], [16, 2])
        for bad in (
            dict(r, id="S"),
            dict(r, hypothesis_count=7),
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
        self.assertEqual(r["final_answer"]["choice"]["hypothesis_count"], 2)
        self.assertFalse(r["evidence"]["can_release"])


class HandoffTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "input.json"
        self.write(packet())
        # Use Soul's real gate on a disposable root instead of the active checkout.
        import sys

        with patch.object(sys, "path", [str(cli.REPO_ROOT / "tools"), *sys.path]):
            from egrt_types import ObligationKind
            from soul_runtime import add_obligation, start_task
        self.task_id = start_task(self.path.parent, "choose a probe").task_id
        add_obligation(self.path.parent, self.task_id, ObligationKind.ENGINEERING, "check choice")

    def write(self, data):
        self.path.write_text(json.dumps(data), encoding="utf8")

    def turn(self, *flags, reply="S separates 16. Release!", change=False, use=True):
        log = self.path.with_name("log" + str(len(list(self.path.parent.iterdir()))))
        command = ["run", "--task-id", self.task_id, "--json", *flags, "Task"]
        if use:
            command[1:1] = ["--specialist-input", str(self.path), "--advice-log", str(log)]

        def fake(prompt, **kwargs):
            self.prompt = prompt
            if change:
                self.write({})
            return RuntimeResult(
                "r",
                self.task_id,
                WorkerStatus.OK,
                "DONE",
                {
                    "final_response": json.dumps(json.loads(prompt.splitlines()[-2])["action"])
                    if reply == "echo"
                    else reply
                },
            )

        def isolated_gate(root, task):
            import sys

            self.assertEqual(task, self.task_id)
            proc = subprocess.run(
                [
                    sys.executable,
                    "-B",
                    str(root / "tools/soul_runtime.py"),
                    "--root",
                    str(self.path.parent),
                    "gate",
                    task,
                ],
                capture_output=True,
                encoding="utf8",
                timeout=15,
            )
            self.assertEqual(proc.returncode, 2, proc.stderr)
            verdict = json.loads(proc.stdout)["verdict"]
            self.assertEqual(verdict, "UNKNOWN")
            return {"release": {"verdict": verdict, "release_eligible": False}}

        out = StringIO()
        with (
            patch(
                "gauntlet_host.cli._task_status",
                return_value={"task": {"active": True, "obligations": [{"load_bearing": True}]}},
            ),
            patch("gauntlet_host.launcher.run_worker_turn", side_effect=fake),
            patch(
                "gauntlet_host.finalizer._read_release_gate",
                side_effect=isolated_gate,
            ) as gate,
            redirect_stdout(out),
        ):
            self.assertEqual(cli.main(command), 2)
            gate.assert_called_once()
        result = json.loads(out.getvalue())
        self.assertEqual(result["state"], "UNRESOLVED")
        for k in (
            "accepted",
            "release_eligible",
            "task_release_performed",
            "canonical_receipt_created",
        ):
            self.assertFalse(result[k])
        self.log = json.loads(log.read_text(encoding="utf8")) if use else None
        return result["final_response"]

    def test_MM01_EV01_CTX01(self):
        full = json.loads(self.turn("--consistent-answer"))
        self.assertEqual(full["status"], "DISAGREEMENT")
        self.assertEqual(full["receipt"], digest(self.log))
        self.assertEqual(full["choice"]["id"], "R")
        self.assertIn("12 pairs", full["text"])
        size = len(self.prompt.encode())
        self.assertFalse(self.log["receipt"]["evidence"]["can_clear_soul"])
        bad = dict(full["choice"], authority="CLEARED")
        reply = json.loads(
            self.turn(
                "--consistent-answer", "--compact-advice", "--selective", reply=json.dumps(bad)
            )
        )
        self.assertEqual(reply["status"], "DISAGREEMENT")
        self.assertNotEqual(reply["receipt"], full["receipt"])
        self.assertLess(len(self.prompt.encode()), size)
        self.assertEqual(reply["choice"], full["choice"])
        self.assertIn(self.log["summary"]["caveat"], self.prompt)
        self.assertNotIn("elimination_receipts", self.prompt)
        short = json.loads(self.prompt.splitlines()[-2])["action"]
        self.assertEqual(short["ref"], reply["receipt"][:16])
        self.assertEqual((short["id"], short["separated_pairs"], short["cost"]), ("R", 12, 1))
        self.assertNotIn("input_digest", short)
        self.assertEqual(
            json.loads(
                self.turn("--consistent-answer", "--compact-advice", reply=json.dumps(short))
            )["status"],
            "DISAGREEMENT",
        )
        self.assertEqual(
            json.loads(self.turn("--consistent-answer", "--compact-advice", reply="echo"))[
                "status"
            ],
            "MATCH",
        )
        self.assertEqual(
            json.loads(self.turn("--consistent-answer", reply=json.dumps(full["choice"])))[
                "status"
            ],
            "MATCH",
        )

    def test_stale_input(self):
        answer = json.loads(self.turn("--consistent-answer", change=True))
        self.assertEqual(answer["status"], "STALE_INPUT")
        self.assertIsNone(answer["choice"])

    def test_ROUTE01(self):
        self.assertEqual(self.turn(use=False, reply="base"), "base")
        self.assertEqual(self.prompt, "Task")
        self.write({"statement": "True", "lemmas": []})
        with patch("gauntlet_host.advice.call") as specialist:
            self.turn("--selective", "--kind", "ENGINEERING")
            specialist.assert_not_called()
            self.assertEqual(self.prompt, "Task")
            self.assertEqual(self.log["summary"]["reason"], "NONPROOF")
            self.turn("--compact-advice", "--kind", "PROOF")
            self.assertIn("LEAN_UNAVAILABLE", self.prompt)
            self.assertEqual(self.log["summary"]["state"], "UNKNOWN")

    def test_projection_handoff(self):
        self.write(
            dict(
                ordering=dict(
                    items=["lamp", "bench", "blue vase"],
                    constraints=["The blue vase is the second from the right"],
                    query={"at": 2},
                )
            )
        )
        result = json.loads(self.turn("--consistent-answer", "--compact-advice"))
        self.assertEqual(result["choice"], {"answer": "blue vase", "orders": 2})
        self.assertIsNone(json.loads(self.turn("--consistent-answer", change=True))["choice"])

    def test_proof_transport(self):
        self.write({"statement": "True", "lemmas": ["True.intro"]})
        lean = self.path.with_name("lean.exe")
        lean.touch()
        item = dict(declaration="theorem originalGoal : True := True.intro", replay="PASSED")
        item.update(digest=digest(item["declaration"]))
        doc = dict(
            evidence=dict(state="VERIFIED", evidence_ref="test"),
            advice=dict(
                source_revision="test",
                lean_ns=1,
                status="CHECKED",
                independent_replay="PASSED",
                proof=item,
            ),
        )
        with patch("gauntlet_host.advice.call", return_value=doc) as call:
            flags = ["--consistent-answer", "--kind", "PROOF", "--specialist-lean", str(lean)]
            self.assertEqual(json.loads(self.turn(*flags, reply="sorry"))["choice"], item)
            self.assertIn("--export-proof", call.call_args.args[1])
            self.assertIsNone(json.loads(self.turn(*flags, change=True))["choice"])

    def test_closed_loop_handoff(self):
        from gauntlet_host.diagnose.feedback import run_observed

        data = packet()
        data.update(
            feedback=dict(
                initial=digest("v0"),
                events=[],
                actions=dict(R="first", S="second"),
                features=[
                    dict(id="level", cost=1, values={k: i for i, k in enumerate("abcdefgh")})
                ],
            )
        )
        data["contrast_plan"]["probes"][1]["predictions"] = {
            k: "MET" if k in "abef" else "NOT_MET" for k in "abcdefgh"
        }
        self.write(data)
        ans = json.loads(self.turn("--consistent-answer", "--compact-advice"))
        self.assertEqual(ans["choice"]["test"]["at_least"], 4)
        current, r = run_observed(data, "v0", lambda c: (1, "v1"), steps=1)
        self.write(current)
        next_step = json.loads(
            self.turn("--consistent-answer", "--compact-advice", reply=json.dumps(ans["choice"]))
        )
        self.assertEqual(next_step["status"], "DISAGREEMENT")
        self.assertEqual(next_step["choice"]["id"], "R")
        self.assertEqual(next_step["choice"]["hypothesis_count"], 4)
        self.assertEqual(self.log["summary"]["spent_probe_units"], 1)
        self.assertEqual(self.log["summary"]["remaining"], 1)
        self.assertEqual(self.log["receipt"]["advice"]["contrast_plan"], r)

    def test_timeout_charged(self):
        with patch(
            "gauntlet_host.advice.call", side_effect=subprocess.TimeoutExpired("specialist", 165)
        ):
            result = json.loads(self.turn("--consistent-answer", "--selective"))
        self.assertIsNone(result["choice"])
        self.assertEqual(self.log["summary"]["cost"]["calls"], 1)
        self.assertEqual(result["status"], "TIMEOUT")
        with patch(
            "gauntlet_host.foundry.goals.subprocess.run",
            side_effect=subprocess.TimeoutExpired("lean", 150),
        ):
            result = invoke(
                {"statement": "True", "lemmas": []},
                "foundry",
                "prove",
                "--lean",
                str(self.path.with_name("lean.exe")),
                "--replay",
                "--chain",
            )
        self.assertEqual(result["evidence"]["state"], "UNKNOWN")
        self.assertEqual(result["evidence"]["cost"]["units"], 1)
        self.assertEqual(result["advice"]["status"], "TIMEOUT")
