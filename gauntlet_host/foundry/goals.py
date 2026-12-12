"""Closed Lean proposition fragment. Never splice caller tactics or commands."""

import re
import subprocess
import tempfile
from pathlib import Path

LEMMAS = {
    "And.intro",
    "Or.inl",
    "Or.inr",
    "Exists.intro",
    "Iff.intro",
    "True.intro",
    "Eq.refl",
    "And.left",
    "And.right",
}


def expression(x):
    if isinstance(x, str) and re.fullmatch("[A-Z]|[a-z]|True|False|Nat|Prop|[0-9]{1,4}", x):
        return x
    if not isinstance(x, list):
        raise ValueError
    match x:
        case [op, a, b] if op in ("→", "∧", "∨", "↔", "=", " "):
            return f"({expression(a)} {op} {expression(b)})"
        case [q, v, t, b] if q in ("∀", "∃") and isinstance(v, str) and re.fullmatch("[A-Za-z]", v):
            return f"({q} {v} : {expression(t)}, {expression(b)})"
        case _:
            raise ValueError("unsupported term")


def prove(packet, lean, *, project=False, chain=False, stock=False, replay=False):
    import time
    from gauntlet_host.specialist import digest

    if (
        set(packet) != {"statement", "lemmas"}
        or not isinstance(packet["lemmas"], list)
        or len(packet["lemmas"]) > 8
        or len(set(packet["lemmas"])) != len(packet["lemmas"])
        or not set(packet["lemmas"]) <= LEMMAS
    ):
        raise ValueError
    target = expression(packet["statement"])
    names = ", ".join(packet["lemmas"])
    tactic = Path(__file__).with_name("FoundryStep.lean").read_text(encoding="utf8")
    mode = "both" if chain and project else "project" if project else "chain" if chain else "frozen"
    fallback = "" if stock else f"  | foundry_goal_search {mode} 32 [{names}]"
    source = (
        tactic
        + f"""
set_option autoImplicit false
theorem originalGoal : {target} := by
  intros
  first
  | solve_by_elim [{names}]
{fallback}
#check (originalGoal : {target})
#print originalGoal
#print axioms originalGoal
"""
    )
    if replay:
        source += f"def frozenTarget : Prop := {target}\n" + Path(__file__).with_name(
            "Replay.lean"
        ).read_text(encoding="utf8")
    meta = dict(
        source_revision=digest(source),
        policy="stock" if stock else mode,
        independent_replay="UNCONFIRMED" if replay else "OFF",
    )
    start = time.monotonic_ns()
    with tempfile.TemporaryDirectory() as tmp:
        Path(tmp, "Goal.lean").write_text(source, encoding="utf8")
        try:
            proc = subprocess.run(
                [str(lean), "Goal.lean"], cwd=tmp, capture_output=True, encoding="utf8", timeout=150
            )
        except subprocess.TimeoutExpired:
            return dict(
                status="TIMEOUT", target=target, lean_ns=time.monotonic_ns() - start, **meta
            )
    ok = (
        proc.returncode == 0
        and "'originalGoal' does not depend on any axioms" in proc.stdout
        and "sorry" not in proc.stdout
    )
    if replay:
        ok = ok and "FOUNDRY_REPLAY_OK" in proc.stdout.splitlines()
        if ok:
            meta["independent_replay"] = "PASSED"
    attempted = "FOUNDRY_ATTEMPTS" in proc.stdout
    return dict(
        status="CHECKED" if ok else "UNKNOWN",
        target=target,
        lean_ns=time.monotonic_ns() - start,
        winner=("fallback" if attempted else "stock") if ok else None,
        fallback_attempted=attempted,
        diagnostics=(proc.stdout + proc.stderr)[-3000:],
        **meta,
    )
