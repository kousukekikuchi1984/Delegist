# Formal verification experiment

The model covers one foreground ACP v1 execution. Lean checks the classifier and receipt budget. Veil models initialization, session setup, prompt response correlation, permission denial, shutdown and receipt finalization. Rust tests exercise the classifier, CLI, parser and serializer.

## Reproduce

Use Python 3, Git and [Elan](https://github.com/leanprover/elan). The toolchain file selects Lean 4.35.0 and the Lake manifest pins Veil 4.35.0 and every transitive revision. The runner scopes Git’s SHA-1 default to Lake’s dependency subprocesses so that SHA-256 Delegist checkouts can build the pinned upstream sources. The supported verification runner is Ubuntu 24.04 x86_64. Install Clang 15, LLD 15, libc++ 15 and libc++abi 15 for the bundled cvc5 build, following the [formal workflow](../.github/workflows/formal-verification.yml). The dependency graph also includes LeanSMT and Veil's proof, model checking and widget libraries. A source rebuild of upstream widgets can require Node.js and npm.

From the repository root:

```sh
python3 formal/verify.py
cargo +1.90.0 test --locked --all-features
```

The first command builds the specification, checks the pure Lean theorems, reconstructs Veil’s induction obligations as Lean proofs and audits their dependencies, checks the shared outcome vectors and 12 symbolic witnesses, exhausts the reachable finite states, and requires three deliberate faults to violate their named safety properties. It emits a JSON line with state and witness counts, the number of audited induction proofs, rejected mutations and the elapsed time for the formal checks. The production build, release artifacts, public CLI and Agent Skill use no formal tooling.

See [the traceability and evaluation notes](../docs/formal-verification.md) for scope, assumptions and interpretation.

## CI timing and cache policy

The verification job reports a result on every PR. It classifies the checked-out PR merge tree against its first parent. README, contributor, and Markdown documentation changes can use the short path. Architecture, security, formal traceability, source, tests, manifests, and verification tooling still run the full check. Main pushes and manual runs always perform full verification. Older runs for the same PR or branch event are cancelled.

The cache stores Lake dependency checkouts and their built artifacts under `formal/.lake/packages`. Its exact key includes OS, architecture, compiler package versions, the pinned Lean toolchain, the Lake manifest, the Lake package configuration, and the workflow. Only a successful main push can save to this cache. PR jobs restore with read-only repository permissions and checkout credentials disabled. The verifier checks the pinned Git revisions and tracked dependency files. The project build directory is excluded so project proofs run again in CI.

Use the existing workflow's `benchmark` input to measure a cold run and a second run on the same runner that retains dependencies and rebuilds project proofs. The reproducible command for an authorized repository collaborator is:

```sh
gh workflow run formal-verification.yml --ref YOUR_BRANCH -f benchmark=true
```

The benchmark skips cache restore and uses three mutation workers. For a serial comparison with prepared dependencies, run `python3 formal/verify.py --mutation-jobs 1`. The JSON reports wall-clock times for Lake dependency resolution and builds, the project build, shared vectors, model checking, witness reconstruction, induction and audit, and each mutation. Parallel mutation durations overlap. The workflow records Lean and Rust provisioning and conformance separately. The same-runner warm measurement excludes transfer from the hosted cache service. See [issue #20](https://github.com/kousukekikuchi1984/Delegist/issues/20) for measured comparisons.

## Lifecycle kernel replay comparison

The optional replay comparison uses a fresh project build and rechecks the
`Delegist.Lifecycle` artifacts on the same runner with Lean's bundled
`leanchecker`. It compares the primary induction theorem names and each theorem's
axiom dependencies with the full proof audit. It reruns the finite model check,
the symbolic witnesses, the pure contract and shared outcome vectors, and all
three mutation checks. The workflow still runs Rust conformance once on the
same checkout.

Reproduce the CI comparison with:

```sh
gh workflow run formal-verification.yml --ref YOUR_BRANCH -f compare_replay=true
```

With the pinned toolchain already provisioned, use a fresh project build
directory locally and run:

```sh
python3 formal/verify.py --mutation-jobs 3 --compare-lifecycle-replay
```

The comparison reports both paths after dependency preparation. It measures
replay on newly produced artifacts in one job. Ordinary CI continues to
generate proofs and the experiment does not restore project proofs from an
external artifact or a shared cache. See [issue #20](https://github.com/kousukekikuchi1984/Delegist/issues/20)
for the measured results and the open questions about cross-run reuse.
