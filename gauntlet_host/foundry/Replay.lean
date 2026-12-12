-- Host appends this check to closed, generated declarations only.
open Lean in
run_cmd do
  let env ← getEnv
  let some (.thmInfo proof) := env.find? `originalGoal | throwError "missing proof"
  let some (.defnInfo spec) := env.find? `frozenTarget | throwError "missing target"
  unless proof.type == spec.value do throwError "target changed"
  unless (← collectAxioms `originalGoal).isEmpty do throwError "axiom dependency"
  -- No candidate, wrapper or solver declarations exist in this fresh environment.
  let clean ← Lean.importModules #[{module := `Init}] {}
  let decl := Declaration.thmDecl {
    name := `replayedGoal, levelParams := [], type := spec.value, value := proof.value }
  match clean.addDeclCore 4000000 1024 decl none with
  | .error _ => throwError "independent kernel replay failed"
  | .ok _ => logInfo "FOUNDRY_REPLAY_OK"
