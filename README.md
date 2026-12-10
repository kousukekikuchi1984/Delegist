# Agent Dispatcher

`delegist` runs one coding-agent turn through acpx and returns one JSON receipt, capped at 384 bytes. Use it when the host needs to decide whether to verify work, inspect a failure, or investigate an uncertain outcome. A host that just needs a short answer can use the [minimal acpx skill](benchmarks/minimal-acpx/SKILL.md) directly.

Use the [versioned installer](docs/distribution.md) for prebuilt Linux and macOS binaries, or build with stable Rust. After installation, run `delegist doctor` to check the local runtime.

```sh
cargo build --release --locked
./target/release/delegist run --agent codex --task TASK-123 \
  --cwd /path/to/workspace --prompt-file /path/to/task.md
```

Use `--prompt-file -` for stdin. Install and authenticate the [external runtime](docs/compatibility.md) yourself. Use a trusted PATH and a provisioned HOME in an isolated execution environment. The CLI refuses acpx config files and never installs an adapter. Expose the binary on PATH and install [the skill directory](skills/delegist) in your host's skill search path.

```json
{"status":"completed","id":"exec-Ab12Cd34Ef56","exit_code":0,"report":"exec-Ab12Cd34Ef56/report.json"}
```

Reports are relative to the [platform data directory](docs/architecture.md#reports). A completed turn still needs an independent acceptance check. If the subprocess disappears without a receipt, treat the outcome as unknown.

## Git SHA-256 and Codex Cloud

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

- [Contract and lifecycle](docs/architecture.md) · [Security boundary](docs/security.md)
- [Upstream review](docs/landscape.md) · [Measured comparison](docs/benchmarks.md)
- [Reference integration](examples/orchestrator.py) · [Real orchestrator experiment](docs/experiment-protocol.md)

Provisional project name and [license proposal](LICENSE). No packages or releases have been published by this implementation.
