# Versioning

Delegist follows [Semantic Versioning 2.0.0](https://semver.org/spec/v2.0.0.html). Before 1.0, public interfaces can change. Describe breaking changes to the CLI, receipt contract, and Agent Skill in release notes. The 0.1.0 milestone establishes the first accepted MVP and makes no 1.0 compatibility commitment.

Use immutable annotated Git tags named `vMAJOR.MINOR.PATCH` or `vMAJOR.MINOR.PATCH-PRERELEASE`. Keep build metadata out of release tags and asset names. Match the Cargo manifest, lockfile and `delegist --version` to the tag without its `v` prefix. Package assets as `delegist-<tag>-<os>-<arch>` with a matching `.sha256` sidecar. Run the quality gates and verify the exact target commit before tagging. Publish a GitHub Release or binaries only with maintainer approval.

## Release gates

- **Alpha** checkpoints establish reproducible builds. Document incomplete integrations, runtime compatibility limits, known defects and interface changes.
- **Release candidates** require successful GrokBot-to-Codex delegation, independent acceptance of the work, correct receipt interpretation, and verified handling of failed, unknown and missing receipts. Require passing applicable quality gates and resolve release-blocking correctness and security defects.
- **Stable MVP** requires accepted real-world integration, documented execution guarantees and limitations, an approved open-source license, verified release artifacts and reproducible installation instructions.

## Initial milestones

| Version | Milestone |
| --- | --- |
| [`v0.1.0-alpha.1`](releases/v0.1.0-alpha.1.md) | Verified implementation and formal verification checkpoint |
| [`v0.1.0-alpha.2`](releases/v0.1.0-alpha.2.md) | Native ACP Integration checkpoint |
| [`v0.1.0-alpha.3`](releases/v0.1.0-alpha.3.md) | Proposed model selection, worker usage and host verification checkpoint |
| `v0.1.0-rc.1` | Validate the GrokBot-to-Codex path and operational handling of failed, unknown, and missing receipts |
| `v0.1.0` | Accepted MVP and initial public release |

The [native Rust ACP migration](https://github.com/kousukekikuchi1984/Delegist/pull/11) is complete. The [GrokBot recovery drill](https://github.com/kousukekikuchi1984/Delegist/issues/25) and [matched host measurements](https://github.com/kousukekikuchi1984/Delegist/issues/26) remain open. Offline fixtures cover synthetic peers only.

These milestones describe the checkpoint sequence. Dates and potential features remain open. Add alpha and release candidate iterations as needed.
