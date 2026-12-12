import Lean
open Lean Meta Elab Tactic

namespace FoundryStep

structure Decision where
  candidate : Name
  outcome : String
  deriving Inhabited

abbrev Ledger := IO.Ref (Array Decision)

partial def resultType (ty : Expr) : Expr :=
  match ty with
  | .forallE _ _ body _ => resultType body
  | .mdata _ t => resultType t
  | t => t

def key (goal ty : Expr) : Nat :=
  let ret := resultType ty
  let head := if (goal.getAppFn.constName?).isSome &&
    goal.getAppFn.constName? == ret.getAppFn.constName? then 100 else 0
  let xs := goal.getUsedConstants
  let ys := ret.getUsedConstants
  head + (xs.filter (fun x => ys.contains x)).size

def rank (opts : Array Name) (target : Expr) : TacticM (List Name) := do
  let env ← getEnv
  let pairs := opts.map fun n => (n, ((env.find? n).map (fun ci => key target ci.type)).getD 0)
  return (pairs.toList.mergeSort (fun a b => a.2 ≥ b.2)).map (·.1)

partial def run (opts : Array Name) (frozen : List Name) (adaptive : Bool)
    (limit : Nat) (ledger : Ledger) : TacticM Unit := do
  let pending ← getUnsolvedGoals
  let goal :: more := pending | setGoals []; return
  setGoals pending
  -- Each local may instantiate a shared witness differently. Restore all
  -- metavariables and siblings when the remainder of a branch fails.
  let locals ← goal.withContext do getLCtx
  for decl in locals do
    if decl.isImplementationDetail then continue
    let st ← saveState
    try
      let matched ← goal.withContext do isDefEq (← goal.getType) decl.type
      if matched then
        goal.assign decl.toExpr
        setGoals more
        run opts frozen adaptive limit ledger
        return
    catch _ => pure ()
    st.restore
  let curr ← goal.withContext do instantiateMVars (← goal.getType)
  let ranked ← if adaptive then rank opts curr else pure frozen
  for n in ranked do
    if (← ledger.get).size ≥ limit then break
    let st ← saveState
    let idx := (← ledger.get).size
    ledger.modify (·.push ⟨n,"not_applicable"⟩)
    try
      let fresh ← goal.withContext do goal.apply (← mkConstWithFreshMVarLevels n)
      ledger.modify (fun entries => entries.set! idx ⟨n,"applicable"⟩)
      setGoals (fresh ++ more)
      run opts frozen adaptive limit ledger
      return
    catch _ =>
      ledger.modify fun entries =>
        if entries[idx]!.outcome == "applicable" then
          entries.set! idx ⟨n,"backtracked"⟩
        else entries
      st.restore
  throwError "No checked route at the fixed application cap"

syntax "foundry_goal_search " ident num "[" ident,* "]" : tactic

elab_rules : tactic
  | `(tactic| foundry_goal_search $mode:ident $limit:num [$names:ident,*]) => do
    let opts ← names.getElems.mapM fun n => realizeGlobalConstNoOverloadWithInfo n
    let adaptive := mode.getId == `adaptive
    unless adaptive || mode.getId == `frozen do throwError "unknown Foundry mode"
    let ledger ← IO.mkRef #[]
    let goal ← getMainGoal
    let initial ← goal.withContext do instantiateMVars (← goal.getType)
    let ordered ← rank opts initial
    let st ← saveState
    let ok ← do
      try
        run opts ordered adaptive limit.getNat ledger
        pure true
      catch _ =>
        st.restore
        pure false
    let path := (← ledger.get).map (fun s => s.candidate.toString ++ ":" ++ s.outcome)
    logInfo m!"FOUNDRY_ATTEMPTS {toJson path |>.compress}"
    unless ok do throwError "FOUNDRY_NO_PROOF_AT_CAP"
end FoundryStep
