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

The published Allocist v0.1 task input expresses routing fields such as `id`, `work_id`, `project`, `data_class`, `requires`, `model`, and budget/timing amounts. It does not express a required output channel, answer-completeness contract, artifact path permission, or independent acceptance path.

`workspace_write` or a similar write permission is not, by itself, permission to use an arbitrary artifact path and does not prove completeness. When a required output constraint cannot be represented in the current Allocist contract, the trusted host must restrict candidates before dispatch. If no permitted sufficient path is available, do not execute. Any future Allocist field for output admission is an extension proposal, not current Delegist or Allocist v0.1 behavior.

## Decision table

The 1,024-byte limit is the Delegist report `untrusted_text_prefix` budget in UTF-8 bytes. The reference host reads a version 2 report and validates agent/task/status/exit/stream fields before using answer text.

| Situation | Host recommendation | Reference host behavior |
|---|---|---|
| Execution evidence is enough | Use `execution` mode and run an independent verifier | `--require-output execution` runs the verifier after a completed receipt; verifier exit decides acceptance |
| Short or complete answer required, full answer fits a known bound <= 1,024 UTF-8 bytes | Admit only when the preview channel is permitted and the minimum known size is within bound; still verify the recovered answer | `--require-output short-answer|complete-answer --answer-channel report-preview --required-answer-bytes N` rejects `N` outside 1-1024 before dispatch; after completion rejects missing/blank/truncated/unreadable answer or answer smaller than `N` |
| Complete answer required, length unknown | Do not treat preview as sufficient by default; choose an approved artifact path before dispatch or decline the route | No pre-dispatch length proof. If preview mode is used anyway, completed execution is rejected when the report is missing, unreadable, truncated, blank, or fails verification |
| Complete answer required, known minimum > 1,024 bytes or preview channel unavailable | Reject before dispatch | `--required-answer-bytes` > 1,024 is rejected before dispatch; `--answer-channel none` is rejected before dispatch for answer modes. No worker is launched on those admission failures |
| Read-only task needs a returned answer and no approved return channel exists | Reject before dispatch; do not widen permissions | Same as above: unavailable answer channel is rejected before dispatch. Reference host does not change workspace permissions |
| Approved artifact path can carry the result | Pre-approve an absolute path inside the trusted workspace root; keep workspace policy unchanged; verify bytes independently | `--require-output artifact --artifact-path ...` preflights path (absolute, inside workspace, no `..`, no symlink components). Missing path may be allowed before dispatch because the worker may create it; existing non-regular path is rejected. After completion reads a non-empty regular UTF-8 file <= 65,536 bytes and passes exact bytes to verifier stdin |
| Artifact missing, outside workspace, symlinked, wrong type, empty, oversize, invalid UTF-8, or unreadable | Reject acceptance; keep execution outcome separate | Reference host rejects with `INVALID_ARTIFACT`/related admission or post-execution reason; verifier is not treated as success |
| Independent verifier fails | Reject acceptance | Completed execution can remain completed; host returns rejected acceptance (`VERIFIER_REJECTED`) |
| Execution failed, receipt missing/malformed, or outcome unknown | Do not accept; reconcile before any new execution | Reference host returns not accepted/rejected outcome; it performs no automatic retry, model switch, agent switch, or permission widening |

## Acceptance boundary

- **Execution completion** is the Delegist receipt/process outcome.
- **Answer/artifact retrieval** is a host read of a bounded report preview or an approved artifact path.
- **Independent acceptance** is a separate host-owned verifier decision over retrieved bytes or workspace state.

These states must be recorded separately. A completed execution with missing, truncated, or unverified required output is not accepted.

## Contextist evidence references

If Contextist stores continuity data, keep it limited to optional evidence references: task/receipt identifiers, report reference, approved artifact path, verifier identity/result, and acceptance decision. Do not store raw transcripts or full untrusted report/answer bodies unless a separate host policy explicitly authorizes it.

## Non-goals

- No new result channel in Delegist.
- No receipt schema change and no CLI change.
- No implicit retry, fallback agent/model, or permission widening.
- No claim that a 1,024-byte preview proves a complete long answer.
