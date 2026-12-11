# Distribution

Delegist packages the same `delegist` executable and Agent Skill for four targets. The installer installs a standalone executable named `delegist`. An older `dispatch` installation can be removed separately after verifying the new executable on PATH.

| OS | CPU | Rust release target | Native CI runner |
|---|---|---|---|
| Linux | x86-64 | x86_64-unknown-linux-musl | ubuntu-24.04 |
| Linux | ARM64 | aarch64-unknown-linux-musl | ubuntu-24.04-arm |
| macOS | Intel | x86_64-apple-darwin | macos-15-intel |
| macOS | Apple Silicon | aarch64-apple-darwin | macos-15 |

## Install

Once a maintainer attaches build outputs to a GitHub Release, run the installer from that tagged checkout. The following example uses the future stable MVP version. Alpha checkpoints may carry only a Git tag.

```sh
sh install.sh v0.1.0
export PATH="$HOME/.local/bin:$PATH"
delegist doctor
```

The script selects the asset using `uname`, including amd64/x86_64 and arm64/aarch64 aliases. No Rust toolchain is required. It uses POSIX shell syntax and standard utilities plus curl, mktemp and either sha256sum or shasum. It checks SHA-256 before replacing a binary. Checksums are distributed with the release and depend on trust in the release publisher. Set `DELEGIST_INSTALL_DIR` for a different absolute destination. Set `DELEGIST_RELEASE_DIR` to install from downloaded assets offline.

CI produces a binary named `delegist-vVERSION-OS-ARCH` and a corresponding `.sha256` file containing a single hex digest. It uploads a separate Actions artifact per architecture. After the project license is approved, a release maintainer can attach all eight files unchanged to the matching GitHub Release. Tag pushes do not start CI uploads or publish a GitHub Release. See the [versioning policy](versioning.md).

For local packaging, use the same script with an already built native or cross-compiled binary.

```sh
sh scripts/package-release.sh v0.1.0-alpha.2 aarch64-apple-darwin \
  target/aarch64-apple-darwin/release/delegist dist
```

## Runtime provisioning and containers

Install the standalone agent bundles in a new absolute directory outside delegated workspaces. The provisioner verifies each archive against its pinned SHA-256 before extraction. Keep the bundle files together so launchers can find their companion executables.

```sh
sh scripts/provision-runtime.sh "$HOME/.local/share/delegist-runtime"
export PATH="$HOME/.local/share/delegist-runtime/runtime/bin:$PATH"
delegist doctor
```

The provisioner uses POSIX shell, curl, standard utilities, a SHA-256 utility, and tar or unzip. It installs Codex ACP 2.13.0 from [Brevilabs' independent package](https://github.com/Brevilabs/codex-acp-binary/releases/tag/v2.13.0), [Claude Agent ACP 0.116.0](https://github.com/agentclientprotocol/claude-agent-acp/releases/tag/v0.116.0), and [OpenCode 1.19.6](https://github.com/anomalyco/opencode/releases/tag/v1.19.6). Their archives contain third-party executables and embedded runtimes. Delegist ships its own Rust executable and skill separately. Authenticate the selected agent under the execution identity before dispatch.

The two Linux dispatcher builds use static musl and CI runs them in restricted Alpine containers. The provided Linux agent bundles target glibc. Use a compatible execution environment for those bundles. The Intel OpenCode bundle uses its baseline build.

## What the checks establish

- A cross-build and binary header check establish the target format. Native CI also executes the binary, tests the installation and runs the Rust contract tests and Python fixtures.
- CI starts each pinned real ACP adapter with an isolated HOME and sends only `initialize`. The Rust integration tests run Delegist against mock ACP peers and exercise default permission denial.
- `delegist doctor` prints platform, version-probe and policy information as JSON. Exit 0 means its local pinned version probes passed. Exit 1 means a dependency differs, could not be checked or is unavailable, or the environment failed validation. Run it from the proposed workspace, as it uses the dispatcher's working-directory and PATH checks.
- The version probes and real-adapter check make no inference requests. Mock peers receive synthetic prompts. Authentication, actual model replies, provider behavior and OS-level sandbox enforcement require separate checks. A live-agent outcome applies only to the recorded platform and dependency versions.
