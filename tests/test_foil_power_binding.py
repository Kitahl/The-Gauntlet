"""Execute the real Power verifier against a synthetic local file and fresh Soul gate."""

import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

SOURCE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SOURCE / "tools"))
from egrt_store import RuntimeStore, new_id  # noqa: E402
from egrt_types import ObligationKind, Verdict, digest  # noqa: E402
from power_runtime import (  # noqa: E402
    VerificationCheck,
    VerificationPlan,
    run_bound_plan,
    run_plan,
)
from soul_runtime import add_obligation, start_task  # noqa: E402


class NativePower(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="foil-power-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.store = RuntimeStore(self.root)
        self.task = start_task(
            self.root, "synthetic verification", metadata={"exact_evidence_required": True}
        )
        self.artifact = self.root / "test_alpha.py"
        self.artifact.write_text(
            "import unittest\nclass TestAlpha(unittest.TestCase):\n    def test_number(self):\n        self.assertEqual(2+3, 5)\n"
        )
        self.obligation = add_obligation(
            self.root, self.task.task_id, ObligationKind.ENGINEERING, "named unit test passes"
        )
        self.plan = VerificationPlan(
            "plan-alpha",
            self.obligation.obligation_id,
            "test_alpha.py",
            self.obligation.claim,
            (),
            (
                VerificationCheck(
                    "exact-test",
                    "python-unittest",
                    (sys.executable, "-m", "unittest", "test_alpha.py"),
                ),
            ),
        )
        self.register(self.plan)

    def register(self, plan):
        raw = self.store.read_task(self.task.task_id)
        raw["obligations"][0]["metadata"]["exact_evidence"] = {
            "target": plan.system_boundary,
            "artifact_revision": hashlib.sha256(self.artifact.read_bytes()).hexdigest(),
            "verifier": "power_runtime:" + digest(plan),
            "check_epoch": "run-1",
        }
        self.store.write_task(raw)

    def gate(self):
        p = subprocess.run(
            [
                sys.executable,
                "-B",
                str(SOURCE / "tools/soul_runtime.py"),
                "--root",
                str(self.root),
                "gate",
                self.task.task_id,
            ],
            text=True,
            capture_output=True,
            timeout=10,
        )
        return json.loads(p.stdout)["verdict"]

    def test_native_success(self):
        r, result = run_bound_plan(self.root, self.plan, task_id=self.task.task_id)
        self.assertEqual(result["checks"][0]["exit_code"], 0)
        self.assertEqual(r.verdict, Verdict.CLEARED)
        self.assertEqual(self.gate(), "CLEARED")
        self.assertEqual(digest(self.store.read_named_state("power", r.receipt_id)), r.output_hash)

    def test_empty_or_all_skipped_suite_does_not_clear(self):
        for expected_exit, source in (
            (5, "import unittest\n"),
            (
                0,
                "import unittest\nclass TestAlpha(unittest.TestCase):\n"
                "    @unittest.skip('fixture')\n    def test_skipped(self): pass\n",
            ),
        ):
            with self.subTest(source=source):
                self.artifact.write_text(source)
                self.register(self.plan)
                receipt, result = run_bound_plan(self.root, self.plan, task_id=self.task.task_id)
                self.assertEqual(result["checks"][0]["exit_code"], expected_exit)
                self.assertEqual(result["checks"][0]["executed_test_count"], 0)
                self.assertEqual(receipt.verdict, Verdict.UNKNOWN)
                self.assertEqual(self.gate(), "UNKNOWN")

    def test_legacy_native_result_cannot_clear_exact(self):
        r, _ = run_plan(self.root, self.plan)
        self.assertEqual(r.verdict, Verdict.CLEARED)
        self.assertEqual(self.gate(), "UNKNOWN")

    def test_revision_changes(self):
        run_bound_plan(self.root, self.plan, task_id=self.task.task_id)
        self.artifact.write_text("# changed revision\n")
        self.register(self.plan)
        self.assertEqual(self.gate(), "UNKNOWN")

    def test_unregistered_file_mutation_blocks_release(self):
        run_bound_plan(self.root, self.plan, task_id=self.task.task_id)
        self.artifact.write_text("# changed without metadata update\n")
        self.assertEqual(self.gate(), "UNKNOWN")

    def test_native_result_record_missing(self):
        r, _ = run_bound_plan(self.root, self.plan, task_id=self.task.task_id)
        (self.store.base / "power" / f"{r.receipt_id}.json").unlink()
        self.assertEqual(self.gate(), "UNKNOWN")

    def test_native_result_record_changed(self):
        r, result = run_bound_plan(self.root, self.plan, task_id=self.task.task_id)
        result["checks"] = []
        self.store.write_named_state("power", r.receipt_id, result)
        self.assertEqual(self.gate(), "UNKNOWN")

    def test_native_issue_is_named_check_failure(self):
        self.artifact.write_text(
            "import unittest\nclass TestAlpha(unittest.TestCase):\n    def test_number(self): self.assertEqual(2+3, 6)\n"
        )
        self.register(self.plan)
        r, result = run_bound_plan(self.root, self.plan, task_id=self.task.task_id)
        self.assertEqual(r.verdict, Verdict.ISSUE)
        self.assertEqual(self.gate(), "ISSUE")

    def test_different_plan_not_executed(self):
        with patch("power_runtime.run_check") as check:
            with self.assertRaises(ValueError):
                run_bound_plan(
                    self.root,
                    replace(self.plan, system_boundary="other.py"),
                    task_id=self.task.task_id,
                )
            check.assert_not_called()

    def test_native_missing_verifier(self):
        plan = replace(
            self.plan, checks=(VerificationCheck("missing", "unknown-verifier", ("missing",)),)
        )
        self.register(plan)
        r, _ = run_bound_plan(self.root, plan, task_id=self.task.task_id)
        self.assertEqual(r.verdict, Verdict.UNAVAILABLE)
        self.assertEqual(self.gate(), "UNAVAILABLE")

    def test_native_timeout(self):
        self.artifact.write_text(
            "import time, unittest\nclass TestAlpha(unittest.TestCase):\n    def test_wait(self): time.sleep(2)\n"
        )
        plan = replace(self.plan, checks=(replace(self.plan.checks[0], timeout_seconds=1),))
        self.register(plan)
        r, result = run_bound_plan(self.root, plan, task_id=self.task.task_id)
        self.assertEqual(result["checks"][0]["reason"], "timeout")
        self.assertEqual(r.verdict, Verdict.UNKNOWN)
        self.assertEqual(self.gate(), "UNKNOWN")

    def test_duplicate_plan_ids_before_execution(self):
        plan = replace(self.plan, checks=self.plan.checks * 2)
        self.register(plan)
        with patch("power_runtime.run_check") as check:
            with self.assertRaises(ValueError):
                run_bound_plan(self.root, plan, task_id=self.task.task_id)
            check.assert_not_called()

    def test_hash_consistent_but_empty_native_check_results(self):
        r, result = run_bound_plan(self.root, self.plan, task_id=self.task.task_id)
        result["checks"] = []
        updated = replace(r, receipt_id=new_id("rcpt"), output_hash=digest(result))
        self.store.write_named_state("power", updated.receipt_id, result)
        self.store.write_receipt(updated)
        self.assertEqual(self.gate(), "UNKNOWN")

    def test_hash_consistent_but_contradictory_check_exit(self):
        r, result = run_bound_plan(self.root, self.plan, task_id=self.task.task_id)
        result["checks"][0]["exit_code"] = 1
        updated = replace(r, receipt_id=new_id("rcpt"), output_hash=digest(result))
        self.store.write_named_state("power", updated.receipt_id, result)
        self.store.write_receipt(updated)
        self.assertEqual(self.gate(), "UNKNOWN")

    def test_hash_consistent_but_duplicate_check_results(self):
        r, result = run_bound_plan(self.root, self.plan, task_id=self.task.task_id)
        result["checks"] *= 2
        updated = replace(r, receipt_id=new_id("rcpt"), output_hash=digest(result))
        self.store.write_named_state("power", updated.receipt_id, result)
        self.store.write_receipt(updated)
        self.assertEqual(self.gate(), "UNKNOWN")

    def test_stale_artifact_before_check(self):
        self.artifact.write_text("# stale artifact\n")
        with patch("power_runtime.run_check") as check:
            r, _ = run_bound_plan(self.root, self.plan, task_id=self.task.task_id)
            check.assert_not_called()
        self.assertEqual(r.verdict, Verdict.UNKNOWN)
        self.assertEqual(self.gate(), "UNKNOWN")


if __name__ == "__main__":
    unittest.main(verbosity=2)
