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
sh scripts/package-release.sh v0.1.0-alpha.1 aarch64-apple-darwin \
  target/aarch64-apple-darwin/release/delegist dist
```

## Runtime provisioning and containers

Outside task execution, install Node.js **24.16.0** and use the explicit provisioner to install the pinned acpx and adapter packages into an absolute, trusted prefix. Review the packages and environment before using credentials. The macOS package selection uses a baseline build for Intel. The Linux provisioner selects glibc OpenCode executables for each architecture.

```sh
sh scripts/provision-runtime.sh /opt/delegist-runtime
export PATH="/opt/delegist-runtime/node_modules/.bin:$PATH"
delegist doctor
```

Use a prefix you can write during provisioning. Keep it outside delegated workspaces. Authenticate the actual agents separately using the execution identity. Set up any native configuration, bundled plugins or provider packages required for the deployment before dispatch. Use trusted configuration. The dispatcher sets npm to offline mode. It disables automatic updates for Claude Code and OpenCode, and disables default plugins for OpenCode. Native tools and custom runtimes can still have their own installation or network behavior. An execution environment that needs to enforce that policy must restrict network egress itself.

The two Linux dispatcher builds use static musl and CI runs them in restricted Alpine containers. Running the dispatcher in Alpine does not imply that the full glibc backend bundle works in Alpine. Use a compatible runtime environment such as a Debian-based Node image for the provisioned agents, or independently verify the musl versions of all required agent binaries before use. Docker is used for the Linux CI check. A container service is optional for users. This repository does not ship an OCI image.

## What the checks establish

- A cross-build and binary header check establish the target format. Native CI also executes the binary, tests the installation and runs the Rust contract tests and Python fixtures.
- CI starts each pinned real ACP adapter with an isolated HOME and sends only `initialize`. It checks the bundled Codex and Claude binaries separately. A separate fixture drives real acpx through `delegist` and checks ACP permission denial.
- `delegist doctor` prints platform, version-probe and policy information as JSON. Exit 0 means its local pinned version probes passed. Exit 1 means a dependency differs, could not be checked or is unavailable, or the environment failed validation. Run it from the proposed workspace, as it uses the dispatcher's working-directory and PATH checks.
- Neither the version probes nor the credential-free CI send prompts. Authentication, actual model replies, provider behavior and OS-level sandbox enforcement require separate checks. A live-agent outcome applies only to the recorded platform and dependency versions.
