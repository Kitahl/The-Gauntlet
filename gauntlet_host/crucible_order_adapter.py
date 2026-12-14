"""Opt-in, elaboration-first order adapter for the shared Lean proof loop."""

import json
from pathlib import Path

from .crucible_order import propose, unpack
from .crucible_vm import require
from .joint_lean import Lean
from .specialist import digest

# Lean 4.31 and 4.33 differ by a recursion-limit argument. Both forms
# use the original Init-only independent replay with checking enabled.
PORTABLE = """  let checked : Except Kernel.Exception Environment := by
    first
    | exact clean.addDeclCore 4000000 1024 decl none
    | exact clean.addDeclCore 4000000 decl none
  match checked with"""


class OrderBlueprint(Lean):
    def __init__(self, statement, compiler):
        self.statement = statement
        self.compiler = compiler
        self.plan = None
        _, self.target = unpack(statement)
        self.expected = statement
        root = Path(__file__).with_name("foundry")
        policy = (root / "Replay.lean").read_text(encoding="utf8")
        self.replay = "#print axioms originalGoal\n" + policy.replace(
            "  match clean.addDeclCore 4000000 1024 decl none with", PORTABLE
        )
        self.reader = (root / "OrderRead.lean").read_text(encoding="utf8")
        self.prelude = (
            f"def orderInput : Prop := {self.target}\n"
            + self.reader
            + """
open Lean in
run_cmd do
  let some (.defnInfo spec) := (← getEnv).find? `orderInput | throwError "missing input"
  Elab.Command.liftTermElabM do
    let view ← CrucibleRead.read spec.value
    logInfo m!"CRUCIBLE_ORDER {view.compress}"
"""
        )

    def generate(self, history, adaptive):
        if not history:
            return ["order_native"]
        if len(history) != 1 or history[0]["selected"] != "order_native":
            return []
        operands = history[0]["observation"].get("operands")
        if not operands:
            return []
        require(operands == self.expected, "elaborated operand mismatch")
        self.plan = propose(operands)
        return ["order_bridge"] if self.plan else []

    def restore(self, term):
        # Recreate code from the closed packet, never use saved tactic text.
        require(term in ("order_native", "order_bridge"))
        if term == "order_bridge":
            self.plan = propose(self.statement)
            require(self.plan is not None)

    def declaration(self, tactic):
        if tactic == "order_native":
            body = "intros\n  first | solve_by_elim | assumption"
        else:
            require(tactic == "order_bridge" and self.plan)
            body = self.plan["tactic"]
        return f"theorem originalGoal : {self.target} := by\n  {body}\n"

    def check(self, tactic, remaining):
        result = super().check(tactic, remaining)
        observed = result.pop("operand_read", None)
        if observed != self.expected or digest(observed) != digest(self.expected):
            return dict(state="UNKNOWN", reason="UNBOUND_OPERANDS", proof=None)
        result["operands"] = observed
        return result

    def observe(self, stdout):
        rows = [
            line.removeprefix("CRUCIBLE_ORDER ")
            for line in stdout.splitlines()
            if line.startswith("CRUCIBLE_ORDER ")
        ]
        if len(rows) == 1:
            try:
                return json.loads(rows[0])
            except ValueError:
                return None

    def finish(self, history, status):
        result = super().finish(history, status)
        result["blueprint"] = self.plan
        result["proof_digest"] = digest(result["proof"]) if result["proof"] else None
        if status == "EXHAUSTED":
            result.update(outcome="UNKNOWN", reason="NO_CHECKED_ORDER_ROUTE")
        return result
