# FOIL R4 in Bastion

The parent includes one row for each pending obligation. A row contains its ID
and a zero-based index into a list of shared profiles. Each profile names a
verifier, suggested capabilities and state. Only identical profiles share an
index. The worker checks the task revision and pending IDs. It rejects overflow
instead of dropping rows. Limits remain 2,048 characters for advice and 4,096
for status. Advice grants no permission and cannot clear an obligation.

## Native checks

Use `tools/soul_runtime.py start --exact-evidence --goal ...` for a new exact
task. For individual checks, `add` accepts the four fields together via
`--target`, `--artifact-revision`, `--verifier` and `--check-epoch`.
The target is a project-relative file. The revision is its SHA-256. Change
the epoch to require a new check. Exact details belong in `obligation-get`.
Legacy tasks retain their previous policy unless explicitly scoped. No
historical result gains a binding on migration.

* Mind accepts `PROOF` for `mind:exact-arithmetic-equality.v1`. Use a JSON file
  with string fields `left` and `right` and the literal claim `(left) == (right)`
  with the expressions substituted. Run `tools/mind_runtime.py --root ROOT TASK_ID OBLIGATION_ID`.
  The gate reevaluates the bounded rational expression.
* Power accepts `ENGINEERING`. The trusted owner creates a VerificationPlan
  with the assigned obligation ID and registers `power_runtime:` plus the plan
  digest in the obligation's `metadata.exact_evidence` before calling
  `run_bound_plan(root, plan, task_id=...)`. Use the existing task lock for
  registration. The gate checks the recorded results and current file revision.
  It does not rerun commands or prove that the chosen tests cover the claim.
  The owner controls the plan and the local evidence store.

Unregistered native verifiers remain unresolved under exact policy. No live
tasks are migrated, released or assigned new permissions by this change.

## Qualification

Run the phase fixtures in separate fresh worktrees with the pinned Hermes
dependency and the Bastion environment. Use `.github/token100_verify.py --output PATH`
for a two-turn loopback test. It checks the first request, batched refresh,
session continuity and the absence of canonical writes. It cannot measure
model accuracy. The optional short prompt in `experiments/foil-r4/foil`
is for an isolated comparison. The normal Counterform skill remains in place.
