# Measuring a real orchestrator

The offline benchmark measures bytes that a host might load. This experiment measures what one chosen host actually loads and whether it completes the engineering work. Run it only after the operator authorizes the provider, model, spending limit and number of trials. No real orchestrator or provider run is included in the fixture results.

## Prepare matched trials

1. Use an openly licensed test repository at a recorded commit. Prepare one clean, equivalent worktree per task, group and repetition. Keep prompts, hidden acceptance checks and the verifier outside agent-writable paths. Allocate workspaces and enforce quotas in the host.
2. Freeze native CLI, adapter, acpx, dispatcher, OS, provider, orchestrator model, delegated model, cache strategy, credential scope and permission settings. Use the same effective OS sandbox, initial files, tool access and prompt bytes wherever possible. Do not weaken protections to obtain parity. Record unsupported model selection, native permission differences and unknown identities. Exclude confounded comparisons from causal claims while retaining the trials.
3. Start a fresh chat/session per independent trial, expose only the designated skill, and randomize group order within task and repetition. Predeclare at least three repetitions if budget allows. Keep warm-cache and cold-cache trials separate. Record the order, seed, task, fixture hash and time limit. Use the same policy for failures and never automatically retry interrupted work.
4. Give the host the same high-level instruction to delegate once and independently check the result. Let the host use a completion notification or one foreground wait. Preserve natural host behavior for a separate observational arm if it chooses to poll or read logs. Record all such reads and tool calls.

| Group | Configuration |
|---|---|
| A | Released acpx 0.23.0 and the bundled Skill. Use structured output. Predeclare a quiet-mode sensitivity run if comparing instruction footprint. |
| B | [Minimal acpx Skill](../benchmarks/minimal-acpx/SKILL.md) with quiet output. Use the same local adapter, text and policy as C. |
| C | [Delegist Skill](../skills/delegist/SKILL.md) with the pinned Delegist build and adapter. Record one execution receipt and any explicit report read. |

B versus C is primary. A versus B isolates instruction size only when options and output mode also match. Match the configured model and filesystem/network restrictions for all groups. Mark any pair with differing models or access as non-equivalent.

## Task cards and independent acceptance

| Category | Example task | Host-owned evidence |
|---|---|---|
| Read-only investigation | Locate both callers of a named symbol | Compare file/symbol pairs with a precomputed oracle and verify a clean worktree |
| Bug fix | Fix the empty-list case of a small parser | Hidden failing-before/passing-after regression and allowed diff scope |
| Unit tests | Cover the cache expiry boundary | New test passes correct implementation and fails a preselected mutant |
| Code review | Review a patch with a seeded correctness bug | Blind score against expected defect and location, record false positives |
| Failed execution | Run with a missing adapter or a deliberately denied operation | Stable error or uncertainty, no false completion, inspect any side effects |
| Large output | Investigate a repository with a large generated file | Correct answer against oracle, trace bytes and diagnostic reads |
| Uncertain execution | Inject a backend timeout after writing a marker in a disposable workspace | Confirm the marker and no false completion. Review process, Git and external state before any new trial. |

For the read-only and review cards, define in advance where answers must be returned. C's report offers a 1,024-byte prefix. If a result cannot be retrieved in full and the acceptance rubric requires it, score the trial accordingly. Use the same acceptance rubric for B and C.

### Choose a delivery channel before dispatch

The [reference host](../examples/orchestrator.py) defaults to `--require-output execution` for workspace checks. For the Factorist/Allocist/Contextist admission mapping and the decision table, see [output admission for complete-answer tasks](36-output-admission.md). For tasks that require returned content, the host must choose an appropriate channel before launching a worker. It owns the sandbox, trusted workspace root, protected report and artifact channels, and independent `--verify` executable. Protect the verifier and its oracle from worker writes. Use a fresh artifact destination and prevent concurrent changes during assessment.

**Answers.** Both `--require-output short-answer` and `--require-output complete-answer` require the full answer. The default `--answer-channel report-preview` can carry at most 1,024 UTF-8 bytes. The host rejects `--answer-channel none` before dispatch in either answer mode. Use `--required-answer-bytes N` only in these modes to declare a known minimum. A value outside 1–1,024 prevents dispatch. A shorter result fails assessment. When the length is unknown, admission cannot guarantee delivery. Choose a suitable artifact channel up front if truncation would make the trial unusable.

After a completed receipt, the host checks a version 2 report for the same agent with status `completed`. It rejects duplicate keys, missing or blank answers, malformed fields and truncated text before invoking the verifier. The verifier receives the recovered answer's exact UTF-8 bytes on stdin, without an added newline. Its exit code must be zero for acceptance.

**Artifacts.** Use `--require-output artifact --artifact-path /absolute/path/inside/workspace`. Preflight requires an absolute path beneath the trusted workspace root without parent traversal. Symlinks in the path below that root, including the final component, are forbidden. After completion the host checks the path again and reads a nonempty regular UTF-8 file of at most 65,536 bytes. The verifier receives those exact bytes on stdin. Only successful verification permits `artifact_verified: true`.

Keep execution status, content availability and acceptance separate. A failed verifier rejects the task even when the receipt says `completed`. Never replay a run, widen permissions or switch agents or models automatically to recover missing content. Reconcile unknown outcomes before considering any new execution. These checks leave the 384-byte receipt limit unchanged.

## Measurement and decision

Record one row per attempted trial. Suggested fields are run/group/task, versions and revision, effective capabilities, timing, correctness verdict and verifier evidence, failure class, receipt bytes, number of tool calls, status checks, detail reads, upstream bytes, additional disk bytes, and an equivalence note. Count interactions needed for verification as well as dispatch. Retain a row for every denial, missing capability, timeout, incomplete result or cancellation.

Collect actual orchestrator input, cached input when available, and output tokens through independent task acceptance. Include skill discovery, loaded instructions, diagnostic retrieval, and verification. Count host LLM invocations, tool-result bytes exposed to the model, and human interventions. Collect delegated-agent tokens and provider bills separately with their source. Use null for missing measurements. Never infer billed tokens from file size. Use the documented offline tokenizer only for text-size comparisons. Publish aggregated, redacted evidence after owner review.

Report per-task paired B/C differences, trial counts, median and spread, pass rate and uncertainty/unsupported counts. Separate correctness failures from transport failure. Compare full host cost only within matched trials that have actual usage. Retain the skill-only option if the receipt adds cost or loses necessary information without a compensating benefit.

## Reproducible fixtures

Use the [GrokBot operator guide](../benchmarks/operational/README.md) for the credential-free fault drill, frozen task cards, matched command plans and versioned JSONL aggregation. Record executor and context experiment results in their linked issues.

## First integration with GrokBot and Codex

Start with one authorized Group C bug-fix trial. Run Group B on an equivalent fresh worktree for the primary comparison when authorized. Use the same pinned Codex adapter, provider configuration, prompt bytes, verifier, effective sandbox and credential scope. Keep the host model, caches and acceptance policy comparable. Separate the accounts for host and worker token usage in the measurements.

Provision the following once under GrokBot's execution identity, from the Delegist checkout.

```sh
DELEGIST_ROOT="$PWD"
RUNTIME="$HOME/.local/share/delegist-runtime"
cargo build --release --locked
sh scripts/provision-runtime.sh "$RUNTIME"
export PATH="$DELEGIST_ROOT/target/release:$RUNTIME/runtime/bin:$PATH"
delegist doctor
```

Apply that PATH to GrokBot's tool process and provision Codex authentication for the same execution identity. Keep the runtime prefix, prompt and verifier outside the worker-writable worktree. Set `WORKSPACE`, `PROMPT` and `VERIFY` to absolute paths for the disposable worktree, task prompt and trusted executable verifier. Set `TASK_ID` to the trial ID. In GrokBot's configured skill search path for each fresh chat, load only the designated Skill directory. Give GrokBot the same instruction in each arm to delegate once, await the tool, reconcile uncertainty, and obtain the independent acceptance verdict.

Group C loads `$DELEGIST_ROOT/skills/delegist` and dispatches:

```sh
delegist run --agent codex --task "$TASK_ID" --cwd "$WORKSPACE" --prompt-file "$PROMPT"
```

Group B loads `$DELEGIST_ROOT/benchmarks/minimal-acpx` and dispatches:

```sh
acpx --cwd "$WORKSPACE" --agent codex-acp \
  --deny-all --non-interactive-permissions fail --no-fs --no-terminal \
  --prompt-retries 0 --format quiet exec --file "$PROMPT"
```

Collect each tool's exit status and stdout as separate fields. Run the same host-owned acceptance command in either arm in a separate sandbox when evidence and reconciliation permit:

```sh
(cd "$WORKSPACE" && "$VERIFY")
```

Record the verifier exit status and its independently assessed verdict. An absent receipt, lost transport, or an interrupted turn calls for reconciliation before further execution. A completed receipt and a successful verifier exit are separate observations. If diagnostics are needed, use an explicit bounded read and record what GrokBot actually saw.

GrokBot must record each host-model call's input, output and cached input when the provider supplies it. Include discovery and loaded skill text, tool results exposed to the model, diagnostic calls and verification interactions through the acceptance decision. It must also record invocation count, dispatch and end-to-end wall time, verdict, human intervention, and uncertain outcomes. Obtain Codex worker tokens separately from worker/provider telemetry. Use null for unreported usage. The receipt carries no token accounting, and the offline benchmarks remain estimates.

## Generic host integration

Run these commands from the Delegist checkout. Use a trusted runtime prefix outside the delegated workspace.

```sh
cargo build --release --locked
sh scripts/provision-runtime.sh "$HOME/.local/share/delegist-runtime"
export PATH="$PWD/target/release:$HOME/.local/share/delegist-runtime/runtime/bin:$PATH"
delegist doctor
```

Authenticate the selected agent in the host-provisioned execution identity and install the [Skill directory](../skills/delegist) in the orchestrator's search path. For investigation, mount the repository read-only with access only to the paths required by the task. For a bug fix, make only a disposable worktree writable and run the verifier independently. The host chooses and enforces these profiles. Delegist applies ACP permission denial and cannot grant write rights or enforce read-only filesystem access.

Use the receipt status and process exit code together. Run an independent verifier for a completed turn. Inspect failed turns for side effects. Treat missing receipts and unknown outcomes as unresolved, and reconcile process, workspace, Git, artifact and external state as applicable before another run. The reference host can read validated report metadata on explicit request.


[examples/orchestrator.py](../examples/orchestrator.py) launches one foreground child with direct arguments, awaits a process-completion event, checks the receipt and optionally reads selected diagnostic fields. It then runs a trusted verifier in the allocated workspace. Supply the verifier separately and isolate it appropriately if it executes repository code.

```sh
python3 examples/orchestrator.py --delegist /path/to/delegist \
  --agent codex --task parser-empty --cwd /isolated/worktree \
  --prompt /host/tasks/parser.md --verify /host/checks/parser-empty
```

Add `--diagnostics` for a bounded report read. The example writes only counts, stream validity and stop reason to stderr. Its own JSON distinguishes a completed turn from an independently verified task. The credential-free `python3 tests/reference_smoke.py` demonstrates both acceptance and rejection of a completed turn.

An asynchronous orchestrator can run this coroutine as a tool task and notify its own scheduler when the awaited process exits. A synchronous host can block once on the CLI. Neither integration calls a model to check progress. Hosts that abandon children on disconnect need their own lifecycle containment and unknown-outcome reconciliation before using this in production.
