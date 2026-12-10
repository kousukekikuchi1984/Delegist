# A bounded receipt helps when the final answer grows

Five repetitions per cell on arm64 macOS, Rust 1.90.0 release build, 2026-12-10. All runs were credential-free. The synthetic software checks passed for all 16 group/scenario combinations. These checks establish correct handling of the fixture outcomes, not engineering task correctness in a live system.

| Skill | Front matter | Body | Whole file |
|---|---:|---:|---:|
| A · native CLI, no skill | 0 | 0 | 0 |
| B · official acpx 0.23.0 | 67 | 10,273 | 10,339 |
| C · minimal quiet acpx | 22 | 82 | 103 |
| D · dispatcher | 32 | 77 | 108 |

Counts use tiktoken 0.12.0, cl100k_base, ordinary encoding of exact UTF-8 bytes, including newlines. Columns are encoded separately. Discovery is approximated by YAML front matter including delimiters. Actual host serialization/caching can differ. The full upstream skill is an available instruction load, not an assumption that it is always injected.

## Orchestrator-facing stdout

Cells show **bytes / tokens** including the final newline. A and C returned identical output for this fixture. B used structured mode and D consumed that same stream. B can also select quiet mode, which gives C's output sizes with B's skill.

| Fixture | A · native | B · ACP stream | C · quiet | D · receipt | D report bytes |
|---|---:|---:|---:|---:|---:|
| Short answer | 17 / 4 | 383 / 101 | 17 / 4 | 103 / 38–40 | 261 |
| 128 tool updates, same short answer | 17 / 4 | 78,225 / 15,589 | 17 / 4 | 103 / 32–40 | 265 |
| 128 tool updates, verbose final answer | 20,993 / 3,073 | 99,201 / 18,658 | 20,993 / 3,073 | 103 / 36–38 | 1,272 |
| Prompt error | 0 / 0 | 222 / 64 | 0 / 0 | 122 / 41–45 | 245 |

The raw D inputs in bytes and tokens are the B column. A and C have no subsequent filtering in this harness. Their nonzero exit is available even when stdout is empty. The comparison excludes stderr for all groups. Random execution IDs account for D's token ranges. Report storage counts file contents only. A–C have zero dispatcher artifact bytes. Native agent state and filesystem allocation were not measured.

For the verbose case, D reduced bytes by **99.51% against C** and **99.90% against B**. For short results, C saved 86 bytes relative to D and returned the actual answer. D returns a typed state and reference. A host that needs answer text must make an explicit retrieval, and the report contains only its bounded prefix. Reading that report adds bytes and tokens to consumption. A long answer needed in full is a poor fit for this interface.

All groups require **one** foreground invocation and **zero** status checks to get the turn outcome. No group has an interaction-count advantage here. D adds zero inference calls, zero LLM polling and no automatic raw-log injection. Independent verification and optional diagnostic reads are additional host actions for whichever group needs them. Accepted/status budgets are inapplicable because neither asynchronous admission nor status is exposed.

## Cost of the boundary

Median wall time in milliseconds, measured with a monotonic clock around process spawn and wait. Each fake backend is a fresh Python process. D also spawns a version probe. Timings include runtime startup, parsing, file creation and syncing the report.

| Fixture | A | B | C | D | D minus B |
|---|---:|---:|---:|---:|---:|
| Short | 37.03 | 36.67 | 39.25 | 83.81 | 47.14 |
| Tools | 36.70 | 37.80 | 36.80 | 87.05 | 49.25 |
| Verbose | 40.33 | 41.48 | 40.17 | 88.96 | 47.48 |
| Failure | 40.31 | 40.73 | 40.53 | 80.62 | 39.89 |

Median dispatch --help startup was 4.35 ms. The D-minus-B column measures the incremental end-to-end processing cost and includes the probe. It does not isolate parser CPU or predict real acpx latency. Per-invocation peak RSS readings for D ranged from 16,736 to 17,088 KiB across scenario maxima. The harness uses wait4 child resource accounting; the kernel may include descendants. These figures are unsuitable as measurements of the Rust heap alone.

## Reproduce

```sh
cargo build --release --locked
python3 -m venv .venv
.venv/bin/pip install -r benchmarks/requirements.txt
.venv/bin/python benchmarks/measure.py
```

Initial setup downloads the tokenizer and its vocabulary. Once cached, the standard run needs no network, provider or installed acpx. The runner uses the [frozen configurations](../benchmarks/baselines.md), checks the receipt/report against known fixture outcomes, asserts skill and response budgets and prints all measurements. To verify B's frozen counts from the released package, add `--official-skill /path/to/acpx/skills/acpx/SKILL.md`. The harness checks the SHA-256 digest before using it. CI runs a one-repeat regression.

The direct native baseline uses Codex's plain final-answer shape and the ACP fixture uses a simplified deterministic exchange. The four selectors simulate work; no agent solves a problem. There are no provider-reported usage figures for either orchestrator or delegated agent. The evidence supports a hard bound and improved failure semantics. For consistently short answers, the minimal skill is sufficient. Use the [external experiment](experiment-protocol.md) before drawing conclusions about total inference cost, accuracy or time saved.
