# Formal verification experiment

The model covers one foreground execution. Lean checks the pure classification and receipt budget. Veil checks the finite lifecycle and uses symbolic trace queries to exercise representative paths. Rust tests exercise the real CLI, parser and serializer. Each layer has its own evidence and trust boundary.

## Reproduce

Use Python 3, Git and [Elan](https://github.com/leanprover/elan). The toolchain file selects Lean 4.35.0 and the Lake manifest pins Veil 4.35.0 and every transitive revision. The runner scopes Git’s SHA-1 default to Lake’s dependency subprocesses so that SHA-256 Delegist checkouts can build the pinned upstream sources. The supported verification runner is Ubuntu 24.04 x86_64. Install Clang 15, LLD 15, libc++ 15 and libc++abi 15 for the bundled cvc5 build, following the [formal workflow](../.github/workflows/formal-verification.yml). The dependency graph also includes LeanSMT and Veil's proof, model checking and widget libraries. A source rebuild of upstream widgets can require Node.js and npm.

From the repository root:

```sh
python3 formal/verify.py
cargo +1.90.0 test --locked --all-features
```

The first command builds the specification, checks the pure Lean theorems, reconstructs Veil’s induction obligations as Lean proofs and audits their dependencies, executes the reference vectors, requires a successful finite-state check and five symbolic reachability witnesses, and runs a faulty variant that must produce the expected violation. It emits one JSON line with the state count, witness count, mutation result and wall-clock time for the formal checks, including a Lake build and excluding toolchain installation and Cargo. The production build, release artifacts, public CLI and Agent Skill use no formal tooling.

See [the traceability and evaluation notes](../docs/formal-verification.md) for scope, assumptions and interpretation.
