# Foreground execution contract

The host selects an agent and provides an already allocated workspace. The skill makes one blocking CLI call. Rust validates the request, probes the installed acpx version, resolves a fixed launcher and runs one `exec` command. All ACP communication, adapter startup, negotiation and authentication belong to acpx and the adapter. There is no model client, database, daemon, session store, scheduler or retry loop in the dispatcher.

## Inputs

`run` requires each option exactly once. The agent is `codex`, `claude` or `opencode`. Task IDs use 1–64 ASCII letters, digits, hyphens or underscores. IDs correlate work for the caller and never form a path. The cwd must resolve to an existing directory, cannot be the filesystem root, cannot contain HOME, and must be outside the artifact root. Use a UTF-8 regular prompt file or stdin, up to 65,536 bytes. Empty/whitespace input fails validation. One encoded ACP text block preserves literal input including text resembling structured JSON. An anonymous file supplies stdin so a full pipe cannot deadlock prompt delivery.

The supported operation has no model override or selectable permission profile. Requests for other options and commands fail before dispatch. An adapter uses its own configured model. There is no claim to observe its actual identity. The CLI does not substitute another agent or try a different executable type if one is unavailable.

## Evidence and replies

One UTF-8 JSON receipt on stdout per run, at most 384 bytes including the terminating newline. Routine runs have empty stderr. Help and doctor have their own output formats. If a receipt exceeds the budget, the optional ID and report path are omitted and the recorded classification and exit code are retained. Branch on the JSON status and the dispatcher process code. The optional `exit_code` is the observed **acpx** exit code. The field does not describe the native coding CLI or any tools it ran.

| Status | Dispatcher exit | Required evidence and action |
|---|---:|---|
| completed | 0 | acpx exited zero, the parseable stream contained exactly one observed prompt and its matching JSON-RPC result was end_turn, and the report was saved. Run the host verifier. |
| failed | 1 | Preflight rejection, acpx permission denial (exit 5), a matching prompt error with exit 1, or a recognized incomplete turn with exit zero. Prior tool effects may remain. |
| unknown | 2 | Missing, contradictory, malformed or oversized evidence, interrupted transport, unsupported stop reason, unclassified upstream exit or a report-write failure after launch. Reconcile process, workspace, Git, artifact, and external state as applicable before any new attempt. |

After launch, report-write failure takes precedence and yields unknown. With a saved report, exit 5 is the pinned acpx permission-denial signal even when the stream is invalid. Other post-launch classifications require sufficient valid stream evidence.

A dropped dispatcher process or broken stdout can leave **no receipt**. Map that condition to unknown in the host. Receipt IDs are fresh per invocation. They have no resume, deduplication, polling or acceptance semantics. A preflight error has only status and error. A run normally adds `id` and `report`. When report storage fails after launch the path is omitted.

| Stable error | Meaning |
|---|---|
| INVALID_REQUEST | Invalid, duplicate or missing required input |
| UNSUPPORTED_CAPABILITY | Operation, agent, or flag outside the exposed contract |
| UNSAFE_CONFIGURATION | Ineligible environment, path, or acpx configuration |
| BACKEND_UNAVAILABLE / UNSUPPORTED_VERSION | acpx could not be invoked or did not return the exact supported version |
| AGENT_UNAVAILABLE | The selected adapter executable was not found |
| ARTIFACT_UNAVAILABLE | Private input/report storage failed |
| PERMISSION_DENIED | acpx reported exit 5 |
| AGENT_ERROR | acpx exited 1 with a correlated prompt error |
| INCOMPLETE_TURN | Agent returned max_tokens, max_turn_requests or refusal |
| EXECUTION_STATE_UNAVAILABLE | Evidence was insufficient to classify the turn |

## Reports

Rust drains stdout incrementally. The maximum NDJSON line is 1 MiB before its newline. A broken frame invalidates the stream and remaining bytes are drained. IDs are scoped to this foreground exchange. acpx JSON lacks direction metadata, so a request overlapping the prompt ID invalidates the stream, including a request still pending at prompt admission. Repeated envelope fields and repeated terminal fields are invalid. Notification text that happens to contain success markers has no effect. Only a known ACP stop reason can finish a prompt. This is a narrow parser for a pinned producer, not a full ACP validator.

Report paths in receipts are relative to the platform data directory. On Linux, use `$XDG_DATA_HOME/delegist` when XDG_DATA_HOME is absolute, otherwise `$HOME/.local/share/delegist`. On macOS, use `$HOME/Library/Application Support/delegist`. Read a report only when needed. The [reference host](../examples/orchestrator.py) validates the relative reference, reads at most 8 KiB, and prints selected metadata on request.

Each bounded report (maximum 8 KiB) stores the agent/task, acpx exit, stop reason, byte/event counts, stream validity, and up to 1,024 UTF-8 bytes of assistant text chunks in arrival order for the observed session. This prefix can include intermediate assistant text. It is not a summary, a claim of completion, or proof of correctness. `text_truncated` indicates a dropped suffix of accepted text. No raw transcript, thoughts, tool outputs, stderr or prompt file is archived by Rust. The agent can still quote sensitive material in its own text. Retrieve it explicitly. `task_verified` is always false. An independent host verifier can store its own verdict.

## Lifecycle decisions

The [acpx session model](https://github.com/openclaw/acpx/blob/v0.23.0/docs/sessions.md) includes named, reattachable sessions and a queue owner. One-shot exec avoids that persistent workflow. An ACP session ID, an acpx local record ID and an adapter-native session ID can differ. None is used as a dispatcher receipt ID.

The [upstream process lifecycle](https://github.com/openclaw/acpx/blob/v0.23.0/docs/runtime-process-lifecycle.md) describes cooperative cleanup with limits after owner death. Its [CLI exit codes](https://github.com/openclaw/acpx/blob/v0.23.0/docs/exit-codes.md) include timeout and interruption. No deadline, cancel, status, result or resume command is exposed here. The version probe is capped at 256 stdout bytes and has a three-second read and exit deadline. A stalled execution can block indefinitely unless the host applies a deadline. A process killed during work may leave live descendants, partial edits and an incomplete report. Enforce a deadline and process containment at the host boundary when needed. Limit concurrency externally and use independent workspaces. Repeating a task label starts new work.

## Naming and distribution

The Cargo package, executable and Agent Skill use the name delegist. See [distribution](distribution.md) for build targets and provisioning. Cargo publishing is disabled.

Reports from pre-release builds remain readable manually at `$HOME/.agent-dispatcher`. Delegist leaves that directory in place. Keep the old root when interpreting its receipts. If consolidating archives, copy the old root to a separate private archive, verify the copy, and keep it separate from the active runtime data directory.
