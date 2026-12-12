set_option autoImplicit false
theorem originalGoal : ∀ P Q : Type → Prop, P Nat → P Int → Q Int → ∃ T : Type, P T ∧ Q T := by
  intro P Q n i q
  -- The fourth attempt commits Nat. No fuel remains to repair its sibling.
  run_tac
    let st ← Lean.Elab.Tactic.saveState
    let before ← Lean.Elab.Tactic.getGoals
    let ledger ← IO.mkRef #[]
    let failed ← try
      FoundryStep.run #[``Exists.intro, ``And.intro] [``Exists.intro, ``And.intro] false 4 ledger
      pure false
    catch _ =>
      st.restore
      pure true
    let entries ← ledger.get
    unless failed && entries.size == 4 && entries[3]!.outcome == "backtracked" do
      throwError "expected a failed charged branch"
    unless (← Lean.Elab.Tactic.getGoals) == before && !(← before.head!.isAssigned) do
      throwError "leaked goal assignment"
    logInfo "FOUNDRY_BUDGET_RESTORED_4"
  exact ⟨Int,i,q⟩
def frozenTarget : Prop := ∀ P Q : Type → Prop, P Nat → P Int → Q Int → ∃ T : Type, P T ∧ Q T
