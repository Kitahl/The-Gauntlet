# Crucible v1 • bounded construction and replay

Run from this checkout with Python 3.12 or later. All inputs are local. The existing merged endpoint keeps its defaults. The new modes use no models. No result grants execution, release or Soul authority.

```powershell
python -B -X utf8 -m gauntlet_host.cli merged --crucible --trace --input examples/crucible/pairs.json
python -B -X utf8 -m gauntlet_host.cli merged --crucible --trace --input examples/crucible/grid.json
python -B -X utf8 -m gauntlet_host.cli merged --crucible --trace --input examples/crucible/lean.json --slots 2 --seconds 150 --lean "$HOME/.elan/toolchains/leanprover--lean4---v4.33.1/bin/lean.exe"
python -B -X utf8 -m unittest discover -s tests -p test_crucible.py
```

Supply a trusted, absolute Lean executable for proofs. Use --fixed for the alternate order, keeping the same slots and seconds. Each slot covers one candidate check. A check may include several bounded deterministic operations. The time budget covers the shared loop including generation, checking and finalization. Timeouts withhold late results. The deadline is cooperative in Python. Lean has a subprocess timeout. Use an external supervisor for hard process containment. Input parsing and exporting receipts are outside the loop.

## What the adapters discover

**Pairs.** Input is a nonempty set of up to 12 distinct distances in 1..48, a maximum value N in 1..48 and optionally a list of 1..4096 positive integers at most N. Decide existence of a nonempty multiset on 1..N, with unlimited multiplicity, that can be partitioned separately into pairs at each distance. A supplied candidate is a suggestion. Mastermind chooses between tests of the minimum's possible mates. A failure refutes this candidate. If those tests pass, replay all remaining pairs. The smallest unused point must be a lower endpoint. This gives a forced original-domain check.

When 1 + sum(distances) fits, x times the product of the binomials is a witness. Otherwise let L be their polynomial LCM. Shift the minimum to 1 and divide by its multiplicity. Every feasible polynomial has the form x L H with H(0)=1 and degree at most N−1−deg L. For every i, each coefficient of H L/(1+x^i) must be nonnegative. This is a rational linear system. Any rational solution can be scaled to integer counts, because cardinality is free. Every proposed construction must reconstruct exactly for every offset. Exact elimination either constructs the coefficients or returns a combination of inequalities proving a negative constant. A negative degree bound also suffices. Cap breaches return UNKNOWN. A certificate depends on the encoding and the solver's exact arithmetic. It has no Lean proof status. No fixed cardinality, exact maximum, distinctness or optimum is implied.

**Reducing the pairing search.** After translating a feasible multiset so its minimum is 1, add its reflection under k ↦ N+1−k. Each pair is preserved with endpoints swapped. The sum has both endpoints and can be normalized again. The common factor L is reciprocal. Thus for d=N−1−deg L there is a feasible H with H[j]=H[d−j] whenever any solution exists. This argument depends on unrestricted multiplicity. It does not apply to a given candidate or to arbitrary grid symmetries.

For d≥2, fold equal coefficients into one variable. Solve first with no constraints. Add the most violated row at each step, checking all rows before returning a witness. Allow 10 free variables after folding, 64 checks and 12,000 elimination pairs across refinements, under the original deadline. A negative result must pass the original checker. For each weighted folded row, add the original and reversed rows with that weight. Their weighted sum has equal negative endpoints and zero interior. Add the nonnegative highest-coefficient constraint to cancel the far endpoint. Replay this certificate against the original, unfolded inequalities. The projection trace records the parameter map, selected row indices, signed violations and work. Exceeding a bound returns UNKNOWN.

**Lean.** Try assumption first. After an observed failure, decompose the closed positive propositional fragment with implication chains and conjunctions. The joint premise search shortlists compatible sets. Build ordered local facts from actual inputs, using projections and conjunction intro. Cyclic support alone creates no fact. Missing inputs remain in the blueprint. Only the exact target checked with Replay.lean in a fresh Lean process can return a proof. An attempt that never reached closure may still show a proposed blueprint.

**Grids.** Infer one foreground translation and a common color substitution from the demonstration conflicts. Replay the composition on every example. Withhold this route for clipped query cells or unseen foreground colors. Retain other rules and group identical predictions. A grid is always a demonstration hypothesis. A supplied incumbent is preserved on disagreement. No hidden output is accepted.

When a common motion with recoloring is unavailable, try a rigid displacement per foreground color. Infer the vector for each color from the demonstrations and require all its points to match under that vector every time it appears. Render simultaneously. Each occupied destination must identify one source. If two sources collide, return both coordinates and the destination in the unresolved record. Unknown colors and out-of-bounds placements withhold this rule too. Other rules keep their own semantics. This is a constrained program generator, with no assumption that colors always identify objects.

Use --trace to inspect the exact candidates, observations and selected actions. In compact mode the Crucible receipt includes a digest of the full receipt and another of the history. These fingerprints detect changes relative to a trusted copy. They do not authenticate authorship. Store the full receipt for replay. Existing merged feedback and game handling remain available without --crucible.
