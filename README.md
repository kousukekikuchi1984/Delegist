# Agent Dispatcher

`dispatch` runs one coding-agent turn through acpx and returns one JSON receipt, capped at 384 bytes. Use it when the host needs to decide whether to verify work, inspect a failure, or investigate an uncertain outcome. A host that just needs a short answer can use the [minimal acpx skill](benchmarks/minimal-acpx/SKILL.md) directly.

Use the [versioned installer](docs/distribution.md) for prebuilt Linux and macOS binaries, or build with stable Rust. After installation, run `delegist doctor` to check the local runtime.

```sh
cargo build --release --locked
./target/release/dispatch run --agent codex --task TASK-123 \
  --cwd /path/to/workspace --prompt-file /path/to/task.md
```

Use `--prompt-file -` for stdin. Install and authenticate the [external runtime](docs/compatibility.md) yourself. Use a trusted PATH and a provisioned HOME in an isolated execution environment. The CLI refuses acpx config files and never installs an adapter. Expose the binary on PATH and install [the skill directory](skills/agent-dispatcher) in your host's skill search path.

```json
{"status":"completed","id":"exec-Ab12Cd34Ef56","exit_code":0,"report":"exec-Ab12Cd34Ef56/report.json"}
```

Reports are relative to `$HOME/.agent-dispatcher/`. A completed turn still needs an independent acceptance check. If the subprocess disappears without a receipt, treat the outcome as unknown.

- [Contract and lifecycle](docs/architecture.md) · [Security boundary](docs/security.md)
- [Upstream review](docs/landscape.md) · [Measured comparison](docs/benchmarks.md)
- [Reference integration](examples/orchestrator.py) · [Real orchestrator experiment](docs/experiment-protocol.md)

Provisional project name and [license proposal](LICENSE). No packages or releases have been published by this implementation.
