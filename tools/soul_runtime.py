"""Typed Crown/Soul runtime: obligations, routing and release gate."""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path

from egrt_store import RuntimeStore, new_id, utcnow
from egrt_types import (
    EXACT_REQUIREMENT_KEY,
    Obligation,
    ObligationKind,
    RuntimeEvent,
    TaskState,
    Verdict,
    digest,
    exact_evidence_binding,
    text_digest,
)
from private_io import write_private_text

MODULE_FOR_KIND = {
    ObligationKind.PROOF: "mind",
    ObligationKind.DISCOVERY: "space",
    ObligationKind.SYNTHESIS: "reality",
    ObligationKind.ENGINEERING: "power",
    ObligationKind.EVALUATION: "time",
    ObligationKind.ASSURANCE: "gauntlet",
    ObligationKind.PREFLIGHT: "meditate",
    ObligationKind.REVIEW: "council",
    ObligationKind.ADAPTATION: "foil",
    ObligationKind.ADVERSARY: "blackgem",
}


# Release severity, worst first. UNAVAILABLE must outrank CLEARED: a module that
# could not run has not cleared anything.
_SEVERITY = {
    Verdict.CLEARED: 0,
    Verdict.UNKNOWN: 1,
    Verdict.UNAVAILABLE: 2,
    Verdict.ISSUE: 3,
}


def _worse(left: Verdict, right: Verdict) -> Verdict:
    return right if _SEVERITY[right] > _SEVERITY[left] else left


def _module_for(obligation: dict) -> str | None:
    try:
        return MODULE_FOR_KIND[ObligationKind(obligation["kind"])]
    except (KeyError, ValueError):
        return None


def start_task(root: Path, goal: str, *, metadata: dict | None = None) -> TaskState:
    store = RuntimeStore(root)
    task = TaskState(task_id=new_id("task"), goal_hash=text_digest(goal), metadata=metadata or {})
    store.write_task(task)
    write_private_text(store.base / "active_task", task.task_id + "\n")
    store.append_event(RuntimeEvent(
        event_id=new_id("evt"), event_type="task.started", component="soul",
        task_id=task.task_id, payload_hash=digest({"goal_hash": task.goal_hash}),
        timestamp=utcnow(), metadata={"active": True},
    ))
    # A task gets its own registered-authority baseline so refresh monitoring is
    # meaningful even when SessionStart happened before the typed task began.
    try:
        from gauntlet_monitor import snapshot as authority_snapshot
        authority_snapshot(root, task_id=task.task_id)
    except Exception:
        # Failure to snapshot cannot be silently converted into CLEARED later:
        # gauntlet.refresh will return UNKNOWN when no authority.snapshot exists.
        pass
    return task


def add_obligation(root: Path, task_id: str, kind: ObligationKind, claim: str, *, load_bearing: bool = True, metadata: dict | None = None) -> Obligation:
    store = RuntimeStore(root)
    obligation = Obligation(
        obligation_id=new_id("obl"),
        kind=kind,
        claim=claim,
        load_bearing=load_bearing,
        required_module=MODULE_FOR_KIND[kind],
        metadata=metadata or {},
    )
    # Read-modify-write under an advisory lock: concurrent hook processes otherwise
    # each append to a stale copy and all but the last obligation is lost.
    with store.lock(f"task-{task_id}"):
        raw = store.read_task(task_id)
        if raw is None:
            raise KeyError(f"unknown task {task_id}")
        raw.setdefault("obligations", []).append(json.loads(json.dumps(obligation, default=lambda o: getattr(o, "value", o.__dict__))))
        store.write_task(raw)
    store.append_event(RuntimeEvent(
        event_id=new_id("evt"), event_type="obligation.created", component="soul",
        task_id=task_id, payload_hash=digest(obligation), timestamp=utcnow(),
        metadata={"obligation_id": obligation.obligation_id, "kind": kind.value, "required_module": obligation.required_module, "load_bearing": load_bearing},
    ))
    return obligation


def _exact_required(task: dict, obligation: dict) -> bool:
    # Legacy unscoped tasks retain their existing semantics until the owner
    # explicitly migrates them. Malformed opt-in metadata cannot fall back.
    task_meta, obl_meta = task.get("metadata", {}), obligation.get("metadata", {})
    if not isinstance(task_meta, dict) or not isinstance(obl_meta, dict):
        return True
    return (
        task_meta.get("exact_evidence_required", False) is not False
        or EXACT_REQUIREMENT_KEY in obl_meta
    )


def _exact_result_reason(
    store: RuntimeStore, task: dict, obligation: dict, module: str, receipt: dict
) -> str | None:
    try:
        binding = exact_evidence_binding(task, obligation, module)
    except ValueError:
        return "exact-requirement-missing-or-invalid"
    if receipt.get("evidence_binding") != binding:
        return "missing-or-stale-exact-binding"
    scope = obligation["metadata"][EXACT_REQUIREMENT_KEY]
    if receipt.get("verifier") != scope["verifier"]:
        return "wrong-verifier"
    # An inconclusive result may remain UNKNOWN/UNAVAILABLE without an artifact.
    # Only conclusive results must carry a completed, matching native result.
    if receipt.get("verdict") in (Verdict.CLEARED.value, Verdict.ISSUE.value):
        if (
            not isinstance(receipt.get("output_hash"), str)
            or not re.fullmatch(r"[0-9a-f]{64}", receipt["output_hash"])
            or receipt.get("unresolved") != []
        ):
            return "missing-or-incomplete-native-result"
        evidence = receipt.get("evidence")
        if not isinstance(evidence, list) or not any(
            isinstance(row, dict)
            and row.get("verifier") == scope["verifier"]
            and row.get("claim") == obligation["claim"]
            and isinstance(row.get("artifact"), dict)
            and row["artifact"].get("locator") == scope["target"]
            and row["artifact"].get("version") == scope["artifact_revision"]
            for row in evidence
        ):
            return "native-evidence-scope-mismatch"
        # Only native validators explicitly implemented at the owning boundary
        # can make a conclusive exact-evidence decision. A matching envelope is
        # necessary but not sufficient. Other families remain open.
        if module == "mind" and scope["verifier"] == "mind:exact-arithmetic-equality.v1":
            try:
                from mind_runtime import validate_bound_equality

                return validate_bound_equality(store, task, obligation, receipt)
            except (ImportError, OSError, ValueError, TypeError, KeyError, ArithmeticError):
                return "native-verifier-or-result-unavailable"
        if module == "power" and re.fullmatch(r"power_runtime:[0-9a-f]{64}", scope["verifier"]):
            try:
                result = store.read_named_state("power", receipt["receipt_id"])
                expected = {
                    "task_id": task["task_id"],
                    "obligation_id": obligation["obligation_id"],
                    "evidence_binding": binding,
                    "target": scope["target"],
                    "revision_before": scope["artifact_revision"],
                    "revision_after": scope["artifact_revision"],
                    "verifier": scope["verifier"],
                    "verdict": receipt["verdict"],
                    "unresolved": [],
                }
                if (
                    not isinstance(result, dict)
                    or digest(result) != receipt["output_hash"]
                    or any(result.get(k) != v for k, v in expected.items())
                ):
                    return "native-result-missing-or-mismatched"
                path = store.root / scope["target"]
                if (
                    Path(scope["target"]).is_absolute()
                    or not path.resolve().is_relative_to(store.root)
                    or not path.is_file()
                ):
                    return "native-target-unavailable"
                if hashlib.sha256(path.read_bytes()).hexdigest() != scope["artifact_revision"]:
                    return "native-target-revision-changed"
                if (
                    receipt.get("action") != "exact-verification-plan"
                    or receipt.get("input_hash") != scope["verifier"].split(":", 1)[1]
                ):
                    return "native-plan-identity-mismatch"
                from power_runtime import validate_bound_plan_checks

                return validate_bound_plan_checks(result)
            except (ImportError, OSError, ValueError, TypeError, KeyError):
                return "native-result-or-target-unavailable"
        return "native-exact-verifier-not-registered"
    return None


def release_gate(root: Path, task_id: str) -> tuple[Verdict, dict]:
    store = RuntimeStore(root)
    task = store.read_task(task_id)
    if task is None:
        return Verdict.UNKNOWN, {"reason": "task-not-found"}
    obligations = task.get("obligations", [])
    if task.get("task_id") != task_id or not isinstance(obligations, list):
        return Verdict.UNKNOWN, {"task_id": task_id, "reason": "invalid-task-identity"}
    ids = [row.get("obligation_id") for row in obligations if isinstance(row, dict)]
    if len(ids) != len(obligations) or any(not isinstance(i, str) or not i.strip() for i in ids):
        return Verdict.UNKNOWN, {"task_id": task_id, "reason": "invalid-obligation-id"}
    if len(ids) != len(set(ids)):
        return Verdict.UNKNOWN, {"task_id": task_id, "reason": "duplicate-obligation-id"}
    details = []
    overall = Verdict.CLEARED
    for obligation in obligations:
        if not obligation.get("load_bearing", True):
            continue
        receipts = store.receipts_for(obligation["obligation_id"])
        # An obligation with no explicit required_module still has one implied by its
        # kind; falling back to "accept any module" would let an unrelated module
        # clear it.
        expected = obligation.get("required_module") or _module_for(obligation)
        exact = _exact_required(task, obligation)
        if (
            not expected
            or (exact and expected != _module_for(obligation))
            or (
                expected == "foil"
                and (exact or obligation.get("kind") != ObligationKind.ADAPTATION.value)
            )
        ):
            details.append(
                {
                    "obligation_id": obligation["obligation_id"],
                    "verdict": Verdict.UNKNOWN.value,
                    "reason": "native-owner-required",
                }
            )
            overall = _worse(overall, Verdict.UNKNOWN)
            continue
        receipts = [
            r for r in receipts if r.get("module") == expected and r.get("task_id") == task_id
        ]
        if not receipts:
            details.append(
                {
                    "obligation_id": obligation["obligation_id"],
                    "verdict": Verdict.UNKNOWN.value,
                    "reason": "missing-receipt",
                }
            )
            overall = _worse(overall, Verdict.UNKNOWN)
            continue
        # Each module owns the aggregate current state of its obligation. Historical
        # receipts remain auditable, but the most recently stored valid receipt is
        # authoritative for release; an old green result cannot mask a newer issue.
        current = receipts[-1]
        reason = _exact_result_reason(store, task, obligation, expected, current) if exact else None
        if reason:
            details.append(
                {
                    "obligation_id": obligation["obligation_id"],
                    "verdict": Verdict.UNKNOWN.value,
                    "receipt_id": current.get("receipt_id"),
                    "reason": reason,
                }
            )
            overall = _worse(overall, Verdict.UNKNOWN)
            continue
        try:
            verdict = Verdict(current.get("verdict", Verdict.UNKNOWN.value))
        except ValueError:
            verdict = Verdict.UNKNOWN
        details.append(
            {
                "obligation_id": obligation["obligation_id"],
                "verdict": verdict.value,
                "receipt_id": current.get("receipt_id"),
                "historical_receipt_ids": [r.get("receipt_id") for r in receipts[:-1]],
            }
        )
        overall = _worse(overall, verdict)
    if not details and _exact_required(task, {}):
        return Verdict.UNKNOWN, {
            "task_id": task_id,
            "obligations": [],
            "reason": "no-load-bearing-exact-obligations",
        }
    return overall, {"task_id": task_id, "obligations": details}


def release_task(root: Path, task_id: str) -> tuple[Verdict, dict]:
    verdict, detail = release_gate(root, task_id)
    if verdict != Verdict.CLEARED:
        return verdict, detail
    store = RuntimeStore(root)
    task = store.read_task(task_id)
    if task is None:
        return Verdict.UNKNOWN, {"reason": "task-not-found", "task_id": task_id}
    task["active"] = False
    task["released"] = True
    store.write_task(task)
    active = store.base / "active_task"
    if active.exists() and active.read_text(encoding="utf-8").strip() == task_id:
        active.unlink()
    store.append_event(
        RuntimeEvent(
            event_id=new_id("evt"),
            event_type="release.completed",
            component="soul",
            task_id=task_id,
            payload_hash=digest(detail),
            timestamp=utcnow(),
            metadata={"verdict": verdict.value},
        )
    )
    return verdict, detail


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--root", default=".")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("start")
    s.add_argument("--goal", required=True)
    s.add_argument("--exact-evidence", action="store_true")
    a = sub.add_parser("add")
    a.add_argument("task_id")
    a.add_argument("kind", choices=[k.value for k in ObligationKind])
    a.add_argument("--claim", required=True)
    a.add_argument("--target")
    a.add_argument("--artifact-revision")
    a.add_argument("--verifier")
    a.add_argument("--check-epoch")
    g = sub.add_parser("gate")
    g.add_argument("task_id")
    r = sub.add_parser("release")
    r.add_argument("task_id")
    args = p.parse_args(argv)
    root = Path(args.root).resolve()
    if args.cmd == "start":
        task = start_task(
            root,
            args.goal,
            metadata={"exact_evidence_required": True} if args.exact_evidence else None,
        )
        print(json.dumps({"task_id": task.task_id, "goal_hash": task.goal_hash}, indent=2))
        return 0
    if args.cmd == "add":
        values = {
            "target": args.target,
            "artifact_revision": args.artifact_revision,
            "verifier": args.verifier,
            "check_epoch": args.check_epoch,
        }
        if any(v is not None for v in values.values()) and not all(
            isinstance(v, str) and v.strip() for v in values.values()
        ):
            p.error("all four exact scope fields are required together")
        metadata = (
            {EXACT_REQUIREMENT_KEY: values} if all(v is not None for v in values.values()) else None
        )
        obligation = add_obligation(
            root, args.task_id, ObligationKind(args.kind), args.claim, metadata=metadata
        )
        print(
            json.dumps(
                {"obligation_id": obligation.obligation_id, "module": obligation.required_module},
                indent=2,
            )
        )
        return 0
    if args.cmd == "release":
        verdict, detail = release_task(root, args.task_id)
    else:
        verdict, detail = release_gate(root, args.task_id)
    print(json.dumps({"verdict": verdict.value, **detail}, indent=2))
    return 0 if verdict == Verdict.CLEARED else 2


if __name__ == "__main__":
    raise SystemExit(main())
