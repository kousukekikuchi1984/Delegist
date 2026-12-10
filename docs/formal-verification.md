# Formal verification

The experiment covers one `run` invocation and the [foreground execution contract](architecture.md). A host supplies the workspace and decides whether the task passed. A completed execution means Delegist observed enough evidence to classify the turn. Failed and unknown executions can both leave effects. The model supplies no retry-safety verdict.

## Contract audit

- Exit zero alone is insufficient. Require one correlated `end_turn` response in a valid stream and a saved report. Correlation and input validation are parser obligations.
- Validation and setup failures precede prompt submission. After launch, report storage failure yields unknown even if the acquired execution evidence was conclusive. Exit 5 from pinned acpx is definitive permission denial with a saved report, including when the stream is malformed. The architecture now states this priority explicitly.
- A transport failure does not establish whether the prompt reached the agent. There is no resubmission. The dispatcher can block while waiting for the child or pipe EOF. Process death or stdout failure may prevent a complete receipt. Platform isolation and descendant containment are external.
- The receipt counts UTF-8 bytes including the final newline. The execution identifier is generated locally. The caller's task ID, the ACP session ID, protocol text and backend diagnostics are absent from the receipt.

## Traceability

| ID | Contract and formal status | Implementation and conformance |
| --- | --- | --- |
| INV-001 | Finite check `singleTurn` caps attempts at one, including uncertain delivery. | `run` starts one acpx process. The CLI vectors count launches. `argv_and_private_artifact` checks upstream retries are disabled. |
| INV-002 | Finite check `receiptUnique` caps emissions at one. The `emit` action can run after finalization while the invocation and output channel remain available. Reachability witnesses exercise emission and output loss. | `main` writes once. The contract test harness checks one JSON line. Delivery depends on host/process health and stdout. |
| INV-003 | Lean `receipt_budget` proves the arithmetic bound given encoded field budgets. | `Reply::encode` uses serde_json and counts serialized bytes. The Rust budget test covers full fields, negative i32, Unicode and JSON escaping. |
| INV-004 | Lean `completed_iff` proves the independent completion predicate. Finite check `noFalseCompletion` also requires a submitted attempt. | `events::consume`, `outcome` and `run`. Shared vectors run against the real CLI; malformed and duplicate evidence tests cover parser behavior. |
| INV-005 | Lean `unknown_iff` proves that absent conclusive evidence the result stays unknown. `lost_artifact_unknown` proves artifact-loss precedence. Finite checks track an immutable finalized outcome. A symbolic witness reaches unknown following transport loss. | `outcome` and `run`. Shared vectors check missing, invalid and inconclusive evidence. Post-launch real disk failure is outside the fixture domain. |
| INV-006 | Finite check `singleTurn` detects resubmission. The model has no retry or fallback transition. | `run` has one spawn and passes `--prompt-retries 0`. Shared vectors check launch counts even after failure. Existing upstream integration exercises pinned acpx. A Unix fixture demonstrates that an interrupted parent can leave a live descendant. |
| INV-007 | Finite checks `terminalStable` and `sealedOutcome` compare the recorded outcome with the finalization snapshot. Late events stutter. Duplicate evidence before sealing makes the stream invalid. | `events::consume` finishes before classification. `run` returns its result once. Parser tests cover duplicate terminal evidence. |
| INV-008 | Finite checks `fixedPermission` and `denialRequiresRequest` cover Delegist's modeled decision and fixed policy. Backend or OS enforcement has no proof. | `Host::command` and `run` constrain execution and pass a fixed set of ACP flags. CI also checks real acpx with a mock peer. |
| INV-009 | Rust conformance only. The Lean byte budget applies to bounded encoded values. | `Reply` exposes only status, locally generated ID, stable error, numeric exit code and local report reference. CLI tests check stderr and diagnostic isolation, including a large noisy child. |
| INV-010 | Rust conformance only. The model has no acceptance transition or field. | `run` sets `task_verified = false` in the report. CLI tests check it independently of the completed receipt. |

### Bounds and assumptions

The Veil model exhausts the reachable states of one invocation with enumerated phases, saturating attempt and receipt counts, abstract exit and response categories, and boolean transport, output and permission observations. It places no depth cutoff on the finite-state check. The symbolic trace queries are separate, with explicitly named paths of up to nine actions. State has no user strings, filesystem paths, numeric protocol IDs, timers, concurrent invocations or scheduler. A matching response can be drained after the process exits. An interruption may leave partial work. Cancellation is an observed backend result or interruption. Delegist has no cancellation action.

`recordOutcome` snapshots the outcome and changes phase. Normal events are disabled after sealing. A late event can occur without altering the snapshot. The receipt action represents a complete write and is enabled after sealing when the invocation is alive and stdout works. Eventual action scheduling, process exit and pipe EOF are unproved. The model permits abrupt death and output loss. Receipt uniqueness makes no claim about delivery after those events.

The receipt arithmetic assumes up to 59 bytes for keys, quotes, punctuation and newline, 9 for status, 17 for generated ASCII ID, 27 for the longest stable error, 11 for an i32 decimal including sign, and 29 for the ASCII report reference. Absent optional fields cost zero value bytes and remove their syntax. JSON escapes invalidate the raw-length budget for free text. Production identifiers and fixed wire strings need no escaping. Rust also tests defensive omission of oversized optional fields after serde_json encoding.

The Lean kernel checks the pure theorems. The axiom audit allows the standard Lean dependencies `propext`, `Classical.choice` and `Quot.sound`. Veil's finite checking depends on its DSL extraction and evaluator. cvc5 supplies satisfiability answers for the reachability queries. Those witness checks do not establish symbolic induction. Full refinement of Rust, general lifecycle induction, OS isolation, third-party backend correctness and unconditional liveness are unproved. The 15 hand-authored TSV cases assume report storage succeeds and preserve exit and validity distinctions. Lean groups cancellation and missing evidence and compares status. Rust exercises the JSON-RPC parser and checks status, public error and CLI exit code.

## Counterexample and costs

The negative verification weakens the attempt guard to permit resubmission after transport loss. In a live invocation, validation and startup allow a prompt submission. A stream failure followed by a second submission enters the saturating `many` state and violates INV-001. The expected model keeps the count at one even if delivery is uncertain. The affected Rust component is `run`, whose single process launch and fixed upstream retry limit already implement the expected behavior. The launch-count assertions in the shared CLI vectors cover the related runtime boundary. This deliberate fault is a model experiment. The contract audit found a documentation ambiguity and did not establish a Rust defect.

The checked scope is small enough to rerun from the command line. Use the JSON runner output for observed state counts and timings. A Lake build has a cold dependency cost. The conformance fixtures supply independent cases that both implementations can run without inference. The extra maintenance includes one finite model, one pure classifier, one executable fixture reader and a dedicated single-architecture CI job. Changes to parser categories or outcome priority may require updating both models and the shared cases. Development time and token use have no isolated measurements. The experiment supplies evidence about concrete guarantees and no measured productivity gain.

Keep this scope until changes provide evidence about its maintenance cost. A post-launch artifact write fault test or trace conformance for receipt finalization would close a specific gap before adding broader protocol models.
