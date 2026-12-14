"""Offline exchange, saved receipts and exact-target advisory replay."""

import json
import sys
from pathlib import Path
from queue import Empty, Queue
from threading import Thread

from .crucible_vm import require
from .crucible_writer import artifact, validate_source
from .diagnose.decision import unique
from .specialist import digest


def exchange(request, remaining):
    """An explicitly attached caller may return one function per turn over JSON lines."""
    print(json.dumps(request), flush=True)
    replies = Queue()

    def read():
        replies.put(sys.stdin.readline(32769))

    Thread(target=read, daemon=True).start()
    try:
        line = replies.get(timeout=max(0, remaining))
    except Empty as e:
        raise TimeoutError from e
    if not line:
        return None
    if len(line) > 32768:
        return ""
    try:
        data = json.loads(line, object_pairs_hook=unique)
        require(set(data) == {"request", "source"} and data["request"] == digest(request))
        if data["source"] is None:
            return None
        return validate_source(artifact(data["source"]))
    except (ValueError, TypeError, RecursionError, KeyError):
        # Invalid replies still consume an attempt and carry no source authority.
        return ""


def handoff(packet, receipt, compiler):
    """Bind a checked local declaration to its original term. No authority transfer."""
    from .crucible import build

    require(packet["domain"] == "lean" and compiler and receipt["status"] == "VERIFIED")
    final = receipt["final"]
    adapter = build(packet, compiler, False)
    term = receipt["history"][-1]["selected"]
    if isinstance(packet["statement"], dict):
        adapter.restore(term)
        require(receipt["history"][-1]["observation"].get("operands") == adapter.expected)
        require(final["blueprint"] == adapter.plan)
    elif term == "compose":
        adapter.generate([dict(selected="assumption", observation=dict(state="OBSERVED"))], True)
        require(adapter.plan is not None)
    else:
        require(
            term in adapter.generate([], False)
            or term in ("constructor <;> solve_by_elim", "solve_by_elim (maxDepth := 4)")
        )
    declaration = adapter.declaration(term)
    require(final["proof"] == declaration and final["target"] == adapter.target)
    return dict(
        schema="crucible.lean.advice.v1",
        target=adapter.target,
        statement=packet["statement"],
        target_digest=digest(adapter.target),
        declaration=declaration,
        proof_digest=digest(declaration),
        construction=adapter.plan,
        source_id=receipt["history"][-1]["observation"]["source_hash"],
        checker=dict(
            compiler=str(compiler), policy=digest(adapter.replay), imports=["Init"], axioms=[]
        ),
        direction="original declaration",
        authority="ADVISORY_ONLY",
        requires_independent_replay=True,
    )


def reopen(path, packet, compiler=None):
    require(Path(path).stat().st_size <= 33554432)
    row = json.loads(Path(path).read_bytes(), object_pairs_hook=unique)
    require(type(row) is dict and row.get("schema") == "crucible.v1" and "history" in row)
    unsigned = dict(row)
    require(unsigned.pop("receipt_digest", None) == digest(unsigned), "receipt mismatch")
    require(row["seal"] == digest(row["final"]) and row["attempts"] == len(row["history"]))
    require(
        row["authority"] == "ADVISORY_ONLY"
        and not any(row[k] for k in ("can_execute", "can_clear_soul", "can_release"))
    )
    if packet["domain"] == "lean":
        require(row["input_digest"] == digest(packet), "target changed")
        require(
            row.get("lean_advice") and row["status"] == "VERIFIED", "no checked advice to reopen"
        )
        require(
            digest(row["lean_advice"]) == digest(handoff(packet, row, compiler)),
            "invalid proof handoff",
        )
    else:
        require(row["domain"] == packet["domain"], "different domain")
        expected = [
            artifact(o["source"])
            for h in row["history"]
            if "source" in (o := h["observation"]) and o.get("prediction") is not None
        ]
        require(
            expected and expected == row["final"]["writer"]["programs"], "missing program evidence"
        )
    return row


def compact(row):
    ref = dict(row)
    ref["full_digest"] = ref.pop("receipt_digest")
    ref["history_digest"] = digest(ref.pop("history"))
    ref["projection"] = "crucible.compact.v1"
    ref["receipt_digest"] = digest(ref)
    return ref
