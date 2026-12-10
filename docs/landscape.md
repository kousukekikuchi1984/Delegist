# What already exists

Reviewed on 2026-12-10. Links pin the default-branch source inspected. Dates below are the GitHub repository API's last push (UTC), an activity signal, not a support commitment. The first five repositories were public and unarchived.

| Project | Last push | License evidence | What to reuse or avoid rebuilding |
|---|---|---|---|
| [acpx](https://github.com/openclaw/acpx/tree/914f3757b21bebdd9818bf4aef95948c40b2996a) | Dec 9 | MIT, LICENSE and package.json | One-shot prompts, named sessions, queue owner, cooperative cancellation, ACP permissions, auth and raw NDJSON. Use its released CLI. Quiet mode hides tool traffic but returns arbitrary final text. |
| [RTK](https://github.com/rtk-ai/rtk/tree/0b2392dace1dfe6dd3e6250b10ed16bea91af568) | Dec 9 | Apache-2.0, LICENSE and Cargo.toml | Its command filters and runner reduce shell-tool output. This can help inside the delegated agent, independently of the orchestrator response. No need to copy its filters or attribute its savings to this project. |
| [sanduq-skills](https://github.com/samykabu/sanduq-skills/tree/efc2fe35509826446e1c8b90d9fb94da46e84c79/skills/agent-tools/skills/delegate-task) | Nov 30 | MIT, root LICENSE | Closest overlap. The Node driver starts and collects runs, distinguishes ambiguous outcomes, checks Git changes and supports bounded summary projection. Consider it for background native CLI jobs. It supervises processes and keeps prompt/output artifacts. Some profiles permit bypass. Those choices need operator review. |
| [delegate-skills](https://github.com/amElnagdy/delegate-skills/tree/b61f641b8a84a8be7659de9818cabefbb0e2eefb/skills) | Dec 9 | MIT, root LICENSE | Implementer-specific skills, scripts and reviewer-owned verification. Adopt independent review. Separate implementer instructions and background job handling serve a broader workflow. |
| [agent-harness](https://github.com/getlatentic/agent-harness/tree/cd42566aab9e21903e96b4d59ab7e674f7fb415d/crates) | Sep 6 | MIT OR Apache-2.0 in workspace manifest, both license files | Rust Harness trait, generic cli-stream engine, native Claude and Codex adapters and optional ACP with an explicit OpenCode constructor. Normalized events are useful to embedded consumers. A second transport and async runtime would need a measured benefit here. |
| [boltz-one/acpx](https://github.com/boltz-one/acpx) | Unknown | Unknown | GitHub's unauthenticated repository API returned 404. Cannot distinguish a private repository, deletion or rename. No capabilities, maintenance or redistribution rights assumed. |

## Interfaces reviewed

The [Agent Skills specification](https://agentskills.io/specification) separates discovery metadata from loaded instructions. Both sizes matter. The [ACP protocol](https://agentclientprotocol.com/protocol/prompt-turn) exchanges JSON-RPC requests, updates and stop reasons. A finished turn is evidence about transport and agent state. Task acceptance requires a separate check.

The native alternatives include [Codex exec](https://developers.openai.com/codex/noninteractive) with JSONL, [Claude print mode](https://code.claude.com/docs/en/headless) with JSON or streaming output, and [OpenCode CLI](https://opencode.ai/docs/cli/) with its [non-interactive run command](https://opencode.ai/docs/cli/commands/). Model controls, permission enforcement, event schemas and session identity differ. A common orchestrator receipt does not establish equivalent agent behavior.

## Decision before implementation

Compare native output, the stock skill, and a deliberately strong minimal acpx skill using quiet mode. Short answers or hosts that need the answer immediately may be served better by quiet mode alone. Implement only a candidate foreground boundary that caps replies in bytes, correlates the ACP response, and separates diagnostics from the next orchestrator decision. A host can also implement these checks directly. The experiment measures the benefit of that contract, not a unique advantage of Rust.

Pin the [0.23.0 release source](https://github.com/openclaw/acpx/tree/v0.23.0), the published npm latest observed during review. The inspected development manifest already said 0.24.0. Its [registry](https://github.com/openclaw/acpx/blob/v0.23.0/src/agent-registry.ts) includes package-exec launch paths. Use explicit preinstalled adapter commands through the [CLI override](https://github.com/openclaw/acpx/blob/v0.23.0/docs/CLI.md), and exclude untrusted configuration. Leave session ownership, scheduling and host isolation outside the dispatcher.
