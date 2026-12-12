"""Bounded fault-domain discrimination and harness-repair review.

The module separates four competing failure domains and crosswalks observed
failures to an external challenger taxonomy.  It is deliberately diagnostic:
no diagnosis promotes a patch, and a harness patch may become only a
REVIEWABLE_CANDIDATE after frozen replay, unseen validation, rollback, and an
independent verifier all pass.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from enum import Enum
from pathlib import PurePosixPath
from typing import Any, Mapping, Sequence

SCHEMA_VERSION = "mastermind/fault-discrimination/1"
AUTHORITY = "PRE_REVIEW_ONLY"
TAXONOMY_AUTHORITY = "CHALLENGER_DIAGNOSTIC_ONLY"
_HEX64 = re.compile(r"^[0-9a-f]{64}$")


class RunStatus(str, Enum):
    PASS = "PASS"
    FAIL = "FAIL"
    ERROR = "ERROR"
    TIMEOUT = "TIMEOUT"
    NOT_MEASURED = "NOT_MEASURED"


class FaultDomain(str, Enum):
    ARTIFACT_DEFECT = "ARTIFACT_DEFECT"
    HARNESS_DEFECT = "HARNESS_DEFECT"
    TOOLING_DEFECT = "TOOLING_DEFECT"
    MODEL_OR_STRATEGY_DEFECT = "MODEL_OR_STRATEGY_DEFECT"
    UNKNOWN_BLOCKED = "UNKNOWN_BLOCKED"


class FailureStage(str, Enum):
    WRONG_APPROACH = "WRONG_APPROACH"
    WEAK_EVIDENCE = "WEAK_EVIDENCE"
    EXECUTION_FAILURE = "EXECUTION_FAILURE"
    ANALYSIS_FAILURE = "ANALYSIS_FAILURE"
    VERIFICATION_FAILURE = "VERIFICATION_FAILURE"
    WRITING_COMMUNICATION_FAILURE = "WRITING_COMMUNICATION_FAILURE"
    METACOGNITIVE_FAILURE = "METACOGNITIVE_FAILURE"


def canonical_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def canonical_sha256(value: Any) -> str:
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def _require_sha(value: str, label: str) -> None:
    if not _HEX64.fullmatch(str(value or "")):
        raise ValueError(f"{label} must be a lowercase 64-character SHA-256 digest")


def _path(path: str) -> str:
    text = str(path or "").replace("\\", "/").strip()
    if not text or text.startswith("/") or re.match(r"^[A-Za-z]:", text):
        raise ValueError("changed path must be project-relative")
    value = str(PurePosixPath(text))
    if any(part in {"", ".", ".."} for part in PurePosixPath(value).parts):
        raise ValueError("path traversal is not allowed")
    return value


def _allowed(path: str, allowed_paths: Sequence[str]) -> bool:
    for candidate in allowed_paths:
        root = _path(str(candidate).rstrip("/"))
        if path == root or path.startswith(root + "/"):
            return True
    return False


@dataclass(frozen=True)
class FactorialTrial:
    artifact_variant: str
    harness_variant: str
    status: RunStatus
    artifact_sha256: str
    harness_sha256: str
    command_set_sha256: str
    environment_sha256: str
    budget_units: float
    result_sha256: str
    attempt_id: str

    @property
    def cell(self) -> str:
        return f"{self.artifact_variant.upper()}_ARTIFACT__{self.harness_variant.upper()}_HARNESS"


@dataclass(frozen=True)
class DomainProbe:
    domain: FaultDomain
    baseline_status: RunStatus
    candidate_status: RunStatus
    frozen_artifact_sha256: str
    frozen_harness_sha256: str
    command_set_sha256: str
    environment_sha256: str
    budget_units: float
    receipt_sha256: str
    executor_id: str
    verifier_id: str


def _trial(raw: Mapping[str, Any]) -> FactorialTrial:
    row = FactorialTrial(
        artifact_variant=str(raw.get("artifact_variant", "")).upper(),
        harness_variant=str(raw.get("harness_variant", "")).upper(),
        status=RunStatus(str(raw.get("status", "NOT_MEASURED")).upper()),
        artifact_sha256=str(raw.get("artifact_sha256", "")),
        harness_sha256=str(raw.get("harness_sha256", "")),
        command_set_sha256=str(raw.get("command_set_sha256", "")),
        environment_sha256=str(raw.get("environment_sha256", "")),
        budget_units=float(raw.get("budget_units", 0.0)),
        result_sha256=str(raw.get("result_sha256", "")),
        attempt_id=str(raw.get("attempt_id", "")),
    )
    if row.artifact_variant not in {"BASELINE", "CANDIDATE"} or row.harness_variant not in {
        "BASELINE",
        "CANDIDATE",
    }:
        raise ValueError("factorial trial variants must be BASELINE or CANDIDATE")
    if not row.attempt_id:
        raise ValueError("factorial trial attempt_id is required")
    if row.budget_units <= 0:
        raise ValueError("factorial trial budget_units must be positive")
    for label, digest in (
        ("artifact_sha256", row.artifact_sha256),
        ("harness_sha256", row.harness_sha256),
        ("command_set_sha256", row.command_set_sha256),
        ("environment_sha256", row.environment_sha256),
        ("result_sha256", row.result_sha256),
    ):
        _require_sha(digest, label)
    return row


def _probe(raw: Mapping[str, Any]) -> DomainProbe:
    row = DomainProbe(
        domain=FaultDomain(str(raw.get("domain", "UNKNOWN_BLOCKED"))),
        baseline_status=RunStatus(str(raw.get("baseline_status", "NOT_MEASURED")).upper()),
        candidate_status=RunStatus(str(raw.get("candidate_status", "NOT_MEASURED")).upper()),
        frozen_artifact_sha256=str(raw.get("frozen_artifact_sha256", "")),
        frozen_harness_sha256=str(raw.get("frozen_harness_sha256", "")),
        command_set_sha256=str(raw.get("command_set_sha256", "")),
        environment_sha256=str(raw.get("environment_sha256", "")),
        budget_units=float(raw.get("budget_units", 0.0)),
        receipt_sha256=str(raw.get("receipt_sha256", "")),
        executor_id=str(raw.get("executor_id", "")),
        verifier_id=str(raw.get("verifier_id", "")),
    )
    if row.domain not in {FaultDomain.TOOLING_DEFECT, FaultDomain.MODEL_OR_STRATEGY_DEFECT}:
        raise ValueError("domain probe may discriminate only TOOLING or MODEL_OR_STRATEGY")
    if row.budget_units <= 0:
        raise ValueError("domain probe budget_units must be positive")
    for label, digest in (
        ("frozen_artifact_sha256", row.frozen_artifact_sha256),
        ("frozen_harness_sha256", row.frozen_harness_sha256),
        ("command_set_sha256", row.command_set_sha256),
        ("environment_sha256", row.environment_sha256),
        ("receipt_sha256", row.receipt_sha256),
    ):
        _require_sha(digest, label)
    if not row.executor_id or not row.verifier_id or row.executor_id == row.verifier_id:
        raise ValueError("domain probe requires independent executor/verifier identities")
    return row


def diagnose_fault_domain(
    trials: Sequence[FactorialTrial | Mapping[str, Any]],
    *,
    domain_probes: Sequence[DomainProbe | Mapping[str, Any]] = (),
) -> dict[str, Any]:
    failures: list[str] = []
    parsed: list[FactorialTrial] = []
    for raw in trials:
        try:
            parsed.append(raw if isinstance(raw, FactorialTrial) else _trial(raw))
        except (TypeError, ValueError) as exc:
            failures.append(f"INVALID_FACTORIAL_TRIAL:{exc}")
    by_cell: dict[str, FactorialTrial] = {}
    for row in parsed:
        if row.cell in by_cell:
            failures.append(f"DUPLICATE_FACTORIAL_CELL:{row.cell}")
        by_cell[row.cell] = row
    required_cells = {
        "BASELINE_ARTIFACT__BASELINE_HARNESS",
        "CANDIDATE_ARTIFACT__BASELINE_HARNESS",
        "BASELINE_ARTIFACT__CANDIDATE_HARNESS",
        "CANDIDATE_ARTIFACT__CANDIDATE_HARNESS",
    }
    missing = required_cells - set(by_cell)
    if missing:
        failures.append("MISSING_FACTORIAL_CELLS:" + ",".join(sorted(missing)))

    if parsed:
        command_ids = {row.command_set_sha256 for row in parsed}
        environment_ids = {row.environment_sha256 for row in parsed}
        budgets = {row.budget_units for row in parsed}
        if len(command_ids) != 1:
            failures.append("COMMAND_SET_NOT_FROZEN")
        if len(environment_ids) != 1:
            failures.append("ENVIRONMENT_NOT_FROZEN")
        if len(budgets) != 1:
            failures.append("BUDGET_NOT_EQUAL")
        base_artifact_ids = {
            row.artifact_sha256 for row in parsed if row.artifact_variant == "BASELINE"
        }
        candidate_artifact_ids = {
            row.artifact_sha256 for row in parsed if row.artifact_variant == "CANDIDATE"
        }
        base_harness_ids = {
            row.harness_sha256 for row in parsed if row.harness_variant == "BASELINE"
        }
        candidate_harness_ids = {
            row.harness_sha256 for row in parsed if row.harness_variant == "CANDIDATE"
        }
        if any(
            len(values) != 1
            for values in (
                base_artifact_ids,
                candidate_artifact_ids,
                base_harness_ids,
                candidate_harness_ids,
            )
        ):
            failures.append("VARIANT_IDENTITY_NOT_FROZEN")

    diagnosis = FaultDomain.UNKNOWN_BLOCKED
    reason = "INSUFFICIENT_OR_AMBIGUOUS_DISCRIMINATION"
    if not failures and required_cells.issubset(by_cell):
        bb = by_cell["BASELINE_ARTIFACT__BASELINE_HARNESS"].status
        cb = by_cell["CANDIDATE_ARTIFACT__BASELINE_HARNESS"].status
        bc = by_cell["BASELINE_ARTIFACT__CANDIDATE_HARNESS"].status
        cc = by_cell["CANDIDATE_ARTIFACT__CANDIDATE_HARNESS"].status
        if bb == RunStatus.PASS:
            reason = "BASELINE_FAILURE_NOT_REPRODUCED"
        elif any(cell not in {RunStatus.PASS, RunStatus.FAIL} for cell in (bb, cb, bc, cc)):
            reason = "COUNTERFACTUAL_ARM_UNMEASURED_OR_INCONCLUSIVE"
        elif cb == RunStatus.PASS and bc == RunStatus.FAIL and cc == RunStatus.PASS:
            diagnosis = FaultDomain.ARTIFACT_DEFECT
            reason = "ARTIFACT_CHANGE_ALONE_REPAIRS_FROZEN_FAILURE"
        elif bc == RunStatus.PASS and cb == RunStatus.FAIL and cc == RunStatus.PASS:
            diagnosis = FaultDomain.HARNESS_DEFECT
            reason = "HARNESS_CHANGE_ALONE_REPAIRS_FROZEN_FAILURE"
        elif cb == RunStatus.PASS and bc == RunStatus.PASS:
            reason = "BOTH_SINGLE_FACTOR_CHANGES_PASS_ROOT_CAUSE_AMBIGUOUS"
        elif cc == RunStatus.PASS:
            reason = "ONLY_JOINT_CHANGE_PASSES_INTERACTION_NOT_LOCALIZED"
        else:
            reason = "NO_ARTIFACT_OR_HARNESS_REPAIR_WITNESS"

    parsed_probes: list[DomainProbe] = []
    for raw in domain_probes:
        try:
            parsed_probes.append(raw if isinstance(raw, DomainProbe) else _probe(raw))
        except (TypeError, ValueError) as exc:
            failures.append(f"INVALID_DOMAIN_PROBE:{exc}")
    if parsed and "BASELINE_ARTIFACT__BASELINE_HARNESS" in by_cell:
        baseline_cell = by_cell["BASELINE_ARTIFACT__BASELINE_HARNESS"]
        for row in parsed_probes:
            if row.frozen_artifact_sha256 != baseline_cell.artifact_sha256:
                failures.append(f"DOMAIN_PROBE_ARTIFACT_NOT_FROZEN:{row.domain.value}")
            if row.frozen_harness_sha256 != baseline_cell.harness_sha256:
                failures.append(f"DOMAIN_PROBE_HARNESS_NOT_FROZEN:{row.domain.value}")
            if row.command_set_sha256 != baseline_cell.command_set_sha256:
                failures.append(f"DOMAIN_PROBE_COMMAND_SET_DRIFT:{row.domain.value}")
            if row.environment_sha256 != baseline_cell.environment_sha256:
                failures.append(f"DOMAIN_PROBE_ENVIRONMENT_DRIFT:{row.domain.value}")
            if row.budget_units != baseline_cell.budget_units:
                failures.append(f"DOMAIN_PROBE_BUDGET_DRIFT:{row.domain.value}")

    positive_probes = [
        row
        for row in parsed_probes
        if row.baseline_status == RunStatus.FAIL and row.candidate_status == RunStatus.PASS
    ]
    if diagnosis == FaultDomain.UNKNOWN_BLOCKED and positive_probes:
        domains = {row.domain for row in positive_probes}
        if len(domains) == 1:
            diagnosis = next(iter(domains))
            reason = "INDEPENDENT_FROZEN_DOMAIN_PROBE_DISCRIMINATES_FAILURE"
        else:
            reason = "MULTIPLE_DOMAIN_PROBES_PASS_ROOT_CAUSE_AMBIGUOUS"
    elif diagnosis != FaultDomain.UNKNOWN_BLOCKED and positive_probes:
        failures.append("COMPETING_DOMAIN_EXPLANATION_NOT_RESOLVED")
        diagnosis = FaultDomain.UNKNOWN_BLOCKED
        reason = "FACTORIAL_AND_DOMAIN_PROBE_EXPLANATIONS_CONFLICT"

    if failures:
        diagnosis = FaultDomain.UNKNOWN_BLOCKED
        reason = "INVALID_OR_DRIFTED_DISCRIMINATION_EVIDENCE"

    result = {
        "schema": SCHEMA_VERSION,
        "kind": "fault-domain-diagnosis",
        "status": "PASS"
        if not failures and diagnosis != FaultDomain.UNKNOWN_BLOCKED
        else "UNKNOWN_BLOCKED",
        "diagnosis": diagnosis.value,
        "reason": reason,
        "factorial_cells": {key: value.status.value for key, value in sorted(by_cell.items())},
        "domain_probe_count": len(parsed_probes),
        "failures": sorted(set(failures)),
        "authority": AUTHORITY,
        "promotion_authority": "NONE",
    }
    result["receipt_sha256"] = canonical_sha256(result)
    return result


def crosswalk_failure_taxonomy(observation: Mapping[str, Any]) -> dict[str, Any]:
    """Return explicit challenger categories without treating them as authority."""
    stages: list[FailureStage] = []
    reasons: dict[str, str] = {}
    if observation.get("approach_status") in {"WRONG", "CONTRADICTED", "INAPPLICABLE"}:
        stages.append(FailureStage.WRONG_APPROACH)
        reasons[FailureStage.WRONG_APPROACH.value] = (
            "declared approach status is wrong/contradicted/inapplicable"
        )
    if observation.get("evidence_status") in {"WEAK", "MISSING", "UNBOUND", "STALE"}:
        stages.append(FailureStage.WEAK_EVIDENCE)
        reasons[FailureStage.WEAK_EVIDENCE.value] = (
            "declared evidence is weak, missing, unbound, or stale"
        )
    if str(observation.get("execution_status", "PASS")).upper() in {
        "FAIL",
        "ERROR",
        "TIMEOUT",
        "NOT_MEASURED",
    }:
        stages.append(FailureStage.EXECUTION_FAILURE)
        reasons[FailureStage.EXECUTION_FAILURE.value] = (
            "execution did not produce a passing measured result"
        )
    if observation.get("analysis_status") in {"FAIL", "INCOMPLETE", "CONTRADICTED"}:
        stages.append(FailureStage.ANALYSIS_FAILURE)
        reasons[FailureStage.ANALYSIS_FAILURE.value] = (
            "analysis is failed, incomplete, or contradicted"
        )
    if observation.get("verification_status") in {
        "FAIL",
        "ERROR",
        "TIMEOUT",
        "NOT_MEASURED",
        "NONINDEPENDENT",
    }:
        stages.append(FailureStage.VERIFICATION_FAILURE)
        reasons[FailureStage.VERIFICATION_FAILURE.value] = (
            "verification is failed, unmeasured, or non-independent"
        )
    if observation.get("communication_status") in {"FAIL", "INCOMPLETE", "UNSUPPORTED_CLAIM"}:
        stages.append(FailureStage.WRITING_COMMUNICATION_FAILURE)
        reasons[FailureStage.WRITING_COMMUNICATION_FAILURE.value] = (
            "communication is incomplete or contains unsupported claims"
        )
    if observation.get("metacognitive_status") in {
        "FAIL",
        "INCOMPLETE",
        "NO_ALTERNATIVES",
        "NO_UNCERTAINTY",
    }:
        stages.append(FailureStage.METACOGNITIVE_FAILURE)
        reasons[FailureStage.METACOGNITIVE_FAILURE.value] = (
            "metacognitive checks or alternative explanations are absent"
        )
    result = {
        "schema": SCHEMA_VERSION,
        "kind": "external-failure-taxonomy-crosswalk",
        "status": "CLASSIFIED" if stages else "NO_DECLARED_FAILURE",
        "primary_stage": stages[0].value if stages else None,
        "stages": [stage.value for stage in stages],
        "reasons": reasons,
        "authority": TAXONOMY_AUTHORITY,
        "rule": "taxonomy labels challenge diagnosis; they never establish root cause or promotion",
    }
    result["receipt_sha256"] = canonical_sha256(result)
    return result


def evaluate_harness_patch(payload: Mapping[str, Any]) -> dict[str, Any]:
    """Review a bounded harness patch without mutating the production harness."""
    failures: list[str] = []
    baseline_harness_sha = str(payload.get("baseline_harness_sha256", ""))
    candidate_harness_sha = str(payload.get("candidate_harness_sha256", ""))
    frozen_artifact_sha = str(payload.get("frozen_artifact_sha256", ""))
    production_harness_sha = str(payload.get("production_harness_sha256", ""))
    rollback_harness_sha = str(payload.get("rollback_harness_sha256", ""))
    for label, digest in (
        ("baseline_harness_sha256", baseline_harness_sha),
        ("candidate_harness_sha256", candidate_harness_sha),
        ("frozen_artifact_sha256", frozen_artifact_sha),
        ("production_harness_sha256", production_harness_sha),
        ("rollback_harness_sha256", rollback_harness_sha),
    ):
        try:
            _require_sha(digest, label)
        except ValueError as exc:
            failures.append(str(exc))
    if baseline_harness_sha == candidate_harness_sha:
        failures.append("HARNESS_PATCH_HAS_NO_IDENTITY_CHANGE")
    if production_harness_sha != baseline_harness_sha:
        failures.append("PRODUCTION_HARNESS_WAS_MUTATED")
    if rollback_harness_sha != baseline_harness_sha:
        failures.append("ROLLBACK_DID_NOT_RESTORE_BASELINE")

    allowed_paths = [str(item) for item in payload.get("allowed_harness_paths", []) if str(item)]
    changed_paths: list[str] = []
    try:
        changed_paths = sorted({_path(str(item)) for item in payload.get("changed_paths", [])})
    except ValueError as exc:
        failures.append(f"INVALID_CHANGED_PATH:{exc}")
    if not changed_paths:
        failures.append("NO_HARNESS_CHANGED_PATHS")
    for path in changed_paths:
        if not _allowed(path, allowed_paths):
            failures.append(f"CHANGE_OUTSIDE_HARNESS_BOUNDARY:{path}")

    known = [
        dict(row) for row in payload.get("known_failure_replays", []) if isinstance(row, Mapping)
    ]
    unseen = [
        dict(row) for row in payload.get("unseen_validations", []) if isinstance(row, Mapping)
    ]
    if not known:
        failures.append("NO_KNOWN_FAILURE_REPLAYS")
    if not unseen:
        failures.append("NO_UNSEEN_VALIDATION")
    if any(str(row.get("status", "")).upper() != "PASS" for row in known):
        failures.append("KNOWN_FAILURE_REPLAY_NOT_PASS")
    if any(str(row.get("status", "")).upper() != "PASS" for row in unseen):
        failures.append("UNSEEN_VALIDATION_NOT_PASS")
    known_ids = {str(row.get("case_id", "")) for row in known}
    unseen_ids = {str(row.get("case_id", "")) for row in unseen}
    if "" in known_ids or "" in unseen_ids:
        failures.append("VALIDATION_CASE_ID_MISSING")
    if known_ids & unseen_ids:
        failures.append("UNSEEN_SET_OVERLAPS_KNOWN_FAILURES")
    for row in known + unseen:
        try:
            _require_sha(str(row.get("receipt_sha256", "")), "case receipt_sha256")
        except ValueError:
            failures.append(f"INVALID_CASE_RECEIPT:{row.get('case_id', '?')}")
        if str(row.get("artifact_sha256", "")) != frozen_artifact_sha:
            failures.append(f"ARTIFACT_NOT_FROZEN:{row.get('case_id', '?')}")
        if str(row.get("harness_sha256", "")) != candidate_harness_sha:
            failures.append(f"CANDIDATE_HARNESS_NOT_USED:{row.get('case_id', '?')}")

    rollback = (
        payload.get("rollback_receipt")
        if isinstance(payload.get("rollback_receipt"), Mapping)
        else {}
    )
    if rollback.get("status") != "PASS":
        failures.append("ROLLBACK_RECEIPT_NOT_PASS")
    try:
        _require_sha(str(rollback.get("receipt_sha256", "")), "rollback receipt_sha256")
    except ValueError:
        failures.append("ROLLBACK_RECEIPT_HASH_INVALID")
    executor_id = str(payload.get("executor_id", ""))
    verifier_id = str(payload.get("verifier_id", ""))
    if not executor_id or not verifier_id:
        failures.append("EXECUTOR_AND_VERIFIER_IDENTITIES_REQUIRED")
    elif executor_id == verifier_id:
        failures.append("VERIFIER_NOT_INDEPENDENT")

    result = {
        "schema": SCHEMA_VERSION,
        "kind": "bounded-harness-patch-review",
        "status": "REVIEWABLE_CANDIDATE" if not failures else "REJECTED",
        "baseline_harness_sha256": baseline_harness_sha,
        "candidate_harness_sha256": candidate_harness_sha,
        "frozen_artifact_sha256": frozen_artifact_sha,
        "production_harness_unchanged": production_harness_sha == baseline_harness_sha,
        "rollback_restored_baseline": rollback_harness_sha == baseline_harness_sha,
        "changed_paths": changed_paths,
        "known_failure_replay_count": len(known),
        "unseen_validation_count": len(unseen),
        "executor_id": executor_id,
        "verifier_id": verifier_id,
        "failures": sorted(set(failures)),
        "authority": AUTHORITY,
        "promotion_authority": "NONE",
        "rule": "a single successful trajectory cannot rewrite production harness state",
    }
    result["receipt_sha256"] = canonical_sha256(result)
    return result


def diagnose_payload(payload: Mapping[str, Any]) -> dict[str, Any]:
    return diagnose_fault_domain(
        [row for row in payload.get("factorial_trials", []) if isinstance(row, Mapping)],
        domain_probes=[row for row in payload.get("domain_probes", []) if isinstance(row, Mapping)],
    )
