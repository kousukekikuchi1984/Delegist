# Output admission for complete-answer tasks

This note records the host-side decision for [issue #36](https://github.com/kousukekikuchi1984/Delegist/issues/36). It complements the [experiment protocol](experiment-protocol.md) and the [reference host](../examples/orchestrator.py). It does not change the Delegist CLI, the 384-byte receipt, ACP permissions, or the meaning of `completed`, `failed`, and `unknown`.

## Decision owners

| Concern | Owner | Delegist provides |
|---|---|---|
| Required output, allowed delivery path, independent acceptance condition, and pre-dispatch recheck | Factorist or the trusted host before route selection and immediately before execution | Bounded execution evidence only |
| Candidate restriction when the output contract is not representable | Allocist input/policy plus trusted host admission | No routing, no automatic fallback |
| Optional evidence reference for later inspection | Contextist or host records | Report path/reference only when needed |

A short answer still requires the full answer when the task's acceptance condition requires it. A known minimum byte count is not a maximum-length guarantee and does not prove that the full answer fits the preview channel.

## Current Allocist v0.1 contract

In the [Allocist v0.1 input schema](https://github.com/kousukekikuchi1984/Allocist/blob/main/contracts/v0.1/input.schema.json), a task can specify quota demand (`demand`) and a start window (`earliest_start`, `latest_start`). Policy rules set monetary constraints through `spend_cap` and `require_budget`. The schema has no fields for a required output channel, answer completeness, artifact path permission, or independent acceptance path.

`workspace_write` or a similar write permission is not, by itself, permission to use an arbitrary artifact path and does not prove completeness. When a required output constraint cannot be represented in the current Allocist contract, the trusted host must restrict candidates before dispatch. If no permitted sufficient path is available, do not execute. Any future Allocist field for output admission is an extension proposal, not current Delegist or Allocist v0.1 behavior.

## Decision table

The 1,024-byte limit is the Delegist report `untrusted_text_prefix` budget in UTF-8 bytes. The reference host reads a version 2 report and validates agent/task/status/exit/stream fields before using answer text.

| Situation | Host recommendation | Reference host behavior |
|---|---|---|
| Execution evidence is enough | Use `execution` mode and run an independent verifier. | In `--require-output execution` mode, the host runs the verifier after completion. The verifier exit code determines acceptance. |
| The full answer is known to fit within 1,024 UTF-8 bytes | Use the preview only if permitted. Verify the recovered answer. | With `--require-output short-answer` or `--require-output complete-answer`, the optional `--required-answer-bytes N` must be in 1–1,024. The host rejects invalid limits before dispatch and withholds acceptance for unreadable reports or missing, blank, truncated or undersized answers. |
| Complete answer required, length unknown | Choose an approved artifact channel with sufficient capacity before dispatch or decline the route. | The host cannot prove the answer will fit before dispatch. With `--answer-channel report-preview`, execution remains `completed` even if the host rejects task acceptance because the answer is unavailable, truncated or fails verification. |
| Known minimum exceeds 1,024 bytes or preview is unavailable | Exclude the preview route before dispatch. Consider only channels already permitted for this task. | In either answer mode, `--required-answer-bytes` above 1,024 or `--answer-channel none` prevents worker launch. |
| Read-only task needs a returned answer and no approved return channel exists | Decline the route and preserve read-only access. | In answer modes, the host rejects `--answer-channel none` before dispatch. It does not change workspace permissions. |
| Approved artifact path can carry the result | Approve a fresh destination inside the trusted workspace and verify the bytes independently. | `--require-output artifact --artifact-path PATH` requires an absolute path beneath the workspace without `..` or symlink components. The file may be created during execution. After completion the host passes the exact bytes of a nonempty regular UTF-8 file of at most 65,536 bytes to the verifier on stdin. |
| Artifact path is invalid or the required artifact cannot be recovered | Refuse invalid paths before dispatch. If retrieval fails after completion, reject task acceptance. | A missing path argument or invalid path fails admission with `MISSING_ARTIFACT_PATH` or `INVALID_ARTIFACT_PATH`. A missing, symlinked, nonregular, empty, oversized, invalid UTF-8 or unreadable file after completion yields `INVALID_ARTIFACT`. |
| Independent verifier fails | Reject task acceptance. | Execution remains `completed`. In answer and artifact modes the host reports `VERIFIER_REJECTED`. |
| Execution failed, receipt missing or malformed, or outcome unknown | Withhold acceptance and reconcile before any new execution. | The host grants no acceptance and performs no automatic retry, model switch, agent switch or permission widening. |

## Acceptance boundary

- **Execution completion** is the Delegist receipt/process outcome.
- **Answer/artifact retrieval** is a host read of a bounded report preview or an approved artifact path.
- **Independent acceptance** is a separate host-owned decision based on verification of retrieved bytes or workspace state.

These states must be recorded separately. When required output is missing, truncated or unverified, record the completed execution and withhold task acceptance.

## Contextist evidence references

If Contextist stores continuity data, keep it limited to optional evidence references: task/receipt identifiers, report reference, approved artifact path, verifier identity/result, and acceptance decision. Do not store raw transcripts or full untrusted report/answer bodies unless a separate host policy explicitly authorizes it.

## Non-goals

- No new result channel in Delegist.
- No receipt schema change and no CLI change.
- No implicit retry, fallback agent/model, or permission widening.
- No claim that a 1,024-byte preview proves a complete long answer.
