# Merged local specialist checklist

Starting point f230ad0. Keep the integration branch local. No agent, model, paid endpoint, installation, release or external research runtime dependency.

1. [x] Use one opt-in entry point and one receipt. Keep proposals, observations, native checks and final answers distinct. Cap elapsed time, candidate slots and actions. No automatic retries.
2. [x] Keep Lean siblings isolated. Feed real goal diagnostics to the next attempt. Require exact replay, check timeout behavior and preserve the submitted declaration.
3. [x] Have Mastermind construct new programs from observed grid residuals. Have Foundry check every demonstration. Include competing mapping directions, support inferred from the objects and geometric orientation. Use transformed examples as conditional stress tests. Record unsupported assumptions and disagreements. Preserve the model's supplied grid on inconclusive evidence.
4. [x] For interactive tasks, distinguish visible novelty from goal progress. Use the visible changes after each step to generate the next probe. Detect cycles, suppress repeats and charge every action.
5. [x] Test positive and negative controls first. Compare fixed and adaptive runs with equal resource ceilings. Preserve historical inputs and first submissions. Score the two exposed puzzles and SU15 as development regressions only. Run the full offline suite.
6. [x] Document what worked, what failed and the conditions for any future independent comparison. Keep model evaluation disabled.

The design borrows the idea of examining rival explanations with separate evidence. It runs entirely within Bastion. Difficulty is moderate for the shared loop and high for general rule synthesis. An offline gain on two exposed puzzles cannot establish superiority to other systems.

## What runs

The local command is `python -B -m gauntlet_host.cli merged --input packet.json`. Use `--trace` for the full receipt. The default view drops history. The receipt digest covers the full record before adding the digest itself. The seal covers only the exact final object. Request the fixed control with `--fixed`. Set `--slots` and `--seconds` for the cumulative candidate and elapsed-time limits. The clock rejects late results. A host game callback has to enforce its own interruption deadline. No provider is configured. The command cannot dispatch a game callback from JSON.

1. The adapter validates the packet. No scorer label or command is accepted in the packet.
2. Mastermind proposes a candidate. A local check returns the exact conflicts, goal or frame change. Only this observation can affect the next round. Every candidate consumes a slot. Each arm has its own history.
3. The advisory layer keeps a disagreement visible. A supplied draft remains byte-for-byte identical at the grid-row level. Suggestions are separate. No advice clears Soul, releases anything or authorizes execution.

### Static grids

```json
{"domain":"grid","examples":[{"x":["101"],"y":["111"]},{"x":["303"],"y":["333"]}],"query":["202"]}
```

The base language handles same-size digit grids, local gaps and rectangle legends. The adaptive path infers recolors and translations from the identity errors, then challenges legend orientation using reversal, object color frequencies and distance from the edge. Every candidate must match every original example. The synthesis space remains narrow. A slot-limited result only describes candidates actually checked.

For an optional stress test pass `--symmetry`. Each fitting rule gets both row and column reflection checks on each example. Mastermind's contrast planner groups the cached predictions by response pattern and selects the most discriminating axis per unit cost. The expected reflection behavior is an assumption. The conditional result requires agreement among all rules passing both checks. There is no guarantee that the task respects either reflection. With an optional `incumbent` array, the exact draft stays in `submission` and any different recommendation stays in `suggestion`. Without a draft, a disagreement defaults to withholding the grid.

### Lean and game

Use `{"domain":"lean","statement":["→","True","True"]}` with `--lean ABSOLUTE_PATH_TO_TRUSTED_LEAN`. Only the existing closed expression language is supported. Each tactic runs in a fresh process. The goal diagnostic drives the next template. The original declaration must match the frozen target, have no axioms and replay in a clean kernel environment. The fixed proof control is a short list of tactics.

For a game, the local host calls `gauntlet_host.merged.solve` with a packet containing `domain="game"`, `frame` and `moves`, and supplies a local `step(x,y)` callback separately. The adaptive adapter uses the existing Mastermind region constructor and prioritizes newly changed interior centers. It stops on no visible change, repeated visible state, level progress, invalid observation or exhaustion. This is a conservative point-action policy. Hidden state remains unknown. It cannot plan arbitrary action sequences.

See [the comparison protocol](JOINT_OFFLINE.md) for the commands and future independent evaluation. The updated grid replay allows 24 candidates and 60 seconds per arm. Fixed can exhaust its seven programs early. Reflection incurs extra local checks within a candidate. Compare actual work and wall time alongside the identical ceilings. Archived game moves are replay controls, not fresh competitors.

## Local qualification

The full suite passed 651 tests, including ten new controls. At equal two-attempt ceilings the adaptive Lean run closed one implication that fixed missed. The adaptive grid search withheld both exposed grids by default. Reflection selected the exact solution on dbff022c while faa9f03d remained unsupported. All four original drafts were preserved, including the correct high-effort answer on faa9f03d. These are separate policies. SU15 gained zero levels. The adaptive replay stopped after two actions. No comparison with another model or harness is established.
