# Frozen baseline configurations

| Group | Skill loaded by the host | Command path |
|---|---|---|
| A | Official acpx 0.23.0 Skill | Explicit local adapter with `--format json --json-strict`, one documented acpx exec call |
| B | [Minimal acpx Skill](minimal-acpx/SKILL.md) | Same adapter and acpx options with `--format quiet` |
| C | [Delegist Skill](../skills/delegist/SKILL.md) | One Delegist run over direct ACP |

Each group uses the same prompt and fixture behavior, with one host invocation. A and B replay structured and quiet output from acpx. Group C starts a mock ACP peer, performs the handshake and saves a bounded report. The live experiment can add an A quiet run to control for output format. [Benchmark results](../docs/benchmarks.md)

The verbose fixture emits stderr to exercise diagnostic isolation. Its size is a test input. The timeout selector writes a marker before its process exits. The termination fixture sends a process signal. Provider inference and the host's Skill-loading behavior are outside these checks.
