# Crucible solver writer

Local opt-in on branch codex/crucible-obligations-1213. The code revision is d3a2b61c30cdb9928a06f2c6f7ed7fb8584c3778. The normal specialist installation stays separate. No automatic model dispatch or authority.

## Run

In the isolated repository, with Python 3.12, use a fresh output directory. Each save creates a new file.

```powershell
python -B -m gauntlet_host.cli merged --crucible --input examples/crucible/writer.json --slots 24 --seconds 15 --save first.json
python -B -m gauntlet_host.cli merged --crucible --input examples/crucible/reuse.json --reopen first.json --save second.json
python -B -m gauntlet_host.cli merged --crucible --input examples/crucible/transition.json --trace
```

The first example learns a numerical function. The second submits the exact saved function to new examples. A replay failure blocks the candidate. To retain several programs, keep their complete source artifacts in programs. Their SHA-256 digest binds exact JSON string bytes using the specialist digest convention. It does not certify the author. The command rechecks all demonstrations. Never accept an output on the basis of a digest.

## What is generated

- Grid inputs use the existing examples and query arrays of digit strings, synthesize true, evolve guided and writer plain or feedback. Original checks and synthesis precede the writer. Resizing tasks can reach coordinate synthesis after 16 checks. For aligned grids the writer enters at the previous evolution boundary. Changed cells are grouped by input and output colors, converted to relative coordinates and compiled into a function that reads the original array and writes a fresh copy. An alternative generator infers coordinate projections and conditional pixel programs. Feedback also prioritizes the first failed change and can learn guards against extra writes. Every proposal must replay. Old finite edits can use remaining slots.
- Induction accepts integer or integer-vector examples and query. It searches bounded expression trees, merging identical observed values. The first numerical fit is a hypothesis. It may be wrong on other inputs. Arbitrary word problems and general text interpretation require a separate proposer and checker.
- Transition accepts observed states, one action per adjacent state pair, a list of moves, depth and goal. Programs map state concatenated with action to next state. Breadth-first simulation explores up to 256 transitions per accepted program and up to eight moves. Different next moves, an incomplete model or a missing path withhold advice. Call again with the actual observation. No actions execute. No latent state discovery or general ARC-3 emulator is claimed.
- Lean uses the existing proof constructor and Foundry replay. On VERIFIED the full receipt contains lean_advice. On reopen the identity, exact original goal and proof must match. Only the locally reconstructed allowed tactic executes. The consumer must run its own checker and dependency policy.

## A separate program author

For grid or induction, use writer external and --exchange. The host prints one JSON request per turn with schema, attempt, examples, query and previous observation. An attached author returns a line with request equal to digest(request_object) and source equal to a program string or null to stop. Use gauntlet_host.specialist.digest. The final line is the result. Alternately use solve(packet, crucible=True, proposer=callback) with a trusted local callback accepting a request and remaining seconds. Its return value is source or None. The callback must enforce its own timeout. No provider is included. Caller tokens and costs remain unknown. A future paid comparison must use the existing provider ledger over every call and retry. No benchmark or caller is authorized by this interface.

For an assistant that cannot hold an interactive pipe open, construct a list of proposals as programs=[artifact(source)] using gauntlet_host.crucible_writer.artifact. Supply revisions and previous attempts together under one slot limit. Do not count the supplied code as autonomously generated. Repeated CLI runs each have a separate budget.

## Program language

Define solve(x). Grid input is a rectangular integer matrix. Return a matrix of digits for a grid, otherwise an integer or integer array. Helpers, scalar assignment, indexed integer writes, positive or negative range steps, if/else, return, arithmetic (+ - * // %), single comparisons, and/or/not and the functions clone, array(length,fill), matrix(height,width,fill), min, max, abs and len are supported. The interpreter accepts no imports, attributes, host code execution or host data access. Bounds include 8,192 source characters, 1,200 syntax nodes, 12 stack frames, 32,768 allocation units and 350,000 interpreter ticks per example or query. Simulation uses 12,000 ticks per transition. Use an outer process limit for total CPU and wall time. This is a restricted interpreter in the host process. It has not been certified for untrusted public submissions.

## Cost and evidence

Every checked candidate consumes a slot. Expression enumeration, local statistics and partial samples consume time but are not counted as complete candidate replays. A deadline is not a mathematical refutation. The compact projection has a full_digest reference. --save writes the full history with source text and proposal origin. --trace prints it. Only demonstration agreement permits a grid prediction. Differing survivors stay visible, and the original incumbent has priority. The result is always advisory. No model weights, installed policy, evidence stores or Soul checks change.
