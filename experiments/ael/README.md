# AEL contract experiment

**Recommendation: defer adoption on main.** The [AEL v0.1.0 native release](https://github.com/0xff-ai/ael/releases/tag/v0.1.0) cannot open Delegist's SHA-256 Git repository. The macOS ARM64 and Linux x86-64 binaries both returned exit 70 and reported that the object format was disabled. The [pinned source](https://github.com/0xff-ai/ael/blob/d16d340e9c676514f8e6a0140ebd9c928a95c106/Cargo.toml) enables the SHA-1 backend feature. For the other probes, a temporary SHA-1 repository held an exact archive of the tracked files with a fresh synthetic history. This exercise preserves Delegist's Git object format and says nothing about AEL's behavior on its real history. Revisit when a verified native build can open that checkout directly and a controlled agent comparison can measure task acceptance and actual usage.

The final experiment uses the direct ACP implementation from main at `ae8a19aac72d` (PR #11). The issue preserves earlier observations from the acpx implementation at `0ac6ad6462db`. Track evidence and adoption decisions in [issue #16](https://github.com/kousukekikuchi1984/Delegist/issues/16), linked to the [GrokBot-to-Codex evaluation protocol](../../docs/experiment-protocol.md). The December 18 criteria and feature freeze remain in force.

## Contract and enforcement

[The 121-line AEL specification](../../.ael/system.k) scopes INV-003 through INV-005 to the foreground dispatcher, its receipt and, for the evidence rules, the event reader. It anchors Rust symbols and conformance tests, including report write fault injection, and references published Lean theorems and Veil properties by file and name. The [existing traceability matrix](../../docs/formal-verification.md) owns the definitions and their limitations. The AEL CLI resolves and fingerprints those references. Run `python3 formal/verify.py` for theorem and lifecycle checks and `cargo +1.90.0 test --locked --all-features` for Rust conformance. Use the existing upstream smoke and preflight for backend behavior.

| Architectural intent | Enforcement and evidence |
| --- | --- |
| One execution turn and one bounded receipt | Veil models one attempt and unique emission when the output channel works. Lean checks the byte-budget assumptions. Rust counts serialized bytes and exercises launch counts and framing. AEL fingerprints the receipt encoder's signature and the budget test. |
| No automatic retries or fallback | Veil has one attempt and no retry or fallback transition in scope. Rust sends one prompt over direct ACP. Conformance checks the prompt and the handling of an incompatible ACP version. The absence of an implementation fallback is established by code review. |
| Fail closed on unsupported backend versions | Rust admission and `preflight_errors` reject launcher-version mismatches. AEL protects the bound test and checks that evidence parsing does not import the version-probe component. |
| Host owns task acceptance | The Rust report leaves acceptance to the caller; the reference host smoke exercises independent verification. AEL records an assumption and decision. |
| Foreground operation without a mandatory daemon, added inference, or resource allocation | Reviewed implementation and architecture intent. The AEL decision provides a context pointer. Only the declared static import boundary was mechanically exercised by AEL. |

## Drift probes

Each mutation starts from the same committed scratch snapshot and is reversed immediately afterward. Exit codes and named findings are asserted by the runner.

| Change | Expected and observed result | Diagnostic and review cost |
| --- | --- | --- |
| Rename the Rust `outcome` symbol | Exit 1, `bind/broken-anchor` | Points to the missing code anchor. A real rename needs a reviewed binding change. |
| Change a shared conformance assertion or rename the bound test | Exit 1, `drift/verifier-modified` or `bind/missing-verifier` | Identifies both invariant references to the shared test. Review must establish whether the altered test preserves the contract. |
| Add an event-reader import from the backend version module | Exit 1, `arch/forbidden-dep` | Names the dependency and its owning components. Analysis covers declared static source imports. |
| Edit the INV-004 statement without approval | Exit 3, `model/readonly-spec` | `ael diff --fail-on-breaking` exits 0 but exposes the text diff. Review remains necessary. |
| Rename a theorem in Lean or a safety property in Veil | Exit 1, `drift/verifier-modified` | Detects the enclosing file's byte drift. The finding cannot establish which symbol changed, or whether a proof still holds. |
| Add a comment to the Lean contract | Exit 1, `drift/verifier-modified` | Expected for whole-file integrity and a false positive for semantic drift. An intentional comment change needs review of the new fingerprint. |
| Replace equivalent conditional code in the Rust event reader | Exit 0 with no finding. Existing event-reader tests pass | No spec or lock edit is needed. |
| Return `Completed` for a cancelled or missing terminal result with the same function signature | Exit 0 with no finding. The Rust shared vectors fail on the status assertion | AEL misses the behavioral defect. The unchanged Lean/Veil models check their own definitions. No Rust-to-model refinement is performed. |

The direct ACP lock records four Rust signatures and eleven verifier references across six entities, with no source labels. AEL excludes repository tooling outside this slice. Its native AST check resolves all eleven verifier references on the snapshot; it does not execute them. The direct ACP migration changed implementation symbols, tests and both proof files. The experiment generated a fresh lock for those explicit changes and reviewed the reported references against the new main. The runner never accepts changes or regenerates the lock. Keep future changes to the specification, proofs, tests and workflows explicit in the diff. The existing repository-wide CODEOWNERS entry applies to every experimental file. AEL's approval flags and local hooks provide no independent authorization.

## Context comparison

A loads the full contributor, architecture and formal-verification documents. B loads the system map, the requested file's contract and the foreground decision. B+formal also reads narrowly selected existing Lean and Veil excerpts. The same change request and source file identify both arms. The shared request, command wrappers and source implementation text are excluded from the context counts.

| Request | A bytes / estimated tokens / reads | B bytes / estimated tokens / reads | B+formal bytes / estimated tokens / reads |
| --- | ---: | ---: | ---: |
| Change JSON-RPC envelope validation before terminal evidence | 13,913 / 2,775 / 3 | 5,810 / 1,483 / 3 | 8,116 / 2,135 / 5 |
| Change serialization while preserving the outcome after report write failure | 19,810 / 3,913 / 3 | 6,401 / 1,634 / 3 | 7,750 / 2,020 / 5 |

These are reproducible `o200k_base` estimates from tiktoken 0.12.0. Focused excerpts from existing Markdown could also shrink the baseline. The comparison measures retrieval size and operations. Actual agent tokens, task acceptance and agent-introduced violations are unmeasured. Separate drift probes exercised one deliberately forbidden import and one semantic defect. The Apple Silicon run with the tokenizer and Cargo dependencies cached took 11.84 seconds including a fresh scratch Rust build. Individual AEL checks took 0.073–0.081 seconds, excluding installation. Maintenance adds a scoped model, generated verifier fingerprints, and review whenever a fingerprint changes. No productivity claim follows from this sample.

## Reproduce

Use Python 3.12 or later, Git, Rust 1.90.0 and a verified AEL v0.1.0 executable in a temporary directory. Releases ship native archives for macOS and Linux on x86-64 and ARM64. The pinned CLI is Apache-2.0 and needs no Node.js for the commands used here. Upstream also offers an npm wrapper and a source build. This experiment runs the verified release executable directly.

Download the exact archive from the official release. Verify its SHA-256 before extracting the single `ael` member. The experiment executed these archive selections locally or in branch CI.

| Archive | SHA-256 |
| --- | --- |
| `ael-aarch64-apple-darwin.tar.gz` | `71264d6b48277c734796038db5951e6a7c7df89d2cf21767a02e90af9615e843` |
| `ael-x86_64-unknown-linux-gnu.tar.gz` | `6ecccee64987155d8a042f81643f8af3a6f4b4a4815f3320d9e4a4bb334cf82b` |

From a checkout of the experiment commit:

```sh
python3 experiments/ael/reproduce.py --ael /absolute/path/to/ael
```

For context counts, install [the existing pinned tokenizer requirement](../../benchmarks/requirements.txt) in a separate virtual environment and add `--context` using that environment's Python. The tokenizer's first use fetches its hash-checked vocabulary. Subsequent measurements can use its cache. For ordinary implementation review, retrieve the map and the relevant file contract, consult only the needed formal definitions, run scoped checks, and submit the evidence for independent review.

The branch-only workflow reports the probe result separately from Rust and Lean/Veil. It is not a required check. It runs without a daemon, agent setup, hook installation, relocking, provider calls or production runtime changes.
