# Offline quiet acpx and Delegist comparison

This [#26](https://github.com/kousukekikuchi1984/Delegist/issues/26) control measures local client behavior with a synthetic ACP peer. For a real host, follow the [experiment protocol](../../docs/experiment-protocol.md) and obtain separate authorization.

Build a trusted checkout and record its revision. Use absolute paths to the installed acpx 0.23.0 and Node executables (resolve version manager shims). Python 3.10+ and a temporary filesystem that allows execution are required.

```sh
git rev-parse HEAD
cargo build --release --locked
python3 benchmarks/operational/arms.py --delegist "$PWD/target/release/delegist" \
  --acpx "$ACPX" --node "$NODE" self-test
python3 benchmarks/operational/paired.py --delegist "$PWD/target/release/delegist" \
  --acpx "$ACPX" --node "$NODE" --seed 26 >target/paired.jsonl
```

Each task runs three pairs with randomized order within each pair. Both clients get fresh empty workspaces and homes, identical prompt bytes, disabled filesystem and terminal capabilities, denied permissions, a 25-second process deadline, and the same mock answers and events. No retries. The mock adapts setup and request IDs to each client. The version string for the peer is synthetic. The preflight checks version strings, and the first output row records entry hashes. A matching CLI version does not identify a release build.

The independent check requires a successful command, matching prompt delivery and exact full answer bytes. B reads saved quiet stdout minus one framing newline. C parses the saved receipt and explicitly reads the referenced private report. Recovery here means reconstructing that answer without dispatching again. Neither arm tests a crash or lost capture. The verbose control expects rejection if only the prefix survives. The runner exits nonzero after recording all trials if fixture expectations fail. A passing fixture may include rejected tasks.

Each trial records dispatch time through process cleanup and elapsed time through capture and assessment. The summary gives minimum, median and maximum elapsed nanoseconds and paired differences across all attempts, including failures. A timeout has no measured output sizes. B exit status and C receipt classification stay distinct. Report size counts the file once, even if an extra diagnostic read checks truncation. Host and worker tokens remain null. There is no host model, skill loading, worker inference or billing. OS caches are uncontrolled. These figures cannot establish provider cost, host context savings or real engineering success.

## Local observation

macOS arm64, Node 25.9.0, quiet acpx 0.23.0, release-mode Delegist built from main `fafc9aa`, seed 26. All prompts matched, all processes exited zero and all six C receipts were completed. Sizes are bytes. Elapsed milliseconds include assessment.

| Full answer required | Arm | Stdout | Receipt | Report | Recovered | Accepted | Median ms (min–max) |
|---|---|---:|---:|---:|---:|---:|---:|
| 16 | B | 17 | — | — | 3/3 | 3/3 | 287 (282–305) |
| 16 | C | 103 | 103 | 494 | 3/3 | 3/3 | 138 (135–143) |
| 20,992 | B | 20,993 | — | — | 3/3 | 3/3 | 305 (300–332) |
| 20,992 | C | 103 | 103 | 1,505 | 0/3 | 0/3 | 131 (127–134) |

Median paired C minus B was −144 ms for short answers and −173 ms for verbose answers. The verbose C runs retained the first 1,024 bytes. A host requiring longer answers needs a separately verified artifact or another delivery path. Comparing costs per successful verbose answer is impossible in this sample.
