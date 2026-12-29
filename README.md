# Delegist

```mermaid
flowchart LR
  H["Host · task + selected agent"] --> D["Delegist · one ACP turn"]
  D <-->|"ACP"| A["Coding agent"]
  D --> R["JSON receipt · ≤384 bytes"]
  R --> V["Host · verify or reconcile"]
```

Delegist gives AI orchestrators a deterministic way to run one coding-agent turn. It returns one JSON receipt capped at **384 bytes**, including the newline, and keeps agent output out of the orchestrator's default context. It adds zero model calls.

## Why use Delegist?

Delegist gives an orchestrator a bounded, machine-readable result that distinguishes `completed`, `failed`, and `unknown`. Completion calls for independent task acceptance. Failed turns can leave side effects, and unknown outcomes require reconciliation before the host considers another execution.

Delegist speaks ACP directly from Rust. The dispatcher and the supported standalone agent installs run without Node.js, npm or acpx. Raw agent output stays outside the orchestrator's default context. The host owns isolation, acceptance, and retry decisions.

## Quick start

Build with Rust or use [release assets](docs/distribution.md) when available. Follow the [runtime setup](docs/distribution.md#runtime-provisioning-and-containers) and authenticate the selected agent before running.

```sh
cargo build --release --locked
export PATH="$PWD/target/release:$PATH"
delegist doctor
delegist run --agent codex --task TASK-123 \
  --cwd /path/to/workspace --prompt-file /path/to/task.md
```

Use `delegist models --agent opencode --cwd /path/to/workspace` for bounded discovery without a prompt. Pass an exact ID with `run --model ID` to require the agent to report that selection before dispatch. [Model negotiation](docs/models.md) explains native side effects and why this cannot guarantee inference identity.

Use `--prompt-file -` for stdin. Copy the [`delegist` Skill directory](skills/delegist) into your orchestrator's skill search path. The launchers are Codex ACP, Claude Code ACP, and OpenCode. The [distribution matrix](docs/distribution.md) covers Linux and macOS, both x86-64 and ARM64. See [compatibility](docs/compatibility.md) for runtime versions and live-agent results.

```json
{"status":"completed","id":"exec-Ab12Cd34Ef56","exit_code":0,"report":"exec-Ab12Cd34Ef56/report.json"}
```

A completed turn still needs an independent acceptance check. Retrieve the [bounded report](docs/architecture.md#reports) only when needed. If a turn fails, ends with unknown status, or produces no receipt, inspect relevant state before considering another run. Delegist runs with the permissions of the host execution identity. Use appropriate OS isolation.

## Grok Bot and Codex milestone

On December 11, 2026, Grok Bot successfully delegated a coding task to Codex through Delegist's direct ACP implementation. Delegist returned a 103-byte `completed` receipt and exited with code 0. Grok Bot independently verified the patch with a host-owned check that passed all seven cases after the change. The run required zero retries and zero manual fixes. [Verification results in Issue #18](https://github.com/kousukekikuchi1984/Delegist/issues/18#issuecomment-7620862080)

## Benchmark

In the pre-migration verbose fixture, minimal quiet acpx emitted 20,993 stdout bytes (3,073 estimated tokens). Delegist emitted 103 bytes (36–40 estimated tokens) and no stderr. The short fixture favored quiet acpx on stdout size. Delegist correctly classified all 30 uncertain trials, with zero false completions. Actual external-orchestrator token usage has yet to be measured. [Method and results](docs/benchmarks.md)

## Documentation

- [Versioning and release checkpoints](docs/versioning.md)
- [Execution contract](docs/architecture.md) · [Security boundary](docs/security.md)
- [Codex Cloud and Git SHA-256](docs/compatibility.md#git-object-format-and-codex-cloud)
- [Orchestrator integration and experiment protocol](docs/experiment-protocol.md)
- [Local background tasks and read-only CI monitoring](docs/async-host.md)
- [Optional Grok Bot notifications from a dedicated host](docs/dedicated-host.md)
- [Upstream landscape](docs/landscape.md) · [Source review](docs/review.md)

[License status](LICENSE)
