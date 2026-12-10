# Compatibility and verification

| Layer | Contract | Evidence on 2026-12-10 |
|---|---|---|
| Dispatcher | Rust 2024 single package, foreground Unix binary | Built with Rust 1.90.0 on arm64 macOS. No unsafe code in the package. Ubuntu and macOS CI configured. No local Linux execution claimed. |
| acpx | Exactly 0.23.0 from npm, Node >=22.13.0 per its package manifest | Source tag inspected. Published executable tested with Node 25.9.0 and a local mock ACP peer. Other acpx versions rejected before the turn. |
| Codex | Preinstalled codex-acp launcher, configured [Codex ACP runtime](https://github.com/openclaw/acpx/blob/v0.23.0/agents/Codex.md) | Mock invocation verified. No provider-backed agent version certified. |
| Claude Code | Preinstalled claude-agent-acp launcher and its configured [Claude runtime](https://github.com/openclaw/acpx/blob/v0.23.0/agents/Claude.md) | Mock invocation verified. No provider-backed agent version certified. |
| OpenCode | Preinstalled [opencode acp](https://opencode.ai/docs/cli/acp) | Mock invocation verified including the acp argument. No provider-backed agent version certified. |

Install acpx, Node and the desired agent runtime/adapter deliberately in a trusted PATH outside the workspace. No Rust compiler, Python or tokenizer is needed to run a prebuilt dispatch binary. Credentials must work without interactive setup or secret environment forwarding. An existing global acpx config causes rejection. Use a separate provisioned HOME instead of deleting user configuration. Check the [security limits](security.md) before exposing tools to a repository.

## Verification

Run the standard credential-free checks in the checkout.

```sh
cargo fmt --all -- --check
cargo clippy --all-targets --all-features -- -D warnings
cargo test --all-features --locked
cargo build --release --locked
python3 tests/reference_smoke.py
```

Rust tests replay a checked-in acpx 0.23.0 exchange (only the cwd was normalized), synthetic malformed/oversized input and a fake executable. These tests do not verify installed agents. CI also runs [token regressions](benchmarks.md).

For a real upstream executable check, provision acpx 0.23.0 and Node yourself, then run the following. Use the actual Node binary path if your shell resolves node to a version-manager shim. The script supplies an isolated HOME and PATH with a mock adapter for each agent. It checks the advertised filesystem/terminal capabilities and observes acpx denying an explicit mock permission request. It makes no provider requests.

```sh
python3 tests/upstream_smoke.py --acpx "$(command -v acpx)" --node "$(command -v node)"
```

Only with authorization for a billable provider turn, in an isolated environment with preconfigured authentication, run one smoke per desired agent.

```sh
python3 tests/live_smoke.py --authorize-paid-run --agent codex --dispatch ./target/release/dispatch
```

This checks a fixed reply independently. No production quality, model compatibility, cancellation, workspace isolation, or cost claim follows from the mock tests. Provider billing telemetry was not collected.

## Local live-agent evidence

One foreground smoke per agent ran on arm64 macOS with acpx 0.23.0 and Node 25.9.0. All three used an isolated workspace and a fixed reply check. These runs predate the distribution matrix and its pinned Node release.

| Agent | Launcher | Observed result |
|---|---|---|
| Codex | codex-acp 1.1.5, Codex CLI 0.153.3, ChatGPT login | Passed. Receipt completed with end_turn and the report matched DISPATCH_SMOKE_OK. |
| Claude Code | claude-agent-acp 0.95.0, Claude Code 2.1.126 | AGENT_ERROR. Native login check reported unauthenticated; no expected reply. |
| OpenCode | 1.19.6, DeepSeek V4.1 Flash Free | Timed out after 60 seconds with no receipt. The native log reported that the free usage limit had been reached. |

No attempt was repeated. See [distribution](distribution.md) for platform-pinned builds and credential-free adapter checks. Native CI and the preflight command do not exercise provider inference.

## Licensing and packaging

MIT is proposed, pending owner approval and attribution. The three direct Rust dependencies declare MIT OR Apache-2.0. acpx is an external MIT-licensed executable. Agent CLIs, adapters and providers have separate terms and are not bundled. Review locked transitive dependency notices before distributing binaries. The current LICENSE file records the proposal only.
