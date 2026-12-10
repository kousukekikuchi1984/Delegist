# Security boundary

Use a dedicated unprivileged execution identity, a trusted installation and an isolated workspace. A host running arbitrary coding agents for mutually untrusted users needs OS isolation and resource limits.

| Component | Controls | Limits |
|---|---|---|
| Dispatcher | Fixed agent mapping. Direct argv. Canonical working directory. Exact version gate. Private input and report files. No retries, downloads, config edits or policy decisions from agent text. | Trusts installed executables, HOME, PATH directories, caller-owned prompt and stable workspace during launch. Version output is a compatibility check. It does not authenticate binaries. |
| acpx | Explicit adapter command, deny-all ACP permission decisions, non-interactive fail, disabled advertised filesystem and terminal capabilities, zero prompt retries. | ACP permissions govern mediated requests. Config files can define executable launchers, credentials and MCP servers. The dispatcher rejects both the workspace .acpxrc.json and HOME/.acpx/config.json, including dangling symlinks. |
| Agent and adapter | Runtime is preinstalled by the operator. Provider credentials and model defaults belong to the provisioned runtime. | Native tools, plugins, project instructions and hooks may operate outside ACP mediation. [Claude's settings/approval ordering](https://github.com/openclaw/acpx/blob/v0.23.0/agents/Claude.md) is one concrete example. Review workspace configuration before allowing native code execution. |
| Execution environment | Use separate users or containers, read-only mounts or scoped writable mounts, trusted verifiers, process and network restrictions, and host deadlines as required. | A shared Unix UID is not isolation. A malicious peer with the same rights can read or modify artifacts, credentials, workspace configuration and binaries. The dispatcher cannot prove that all descendants stopped. |

The child inherits only HOME and a rebuilt PATH. Relative, missing and workspace-local PATH directories are excluded. Use ordinary installed binaries or trustworthy wrappers that work in this minimal environment. Do not put untrusted or shared writable directories in PATH. No API key, SSH agent socket, proxy variable, or Node preload option is copied from the ambient environment. Adapters running with this HOME may still access stored credentials and system services. Provision narrowly scoped authentication and prevent network access to other services where practical.

Read-only and workspace-write profiles are **unsupported**. Neither a prompt instruction, an ACP denial, a post-run Git diff nor an agent's self-report enforces an OS access policy. Do not disable approval checks to make a failed task succeed.

The artifact root must be a real private directory under trusted HOME. Per-run names are randomly generated and created exclusively, independently of task IDs. Directories use 0700 and the newly created report uses 0600, subject to a more restrictive umask. The file is opened before agent launch. Do not share HOME with an adversary or concurrently replace paths during dispatch. Report contents remain untrusted. Retrieve only necessary fields and never execute returned text. Account for prompt files, acpx/agent state, the OS filesystem and any provider retention separately.

There is no automatic report retention policy. The host owns disk quotas and expiry for its private run directories. The stream reader bounds frame memory and report size. It does not bound upstream disk use, total runtime, bytes produced or agent memory.
