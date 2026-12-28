# ACP model negotiation

[Issue #31](https://github.com/kousukekikuchi1984/Delegist/issues/31) builds on #28 and #29. [OpenCode substitution #30](https://github.com/kousukekikuchi1984/Delegist/issues/30) remains independent.

## Protocol review

The [v1 specification](https://agentclientprotocol.com/protocol/v1/session-config-options), [stable and unstable schemas](https://github.com/agentclientprotocol/agent-client-protocol/tree/6cfd016/schema/v1) and [Rust SDK](https://github.com/agentclientprotocol/rust-sdk/tree/ba6ead7/src/agent-client-protocol) support the stable configuration path. initialize negotiates protocolVersion 1 and capabilities. The session/new response to cwd and empty mcpServers supplies sessionId and optional configOptions. There is no required global model list. Categories are optional semantic hints. Delegist supports a unique select with category model. Missing or ambiguous hints cannot safely identify the selector. model_config, speed, mode and thought_level are separate controls.

A select has id, name, currentValue and options. Options contain value and name, either flat or in groups with group, name and options. Send session/set_config_option with sessionId, configId from id and value from the exact option. Both the response and session/update with update.sessionUpdate equal to config_option_update carry complete replacement configOptions. Process updates in order. A change can affect other options too. session/prompt takes sessionId and prompt blocks and returns stopReason. There is no atomic compare-and-prompt, model lock or standard per-call identity guarantee. Even after draining pending updates the agent can change state during dispatch or inference. session/cancel requests interruption asynchronously. It cannot undo inference or guarantee no side effects. Keep permission cancellation unchanged and never retry a mismatch.

The [removed experimental interface](https://github.com/agentclientprotocol/agent-client-protocol/blob/6cfd016/docs/rfds/updates.mdx) used models.currentModelId and availableModels with modelId and name. session/set_model took sessionId and modelId with an empty success result. That lacks the full acknowledgement and can use different IDs. No legacy fallback.

## Linux x64 credential-free checks

Checksum-verified standalone bundles from scripts/provision-runtime.sh, separate empty HOME and cwd per adapter (the same temporary directory for both), minimal PATH, auto-update and OpenCode default plugins disabled as in the launcher. Sent initialize, session/new and where possible a different advertised value, then EOF. No prompt. These are observations of individual sessions, never a catalog.

| Capability | Codex 2.13.0 | Claude Agent 0.116.0 | OpenCode 1.19.6 |
|---|---|---|---|
| Discovery | standard in source, runtime auth required | standard | standard |
| configOptions | standard in source | standard | standard |
| Legacy discovery | legacy in source | absent on wire | absent on wire |
| Standard selection | standard in source | standard | standard |
| Legacy selection | legacy in source | unverified | unverified |
| Selected acknowledgement | standard in source | standard | standard |
| Dynamic updates | standard in source | standard in pinned source | standard before set reply |
| Effective observation | unsupported via hint | adapter-specific SDK keys and last assistant | unsupported via prompt usage |
| Strict enforcement | unavailable | unavailable | unavailable |
| Model usage attribution | unsupported | adapter-specific | unsupported |

All three returned protocolVersion 1. Codex returned -32000 Authentication required on session/new. [Pinned server](https://github.com/agentclientprotocol/codex-acp/blob/71ac83e/src/CodexAcpServer.ts) and [option builder](https://github.com/agentclientprotocol/codex-acp/blob/71ac83e/src/ModelConfigOption.ts) show both paths and client-dependent configuration availability. Binary behavior after login remains unverified. Claude returned sessionId, modes and configOptions with five flat model values, currentValue default, then acknowledged opus. OpenCode returned sessionId and configOptions with currentValue opencode/big-pickle, then reported opencode/beam-free in both update and result. Both used id model. See [usage sources and scopes](worker-usage.md) for attribution evidence independent of these setup probes.

Discovery launches trusted code with access to workspace, native configuration and login state. Claude checked authentication. Codex created .codex state. OpenCode created configuration, locks, logs and opencode.db. Restricted networking interfered with setup (including OpenCode ServeError). Network requests and native session persistence are possible. EOF closes the process without promising cleanup of native history. No inference trial was authorized.

For a separate trial, record the exact models result and obtain operator approval for one ID and harmless task. Run once in isolation, retain private acknowledgement evidence, independently verify the task and compare native inference identities and counters for that exact session and scope. Record unavailable evidence or violations and stop even on failure. See the [proposed alpha.3 checkpoint](releases/v0.1.0-alpha.3.md) for CLI and report compatibility and release gates.

## CLI contract

```sh
delegist models --agent opencode --cwd /workspace
delegist run --agent opencode --cwd /workspace --model "$EXACT_ID" \
  --task TASK-123 --prompt-file task.md
```

Discovery uses the same validated workspace, pinned version, environment and setup deadlines as execution. It creates a fresh session and closes stdin without a prompt. Successful output is a single JSON line up to 16 KiB with agent, adapter_version, source (acp_config_options), selection_supported, current_model, models and complete. A selector adds config_id and total. Each entry has id, name and optionally group and group_name. Treat labels as untrusted. Selection support means an advertised control. The setter may still reject it. Without a selector, support and completeness are false. Setup, transport or malformed catalog errors return a bounded error object and nonzero exit.

The list is a prefix in wire order with at most 64 rows and 14,000 serialized row bytes. Complete means all advertised values in this snapshot fit. An omitted ID proves nothing about availability. Discovery is never cached. Execution checks every option in its own session within the 1 MiB frame bound. IDs are exact nonempty UTF-8 strings up to 256 bytes without control characters. No normalization or provider parsing. Duplicate values, mixed groups and multiple model selectors fail closed.

With an explicit request, an already matching advertised selection needs no setter. Otherwise a single setter must acknowledge the requested value on the same selector. Contradictory updates before dispatch stop the run. Without a request there is no model gate. See [model evidence](worker-usage.md#optional-model-evidence).

Invalid CLI input fails before launch. Model stops below occur after launch and before prompt submission. They retain the existing unknown status, private report and artifact failure precedence. No retries.

| Error | Meaning |
|---|---|
| MODEL_UNSUPPORTED | No recognized selector or method not found |
| MODEL_UNAVAILABLE | Exact ID absent in the session's advertised values |
| MODEL_INVALID | Malformed or ambiguous configuration |
| MODEL_REJECTED | Other correlated setter rejection |
| MODEL_MISMATCH | Acknowledgement or update selected another value |
| MODEL_STATE_UNAVAILABLE | Interrupted or inconclusive selection exchange |

Initialization or session creation failure can still produce EXECUTION_STATE_UNAVAILABLE. Missing receipts retain their existing meaning.
