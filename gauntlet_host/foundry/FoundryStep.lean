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

-- Forward facts are kernel terms from this goal's local context. The set is
-- local to this invocation. Never unify a shared witness during saturation.
private def enrich (g : MVarId) (ledger : Ledger) (limit : Nat)
    (project chain : Bool) : TacticM MVarId := g.withContext do
  let mut facts : Array (Expr × Expr) := #[]
  let mut known : Std.HashSet Expr := {}
  for d in (← getLCtx) do
    if d.isImplementationDetail then continue
    let ty ← instantiateMVars d.type
    if ty.hasMVar || known.contains ty || !(← isProp ty) then continue
    known := known.insert ty
    facts := facts.push (ty,d.toExpr)
  let mut current := g
  let mut i := 0
  while i < facts.size && (← ledger.get).size < limit do
    let (ty,v) := facts[i]!
    i := i + 1
    let mut pending : Array (Name × Expr) := #[]
    if project && ty.isAppOfArity ``And 2 then
      pending := pending.push (``And.left, ← mkAppM ``And.left #[v])
      pending := pending.push (``And.right, ← mkAppM ``And.right #[v])
    -- Process each ordered pair when its later fact arrives. Only
    -- nondependent arrows with an exact domain can grow the closure.
    if chain then
      for j in [:i] do
        let (other, w) := facts[j]!
        if ty.isArrow && ty.bindingDomain! == other then
          pending := pending.push (`forward, mkApp v w)
        if i != j+1 && other.isArrow && other.bindingDomain! == ty then
          pending := pending.push (`forward, mkApp w v)
    for (action, value) in pending do
      if (← ledger.get).size ≥ limit then break
      let result ← inferType value
      if result.hasMVar || known.contains result then continue
      ledger.modify (·.push ⟨action,"derived"⟩)
      let (_,next) ← current.note (← mkFreshUserName `fact) value (some result)
      known := known.insert result
      facts := facts.push (result,value)
      current := next
  return current

partial def run (opts : Array Name) (frozen : List Name) (adaptive : Bool)
    (limit : Nat) (ledger : Ledger) (chargeLocals : Bool := true) : TacticM Unit := do
  let pending ← getUnsolvedGoals
  let goal :: more := pending | setGoals []; return
  setGoals pending
  -- Each local may instantiate a shared witness differently. Restore all
  -- metavariables and siblings when the remainder of a branch fails.
  let locals ← goal.withContext do getLCtx
  for decl in locals do
    if decl.isImplementationDetail then continue
    let st ← saveState
    let idx := (← ledger.get).size
    try
      let matched ← goal.withContext do isDefEq (← goal.getType) decl.type
      if matched then
        if chargeLocals then
          if idx ≥ limit then throwError "local fuel exhausted"
          ledger.modify (·.push ⟨`localFact, "used"⟩)
        goal.assign decl.toExpr
        setGoals more
        run opts frozen adaptive limit ledger chargeLocals
        return
    catch _ =>
      if chargeLocals && idx < (← ledger.get).size then
        ledger.modify (·.set! idx ⟨`localFact,"backtracked"⟩)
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
      run opts frozen adaptive limit ledger chargeLocals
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
    let project := mode.getId == `project || mode.getId == `both
    let chain := mode.getId == `chain || mode.getId == `both
    unless adaptive || project || chain || mode.getId == `frozen do throwError "unknown Foundry mode"
    let ledger ← IO.mkRef #[]
    let goal ← getMainGoal
    let initial ← goal.withContext do instantiateMVars (← goal.getType)
    let ordered ← rank opts initial
    let st ← saveState
    let ok ← do
      try
        if project || chain then
          let g ← enrich goal ledger limit.getNat project chain
          setGoals (g :: (← getGoals).drop 1)
        -- Unconstrained backward elimination can grow an endless tower of
        -- guessed conjunctions. Only project actual locals in project mode.
        let actions := if project then ordered.filter (fun n => n != ``And.left && n != ``And.right) else ordered
        run opts actions adaptive limit.getNat ledger (project || chain)
        pure true
      catch _ =>
        st.restore
        pure false
    let path := (← ledger.get).map (fun s => s.candidate.toString ++ ":" ++ s.outcome)
    logInfo m!"FOUNDRY_ATTEMPTS {toJson path |>.compress}"
    unless ok do throwError "FOUNDRY_NO_PROOF_AT_CAP"
end FoundryStep
