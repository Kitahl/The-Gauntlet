"""Axiom formal-reasoning runtime adapters and proof/derivation receipts.

A receipt verifies only the supplied formal encoding. The module never upgrades an
English claim merely because a solver or arithmetic evaluator returned successfully.
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import operator
import shutil
import subprocess
from dataclasses import dataclass, field
from fractions import Fraction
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
class ProofObligation:
    obligation_id: str
    natural_claim: str
    formal_claim: str
    assumptions: tuple[str, ...] = ()
    domain: str = "deductive"
    encoding_artifact: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


_BINOPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}
_UNARY = {ast.UAdd: operator.pos, ast.USub: operator.neg}
MAX_EXPRESSION_CHARS = 2048
MAX_AST_NODES = 128
MAX_ABS_EXPONENT = 1000


def _number(node: ast.AST) -> Fraction | int:
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
        return Fraction(str(node.value)) if isinstance(node.value, float) else node.value
    if isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY:
        return _UNARY[type(node.op)](_number(node.operand))
    if isinstance(node, ast.BinOp) and type(node.op) in _BINOPS:
        left, right = _number(node.left), _number(node.right)
        if isinstance(node.op, ast.Div):
            return Fraction(left) / Fraction(right)
        if isinstance(node.op, ast.Pow):
            exponent = right
            if isinstance(exponent, Fraction) and exponent.denominator != 1:
                raise ValueError("fractional exponents are outside exact arithmetic scope")
            exp_int = int(exponent)
            if abs(exp_int) > MAX_ABS_EXPONENT:
                raise ValueError("exponent exceeds exact-arithmetic resource bound")
            return left**exp_int
        return _BINOPS[type(node.op)](left, right)
    raise ValueError("expression contains unsupported syntax")


def exact_arithmetic(expression: str) -> str:
    if len(expression) > MAX_EXPRESSION_CHARS:
        raise ValueError("expression exceeds exact-arithmetic size bound")
    tree = ast.parse(expression, mode="eval")
    if sum(1 for _ in ast.walk(tree)) > MAX_AST_NODES:
        raise ValueError("expression exceeds exact-arithmetic AST bound")
    value = _number(tree.body)
    if isinstance(value, Fraction):
        return str(value.numerator) if value.denominator == 1 else f"{value.numerator}/{value.denominator}"
    return str(value)


def tool_available(tool: str) -> bool:
    return shutil.which(tool) is not None


def _z3_version() -> str | None:
    if not tool_available("z3"):
        return None
    try:
        proc = subprocess.run(["z3", "-version"], text=True, capture_output=True, timeout=5, shell=False)
        return (proc.stdout or proc.stderr).strip()[:200] if proc.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired):
        return None


def run_z3_smt2(path: Path, timeout: int = 20) -> dict[str, Any]:
    if not path.is_file():
        return {"verdict": Verdict.UNAVAILABLE.value, "reason": "SMT2 encoding file not found"}
    if not tool_available("z3"):
        return {"verdict": Verdict.UNAVAILABLE.value, "reason": "z3 executable not found"}
    try:
        proc = subprocess.run(["z3", str(path)], text=True, capture_output=True, timeout=timeout, shell=False)
    except subprocess.TimeoutExpired as exc:
        stdout = exc.stdout.decode("utf-8", errors="replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
        stderr = exc.stderr.decode("utf-8", errors="replace") if isinstance(exc.stderr, bytes) else (exc.stderr or "")
        return {
            "verdict": Verdict.UNKNOWN.value, "reason": "z3 timeout", "solver_status": "timeout",
            "stdout_hash": text_digest(stdout), "stderr_hash": text_digest(stderr), "tool_version": _z3_version(),
        }
    first = (proc.stdout.strip().splitlines() or [""])[0].strip().lower()
    if proc.returncode != 0:
        verdict = Verdict.ISSUE
    elif first in ("sat", "unsat"):
        verdict = Verdict.CLEARED
    elif first == "unknown":
        verdict = Verdict.UNKNOWN
    else:
        verdict = Verdict.UNKNOWN
    return {
        "verdict": verdict.value,
        "solver_status": first or "unknown",
        "exit_code": proc.returncode,
        "stdout_hash": text_digest(proc.stdout),
        "stderr_hash": text_digest(proc.stderr),
        "tool_version": _z3_version(),
    }


def arithmetic_receipt(root: Path, obligation: ProofObligation, expression: str) -> Receipt:
    store = RuntimeStore(root)
    try:
        result = exact_arithmetic(expression)
        verdict = Verdict.CLEARED
        unresolved: tuple[str, ...] = ()
    except Exception as exc:
        result = type(exc).__name__
        verdict = Verdict.ISSUE
        unresolved = (str(exc),)
    receipt = Receipt(
        receipt_id=new_id("rcpt"), module="mind", obligation_id=obligation.obligation_id,
        verdict=verdict, action="exact-arithmetic", input_hash=digest({"obligation": obligation, "expression": expression}),
        output_hash=text_digest(result),
        evidence=(EvidenceRef(
            evidence_class=EvidenceClass.MEASURED,
            verifier="mind:exact_arithmetic",
            metadata={"scope": "exact evaluation of the supplied bounded arithmetic encoding"},
        ),),
        verifier="mind:exact_arithmetic", tool_version="stdlib-ast+fractions",
        started_at=utcnow(), finished_at=utcnow(), unresolved=unresolved,
        notes=f"result={result}; this receipt supports the supplied encoding, not an unstated English generalization",
    )
    store.write_receipt(receipt)
    return receipt


def smt_receipt(root: Path, obligation: ProofObligation, smt2_path: Path) -> Receipt:
    store = RuntimeStore(root)
    if smt2_path.is_file():
        encoding_hash = text_digest(smt2_path.read_text(encoding="utf-8", errors="replace"))
    else:
        encoding_hash = digest({"missing": str(smt2_path)})
    result = run_z3_smt2(smt2_path)
    evidence_class = EvidenceClass.PROVEN if result.get("solver_status") in ("sat", "unsat") and result.get("verdict") == Verdict.CLEARED.value else EvidenceClass.OBSERVED
    receipt = Receipt(
        receipt_id=new_id("rcpt"), module="mind", obligation_id=obligation.obligation_id,
        verdict=Verdict(result["verdict"]), action="z3-smt2",
        input_hash=digest({"obligation": obligation, "encoding_sha256": encoding_hash}),
        output_hash=digest(result),
        evidence=(EvidenceRef(
            evidence_class=evidence_class, verifier="z3",
            metadata={"solver_status": result.get("solver_status"), "scope": "formal SMT2 encoding only", "encoding_sha256": encoding_hash},
        ),),
        verifier="z3", tool_version=result.get("tool_version"), started_at=utcnow(), finished_at=utcnow(),
        unresolved=() if result["verdict"] == Verdict.CLEARED.value else (result.get("reason", "solver did not return a conclusive sat/unsat result"),),
        notes=json.dumps({**result, "boundary": "sat/unsat establishes a property of the supplied encoding only"}, sort_keys=True),
    )
    store.write_receipt(receipt)
    return receipt


# Exact arithmetic equality is deliberately narrower than the legacy evaluator.
# Only a canonical equality over bounded integer/rational expressions is claimed.
EXACT_EQUALITY_VERIFIER = "mind:exact-arithmetic-equality.v1"
MAX_EQUALITY_BYTES = 8192


def _unique_json_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in pairs:
        if key in out:
            raise ValueError("duplicate equality field")
        out[key] = value
    return out


def _bounded_rational(expression: str) -> str:
    if not isinstance(expression, str) or not expression or len(expression) > 512:
        raise ValueError("expression outside equality size bound")
    tree = ast.parse(expression, mode="eval")
    allowed = (
        ast.Expression,
        ast.Constant,
        ast.BinOp,
        ast.UnaryOp,
        ast.Add,
        ast.Sub,
        ast.Mult,
        ast.Div,
        ast.UAdd,
        ast.USub,
    )
    nodes = list(ast.walk(tree))
    if len(nodes) > 64 or any(not isinstance(n, allowed) for n in nodes):
        raise ValueError("only bounded rational arithmetic is supported")
    if any(
        type(n.value) is not int or n.value.bit_length() > 128
        for n in nodes
        if isinstance(n, ast.Constant)
    ):
        raise ValueError("only bounded integer literals are supported")
    # No exponentiation, floating point, names or arbitrary execution. The
    # AST and literal bounds cap numerator/denominator growth for +,-,*,/.
    return exact_arithmetic(expression)


def _evaluate_bound_equality(root: Path, task: dict, obligation: dict) -> dict[str, Any]:
    binding = exact_evidence_binding(task, obligation, "mind")
    scope = obligation["metadata"]["exact_evidence"]
    if scope["verifier"] != EXACT_EQUALITY_VERIFIER:
        raise ValueError("not a registered Mind equality verifier")
    result = {
        "task_id": task["task_id"],
        "obligation_id": obligation["obligation_id"],
        "evidence_binding": binding,
        "target": scope["target"],
        "verifier": EXACT_EQUALITY_VERIFIER,
        "revision": None,
        "verdict": Verdict.UNKNOWN.value,
        "unresolved": [],
    }

    def unresolved(reason: str) -> dict[str, Any]:
        result["unresolved"] = [reason]
        return result

    path = root / scope["target"]
    try:
        if (
            Path(scope["target"]).is_absolute()
            or not path.resolve().is_relative_to(root)
            or not path.is_file()
        ):
            return unresolved("target-unavailable")
        with path.open("rb") as stream:
            raw = stream.read(MAX_EQUALITY_BYTES + 1)
        if len(raw) > MAX_EQUALITY_BYTES:
            return unresolved("target-outside-size-bound")
        revision = hashlib.sha256(raw).hexdigest()
        result["revision"] = revision
        if revision != scope["artifact_revision"]:
            return unresolved("target-revision-mismatch")
        doc = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_json_object)
        if not isinstance(doc, dict) or set(doc) != {"left", "right"}:
            return unresolved("invalid-equality-document")
        left, right = doc["left"], doc["right"]
        if not isinstance(left, str) or not isinstance(right, str):
            return unresolved("invalid-equality-expression")
        # Exact textual identity ensures successful evaluation of a different
        # proposition cannot establish this canonical claim.
        if obligation["claim"] != f"({left}) == ({right})":
            return unresolved("claim-encoding-mismatch")
        a, b = _bounded_rational(left), _bounded_rational(right)
        result.update(
            {
                "left_value": a,
                "right_value": b,
                "verdict": (Verdict.CLEARED if a == b else Verdict.ISSUE).value,
            }
        )
        return result
    except (OSError, ValueError, SyntaxError, ArithmeticError, RecursionError):
        return unresolved("equality-evaluation-inconclusive")


def run_bound_equality(root: Path, *, task_id: str, obligation_id: str) -> tuple[Receipt, dict]:
    """Native Mind owner: prove/refute only the registered exact arithmetic equality."""
    root = root.resolve()
    store = RuntimeStore(root)
    task = store.read_task(task_id)
    if (
        task is None
        or task.get("task_id") != task_id
        or not task.get("active")
        or task.get("released")
    ):
        raise ValueError("exact equality requires an active canonical task")
    rows = [
        row
        for row in task.get("obligations", [])
        if isinstance(row, dict) and row.get("obligation_id") == obligation_id
    ]
    if len(rows) != 1 or rows[0].get("kind") != "PROOF" or rows[0].get("required_module") != "mind":
        raise ValueError("exact equality requires one Mind-owned proof obligation")
    obligation = rows[0]
    started = utcnow()
    result = _evaluate_bound_equality(root, task, obligation)
    verdict = Verdict(result["verdict"])
    evidence = ()
    if verdict in (Verdict.CLEARED, Verdict.ISSUE):
        evidence = (
            EvidenceRef(
                EvidenceClass.PROVEN,
                artifact=ArtifactRef(
                    locator=result["target"], version=result["revision"], sha256=result["revision"]
                ),
                claim=obligation["claim"],
                verifier=EXACT_EQUALITY_VERIFIER,
            ),
        )
    receipt = Receipt(
        new_id("rcpt"),
        "mind",
        obligation_id,
        verdict,
        "exact-arithmetic-equality",
        result["evidence_binding"],
        output_hash=digest(result),
        evidence=evidence,
        verifier=EXACT_EQUALITY_VERIFIER,
        started_at=started,
        finished_at=utcnow(),
        unresolved=tuple(result["unresolved"]),
        task_id=task_id,
        evidence_binding=result["evidence_binding"],
    )
    store.write_named_state("mind", receipt.receipt_id, result)
    store.write_receipt(receipt)
    return receipt, result


def validate_bound_equality(
    store: RuntimeStore, task: dict, obligation: dict, receipt: dict
) -> str | None:
    """Recompute the exact bounded equality at the gate; a receipt alone is insufficient."""
    result = store.read_named_state("mind", receipt["receipt_id"])
    if not isinstance(result, dict) or digest(result) != receipt.get("output_hash"):
        return "native-result-missing-or-mismatched"
    current = _evaluate_bound_equality(store.root, task, obligation)
    if (
        receipt.get("action") != "exact-arithmetic-equality"
        or receipt.get("input_hash") != current["evidence_binding"]
        or receipt.get("verdict") != current["verdict"]
        or result != current
        or current["unresolved"]
    ):
        return "native-equality-replay-mismatch"
    return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Native bounded exact arithmetic equality")
    parser.add_argument("--root", default=".")
    parser.add_argument("task_id")
    parser.add_argument("obligation_id")
    args = parser.parse_args(argv)
    try:
        receipt, result = run_bound_equality(Path(args.root), task_id=args.task_id, obligation_id=args.obligation_id)
    except (ValueError, OSError) as exc:
        print(json.dumps({"verdict": Verdict.UNKNOWN.value, "reason": str(exc)}))
        return 2
    print(json.dumps({"receipt_id": receipt.receipt_id, "result": result}, sort_keys=True))
    return 0 if receipt.verdict == Verdict.CLEARED else 2


if __name__ == "__main__":
    raise SystemExit(main())
