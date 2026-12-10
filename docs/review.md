# Post-review findings

The audit started at 91cd3ef from a clean SHA-256 checkout. The original nine Rust tests and baseline benchmark passed on arm64 macOS. The released backend remained acpx 0.23.0. CI already targeted both architectures on Linux and macOS with native tests, a static ELF interpreter check and restricted Linux containers.

| Original finding | Disposition |
|---|---|
| Git object format compatibility | Confirmed. Retain SHA-256 by owner decision. Documented the [verified Cloud workaround and migration considerations](compatibility.md#git-object-format-and-codex-cloud). |
| README begins with a Cloud workaround | The workaround was already below the quick start. Updated the introduction to lead with the receipt and moved the workaround to compatibility. |
| Incremental value beyond minimal acpx | Confirmed the need to test uncertainty and both output streams. Added a [three-way replay](benchmarks.md) with uncertainty fixtures. External telemetry is still pending. |
| Public names differ | Fixed for Cargo, CLI, Skill, installer and data paths. The existing GitHub repository URL and legacy user data remain available. |
| Four-platform CI | Already implemented. Kept the native matrix, Linux static verification and network-disabled container checks with capabilities dropped. |
| Implementation had not been reviewed | Completed the focused review below. |

## Source review

| Severity | Location and scenario | Correction and regression |
|---|---|---|
| High | [Event parser](../src/events.rs#L69). The parser could accept a terminal frame with duplicate fields, and a request already outstanding before submission could share the prompt ID. Either makes completion evidence ambiguous. | Reject duplicate envelope and terminal fields and track a bounded set of outstanding pre-prompt IDs. Regressions cover duplicate result keys, duplicate IDs and an overlapping request. An exit-zero process with rejected evidence emits unknown. |
| Medium | [Version preflight](../src/version.rs#L13) and [doctor](../src/doctor.rs). A stalled child or inherited pipe could block before work began. Doctor captured potentially unlimited output to disk. | Use one deadline and a bounded nonblocking read. Stop and reap the direct probe child on failure. The stalled-probe test checks bounded return without turn admission. |
| Medium | [Reference integration](../examples/orchestrator.py#L24). Explicit diagnostics validated file size but could re-emit agent-controlled field values as metadata. | Read only bounded regular files, reject direct symlinks, and validate types and stop reason. The reference test rejects an agent string in the event counter. |
| Medium | [Artifact placement](../src/main.rs). A platform data parent may resolve through a symlink into the workspace. That would place reports where the delegated agent can alter them. | Resolve the data parent before admission, reject workspace overlap, and keep root symlink rejection. Regressions cover both parent and root links. |
| Low | [Receipt serialization and artifact lifecycle](../src/main.rs). The budget fallback overwrote known execution status. A failed spawn could leave an empty report. | Strip optional references while retaining status and exit code. Keep the run directory after saving its report. Tests cover UTF-8 byte counts, escaped and oversized values, and failed-spawn cleanup. |

The boundary trusts installed adapters, backend process status, and host-owned filesystem paths. ACP decisions and Git worktrees do not provide OS isolation. Execution deadlines, descendant containment and reconciliation remain host responsibilities. Doctor, mock ACP and native CI establish version, transport and platform behavior. Live login, model replies, external effects and actual orchestrator usage require separate evidence.
