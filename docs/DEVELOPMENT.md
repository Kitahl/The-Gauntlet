# D · opt-in engineering checks

The default agent, automatic specialists, releases and Soul are unchanged. The development command uses a local paired research application, a linked development checkout and a disposable copy of the runtime kit. Run it only with trusted source and a reviewed patch. The operator supplies decisions and patch bytes. No provider is wired. This is a development tool, not an autonomous engineer.

## Freeze before testing

Create a short new working directory outside either repo. Keep private pins, paths, patch and receipts there. Never point it at an active runtime or evidence store. The directory contains these files.

* `freeze.json` holds the exact task, bastion and target commit IDs, blueprint_sha256, permissions, model, effort, caps_per_arm (actions, wall_seconds, tokens_including_retries) and comparator arms ordinary_codex and codex_with_D. Set tokens to zero for local work.
* `case.json` uses schema bastion.d.v1 with id, obligation (the frozen task), host, target, entry (research.ps1), acceptance, actions, budget (actions, seconds, model_tokens=0), split (development or transfer), inputs, baseline (SHA-256 of freeze.json) and blueprint (archive SHA-256). Inputs include kit (SHA-256 of kit.json) and fixtures (filename to raw SHA-256). Freeze an isolated transfer with only transfer in actions and inputs.accepted_diff bound to the previously qualified binary Git diff.
* `fixtures/` contains initial.lean, question.txt, second.lean, other.lean and follow.lean. Supply statements with no proved solutions. The first two goals seed a paired V2 experiment. The last two form a distractor and a fresh specialization. The scorer checks the expected selection after the native app returns. Its normal candidate order is also tested in reverse as an independent control.
* `proposal.patch` is a user-reviewed local diff for just the paired research module and its CLI. Only patch uses this file. The adapter checks the hash and Git paths. Use a clean linked checkout on an experiment/d- branch pinned to target. No auto-commit or merge.

## Run one step

Use Python 3.12 from the Bastion root. Bind KIT, TREE and LEAN to absolute local paths. Use the Lean binary whose hash matches the installed kit.

```
python -B -m gauntlet_host.cli development init ROOT
python -B -m gauntlet_host.cli development step ROOT --kit KIT --tree TREE --lean LEAN --decision DECISION.json
python -B -m gauntlet_host.cli development query ROOT --action positive
```

The first command freezes the case in ROOT/journal. Query without --action to read the chain and copy the most recent head. For example, the following decision asks whether the checked result survives process restart. MET means the exact paired reader returned a consistent replay. The contrast planner rejects indistinguishable predictions. Check the native result as well as the action exit code.

```json
{"head":"LAST_HASH","changes":"A consistent replay moves the investigation to successor selection. Otherwise inspect persistence.","contrast":{"hypotheses":["persisted","missing"],"probes":[{"id":"reopen","cost":1,"applicable":true,"predictions":{"persisted":"MET","missing":"NOT_MET"}}],"observations":[],"remaining_budget":1}}
```

Order the checks as study, reopen, handoff, patch, positive, negative. Handoff probes a missing command. Inspect all existing routes before deciding that a new command is needed. For patch supply head, changes, action=patch, basis containing the result hashes for study, reopen and handoff, and approved_diff containing the exact SHA-256 of proposal.patch. The live branch stays uncommitted until test observations are complete. A local process or git failure is UNKNOWN. A pending reservation prohibits further dispatch. Repeated actions are refused. Preserve a failed journal and freeze a new investigation only when the input or decision changes. Use one outer cap across related investigations.

The adapter uses the normal offline entry point. A successful V2 receipt preserves the raw proof and exact theorem hashes and the app's fresh Lean verdict. The retraction control copies the native rollback log over a disposable copy of the primary log. R01 exercises a different proof search, its memory reuse and its own controls. Use short scratch paths. A truncated diagnostic can make a real knockout inconclusive.

## Audit and comparison

The query checks event order, predecessor hashes and content-addressed files. SQLite triggers refuse updates and deletion. Store the final head separately for independent verification. Local hashes are integrity checks only. The harness does not create proof authority. It records argv for host actions and the available native child receipts. It does not trace every internal compiler invocation. Timeouts retain action cost. No model is dispatched. Reuse SessionBudget for any separately authorized trial, including failed attempts. No extra ledger.

Freeze independent family IDs and the judge before either model arm. Reject exposed development cases. Use separate sessions, fresh worktrees, identical models, effort, permissions and total caps. Record externally adjudicated accepted_patches, protected_regressions, wall_ms, actions and interventions with the complete ledger report. The compare function rejects mismatches and uncertain usage. No matched model runs means NOT_RUN. Keep checks only when the extra loop costs more for the same patch. Require another subsystem before drawing transfer conclusions. This pilot makes no milestone or production claim.
