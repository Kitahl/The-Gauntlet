set_option autoImplicit false
theorem originalGoal : ∀ P Q : Type → Prop, P Nat → P Int → Q Int → ∃ T : Type, P T ∧ Q T := by
  intro P Q n i q
  foundry_goal_search both 32 [Exists.intro,And.intro]
#print originalGoal
def frozenTarget : Prop := ∀ P Q : Type → Prop, P Nat → P Int → Q Int → ∃ T : Type, P T ∧ Q T
