"""Closed Lean proposition fragment. Never splice caller tactics or commands."""

import re
import subprocess
import tempfile
import time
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


def _export(stdout, target, lean, tmp, start, replay_code):
    """Recheck the exact transport text in isolation. Only trusted Lean output enters here."""
    from gauntlet_host.specialist import digest

    block = stdout.partition("theorem originalGoal :")[2]
    term, marker, _ = block.partition("'originalGoal' does not depend on any axioms")
    term = term.rpartition(":=")[2].strip() if ":=" in term else ""
    if not marker or not term or len(term) > 16384:
        return None
    declaration = f"theorem originalGoal : {target} :=\n{term}\n"
    source = (
        "import Lean\nset_option autoImplicit false\n"
        + declaration
        + f"def frozenTarget : Prop := {target}\n"
        + replay_code
    )
    Path(tmp, "Transport.lean").write_text(source, encoding="utf8")
    remaining = 150 - (time.monotonic_ns() - start) / 1e9
    if remaining <= 0:
        raise subprocess.TimeoutExpired("transport", 150)
    check = subprocess.run(
        [str(lean), "Transport.lean"],
        cwd=tmp,
        capture_output=True,
        encoding="utf8",
        timeout=remaining,
    )
    if check.returncode or "FOUNDRY_REPLAY_OK" not in check.stdout.splitlines():
        return None
    return dict(declaration=declaration, digest=digest(declaration), replay="PASSED")


def prove(packet, lean, *, project=False, chain=False, stock=False, replay=False, export=False):
    from gauntlet_host.specialist import digest

    if export and not replay:
        raise ValueError("export requires replay")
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
        replay_code = Path(__file__).with_name("Replay.lean").read_text(encoding="utf8")
        source += f"def frozenTarget : Prop := {target}\n" + replay_code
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
            if export and not proc.returncode and "FOUNDRY_REPLAY_OK" in proc.stdout.splitlines():
                meta["proof"] = _export(proc.stdout, target, lean, tmp, start, replay_code)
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
    if export:
        if not ok:
            meta.pop("proof", None)
        ok = ok and bool(meta.get("proof"))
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
