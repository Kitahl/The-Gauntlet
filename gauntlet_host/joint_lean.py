"""Closed propositional candidate construction. Each sibling gets a fresh Lean process."""

import re
import subprocess
import tempfile
from pathlib import Path

from .foundry.goals import expression
from .specialist import digest


class Lean:
    def __init__(self, statement, compiler):
        self.target = expression(statement)
        self.compiler = compiler
        self.replay = (
            Path(__file__).with_name("foundry").joinpath("Replay.lean").read_text(encoding="utf8")
        )

    def generate(self, history, adaptive):
        options = ["assumption", "constructor <;> assumption", "solve_by_elim"]
        if adaptive and history:
            diagnostic = history[-1]["observation"]["diagnostic"].replace("✝", "")
            # Only closed tactic templates. Never splice diagnostics into code.
            goals = re.findall(r"⊢ ([A-Z])\s*$", diagnostic, re.M)
            if goals and any(
                re.search(r": [A-Z] → " + g + r"\s*$", diagnostic, re.M) for g in goals
            ):
                options.insert(0, "solve_by_elim (maxDepth := 4)")
            elif "⊢" in diagnostic and "∧" in diagnostic:
                options.insert(0, "constructor <;> solve_by_elim")
        return [c for c in options if c not in [r["selected"] for r in history]]

    def select(self, candidates, history):
        return candidates[0]

    def declaration(self, tactic):
        return f"theorem originalGoal : {self.target} := by\n  intros\n  {tactic}\n"

    prelude = ""

    def observe(self, stdout):
        return None

    def check(self, tactic, remaining):
        declaration = self.declaration(tactic)
        source = (
            "import Lean\nset_option autoImplicit false\n"
            + self.prelude
            + declaration
            + f"def frozenTarget : Prop := {self.target}\n"
            + self.replay
        )
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "Candidate.lean").write_text(source, encoding="utf8")
            try:
                p = subprocess.run(
                    [self.compiler, "Candidate.lean"],
                    cwd=tmp,
                    capture_output=True,
                    encoding="utf8",
                    timeout=remaining,
                )
            except subprocess.TimeoutExpired as exc:
                raise TimeoutError from exc
        ok = p.returncode == 0 and "FOUNDRY_REPLAY_OK" in p.stdout.splitlines()
        diag = (p.stdout + p.stderr)[-4096:]
        result = dict(
            state="VERIFIED" if ok else "OBSERVED" if "⊢" in diag else "UNKNOWN",
            terminal=ok,
            diagnostic=diag,
            source_hash=digest(source),
            proof=declaration if ok else None,
        )

        if self.prelude:
            result["operand_read"] = self.observe(p.stdout)
        return result

    def finish(self, history, status):
        return dict(
            target=self.target,
            proof=history[-1]["observation"].get("proof") if status == "VERIFIED" else None,
        )
