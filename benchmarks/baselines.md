# Frozen baseline configurations

| Group | Skill loaded by the host | Command path |
|---|---|---|
| A | Official acpx 0.23.0 Skill | Explicit local adapter with `--format json --json-strict`, one documented acpx exec call |
| B | [Minimal acpx Skill](minimal-acpx/SKILL.md) | Same adapter and acpx options with `--format quiet` |
| C | [Delegist Skill](../skills/delegist/SKILL.md) | One Delegist run, pinned structured acpx underneath |

The benchmark uses identical selectors, plain text prompts, workspace and agent settings. A, B and C each make one host invocation. Delegist adds a subprocess version probe, parses structured replay and persists a bounded report. A and B do not parse acpx output on the host. The live experiment can add an A quiet run to control for output format. A separate credential-free integration test exercises the released acpx binary with mock ACP peers.

The synthetic backend emits the documented output shapes. It also injects stderr in the verbose fixture to exercise what a host sees if the upstream process writes diagnostics. Its stderr volume is a test input and does not estimate real acpx logging volume. The timeout selector writes a marker before returning the upstream timeout exit code. Only the termination fixture sends a process signal.

Use the optional released-acpx lane to run A, B, and C with real acpx and a mock ACP peer on both successful answer sizes. Agent inference and a host's Skill-loading behavior are outside both benchmark lanes.
