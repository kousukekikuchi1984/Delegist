# Delegist benchmark

The results below are from the pre-migration build, with five repetitions per cell on arm64 macOS using Rust 1.90.0 on 2026-12-11. The benchmark uses deterministic fixtures without provider credentials. Estimated text tokens use tiktoken 0.12.0 and cl100k_base ordinary encoding of UTF-8 bytes. No provider-reported token data was collected.

| Skill | Discovery bytes / tokens | Full bytes / tokens |
|---|---:|---:|
| A · official acpx 0.23.0 | 318 / 67 | 45,502 / 10,339 |
| B · minimal quiet acpx | 96 / 22 | 424 / 103 |
| C · Delegist | 108 / 21 | 581 / 131 |

Discovery uses YAML front matter including delimiters. Hosts can format or cache instructions differently. The host may load the official Skill progressively.

## Context and runtime

Stdout cells show bytes and estimated tokens. Stderr shows bytes for A / B / C. See the [baseline definitions](../benchmarks/baselines.md) for production command paths and replay differences.

| Fixture | A stdout | B stdout | C stdout | Stderr A / B / C |
|---|---:|---:|---:|---:|
| Short | 383 / 101 | 17 / 4 | 103 / 38–40 | 0 / 0 / 0 |
| 128 tool updates, short answer | 78,225 / 15,589 | 17 / 4 | 103 / 34–42 | 0 / 0 / 0 |
| 128 tool updates, verbose answer | 99,201 / 18,658 | 20,993 / 3,073 | 103 / 36–40 | 21,504 / 21,504 / 0 |
| Correlated prompt error | 222 / 64 | 0 / 0 | 122 / 39–49 | 0 / 0 / 0 |

C reduced stdout by **99.51%** against B on the verbose fixture. B emitted 86 fewer stdout bytes for short answers and returned the answer directly. C exposes status and a report reference. If the host needs text, one explicit report read adds bytes and retrieves only a bounded prefix. All trials used one foreground invocation and zero status checks.

C's receipts were 103–139 bytes across all ten fixtures and its reports were 245–1,272 bytes. A's stdout gives the raw ACP replay size consumed by C. B hides intermediate ACP output. Random receipt IDs account for the token ranges. C's verbose fixture had a median wall time of 53.22 ms versus 20.82 ms for B, including adapter version preflight and report creation. Its standalone help startup median was 3.10 ms. Peak per-trial RSS for C reached 17,296 KiB by wait4 accounting, which can include subprocesses. The timings include the Python replay process. Live-agent latency and host memory can differ.

## Released acpx with a mock ACP peer

A second measurement used the actual acpx 0.23.0 binary, Node 25.9.0, the same structured and quiet option sets, and a credential-free ACP peer. The peer supplied the same short and verbose answers. Initialization and session traffic make structured stdout larger than replay stdout. There were no provider requests and all three groups had zero stderr in this lane.

| Fixture | A stdout bytes / tokens | B stdout bytes / tokens | C stdout bytes / max tokens |
|---|---:|---:|---:|
| Short | 891 / 268 | 17 / 4 | 103 / 40 |
| Verbose | 99,711 / 18,825 | 20,993 / 3,073 | 103 / 38 |

For the verbose case the median times were 216.39 ms for A, 224.01 ms for B, and 381.60 ms for C. These include Node startup and mock ACP setup. This historical lane used the pre-migration Delegist build. The current harness directly drives its mock ACP peer for Group C and uses replay for A and B.

## Execution outcomes

| Expected outcome | Fixture conditions | Correct C trials |
|---|---|---:|
| completed | Short, tool-heavy, and verbose turns with a correlated end_turn and exit 0 | 15 / 15 |
| failed | Correlated prompt error with exit 1 | 5 / 5 |
| unknown | Signal after terminal evidence, interrupted final frame, missing terminal event, duplicate stop reason, reported timeout after a workspace write, and backend error after submission | 30 / 30 |

There were zero false completions and zero false failures. No uncertain receipt advertised retry safety. A and B expose raw output and exit status, so the harness leaves their outcomes unclassified. Treating exit 0 as completion would misclassify the interrupted, missing, and malformed terminal fixtures. The timeout fixture demonstrates possible side effects despite a backend timeout.

## Run the regression checks

```sh
cargo build --release --locked
python3 -m venv .venv
.venv/bin/pip install -r benchmarks/requirements.txt
.venv/bin/python benchmarks/measure.py
```

The current regression harness measures Group C over direct ACP and retains synthetic acpx output for Groups A and B. Initial setup downloads the tokenizer and vocabulary. Once cached, runs need no network, provider, or installed acpx. Add `--official-skill /path/to/acpx/skills/acpx/SKILL.md` to verify the frozen upstream counts against the released file's digest. CI runs a single repetition and checks the skill budgets, the 384-byte receipt limit, exit status, outcome, and stderr for every candidate fixture. Use the [live experiment protocol](experiment-protocol.md) to measure actual consumption in an external orchestrator.
