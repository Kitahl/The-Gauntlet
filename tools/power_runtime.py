"""Proofrig engineering-verification executor with explicit plans and hashed receipts.

The executor never uses a shell. Known verifier families have constrained command
shapes. Arbitrary custom commands are disabled unless the caller's environment
explicitly sets EGR_POWER_ALLOW_CUSTOM_COMMANDS=1, making that bypass visible at the
outer tool/command boundary rather than silently hidden inside this runtime.
"""
from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from egrt_store import RuntimeStore, new_id, utcnow
from egrt_types import (
    ArtifactRef,
    EvidenceClass,
    EvidenceRef,
    Receipt,
    Verdict,
    digest,
    exact_evidence_binding,
    text_digest,
)


@dataclass(frozen=True)
class VerificationCheck:
    check_id: str
    kind: str
    command: tuple[str, ...]
    expected_exit: int = 0
    timeout_seconds: int = 60
    mandatory: bool = True
    defect_classes: tuple[str, ...] = ()
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class VerificationPlan:
    plan_id: str
    obligation_id: str
    system_boundary: str
    claim: str
    invariants: tuple[str, ...]
    checks: tuple[VerificationCheck, ...]


KNOWN_KINDS = {"python-unittest", "compileall", "pytest", "ruff", "z3", "semgrep", "mutmut", "custom"}
# Modules the constrained python-module families may invoke via `-m`.
ALLOWED_PY_MODULES = {"unittest", "pytest", "compileall", "ruff"}
# Flags that turn a constrained module command into an arbitrary-code vector:
# `-c` executes source, `-W` can import an arbitrary module, `-p` loads a plugin.
BLOCKED_MODULE_FLAGS = ("-c", "-W", "-p")
_PATHY_SUFFIXES = (".py", ".pyi", ".txt", ".cfg", ".toml", ".json", ".ini")


def _basename(value: str) -> str:
    return Path(value).name.lower()


def _has_sep(value: str) -> bool:
    return os.sep in value or "/" in value


def _same_file(a: str, b: str) -> bool:
    try:
        return os.path.samefile(a, b)
    except OSError:
        return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def _looks_like_path(token: str) -> bool:
    if token == "discover":
        return True
    if _has_sep(token) or token.endswith(_PATHY_SUFFIXES):
        return True
    return Path(token).exists()


def _module_args_allowed(args: list[str], *, allow_custom: bool) -> tuple[bool, str | None]:
    """A constrained module command may carry only paths and safe flags.

    A bare non-path token after `-m unittest`/`-m pytest` is a dotted module name,
    which executes arbitrary code at import; that is exactly the vector this guards.
    """
    if allow_custom:
        return True, None
    for token in args:
        if token.startswith("-"):
            if any(token == flag or token.startswith(flag) for flag in BLOCKED_MODULE_FLAGS):
                return False, (
                    f"disallowed flag {token!r} in constrained module command; "
                    "set EGR_POWER_ALLOW_CUSTOM_COMMANDS=1 at the outer boundary to override"
                )
            continue
        if not _looks_like_path(token):
            return False, (
                f"argument {token!r} is not a path or safe flag; arbitrary module names are "
                "refused (set EGR_POWER_ALLOW_CUSTOM_COMMANDS=1 at the outer boundary to override)"
            )
    return True, None


def _command_shape_allowed(check: VerificationCheck) -> tuple[bool, str | None]:
    if check.kind not in KNOWN_KINDS:
        return False, f"unknown verifier kind: {check.kind}"
    if not check.command:
        return False, "empty command"
    command = list(check.command)
    exe = _basename(command[0])
    pythonish = exe.startswith("python") or exe in {"py"}
    allow_custom = os.environ.get("EGR_POWER_ALLOW_CUSTOM_COMMANDS") == "1"
    if check.kind == "custom":
        if not allow_custom:
            return False, "custom command disabled; set EGR_POWER_ALLOW_CUSTOM_COMMANDS=1 at the outer execution boundary"
        return True, None
    if check.kind in {"python-unittest", "compileall"}:
        module = "unittest" if check.kind == "python-unittest" else "compileall"
        if not (pythonish and command[1:3] == ["-m", module]):
            return False, f"{check.kind} command must be python -m {module} ..."
        return _module_args_allowed(command[3:], allow_custom=allow_custom)
    if check.kind == "pytest":
        if pythonish and command[1:3] == ["-m", "pytest"]:
            return _module_args_allowed(command[3:], allow_custom=allow_custom)
        if exe == "pytest":
            return _module_args_allowed(command[1:], allow_custom=allow_custom)
        return False, "pytest command must be pytest ... or python -m pytest ..."
    if check.kind == "ruff":
        if pythonish and command[1:3] == ["-m", "ruff"]:
            return _module_args_allowed(command[3:], allow_custom=allow_custom)
        if exe == "ruff":
            return _module_args_allowed(command[1:], allow_custom=allow_custom)
        return False, "ruff command must be ruff ... or python -m ruff ..."
    expected = {"z3": "z3", "semgrep": "semgrep", "mutmut": "mutmut"}[check.kind]
    return exe == expected, f"{check.kind} command must execute {expected} directly"


def _resolve_executable(check: VerificationCheck) -> tuple[str | None, str | None]:
    """Resolve argv[0] to a trusted absolute path or refuse it.

    Path-existence is not trust: a binary named `z3`/`ruff`/`pytest` sitting in a
    scratch directory must not run just because its file exists. Python families must
    be the active interpreter; direct-binary families must resolve on PATH by name.
    """
    argv0 = check.command[0]
    exe = _basename(argv0)
    pythonish = exe.startswith("python") or exe in {"py"}
    if pythonish or check.kind in {"python-unittest", "compileall"}:
        if _same_file(argv0, sys.executable):
            return sys.executable, None
        resolved = shutil.which(argv0)
        if resolved and _same_file(resolved, sys.executable):
            return resolved, None
        return None, f"python-family verifier must run the active interpreter (sys.executable), got {argv0!r}"
    on_path = shutil.which(exe)
    if on_path is None:
        return None, f"tool not found on PATH: {exe}"
    if _has_sep(argv0) and not _same_file(argv0, on_path):
        return None, f"refusing {argv0!r}: not the {exe} resolved on PATH"
    return on_path, None


def _as_text(value: str | bytes | None) -> str:
    if value is None:
        return ""
    return value.decode("utf-8", errors="replace") if isinstance(value, bytes) else value


def _test_count(kind: str, stdout: str, stderr: str) -> int | None:
    """Count runner-reported outcomes, excluding skipped and uncollected tests."""
    output = re.sub(r"\x1b\[[0-9;]*m", "", stdout + "\n" + stderr)
    if kind == "python-unittest":
        runs = re.findall(r"(?m)^Ran (\d+) tests? in ", output)
        if len(runs) == 1:
            skipped = sum(map(int, re.findall(r"\bskipped=(\d+)\b", output)))
            return max(0, int(runs[0]) - skipped)
    if kind == "pytest":
        return sum(map(int, re.findall(r"\b(\d+) (?:passed|failed|xpassed|xfailed)\b", output)))
    return None


def run_check(root: Path, check: VerificationCheck) -> dict[str, Any]:
    allowed, reason = _command_shape_allowed(check)
    if not allowed:
        return {"check_id": check.check_id, "kind": check.kind, "verdict": Verdict.UNAVAILABLE.value, "reason": reason}
    resolved, resolve_reason = _resolve_executable(check)
    if resolved is None:
        return {"check_id": check.check_id, "kind": check.kind, "verdict": Verdict.UNAVAILABLE.value, "reason": resolve_reason}
    command = [resolved, *list(check.command)[1:]]
    started = time.monotonic()
    try:
        proc = subprocess.run(command, cwd=root, text=True, capture_output=True, timeout=check.timeout_seconds, shell=False)
    except subprocess.TimeoutExpired as exc:
        return {
            "check_id": check.check_id, "kind": check.kind, "verdict": Verdict.UNKNOWN.value,
            "reason": "timeout", "elapsed_seconds": time.monotonic() - started,
            "stdout_hash": text_digest(_as_text(exc.stdout)), "stderr_hash": text_digest(_as_text(exc.stderr)),
            "defect_classes": list(check.defect_classes),
        }
    except OSError as exc:
        return {"check_id": check.check_id, "kind": check.kind, "verdict": Verdict.UNAVAILABLE.value, "reason": type(exc).__name__}
    verdict = Verdict.CLEARED if proc.returncode == check.expected_exit else Verdict.ISSUE
    return {
        "check_id": check.check_id,
        "kind": check.kind,
        "verdict": verdict.value,
        "exit_code": proc.returncode,
        "executed_test_count": _test_count(check.kind, proc.stdout, proc.stderr),
        "expected_exit": check.expected_exit,
        "elapsed_seconds": time.monotonic() - started,
        "stdout_hash": text_digest(proc.stdout),
        "stderr_hash": text_digest(proc.stderr),
        "defect_classes": list(check.defect_classes),
    }


def _evaluate_plan(root: Path, plan: VerificationPlan) -> tuple[Verdict, dict, list[str]]:
    by_id = {c.check_id: c for c in plan.checks}
    if len(by_id) != len(plan.checks):
        raise ValueError("verification check IDs must be unique")
    results = [run_check(root, check) for check in plan.checks]
    mandatory = [r for r in results if by_id[r["check_id"]].mandatory]
    if any(r["verdict"] == Verdict.ISSUE.value for r in mandatory):
        verdict = Verdict.ISSUE
    elif any(r["verdict"] == Verdict.UNKNOWN.value for r in mandatory):
        verdict = Verdict.UNKNOWN
    elif any(r["verdict"] == Verdict.UNAVAILABLE.value for r in mandatory):
        verdict = Verdict.UNAVAILABLE
    elif mandatory and all(r["verdict"] == Verdict.CLEARED.value for r in mandatory):
        verdict = Verdict.CLEARED
    else:
        verdict = Verdict.UNKNOWN
    coverage = {r["check_id"]: r.get("defect_classes", []) for r in results}
    result = {
        "plan_id": plan.plan_id,
        "verdict": verdict.value,
        "checks": results,
        "coverage": coverage,
        "coverage_boundary": "Only named checks/defect classes are covered; green checks do not imply exhaustive correctness.",
        "custom_commands_enabled": os.environ.get("EGR_POWER_ALLOW_CUSTOM_COMMANDS") == "1",
    }
    unresolved = []
    for row in mandatory:
        if row["verdict"] in (Verdict.UNAVAILABLE.value, Verdict.UNKNOWN.value):
            unresolved.append(f"{row['check_id']}: {row.get('reason', row['verdict'])}")
    return verdict, result, unresolved


def run_plan(root: Path, plan: VerificationPlan) -> tuple[Receipt, dict[str, Any]]:
    store = RuntimeStore(root)
    verdict, result, unresolved = _evaluate_plan(root, plan)
    coverage = result["coverage"]
    receipt = Receipt(
        receipt_id=new_id("rcpt"), module="power", obligation_id=plan.obligation_id,
        verdict=verdict, action="verification-plan", input_hash=digest(plan), output_hash=digest(result),
        evidence=(EvidenceRef(evidence_class=EvidenceClass.MEASURED, verifier="power_runtime", metadata={"coverage": coverage}),),
        verifier="power_runtime", started_at=utcnow(), finished_at=utcnow(),
        unresolved=tuple(unresolved), notes=result["coverage_boundary"],
    )
    store.write_named_state("power", plan.plan_id, result)
    store.write_receipt(receipt)
    return receipt, result


def run_bound_plan(
    root: Path, plan: VerificationPlan, *, task_id: str
) -> tuple[Receipt, dict[str, Any]]:
    """Opt-in exact native file check; the owner must register the exact plan first.

    The canonical verifier string is power_runtime:<digest(plan)>. Never derive
    a fresh binding at receipt-write time. Caller still needs ordinary Power
    execution authorization; this function adds no tool permissions. A stable
    artifact snapshot is required; this is not a concurrent mutation sandbox.
    """
    root = root.resolve()
    store = RuntimeStore(root)
    task = store.read_task(task_id)
    if (
        task is None
        or task.get("task_id") != task_id
        or not task.get("active")
        or task.get("released")
    ):
        raise ValueError("exact plan requires an active canonical task")
    rows = [
        row
        for row in task.get("obligations", [])
        if isinstance(row, dict) and row.get("obligation_id") == plan.obligation_id
    ]
    if (
        len(rows) != 1
        or rows[0].get("kind") != "ENGINEERING"
        or rows[0].get("required_module") != "power"
    ):
        raise ValueError("exact plan requires one Power-owned engineering obligation")
    obligation = rows[0]
    binding = exact_evidence_binding(task, obligation, "power")
    scope = obligation["metadata"]["exact_evidence"]
    verifier = "power_runtime:" + digest(plan)
    if (
        scope["verifier"] != verifier
        or scope["target"] != plan.system_boundary
        or obligation["claim"] != plan.claim
    ):
        raise ValueError("native plan does not match the registered exact requirement")
    target = root / scope["target"]
    if Path(scope["target"]).is_absolute() or not target.resolve().is_relative_to(root):
        raise ValueError("exact file target must be inside the verification root")

    def observed_revision() -> str | None:
        try:
            if not target.resolve().is_relative_to(root) or not target.is_file():
                return None
            return hashlib.sha256(target.read_bytes()).hexdigest()
        except OSError:
            return None

    started = utcnow()
    before = observed_revision()
    expected = scope["artifact_revision"]
    if before != expected:
        verdict, result, unresolved = (
            Verdict.UNKNOWN,
            {"plan_id": plan.plan_id, "checks": []},
            ["missing-or-stale-target-before-check"],
        )
        after = before
    else:
        verdict, result, unresolved = _evaluate_plan(root, plan)
        for spec, row in zip(plan.checks, result["checks"], strict=True):
            if (spec.mandatory and spec.kind in {"python-unittest", "pytest"}
                    and "exit_code" in row and not row.get("executed_test_count")):
                unresolved.append(f"{spec.check_id}: no executed tests reported")
                verdict = Verdict.UNKNOWN
        after = observed_revision()
        if after != before:
            verdict = Verdict.UNKNOWN
            unresolved.append("target-changed-during-verification")
        # Incomplete checks do not constitute a conclusive result about this scope.
        if unresolved and verdict == Verdict.ISSUE:
            verdict = Verdict.UNKNOWN
    result.update(
        {
            "verdict": verdict.value,
            "task_id": task_id,
            "obligation_id": plan.obligation_id,
            "evidence_binding": binding,
            "target": scope["target"],
            "revision_before": before,
            "revision_after": after,
            "verifier": verifier,
            "unresolved": unresolved,
            "check_manifest": [
                {
                    "check_id": c.check_id,
                    "kind": c.kind,
                    "mandatory": c.mandatory,
                    "expected_exit": c.expected_exit,
                }
                for c in plan.checks
            ],
        }
    )
    evidence = ()
    if before == expected and after == expected:
        evidence = (
            EvidenceRef(
                EvidenceClass.MEASURED,
                artifact=ArtifactRef(locator=scope["target"], version=expected, sha256=expected),
                claim=obligation["claim"],
                verifier=verifier,
                metadata={"coverage": result.get("coverage", {})},
            ),
        )
    receipt = Receipt(
        new_id("rcpt"),
        "power",
        plan.obligation_id,
        verdict,
        "exact-verification-plan",
        digest(plan),
        output_hash=digest(result),
        evidence=evidence,
        verifier=verifier,
        started_at=started,
        finished_at=utcnow(),
        unresolved=tuple(unresolved),
        task_id=task_id,
        evidence_binding=binding,
    )
    store.write_named_state("power", receipt.receipt_id, result)
    store.write_receipt(receipt)
    return receipt, result


def validate_bound_plan_checks(result: dict) -> str | None:
    """Check native result completeness and aggregate; no tool execution at gate.

    The approved plan is represented by its digest and the trusted owner's
    declared check manifest. This is consistency checking, not authentication
    of hostile local writers or a proof of semantic test coverage.
    """
    manifest, checks = result.get("check_manifest"), result.get("checks")
    if not isinstance(manifest, list) or not isinstance(checks, list) or not manifest:
        return "native-check-manifest-or-results-missing"
    declared = {}
    for row in manifest:
        if (
            not isinstance(row, dict)
            or set(row) != {"check_id", "kind", "mandatory", "expected_exit"}
            or not isinstance(row["check_id"], str)
            or not row["check_id"].strip()
            or row["check_id"] in declared
            or not isinstance(row["kind"], str)
            or type(row["mandatory"]) is not bool
            or type(row["expected_exit"]) is not int
        ):
            return "native-check-manifest-invalid"
        declared[row["check_id"]] = row
    observed = {}
    for row in checks:
        if not isinstance(row, dict) or not isinstance(row.get("check_id"), str):
            return "native-check-result-invalid"
        ident = row["check_id"]
        if ident in observed or ident not in declared or row.get("kind") != declared[ident]["kind"]:
            return "native-check-identity-mismatch"
        observed[ident] = row
    if set(observed) != set(declared):
        return "native-check-result-missing"
    mandatory = [key for key, row in declared.items() if row["mandatory"]]
    if not mandatory:
        return "native-mandatory-check-missing"
    outcomes = []
    for ident in mandatory:
        row, spec = observed[ident], declared[ident]
        if spec["kind"] in {"python-unittest", "pytest"}:
            count = row.get("executed_test_count")
            if type(count) is not int or count < 1:
                return "native-no-executed-tests"
        if (
            type(row.get("exit_code")) is not int
            or type(row.get("expected_exit")) is not int
            or row["expected_exit"] != spec["expected_exit"]
            or any(
                not isinstance(row.get(key), str) or not re.fullmatch(r"[0-9a-f]{64}", row[key])
                for key in ("stdout_hash", "stderr_hash")
            )
        ):
            return "native-mandatory-check-inconclusive"
        expected = (
            Verdict.CLEARED.value
            if row["exit_code"] == spec["expected_exit"]
            else Verdict.ISSUE.value
        )
        if row.get("verdict") != expected:
            return "native-check-verdict-mismatch"
        outcomes.append(expected)
    aggregate = Verdict.ISSUE.value if Verdict.ISSUE.value in outcomes else Verdict.CLEARED.value
    return None if result.get("verdict") == aggregate else "native-aggregate-verdict-mismatch"
