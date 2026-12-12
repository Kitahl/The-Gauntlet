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


def prove(packet, lean):
    if (
        set(packet) != {"statement", "lemmas"}
        or not isinstance(packet["lemmas"], list)
        or len(packet["lemmas"]) > 8
        or not set(packet["lemmas"]) <= LEMMAS
    ):
        raise ValueError
    target = expression(packet["statement"])
    names = ", ".join(packet["lemmas"])
    tactic = Path(__file__).with_name("FoundryStep.lean").read_text(encoding="utf8")
    source = (
        tactic
        + f"""
set_option autoImplicit false
theorem originalGoal : {target} := by
  intros
  first
  | solve_by_elim [{names}]
  | foundry_goal_search frozen 32 [{names}]
#check (originalGoal : {target})
#print originalGoal
#print axioms originalGoal
"""
    )
    with tempfile.TemporaryDirectory() as tmp:
        Path(tmp, "Goal.lean").write_text(source, encoding="utf8")
        try:
            proc = subprocess.run(
                [str(lean), "Goal.lean"], cwd=tmp, capture_output=True, encoding="utf8", timeout=150
            )
        except subprocess.TimeoutExpired:
            return dict(status="TIMEOUT", target=target)
    ok = (
        proc.returncode == 0
        and "'originalGoal' does not depend on any axioms" in proc.stdout
        and "sorry" not in proc.stdout
    )
    return dict(
        status="CHECKED" if ok else "UNKNOWN",
        target=target,
        diagnostics=(proc.stdout + proc.stderr)[-1800:],
    )
