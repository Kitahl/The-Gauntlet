"""Versioned, output-only evidence. No release transitions."""

import hashlib
import json
import time


def digest(value):
    data = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(data.encode()).hexdigest()


def evidence(subject, revision, test, state, result, started, cost=0):
    if (
        state not in ("PROPOSED", "OBSERVED", "VERIFIED", "UNKNOWN")
        or type(cost) is not int
        or cost < 0
    ):
        raise ValueError("invalid evidence")
    return dict(
        schema="bastion.specialist.v1",
        subject_id=subject,
        revision=revision,
        test=test,
        state=state,
        result=result,
        evidence_ref="sha256:" + digest([subject, revision, test, state, result]),
        cost=dict(units=cost, wall_ns=time.monotonic_ns() - started),
        authority="ADVISORY_ONLY",
        can_execute=False,
        can_clear_soul=False,
        can_release=False,
    )


def schedule(calls, budget, execute, *, fixed=False):
    """Host-only. Charge reserved units before each attempt, including retries."""
    if type(budget) is not int or budget < 0:
        raise ValueError
    pending = list(calls)
    for c in pending:
        if (
            set(c) != {"id", "cost", "change_ppm"}
            or type(c["cost"]) is not int
            or c["cost"] <= 0
            or type(c["change_ppm"]) is not int
            or not 0 <= c["change_ppm"] <= 1000000
        ):
            raise ValueError
    if not fixed:
        from fractions import Fraction

        pending.sort(key=lambda c: (-Fraction(c["change_ppm"], c["cost"]), c["cost"]))
    attempts = []
    for c in pending:
        if c["cost"] > budget or (not fixed and not c["change_ppm"]):
            continue
        budget -= c["cost"]
        start = time.monotonic_ns()
        try:
            result = execute(c["id"])
        except Exception as exc:
            result = {"state": "UNKNOWN", "error": type(exc).__name__}
        attempts.append(dict(call=c, result=result, elapsed_ns=time.monotonic_ns() - start))
        if result.get("state") == "VERIFIED":
            break
    return dict(remaining=budget, attempts=attempts, policy="fixed" if fixed else "change_per_unit")
