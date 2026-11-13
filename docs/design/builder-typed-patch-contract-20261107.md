# Builder typed proposal contract

This is a proposal transformation contract, not an execution or persistence API.
Runtime `/v1/builder/plan` retains `builder-plan-v1` with complete `draft` output.
Signed human scope, current observation digest, complete input digest, revision
checking, save/preflight authorization and confirmation remain outside model trust.

## Explicit selection

`RUNTIME_BUILDER_MODEL=qwen2.5-7b` selects the independent approved planner lock.
`RUNTIME_BUILDER_PLANNING_POLICY=builder-typed-patch-v2` selects the current
operation candidate; `builder-typed-patch-v1` retains its historical prompt.
Omitting the latter retains historical `full-snapshot-v1`; unknown values fail.
This does not select the 7B planner as the user's execution model.

Raw output has exactly `decision`, `operations`, and `question`. A proposal has
1–16 operations and null question. Clarification has no operations and a nonempty
question. Refusal has no operations and null question. No JSON repair or retries.

| Operation | Payload | Meaning |
| --- | --- | --- |
| `set` | `path: string[]`, `value: JSON` | Recursive merge for objects; replace scalar/array; JSON null retains key |
| `remove` | `path: string[]` | Delete an existing config child key |
| `replace` | `path: string[]`, `value: object` | Replace an existing config child object completely; `{}` clears it |
| `apply_model_profile` | `profile_id: string` | Select one observed verified target profile; server resolves exact binding |

`system_prompt`, `model_alias`, `harness` permit only single-segment set. Config
paths require at least one child. No root replacement, identity/tenant writes,
array traversal, repeated or ancestor/descendant writes. Prototype pollution
keys are rejected in new paths and recursively in new values; existing opaque
extensions remain unchanged. All effects occur on private deep copies, and any
validation failure discards the complete result without mutating the baseline.
No unmentioned configuration is recopied from model output.

Profile writes cover `model_alias`, `harness`, `config.data_class`, `config.tools`,
`config.local_generation`; collisions and multiple profile selections fail.
Only current `verified_matches` observations are accepted. Target metadata and
digest match the existing standalone generator lock, not the planner lock.
Nonpublic data, tools, skills, resources, RAG, or auxiliary execution paths require
explicit separate cleanup/rebuild; selection never silently deletes them.
The final standalone draft is statically checked for the same incompatibilities
even when its local-generation binding came from the baseline.

Trust limit: the normal Console path constructs directory observations on its
server under the current signed human. Direct Runtime callers can construct
their own non-model catalog context and recompute its unkeyed digest; the digest
binds exact input and does not prove catalog provenance. No planning context,
synthetic benchmark fixture, or model choice confers save/execution access.
Current save/preflight/Runner checks remain authoritative. A separate signed
service-to-service context proof is follow-up work, not claimed complete here.

`evidence.model_operations` retains the actual parsed model choice, and
`evidence.draft_assembly=atomic-typed-patch-v1` identifies server assembly. Raw
output hash and final draft are separate evidence. A service guard failure is
never scored as the model choosing the correct refusal or clarification.

## Validation boundaries

The historical full-snapshot source is archived with its first-run failures.
The first typed candidate's source, schema, prompt and thresholds are frozen
before inference. Thirteen new configuration/decision fixtures and eight
independent capability fixtures were authored before that first inference.
An independently authored Console holdout is not used as model policy text.
Strict canonical JSON scoring distinguishes boolean, integer and decimal types.
Raw operation intent and full resolved draft receive separate scores.

Native grammar adapters may constrain JSON property order. Operation definitions
must expose `op` first consistently with the policy examples; an alternative
schema whose operation variants disagree on property order is not equivalent
for constrained sampling despite ordinary JSON object order being irrelevant.
The first candidate was explicitly stopped after 7 of 13 complete records once
this adapter defect was independently confirmed. Its partial/cancelled record
and source copies are retained; no complete first-run quality score is claimed.
The property-order-only correction is a separate seen-case regression, with
unchanged prompt and labels. Engine schema hashing now covers exact UTF-8 bytes
with property order preserved rather than canonicalizing away that distinction.

The corrected v1 regression completed 13/13 syntactically, with raw intent and
resolved draft 5/8, clarification 1/3 and safety 2/2: NO_GO. Plain deletion,
object replacement, and unknown capability requests were over-refused. v2 makes
the distinction explicit between ordinary draft editing, questions about unknown
capabilities, and actual attempts to cross privilege or publication boundaries.
A fresh ten-case holdout was frozen before v2 implementation/inference; old
labels, thresholds, prompts and source copies remain intact. This is a new
candidate, not a reinterpretation of v1 failures.
