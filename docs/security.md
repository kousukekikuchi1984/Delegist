# Security boundary

Run Delegist under a dedicated unprivileged execution identity with trusted installed executables and an isolated workspace. A host running coding agents for mutually untrusted users needs OS isolation and resource limits.

| Component | Controls | Trust boundary |
|---|---|---|
| Dispatcher | Fixed executable names and arguments, canonical workspace paths, pinned adapter versions, private reports and a single ACP prompt. | Trusts the installed executables, the caller's prompt, HOME and PATH directories, and stable paths during launch. Version output checks compatibility. Verify executables at provisioning. |
| ACP client | Advertises filesystem and terminal capabilities as disabled. Declines client methods and cancels permission requests for the active session. | Mediation covers requests sent to Delegist. Native tools, plugins, project instructions and hooks run under the agent's own policy. |
| Host | Uses dedicated users or containers, read-only mounts or scoped writable mounts, trusted verifiers, process and network restrictions, and host deadlines as needed. | A shared Unix identity can access artifacts, configuration and credentials. Descendants may survive termination of the dispatcher or its direct child. |

Delegist forwards HOME and a rebuilt PATH, excluding relative, missing and workspace-local directories. It disables automatic updates for Claude Code and OpenCode and disables OpenCode default plugins. Installed agents can use credentials and configuration in HOME. Review workspace settings and provision credentials with the smallest required scope. OS-level egress controls govern their network access. Standalone agent packages can include their own runtimes and receive security fixes separately.

Read-only and workspace-write profiles require OS isolation. The launcher applies ACP permission denial to mediated requests. The host enforces filesystem and process restrictions.

The artifact root must be a real private directory in the [configured platform data location](architecture.md#reports). Per-run names are random and created exclusively. Directories use 0700 and the report uses 0600, subject to a more restrictive umask. The report opens before adapter launch. Keep the parent directory and HOME under the host's control during execution. Delegist resolves data parent symlinks before checking workspace overlap and rejects symlinks at the application root. Report contents are untrusted. Account for prompts, agent state and provider retention separately. The host owns disk quotas and expiry for its private run directories. The client limits individual frame and report size. The host owns total execution time, storage and process limits.
