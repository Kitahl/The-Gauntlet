# Foundry submission and Mastermind feedback

These are opt-in parts of the Bastion host. They do not change the installed tools or give the worker execution, release or Soul authority. The host must supply the intended problem. A packet digest binds the answer to that packet, without establishing that it faithfully represents a separate chat message.

## Foundry

Use `python -B -m gauntlet_host.cli foundry prove --input goal.json --lean <absolute-lean> --stock --replay --export-proof`. For the existing local fallback use `--project --chain` in place of `--stock`. Stock still runs first. Export requires replay. The host reads the trusted compiler's full declaration output, re-elaborates the printed term against the original target in a separate file, and repeats kernel replay with only Init. Both launches share 150 seconds. A print or replay failure yields no answer. No worker text enters Lean. This uses the same trusted compiler twice. It is not an independent implementation of the kernel. See [Lean proof validation](https://lean-lang.org/doc/reference/latest/ValidatingProofs/).

Use `python -B -m gauntlet_host.cli foundry order --input order.json` for an all-different problem. For example

```json
{"ordering":{"items":["m","n","p"],"constraints":[["before","m","n"],["offset","n","p",1]],"query":{"at":2}}}
```

Positions are one-based. Offset means position of the second item minus position of the first. Other constraints include `["at","p",3]` and `["distance","m","p",2]`. Query by position or use `{"position":"m"}`. At most eight items, 64 clauses and 120,000 search nodes. The DFS checks all satisfying permutations, with pruning. Only a singleton projection after a complete search yields an answer. Multiple orders may have that same answer. See [all-different constraints](https://docs.minizinc.dev/zh-cn/2.5.1/lib-globals.html).

Alternatively use `{"ordering":{"question":"..."}}` with a complete controlled-English inventory, facts on one axis and one option per item querying the same position. The grammar accepts spatial order, age or finishing rank. It rejects unfamiliar clauses and ambiguous option mappings. See tests/test_foundry_submission.py. This is a limited parser. Verification covers the parsed constraints.

Bastion `run` takes the existing `--specialist-input FILE --advice-log NEW_FILE --consistent-answer`. For proofs include `--kind PROOF --specialist-lean ABSOLUTE_PATH` and optionally `--local-chain --local-project`. The same finish hook returns the replayed declaration or unique projected answer with a receipt after the worker succeeds on the matching task. A changed input invalidates the choice. Compact advice does not force the worker to copy the proof. The usual finalizer still runs.

## Mastermind

The original contrast plan remains available. For adaptive experiments supply only `contrast_plan` and `feedback`. Use `python -B -m gauntlet_host.cli diagnose --consistent --input packet.json` or the same Bastion input flags. The CLI replays observations and proposes one next test. It never executes commands from packets.

- Keep the original hypotheses, predictions, preexisting observations and starting remaining budget fixed. Map each probe ID to a stable action ID in `feedback.actions`. Use the same ID for aliases. Set `initial` to `gauntlet_host.specialist.digest(initial_visible_state)`. Begin with empty `events`.
- Supply zero to four features with an ID, positive integer cost and integer predictions per hypothesis in `values`. Null means unknown. For a tie, no split or a split below floor(n²/4), compare thresholds between distinct predictions against the existing winner. Rank by known opposite pairs per cost, then cheaper cost. Keep the original on an exact tie. Missing predictions never count as disagreements. A missing distinction requests new information. It does not create a sensor.
- Use `gauntlet_host.diagnose.feedback.run_observed(packet, initial, observe, steps=4)` for a fresh host-controlled sequence. The trusted caller authorizes and bounds its own sensor calls. The callback gets the selected test and returns a reading and a comparable post-action snapshot. Use an integer for a generated threshold and MET or NOT_MET for an existing binary probe. TIMEOUT, ERROR and NOT_MEASURED eliminate nothing. A lost snapshot stops the sequence. Each attempt costs its declared units even on failure.
- The returned packet can be replayed by the CLI. Each event contains request, reading, after and reference. The reference is the digest of [request, reading, after]. These hashes check consistency, not authenticity. Treat caller-reported readings as conditional evidence. Never read worker prose as a measurement. One survivor remains unproven. An empty set stops as MODEL_MISSPECIFIED. The separate original fault-model revision path requires its own declared detection table.
- For an existing sequence of unit-cost moves, use `gauntlet_host.diagnose.progress.guarded_batch(actions, initial, observe, budget=12, replan=policy)`. Return the visible snapshot from observe. The optional policy receives the receipt, before and after snapshots and remaining budget after every step. Its list replaces the unused tail. Exclude time and spend from snapshots. Repeating an unchanged action in the same visible state interrupts dispatch. A static display says nothing conclusive about hidden progress. This is a host adapter, not a global hook on arbitrary Hermes calls.

See tests/test_experiment_feedback.py for executable examples. The design uses a bounded one-step heuristic informed by [active learning](https://www.cs.cmu.edu/~dgolovin/papers/nips10.pdf) and [continual planning](https://gki.informatik.uni-freiburg.de/papers/brenner-nebel06.pdf). No probabilistic performance guarantee is assumed.
