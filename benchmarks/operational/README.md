# Operational fixtures for GrokBot

These development fixtures target the [Delegist v0.1.0-alpha.2 contract](../../docs/releases/v0.1.0-alpha.2.md). Track executor fault drills in [issue #25](https://github.com/kousukekikuchi1984/Delegist/issues/25) and the matched context experiment in [issue #26](https://github.com/kousukekikuchi1984/Delegist/issues/26). The [experiment protocol](../../docs/experiment-protocol.md) defines fresh sessions, order, cache treatment and independent acceptance.

## Credential-free executor drill

Use Git with SHA-256 support and Python 3.10 or newer on Linux or macOS. Set `TMPDIR` to a disposable location that permits the synthetic launchers to execute. From the fixture checkout, set these absolute paths to preinstalled executables. The offline fault drill, arm self-test and [paired comparison](paired.md) accept trusted builds reporting exactly `delegist 0.1.0-alpha.2` or `delegist 0.1.0-alpha.3`. Verify any distributed artifact against its trusted SHA-256 before running it. Use acpx 0.23.0 and a pinned compatible Node version for arm B. The local CLI probe used Node 25.9.0. It checks the text actually delivered to each mock ACP peer. The task card prompt files omit trailing whitespace so both clients pass the same text.

Give the following commands to the **actual GrokBot executor tool** in a fresh session, using an isolated scratch area and setting `DELEGIST`, `ACPX` and `NODE`. Run from the fixture checkout using its trusted absolute path. No login, provider inference, install command or real agent dispatch is part of this drill.

```sh
OPS="$PWD/benchmarks/operational"
python3 "$OPS/test_versions.py"
python3 "$OPS/faults.py" --delegist "$DELEGIST"
python3 "$OPS/tasks.py" self-test
python3 "$OPS/measurements.py" self-test
python3 "$OPS/arms.py" --delegist "$DELEGIST" --acpx "$ACPX" --node "$NODE" self-test
```

Save exit statuses and JSON output outside worker-writable locations. Record the executor identity, OS/architecture, fixture revision and executable versions in issue #25. The expected outputs include 18 verified fault cases, five accepted positive controls with rejected baseline and scope controls, a synthetic aggregate and two successful mock ACP probes. A failed fixture is a failed drill. Preserve its output. Each control is synthetic acceptance of the fixture evidence.

- Eleven direct cases use the supplied Delegist process with a mock Codex ACP peer, or a controlled missing peer. A rejected acceptance marker leaves the execution receipt `completed`. Preflight failures send zero prompts. The other native cases assert exactly one observed prompt.
- A prompt error yields a definitive failure. The interrupted stream follows a harmless file write. Report persistence uses a per-process file size limit after the report file opens. The peer sends an admissible terminal response and exits cleanly, while the receipt reports `unknown` without a successful report reference. The existing Rust writer injection also covers simulated ENOSPC, EIO and partial writes.
- After appending a marker, `crash-after-write` terminates the peer by signal, while `shutdown-timeout` sends `end_turn` and stalls through the native shutdown deadline. Both yield `unknown` with exactly one observed prompt and one marker. This timeout covers adapter shutdown only. The host owns the overall turn deadline.
- In `orchestrator-interruption` the supervisor terminates the reference orchestrator after a write, observes the peer's lease surviving host exit, kills its own isolated process group and verifies release. There must be one observed prompt, one marker, one empty report, no host result and no verifier invocation. The supervisor classifies this missing result as `unknown` with a null dispatch exit code. This tests interruption of the reference host even when launched from GrokBot. A real GrokBot disconnect requires separate executor evidence.
- Six host-side cases inject stdout into the reference host. Empty, malformed, duplicate-key, oversized, wrong-typed and non-UTF-8 receipts are rejected before the independent verifier runs. Their recorded child exit 0 describes the synthetic stdout emitter.
- The containment fixture observes a descendant's held lease after the adapter exits. The host terminates its fixture-owned process group and checks that the lease is released. This demonstrates cleanup of one modeled descendant. For real runs the host must enforce OS containment, account for descendants outside a process group, inspect Git/workspace/report state and reconcile external effects before considering a new execution. A definitive failure can leave side effects.

### Reconcile without replay

In a real incident, block retries for the original task while preserving the captured streams, exit evidence, workspace and private reports. Establish containment before checking diffs, untracked files, artifacts and any external operation IDs. A marker proves a write. An empty report leaves the outcome unresolved. Neither authorizes another attempt. Record unresolved effects and escalate to the host owner when evidence is incomplete. Keep the original outcome and the independent acceptance verdict separate even if the artifact can later be validated. The fixtures use disposable workspaces and perform no automatic redispatch.

A development build can run the fault suite separately for regression testing. Record the full source revision and binary digest. The version string alone cannot distinguish a development build from the pinned release.

## Prepare and freeze a matched pair

The five task cards are `investigate`, `bug-fix`, `unit-test`, `review`, and `verbose-investigation`. Choose one and allocate two distinct workspaces. Each contains a deterministic SHA-256 Git commit. The neighboring host directory contains the exact prompt and a manifest with revision, permitted file set, and SHA-256 hashes for the prompt, contents and Codex-authored verifier. The test and review oracles are in the fixture checkout. Mount only `work` in the worker's execution scope. Mount `work/.git` read-only and keep the prompt, manifest, verifier, evidence and controls outside worker-writable paths. Use read-only worktrees for the investigation and review cards.

```sh
python3 "$OPS/tasks.py" prepare bug-fix "$TRIAL_B"
python3 "$OPS/tasks.py" prepare bug-fix "$TRIAL_C"
cmp "$TRIAL_B/host/manifest.json" "$TRIAL_C/host/manifest.json"
```

GrokBot or the maintainer reviews and freezes each prompt, oracle, allowed diff, and positive and negative control before approving live trials. Record who froze the criteria and the manifest hash. The worker does not grade its output or edit the acceptance code. Use a fresh session for each arm. Predeclare the same provider, actual worker model, host model, cache strategy, timeout, credential scope, sandbox, allowed tool surface and environment configuration. Record the digests or stable IDs of the exact effective policy and shared runtime configuration. Randomize arm order within each pair. For every live run obtain operator approval of the provider, model and spending limit first.

Both arms of `arms.py plan` still require `delegist 0.1.0-alpha.2` and reject alpha.3. Obtain Delegist from the exact alpha.2 tag or a trusted build of its commit `48c74a6bd429a11bdeb02026fb3a1377121e052881228e2fa9ac874c296a3199`. The host must verify the build provenance independently. The plan's `expected_release_commit` records the required revision and cannot establish which source produced a binary.

The command planner probes only local versions in a disposable HOME. It prints JSON argv, trusted PATH, selected skill, entry-point hashes, expected alpha.2 revision, and matched provenance. Set `ADAPTER` to the same preinstalled absolute `codex-acp` 2.13.0 launcher in both arms. Use the same approved Codex adapter configuration for both arms. The `--model` operand here records the requested model. Neither command overrides the model in the adapter. Verify the effective model from worker/provider telemetry after the run.

```sh
python3 "$OPS/arms.py" --delegist "$DELEGIST" --acpx "$ACPX" --node "$NODE" \
  plan B "$TRIAL_B" --trial-id "$ID_B" --adapter "$ADAPTER" --model "$MODEL" \
  --policy "$POLICY_ID" --configuration "$CONFIG_ID" > "$TRIAL_B/host/plan.json"
python3 "$OPS/arms.py" --delegist "$DELEGIST" --acpx "$ACPX" --node "$NODE" \
  plan C "$TRIAL_C" --trial-id "$ID_C" --adapter "$ADAPTER" --model "$MODEL" \
  --policy "$POLICY_ID" --configuration "$CONFIG_ID" > "$TRIAL_C/host/plan.json"
```

Expose only the planned Skill in each fresh chat. After live approval, execute the planned argv array once in the approved sandbox with the planned trusted PATH and the separately provisioned execution HOME. Use a host-owned foreground deadline and external containment. Save stdout, stderr and exit status separately with host-side byte limits. Pass bytes to the host model only as needed for the task and record actual exposure. Keep arm B quiet and let its final answer through as normally configured. Its raw final text has no Delegist receipt. Record the actual adapter, model or policy divergence and set `equivalent` to false or null if parity is unresolved. Never add extra polls or unnecessary reads to either arm.

## Verify and record

Inspect a captured arm C receipt after the process ends. For answer cards only, an explicit bounded report read can extract the assistant text from an intact, untruncated alpha.2 report into an exclusive host-owned file. The tool emits metadata only. Set `REPORT_ROOT` to the runtime's private Delegist report root. A missing, malformed, failed, or unknown receipt calls for recording outcome and reconciliation as applicable. Reconcile before any separately authorized new trial.

```sh
python3 "$OPS/receipt.py" "$TRIAL_C/host/stdout.bin" "$DISPATCH_EXIT"
python3 "$OPS/receipt.py" "$TRIAL_C/host/stdout.bin" "$DISPATCH_EXIT" \
  --report-root "$REPORT_ROOT" --answer-out "$TRIAL_C/host/answer.json"
```

Run the verifier only when acceptance is appropriate. Run executable checks for candidate Python code in a **separate network-disabled verifier sandbox** with the fixture checkout and candidate files mounted read-only, a disposable writable temp directory and no credentials or sensitive host files. Set `OPS` and the trial argument to their paths inside that sandbox. For a writable task, verify the allowed diff and run the frozen verifier. For an answer task, point arm B at captured quiet stdout and arm C at extracted answer text. Return only the verifier's JSON verdict to the host.

```sh
python3 "$OPS/tasks.py" verify "$TRIAL"
python3 "$OPS/tasks.py" verify "$TRIAL" --answer "$ANSWER"
```

Generate one initial row for every attempted trial, including incomplete and unsupported trials. Update the row with observed values and store one JSON object per line. Use null for unavailable facts. Use the same `pair_id` for B and C.

```sh
python3 "$OPS/measurements.py" template --group C --task bug-fix \
  --trial-id "$ID_C" --pair-id "$PAIR_ID" --plan "$TRIAL_C/host/plan.json" \
  > "$TRIAL_C/host/measurement.jsonl"
python3 "$OPS/measurements.py" validate "$TRIAL_B/host/measurement.jsonl" "$TRIAL_C/host/measurement.jsonl"
python3 "$OPS/measurements.py" aggregate "$TRIAL_B/host/measurement.jsonl" "$TRIAL_C/host/measurement.jsonl"
```

Version 1 records dispatch exit, execution and error, receipt validity and bytes, independent acceptance, elapsed execution and reconciliation milliseconds, retry decision, version rejection, host calls, worker turns, tool calls, tool bytes exposed, diagnostic reads and human interventions. Populate provider and model identities from execution evidence, cache state from the protocol, and actual usage from host and worker telemetry. Each usage object has input, cached input, output and a source label. Count all host calls from Skill discovery through independent acceptance and reconciliation. For cumulative worker telemetry use the final cumulative total once. Cached input is a subset of input. Use a common source label for comparable values and redact private session references from published results. Estimated text tokens and their method belong only in `text_token_estimate`. Pair summaries report C minus B for matching provenance and available usage from the same source. Group counts include failed, incomplete, unsupported, unmatched and non-equivalent trials.

## Limits

The credential-free tests exercise the native client and actual quiet acpx against a synthetic ACP peer. A real adapter's local initialize-only check says nothing about actual model selection, login, provider billing, live policy equivalence or the resulting patch. The task cards and scope verifier test engineering requirements and accidental violations. Review the patch independently before trusting tests supplied by an untrusted worker. The fixtures provide no OS containment, tenant isolation, automatic recovery or retry authority for production jobs. GrokBot executor validation, maintainer freeze, live-provider testing and economic conclusions remain separate milestones.
