# Compatibility and verification

| Layer | Contract | Evidence on 2026-12-10 |
|---|---|---|
| Dispatcher | Rust 2024 single package, foreground Unix binary | Built with Rust 1.90.0 on arm64 macOS. No unsafe code in the package. Ubuntu and macOS CI configured. No local Linux execution claimed. |
| acpx | Exactly 0.23.0 from npm, Node >=22.13.0 per its package manifest | Source tag inspected. Published executable tested with Node 25.9.0 and a local mock ACP peer. Other acpx versions rejected before the turn. |
| Codex | Preinstalled codex-acp launcher, configured [Codex ACP runtime](https://github.com/openclaw/acpx/blob/v0.23.0/agents/Codex.md) | Mock invocation verified. No provider-backed agent version certified. |
| Claude Code | Preinstalled claude-agent-acp launcher and its configured [Claude runtime](https://github.com/openclaw/acpx/blob/v0.23.0/agents/Claude.md) | Mock invocation verified. No provider-backed agent version certified. |
| OpenCode | Preinstalled [opencode acp](https://opencode.ai/docs/cli/acp) | Mock invocation verified including the acp argument. No provider-backed agent version certified. |

Install acpx, Node and the desired agent runtime/adapter deliberately in a trusted PATH outside the workspace. No Rust compiler, Python or tokenizer is needed to run a prebuilt delegist binary. Credentials must work without interactive setup or secret environment forwarding. An existing global acpx config causes rejection. Use a separate provisioned HOME instead of deleting user configuration. Check the [security limits](security.md) before exposing tools to a repository.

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
python3 tests/live_smoke.py --authorize-paid-run --agent codex --delegist ./target/release/delegist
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

## Git object format and Codex Cloud

Delegist uses Git's SHA-256 object format. If attaching Delegist during Codex Cloud Environment setup fails with `github_resolved_commit_invalid`, start a cloud task in **Default environment** without selecting a repository. If the task can reach GitHub, clone Delegist from inside the running task. This bypasses repository selection during provisioning. Track the provisioning issue at [openai/codex#65773](https://github.com/openai/codex/issues/65773). See the [Codex Cloud guide](https://learn.chatgpt.com/docs/environments/cloud-environments#start-a-task-in-codex-cloud).

```sh
git clone --branch main --single-branch https://github.com/kousukekikuchi1984/Delegist.git
git -C Delegist rev-parse --show-object-format  # sha256
```

This workaround passed in Codex Cloud **Default environment** with no repository attached. Git 2.56.1 cloned commit `70e11cf` and reported `sha256`. The environment had no Rust toolchain. Installing Rust 1.90.0 inside the task let the release build and all 9 tests pass.

Run the following from the directory that contains the `Delegist` clone. Rustup and Cargo state stay in the task workspace, and the PATH change applies only to this subshell. The task needs network access to the Rust distribution and crates.io.

```sh
(
  set -eu
  rust_dir=$(mktemp -d "$PWD/delegist-rust.XXXXXX")
  export RUSTUP_HOME="$rust_dir/rustup" CARGO_HOME="$rust_dir/cargo"
  curl --proto '=https' --tlsv1.2 -fsSL https://sh.rustup.rs -o "$rust_dir/rustup-init.sh"
  sh "$rust_dir/rustup-init.sh" -y --no-modify-path --profile minimal --default-toolchain 1.90.0
  export PATH="$CARGO_HOME/bin:$PATH"
  cd Delegist
  cargo build --release --locked
  cargo test --all-features --locked
)
```

When initializing an empty repository that will fetch Delegist, specify `git init --object-format=sha256` before fetching. To make SHA-256 the default for all new repositories initialized by your Git user, run `git config --global init.defaultObjectFormat sha256`. Existing repositories retain their object format. An explicit `--object-format` or the `GIT_DEFAULT_HASH` environment variable overrides this default. See the [Git configuration reference](https://git-scm.com/docs/git-config#Documentation/git-config.txt-initdefaultObjectFormat).


GitHub serves this SHA-256 repository, and GitHub Actions can check it out using the pinned checkout action. Git tools that assume SHA-1 IDs or initialize an empty SHA-1 checkout before fetching may fail. SHA-1 is more broadly interoperable with those tools. Delegist retains SHA-256 by owner choice.

Changing the format would require a separate migration. First inventory branches, tags, signatures, PRs, Actions references, releases and external links. Back up and verify the original refs and objects. Then reconstruct the history in a new SHA-1 repository and verify its ref tips and file trees. Plan how to redirect or rebuild hosted metadata. Keep the original remote as a rollback and for historical links. Object IDs change, and neither signatures nor platform-managed metadata can be assumed to survive export and import. Release checksums remain SHA-256. Any such change requires owner authorization.

## Licensing and packaging

MIT is proposed, pending owner approval and attribution. The three direct Rust dependencies declare MIT OR Apache-2.0. acpx is an external MIT-licensed executable. Agent CLIs, adapters and providers have separate terms and are not bundled. Review locked transitive dependency notices before distributing binaries. The current LICENSE file records the proposal only.
