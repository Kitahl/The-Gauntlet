"""Native Mind equality, fresh process gate, isolated synthetic artifacts only."""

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
from mind_runtime import (  # noqa: E402
    EXACT_EQUALITY_VERIFIER,
    ProofObligation,
    arithmetic_receipt,
    run_bound_equality,
)
from soul_runtime import add_obligation, start_task  # noqa: E402


class NativeMind(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="foil-mind-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.store = RuntimeStore(self.root)
        self.task = start_task(
            self.root, "bounded equalities", metadata={"exact_evidence_required": True}
        )

    def add(
        self,
        target,
        left,
        right,
        *,
        claim=None,
        verifier=EXACT_EQUALITY_VERIFIER,
        kind=ObligationKind.PROOF,
        raw=None,
    ):
        data = raw if raw is not None else json.dumps({"left": left, "right": right}).encode()
        (self.root / target).write_bytes(data)
        return add_obligation(
            self.root,
            self.task.task_id,
            kind,
            claim or f"({left}) == ({right})",
            metadata={
                "exact_evidence": {
                    "target": target,
                    "artifact_revision": hashlib.sha256(data).hexdigest(),
                    "verifier": verifier,
                    "check_epoch": "epoch-1",
                }
            },
        )

    def cli(self, tool, *args):
        p = subprocess.run(
            [sys.executable, "-B", str(SOURCE / "tools" / tool), "--root", str(self.root), *args],
            text=True,
            capture_output=True,
            timeout=20,
        )
        self.assertIn(p.returncode, (0, 2), p.stderr)
        return p, json.loads(p.stdout)

    def gate(self, command="gate"):
        p, data = self.cli("soul_runtime.py", command, self.task.task_id)
        self.assertEqual(p.returncode, 0 if data["verdict"] == "CLEARED" else 2)
        return data

    def run_native(self, obl):
        return run_bound_equality(
            self.root, task_id=self.task.task_id, obligation_id=obl.obligation_id
        )

    def mutate(self, obl, **changes):
        raw = self.store.read_task(self.task.task_id)
        row = next(r for r in raw["obligations"] if r["obligation_id"] == obl.obligation_id)
        row["metadata"]["exact_evidence"].update(changes)
        self.store.write_task(raw)

    def test_cli_new_scope_real_equality(self):
        p, task = self.cli("soul_runtime.py", "start", "--goal", "native CLI", "--exact-evidence")
        self.assertEqual(p.returncode, 0)
        data = b'{"left":"(1+2)/3","right":"1"}'
        (self.root / "equality.json").write_bytes(data)
        p, o = self.cli(
            "soul_runtime.py",
            "add",
            task["task_id"],
            "PROOF",
            "--claim",
            "((1+2)/3) == (1)",
            "--target",
            "equality.json",
            "--artifact-revision",
            hashlib.sha256(data).hexdigest(),
            "--verifier",
            EXACT_EQUALITY_VERIFIER,
            "--check-epoch",
            "1",
        )
        self.assertEqual(p.returncode, 0)
        p, r = self.cli("mind_runtime.py", task["task_id"], o["obligation_id"])
        self.assertEqual(p.returncode, 0)
        self.assertEqual(r["result"]["left_value"], "1")
        p, g = self.cli("soul_runtime.py", "gate", task["task_id"])
        self.assertEqual(g["verdict"], "CLEARED")
        p, g = self.cli("soul_runtime.py", "release", task["task_id"])
        self.assertEqual(g["verdict"], "CLEARED")

    def test_a_pass_b_remains_open(self):
        a = self.add("a.json", "2+3", "5")
        b = self.add("b.json", "2+4", "6")
        self.run_native(a)
        self.assertEqual(
            {r["obligation_id"]: r["verdict"] for r in self.gate()["obligations"]},
            {a.obligation_id: "CLEARED", b.obligation_id: "UNKNOWN"},
        )
        self.run_native(b)
        self.assertEqual(self.gate()["verdict"], "CLEARED")

    def test_wrong_claim_even_if_encoding_true(self):
        a = self.add("a.json", "2+3", "5", claim="(2+4) == (6)")
        r, result = self.run_native(a)
        self.assertEqual(result["unresolved"], ["claim-encoding-mismatch"])
        self.assertEqual(self.gate()["verdict"], "UNKNOWN")

    def test_exact_false_equality_is_issue(self):
        a = self.add("a.json", "1/3", "1/2")
        r, result = self.run_native(a)
        self.assertEqual(
            (r.verdict, result["left_value"], result["right_value"]), (Verdict.ISSUE, "1/3", "1/2")
        )
        self.assertEqual(self.gate()["verdict"], "ISSUE")

    def test_target_change(self):
        a = self.add("a.json", "2+3", "5")
        self.run_native(a)
        (self.root / "b.json").write_bytes((self.root / "a.json").read_bytes())
        self.mutate(a, target="b.json")
        self.assertEqual(self.gate()["verdict"], "UNKNOWN")

    def test_unregistered_revision_change(self):
        a = self.add("a.json", "2+3", "5")
        self.run_native(a)
        (self.root / "a.json").write_text("{}")
        self.assertEqual(self.gate()["verdict"], "UNKNOWN")

    def test_epoch_change(self):
        a = self.add("a.json", "2+3", "5")
        self.run_native(a)
        self.mutate(a, check_epoch="epoch-2")
        self.assertEqual(self.gate()["verdict"], "UNKNOWN")

    def test_missing_result(self):
        a = self.add("a.json", "2+3", "5")
        r, _ = self.run_native(a)
        (self.store.base / "mind" / f"{r.receipt_id}.json").unlink()
        self.assertEqual(self.gate()["verdict"], "UNKNOWN")

    def test_incomplete_attempt_supersedes_prior_pass(self):
        a = self.add("a.json", "2+3", "5")
        self.run_native(a)
        original = (self.root / "a.json").read_bytes()
        (self.root / "a.json").unlink()
        r, _ = self.run_native(a)
        self.assertEqual(r.verdict, Verdict.UNKNOWN)
        (self.root / "a.json").write_bytes(original)
        self.assertEqual(self.gate()["verdict"], "UNKNOWN")

    def test_bounded_inconclusive_not_issue(self):
        for i, (left, right) in enumerate(
            [("1/0", "0"), ("2**8", "256"), ("0.1", "1/10"), ("True", "1"), ("2+", "2")]
        ):
            with self.subTest(left=left):
                a = self.add(f"{i}.json", left, right)
                r, _ = self.run_native(a)
                self.assertEqual(r.verdict, Verdict.UNKNOWN)
        self.assertEqual(self.gate()["verdict"], "UNKNOWN")

    def test_duplicate_fields(self):
        a = self.add("a.json", "1", "1", raw=b'{"left":"1","left":"2","right":"1"}')
        r, _ = self.run_native(a)
        self.assertEqual(r.verdict, Verdict.UNKNOWN)

    def test_legacy_generic_arithmetic_cannot_clear(self):
        a = self.add("a.json", "2+3", "5")
        r = arithmetic_receipt(self.root, ProofObligation(a.obligation_id, a.claim, a.claim), "2+3")
        self.assertEqual(r.verdict, Verdict.CLEARED)
        self.assertEqual(self.gate()["verdict"], "UNKNOWN")

    def test_unsupported_owner_envelope_not_conclusive(self):
        for kind, module in (
            (ObligationKind.PROOF, "mind"),
            (ObligationKind.DISCOVERY, "space"),
            (ObligationKind.ENGINEERING, "power"),
        ):
            with self.subTest(module=module):
                a = self.add(f"{module}.json", "1", "1", verifier="unknown-check", kind=kind)
                task = self.store.read_task(self.task.task_id)
                row = task["obligations"][-1]
                scope = row["metadata"]["exact_evidence"]
                binding = exact_evidence_binding(task, row, module)
                for v in (Verdict.CLEARED, Verdict.ISSUE):
                    self.store.write_receipt(
                        Receipt(
                            new_id("rcpt"),
                            module,
                            a.obligation_id,
                            v,
                            "synthetic-unregistered",
                            digest(scope),
                            output_hash=digest("result"),
                            evidence=(
                                EvidenceRef(
                                    EvidenceClass.MEASURED,
                                    artifact=ArtifactRef(
                                        scope["target"], version=scope["artifact_revision"]
                                    ),
                                    claim=a.claim,
                                    verifier=scope["verifier"],
                                ),
                            ),
                            verifier=scope["verifier"],
                            task_id=self.task.task_id,
                            evidence_binding=binding,
                        )
                    )
                    self.assertEqual(self.gate()["verdict"], "UNKNOWN")

    def test_exact_empty_task_not_released(self):
        self.assertEqual(self.gate("release")["reason"], "no-load-bearing-exact-obligations")
        self.assertFalse(self.store.read_task(self.task.task_id)["released"])

    def test_result_recomputed_not_merely_hash_consistent(self):
        a = self.add("a.json", "1", "2")
        r, res = self.run_native(a)
        self.assertEqual(r.verdict, Verdict.ISSUE)
        res["verdict"] = "CLEARED"
        res["left_value"] = "2"
        new = replace(
            r, receipt_id=new_id("rcpt"), verdict=Verdict.CLEARED, output_hash=digest(res)
        )
        self.store.write_named_state("mind", new.receipt_id, res)
        self.store.write_receipt(new)
        self.assertEqual(self.gate()["verdict"], "UNKNOWN")

    def test_partial_cli_scope_rejected_without_obligation(self):
        p = subprocess.run(
            [
                sys.executable,
                "-B",
                str(SOURCE / "tools/soul_runtime.py"),
                "--root",
                str(self.root),
                "add",
                self.task.task_id,
                "PROOF",
                "--claim",
                "x",
                "--target",
                "x.json",
            ],
            capture_output=True,
            text=True,
            timeout=20,
        )
        self.assertEqual(p.returncode, 2)
        self.assertEqual(self.store.read_task(self.task.task_id)["obligations"], [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
