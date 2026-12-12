"""Offline qualification of the owning gate. Synthetic persisted Power owner fixtures.
Native subprocess execution is covered separately in test_foil_power_binding.py.

Run with python -B tests/test_foil_exact_gate.py. Every gate read uses a fresh
subprocess and every receipt is persisted in a temporary, isolated root.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

SOURCE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SOURCE / "tools"))
from egrt_store import RuntimeStore, new_id  # noqa: E402
from egrt_types import (  # noqa: E402
    ArtifactRef,
    EvidenceClass,
    EvidenceRef,
    ObligationKind,
    Receipt,
    Verdict,
    digest,
    exact_evidence_binding,
)
from soul_runtime import add_obligation, start_task  # noqa: E402


class ExactGate(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="foil-gate-test-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.store = RuntimeStore(self.root)
        self.task = start_task(
            self.root,
            "Verify two synthetic byte sequences",
            metadata={"exact_evidence_required": True},
        )
        self.a = self.new_obligation("alpha.txt", b"alpha\n")
        self.b = self.new_obligation("beta.txt", b"beta\n")

    def new_obligation(self, target, content):
        (self.root / target).write_bytes(content)
        return add_obligation(
            self.root,
            self.task.task_id,
            ObligationKind.ENGINEERING,
            f"Check content of {target}",
            metadata={
                "exact_evidence": {
                    "target": target,
                    "artifact_revision": hashlib.sha256(content).hexdigest(),
                    "verifier": "power_runtime:" + digest({"synthetic-plan": target}),
                    "check_epoch": "epoch-1",
                }
            },
        )

    def raw(self):
        return self.store.read_task(self.task.task_id)

    def row(self, obligation):
        return next(
            o for o in self.raw()["obligations"] if o["obligation_id"] == obligation.obligation_id
        )

    def mutate(self, obligation, **updates):
        task = self.raw()
        row = next(o for o in task["obligations"] if o["obligation_id"] == obligation.obligation_id)
        row["metadata"]["exact_evidence"].update(updates)
        self.store.write_task(task)

    def fixture_receipt(self, obligation, *, observed_target=None, verdict=None, **kwargs):
        # The synthetic owning verifier captures the request before reading bytes.
        task, row = self.raw(), self.row(obligation)
        scope = row["metadata"]["exact_evidence"]
        binding = exact_evidence_binding(task, row, "power")
        target = observed_target or scope["target"]
        actual_revision = hashlib.sha256((self.root / target).read_bytes()).hexdigest()
        matched = target == scope["target"] and actual_revision == scope["artifact_revision"]
        chosen = verdict if verdict is not None else (Verdict.CLEARED if matched else Verdict.ISSUE)
        # Synthetic persisted result records, not evidence that Power executed.
        result = {
            "task_id": task["task_id"],
            "obligation_id": row["obligation_id"],
            "evidence_binding": binding,
            "target": target,
            "revision_before": actual_revision,
            "revision_after": actual_revision,
            "verifier": scope["verifier"],
            "verdict": chosen.value,
            "unresolved": [],
            "check_manifest": [
                {
                    "check_id": "synthetic-check",
                    "kind": "synthetic",
                    "mandatory": True,
                    "expected_exit": 0,
                }
            ],
            "checks": [
                {
                    "check_id": "synthetic-check",
                    "kind": "synthetic",
                    "verdict": chosen.value,
                    "exit_code": 0 if chosen == Verdict.CLEARED else 1,
                    "expected_exit": 0,
                    "stdout_hash": digest("synthetic stdout"),
                    "stderr_hash": digest("synthetic stderr"),
                }
            ],
        }
        evidence = EvidenceRef(
            EvidenceClass.MEASURED,
            artifact=ArtifactRef(locator=target, version=actual_revision, sha256=actual_revision),
            claim=row["claim"],
            verifier=scope["verifier"],
        )
        r = Receipt(
            new_id("receipt"),
            "power",
            row["obligation_id"],
            chosen,
            "exact-verification-plan",
            scope["verifier"].split(":", 1)[1],
            output_hash=digest(result),
            evidence=(evidence,),
            verifier=scope["verifier"],
            task_id=task["task_id"],
            evidence_binding=binding,
        )
        self.store.write_named_state("power", r.receipt_id, result)
        return replace(r, **kwargs)

    def write(self, obligation, **kwargs):
        r = self.fixture_receipt(obligation, **kwargs)
        self.store.write_receipt(r)
        return r

    def gate(self, cmd="gate"):
        p = subprocess.run(
            [
                sys.executable,
                "-B",
                str(SOURCE / "tools/soul_runtime.py"),
                "--root",
                str(self.root),
                cmd,
                self.task.task_id,
            ],
            text=True,
            capture_output=True,
            timeout=15,
        )
        self.assertIn(p.returncode, (0, 2), p.stderr)
        record = json.loads(p.stdout)
        self.assertEqual(p.returncode, 0 if record["verdict"] == "CLEARED" else 2)
        return record

    def states(self):
        return {o["obligation_id"]: o["verdict"] for o in self.gate().get("obligations", [])}

    def assert_state(self, a, b):
        self.assertEqual(self.states(), {self.a.obligation_id: a, self.b.obligation_id: b})

    def test_missing_results(self):
        self.assert_state("UNKNOWN", "UNKNOWN")

    def test_a_pass_b_open(self):
        self.write(self.a)
        self.assert_state("CLEARED", "UNKNOWN")
        self.assertEqual(self.gate("release")["verdict"], "UNKNOWN")
        self.assertTrue(self.raw()["active"])

    def test_wrong_target_cannot_borrow(self):
        self.write(self.a)
        self.mutate(self.a, target="beta.txt")
        self.assert_state("UNKNOWN", "UNKNOWN")

    def test_wrong_target_result_even_if_receipt_scope_claimed(self):
        self.write(self.a, observed_target="beta.txt", verdict=Verdict.CLEARED)
        self.assert_state("UNKNOWN", "UNKNOWN")

    def test_wrong_revision(self):
        self.write(self.a)
        (self.root / "alpha.txt").write_bytes(b"revised alpha")
        self.mutate(self.a, artifact_revision=hashlib.sha256(b"revised alpha").hexdigest())
        self.assert_state("UNKNOWN", "UNKNOWN")
        self.write(self.a)
        self.assert_state("CLEARED", "UNKNOWN")

    def test_stale_result_is_not_pass_or_failure(self):
        old = self.fixture_receipt(self.a)
        self.mutate(self.a, check_epoch="epoch-2")
        for v in (Verdict.CLEARED, Verdict.ISSUE):
            self.store.write_receipt(replace(old, receipt_id=new_id("receipt"), verdict=v))
            self.assert_state("UNKNOWN", "UNKNOWN")

    def test_wrong_verifier(self):
        self.write(self.a, verifier="unrelated-verifier")
        self.assert_state("UNKNOWN", "UNKNOWN")

    def test_wrong_task(self):
        self.write(self.a, task_id="foreign-task")
        self.assert_state("UNKNOWN", "UNKNOWN")

    def test_wrong_obligation(self):
        r = self.fixture_receipt(self.a)
        self.store.write_receipt(replace(r, obligation_id=self.b.obligation_id))
        self.assert_state("UNKNOWN", "UNKNOWN")

    def test_wrong_module_foil(self):
        self.write(self.a, module="foil")
        self.assert_state("UNKNOWN", "UNKNOWN")

    def test_no_result_neither_pass_nor_issue(self):
        for v in (Verdict.CLEARED, Verdict.ISSUE):
            self.write(self.a, verdict=v, output_hash=None, evidence=())
            self.assert_state("UNKNOWN", "UNKNOWN")

    def test_timeout_supersedes_pass(self):
        self.write(self.a)
        self.write(
            self.a, verdict=Verdict.UNKNOWN, output_hash=None, evidence=(), unresolved=("timeout",)
        )
        self.assert_state("UNKNOWN", "UNKNOWN")

    def test_unavailable_supersedes_pass(self):
        self.write(self.a)
        self.write(
            self.a,
            verdict=Verdict.UNAVAILABLE,
            output_hash=None,
            evidence=(),
            unresolved=("tool unavailable",),
        )
        self.assert_state("UNAVAILABLE", "UNKNOWN")

    def test_incomplete_result_not_conclusive(self):
        for v in (Verdict.CLEARED, Verdict.ISSUE):
            self.write(self.a, verdict=v, unresolved=("timeout",))
            self.assert_state("UNKNOWN", "UNKNOWN")

    def test_valid_exact_receipts_accepted(self):
        self.write(self.a)
        self.write(self.b)
        self.assert_state("CLEARED", "CLEARED")
        self.assertEqual(self.gate("release")["verdict"], "CLEARED")
        self.assertTrue(self.raw()["released"])

    def test_duplicate_obligation_ids_rejected(self):
        self.write(self.a)
        self.write(self.b)
        raw = self.raw()
        raw["obligations"].append(raw["obligations"][0])
        self.store.write_task(raw)
        self.assertEqual(self.gate()["reason"], "duplicate-obligation-id")
        self.assertEqual(self.gate("release")["verdict"], "UNKNOWN")

    def test_duplicate_receipt_id_rejected(self):
        r = self.write(self.a)
        with self.assertRaises(ValueError):
            self.store.write_receipt(replace(r, verdict=Verdict.ISSUE))
        self.assert_state("CLEARED", "UNKNOWN")

    def test_exact_receipt_requires_task_id(self):
        with self.assertRaises(ValueError):
            self.write(self.a, task_id=None)

    def test_legacy_migration_does_not_backfill(self):
        r = self.fixture_receipt(self.a)
        # Old owner record is deliberately unbound. Keep its original contents.
        self.store.write_receipt(replace(r, evidence_binding=None))
        record_path = self.store.receipts / (r.receipt_id + ".json")
        before = record_path.read_bytes()
        self.assert_state("UNKNOWN", "UNKNOWN")
        self.assertEqual(before, record_path.read_bytes())
        self.write(self.a)
        self.assert_state("CLEARED", "UNKNOWN")
        self.assertEqual(before, record_path.read_bytes())

    def test_legacy_compatibility_and_explicit_migration(self):
        raw = self.raw()
        raw["metadata"] = {}
        raw["obligations"][0]["metadata"] = {}
        self.store.write_task(raw)
        r = Receipt(
            new_id("receipt"),
            "power",
            self.a.obligation_id,
            Verdict.CLEARED,
            "legacy-fixture",
            digest("old result"),
            task_id=self.task.task_id,
        )
        self.store.write_receipt(r)
        self.assert_state("CLEARED", "UNKNOWN")
        raw = self.raw()
        raw["metadata"]["exact_evidence_required"] = True
        self.store.write_task(raw)
        self.assert_state("UNKNOWN", "UNKNOWN")

    def test_ambiguous_legacy_task_lookup_is_not_guessed(self):
        raw = self.raw()
        raw["task_id"] = "other-task"
        self.store.write_task(raw)
        self.assertIsNone(self.store.task_for_obligation(self.a.obligation_id))

    def test_foil_cannot_own_exact_gate(self):
        raw = self.raw()
        raw["obligations"][0]["required_module"] = "foil"
        self.store.write_task(raw)
        self.write(self.a, module="foil")
        self.assert_state("UNKNOWN", "UNKNOWN")


if __name__ == "__main__":
    unittest.main(verbosity=2)
