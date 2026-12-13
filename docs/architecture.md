# Foreground execution contract

The host selects an agent and provides an already allocated workspace. The skill makes one blocking CLI call. Rust validates the request, checks the selected launcher version, starts the adapter and exchanges ACP v1 JSON-RPC frames directly. Each run initializes the adapter, creates one session and sends at most one prompt. Provider authentication belongs to the external agent. There is no model client, database, daemon, session store, scheduler or retry loop in the dispatcher.

## Inputs

`run` requires agent, task, cwd and prompt-file exactly once. The agent is `codex`, `claude` or `opencode`. Task IDs use 1–64 ASCII letters, digits, hyphens or underscores. IDs correlate work for the caller and never form a path. The cwd must resolve to an existing directory, cannot be the filesystem root, cannot contain HOME, and must be outside the artifact root. Use a UTF-8 regular prompt file or stdin, up to 65,536 bytes. Empty/whitespace input fails validation. One encoded ACP text block preserves literal input including text resembling structured JSON. The Rust client writes ACP frames through a nonblocking pipe with a write deadline.

An optional `--model ID` requires same-session ACP verification before dispatch. Omit it to use the adapter default. See [model negotiation](models.md) for discovery, evidence limits and error codes. No permission profile is selectable. The CLI does not substitute another agent or try a different executable type if one is unavailable.

## Evidence and replies

One UTF-8 JSON receipt on stdout per run, at most 384 bytes including the terminating newline. Routine runs have empty stderr. Help and doctor have their own output formats. If a receipt exceeds the budget, the optional ID and report path are omitted and the recorded classification and exit code are retained. Use the receipt status and the Delegist process exit code for classification. The optional `exit_code` field records the adapter's process exit code.

| Status | Dispatcher exit | Required evidence and action |
|---|---:|---|
| completed | 0 | The adapter exited zero after a valid stream, the single prompt received a matching `end_turn` response, and the report was saved. Run the host verifier. |
| failed | 1 | Preflight rejection, a permission denial sent by Delegist, a matching prompt error with adapter exit 0 or 1, or a recognized incomplete turn with adapter exit zero. Prior tool effects may remain. |
| unknown | 2 | Missing, contradictory, malformed or oversized evidence, interrupted transport, unsupported stop reason, unclassified upstream exit or a report-write failure after launch. Reconcile process, workspace, Git, artifact, and external state as applicable before any new attempt. |

After launch, report-write failure takes precedence and yields unknown. Once Delegist writes a denial, it records the denial even if the adapter subsequently emits invalid data. Other post-launch classifications require sufficient valid stream evidence.

A dropped dispatcher process or broken stdout can leave **no receipt**. Map that condition to unknown in the host. Receipt IDs are fresh per invocation. They have no resume, deduplication, polling or acceptance semantics. A preflight error has only status and error. A run normally adds `id` and `report`. When report storage fails after launch the path is omitted.

| Stable error | Meaning |
|---|---|
| INVALID_REQUEST | Invalid, duplicate or missing required input |
| UNSUPPORTED_CAPABILITY | Operation, agent, or flag outside the exposed contract |
| UNSAFE_CONFIGURATION | Ineligible environment or path |
| BACKEND_UNAVAILABLE / UNSUPPORTED_VERSION | The adapter could not be invoked or probed, or reported a version outside the supported set |
| AGENT_UNAVAILABLE | The selected adapter executable was not found |
| ARTIFACT_UNAVAILABLE | Private report storage failed |
| PERMISSION_DENIED | Delegist cancelled an ACP permission request |
| AGENT_ERROR | The adapter sent a correlated prompt error and exited 0 or 1 |
| INCOMPLETE_TURN | Agent returned max_tokens, max_turn_requests or refusal |
| MODEL_* | Post-launch selection stopped before any prompt attempt. See [specific codes](models.md). |
| EXECUTION_STATE_UNAVAILABLE | Evidence was insufficient to classify the turn |

## Reports

Rust reads stdout incrementally, enforcing a 1 MiB maximum per NDJSON line. It matches each response to the outstanding client request and rejects malformed frames, duplicate responses and unknown stop reasons. Server requests have a separate direction and can use the same IDs as client requests. Delegist advertises no filesystem or terminal access. It rejects unsupported client methods and cancels a permission request for the active session without selecting any approval option. Only reported assistant text for that session contributes to the bounded preview.

Report paths in receipts are relative to the platform data directory. On Linux, use `$XDG_DATA_HOME/delegist` when XDG_DATA_HOME is absolute, otherwise `$HOME/.local/share/delegist`. On macOS, use `$HOME/Library/Application Support/delegist`. Read a report only when needed. The [reference host](../examples/orchestrator.py) validates the relative reference, reads at most 8 KiB, and prints selected metadata on request.

Each version 2 report (maximum 8 KiB) stores the agent and task, `adapter_exit`, stop reason, bytes and frames read from the adapter, stream validity, and up to 1,024 UTF-8 bytes of assistant text for the session. Version 1 reports used `acpx_exit` and remain readable. This prefix can include intermediate assistant text. It is not a summary, a claim of completion, or proof of correctness. `text_truncated` indicates a dropped suffix of accepted text. No raw transcript, thoughts, tool outputs, stderr or prompt file is archived by Rust. The agent can still quote sensitive material in its own text. Retrieve it explicitly. `task_verified` is always false. An independent host verifier can store its own verdict.

Reports may also contain versioned, bounded `worker_usage` evidence from the matching ACP prompt result. Access is explicit. The normal receipt, default diagnostics, execution classification, and task-acceptance contract keep their existing formats and semantics. The report format remains version 2 and older reports may omit the field. [Worker usage contract](worker-usage.md)

## Lifecycle decisions

Each invocation starts one adapter process after its version probe. The client waits up to 15 seconds each for initialization and session creation. Writes and transport shutdown have three-second deadlines. After a prompt reply the client closes adapter stdin, drains stdout, and checks the adapter exit. A transport failure stops the direct child where possible. The host owns the overall prompt deadline and process containment because descendants can survive interruption. An invocation always starts a new session. Repeating a task label starts new work.

## Naming and distribution

The Cargo package, executable and Agent Skill use the name delegist. See [distribution](distribution.md) for build targets and provisioning. Cargo publishing is disabled.

Reports from pre-release builds remain readable manually at `$HOME/.agent-dispatcher`. Delegist leaves that directory in place. Keep the old root when interpreting its receipts. If consolidating archives, copy the old root to a separate private archive, verify the copy, and keep it separate from the active runtime data directory.
