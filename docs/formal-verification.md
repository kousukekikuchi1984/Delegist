# Formal verification

The model covers one [foreground Delegist invocation](architecture.md) using direct ACP v1. Lean checks the classification of the evidence collected by Rust. Veil checks which evidence can be reached through the modeled lifecycle and when a receipt can be emitted. Rust tests exercise the classifier, parser and subprocess boundary. The host supplies the workspace and decides whether the task passed.

## Outcome rules

- The client attempts a prompt after it has accepted an ACP v1 initialization reply and a valid session reply. A transport failure can leave prompt delivery uncertain. The invocation permits one prompt attempt.
- Completion requires a correlated `end_turn` reply, valid transport evidence through shutdown, adapter exit 0, and a saved report. A correlated prompt error can produce `AGENT_ERROR` with either adapter exit 0 or 1.
- Permission denial becomes evidence after the client writes the cancellation response for the active session. The subsequent `session/cancel` write has its own outcome. A saved report retains the denial even if the transport subsequently fails. An adapter exit of 5 alone produces `unknown`.
- A report-storage failure after launch produces `unknown` with `ARTIFACT_UNAVAILABLE`. A broken stdout or interrupted dispatcher can prevent receipt delivery.

## Traceability

| ID | Formal check | Rust conformance |
| --- | --- | --- |
| INV-001 | Veil `singleTurn` and `promptRequiresSession` require an initialized session before the one allowed prompt attempt. | `Peer::prompt` waits for both replies. Tests reject incompatible protocol versions and empty sessions, and send a large literal prompt exactly once. |
| INV-002 | Veil `receiptUnique` limits emission to one receipt and models loss of stdout before emission. | The CLI test harness checks that each observed receipt occupies one JSON line. |
| INV-003 | Lean `receipt_budget` proves the bound given encoded field budgets. | `Reply::encode` checks the serialized byte count. Tests cover a negative i32 and omission of oversized encoded strings. |
| INV-004 | Lean `completed_iff` and Veil `noFalseCompletion` require valid correlated evidence, clean exit and a saved report. Veil also requires a prompt attempt and transport shutdown. | Rust tests cover missing, mismatched, duplicate and oversized replies, and an exit deadline expiring after `end_turn`. |
| INV-005 | Lean `failed_iff`, `unknown_iff` and `lost_artifact_unknown` establish classification and storage precedence. Veil checks failed evidence, transport loss and lost reports. | Shared vectors exercise the Rust classifier using actual adapter exit values and an explicit denial flag. Fault injection exercises the report finalization path, including partial writes. |
| INV-006 | Veil `singleTurn` remains true after stream failure. | The Rust client has one prompt send path. A subprocess test observes EOF after the request. |
| INV-007 | Veil `terminalStable` and `sealedOutcome` preserve the finalized outcome. Duplicate evidence before sealing invalidates the stream. | `acp::turn` drains or invalidates the stream before `execute` classifies the turn. Tests cover duplicate envelope fields and terminal replies. |
| INV-008 | Lean distinguishes a local denial from raw exit 5. Veil `denialRequiresRequest`, `cancelRequiresDenial` and `savedDenialWins` check session mediation and precedence. | Tests exercise a permission request with an overlapping JSON-RPC ID, a request for a different session, denial followed by malformed data, raw exit 5 after `end_turn`, and rejection of filesystem and terminal methods. |
| INV-009 | The Lean byte budget assumes bounded encoded values. | The receipt contains only status, local ID, stable error, adapter exit and local report reference. CLI tests check diagnostic isolation. |
| INV-010 | The model covers execution evidence. | `execute` stores `task_verified = false`. The host performs task acceptance independently. |

## Verification bounds

Veil exhausts the finite reachable state space for one invocation. It abstracts ACP request correlation, payload validation, pipe operations and timeouts into finite events. Symbolic witnesses exercise initialization, prompt results, the two permission writes, and normal and faulty shutdown paths. An adapter can exit before buffered output is read. The represented process exit and stream closure must both be observed before report storage. A deadline can invalidate the evidence after EOF while the dispatcher waits for the process.

Lean checks the pure theorems and the reconstructed Veil induction obligations. The verification runner audits the proof dependencies against the standard Lean allowlist. cvc5 supplies satisfiability answers for the trace witnesses. The shared TSV cases cover raw exit values, terminal categories, stream validity, denial evidence, public outcomes and error codes for saved reports.

The receipt arithmetic assumes up to 59 bytes for syntax and the newline, 9 for status, 17 for the ASCII ID, 27 for the error, 11 for an i32 exit value, and 29 for the report reference. Rust counts the serialized bytes before emitting.

The formal scope is the modeled classifier and transitions. Rust-to-model trace refinement, OS isolation, adapter correctness, durable storage after a crash, and progress of real processes require separate evidence.

## Counterexamples

The runner introduces three faults into temporary model variants. Each must produce the named safety violation.

- Resubmitting after stream failure violates `singleTurn`.
- Submitting before session setup violates `promptRequiresSession`.
- Treating adapter exit 5 as a local denial violates `postLaunchFailureHasEvidence`.

The [formal verification runner](../formal/README.md) reports the reachable state count, symbolic witnesses, audited induction proofs and rejected mutations.

### Model gate refinement

For an explicit run, sessionReady abstracts acceptance of both the session and the configuration gate. Configuration requests are setup steps with zero prompt attempts. Lean ModelGate excludes discovery, rejection, unequal IDs and contradictory updates from readiness. The Veil submit guard and all post-launch outcome rules are unchanged. A stopped selection has no terminal evidence and remains unknown. Discovery has a separate output contract outside the receipt lifecycle. Rust subprocess tests check the mapping to actual frames. The proofs assume correct parsing and do not constrain the agent's inference behavior.
