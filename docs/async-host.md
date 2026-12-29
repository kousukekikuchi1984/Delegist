# Local background tasks

[async_host.py](../examples/async_host.py) is a Python host example for a trusted Linux or macOS machine. It starts a detached local supervisor for each task. No model is called to check progress. There is no hosted service, webhook, external messaging protocol or remote delivery guarantee. The Delegist CLI still runs one foreground turn with its existing receipt contract.

## Submit once and read by task ID

Use Python 3.10 or newer. Set `STATE` to a dedicated host-owned directory outside the worker workspace on a local filesystem with advisory locking. The host creates it with mode 0700 or requires a private existing directory. Keep this directory, private reports, credentials, executables, prompts and verification oracles inaccessible to the worker. Enforce isolation and resource limits outside this example. A directory mode cannot separate processes running as the same user.

From a trusted checkout, set the remaining variables to absolute paths to the trusted Delegist executable, isolated workspace, prompt and independent verifier. Use an authorized worker identity and budget. Only the submit command below launches a worker.

```sh
host() { python3 examples/async_host.py --state "$STATE" "$@"; }
host submit --task parser-001 --delegist "$DELEGIST" --agent codex \
  --cwd "$WORKSPACE" --prompt "$PROMPT" --verify "$VERIFY"
host get --task parser-001
host wait --task parser-001 --timeout 60
host events
```

Use a fresh ID of 1–64 ASCII letters, digits, underscores or hyphens, starting with a letter or digit. Submission returns a local `running` acknowledgement without waiting for worker completion. It cannot prove dispatch or success. A second submission under the same ID is rejected. Use `get` for one snapshot or `wait` for a bounded foreground wait. A timeout returns the current state and does not cancel the supervisor. `events` lists terminal records as JSON Lines. Consumers should deduplicate by task ID when reading again.

A `finished` record describes the host lifecycle. Read `execution`, `acceptance` and `reconciliation_required` separately. A completed turn can fail verification. A pre-dispatch admission rejection records `execution: null`, `dispatch_attempted: false`, `acceptance: "rejected"` and an error. See [answer and artifact requirements](experiment-protocol.md#choose-a-delivery-channel-before-dispatch). A failed or interrupted turn may already have changed files or external systems.

## Observe selected GitHub Actions runs

Use a trusted authenticated GitHub CLI with read access to github.com. Set `GH_BIN` to its absolute path. The caller selects all relevant workflow run IDs and the exact commit independently. The following command starts a separate local task.

```sh
host watch-ci --task checks-001 --gh "$GH_BIN" --repo "$OWNER/$REPO" \
  --sha "$FULL_SHA" --run-id "$NATIVE_RUN" --run-id "$FORMAL_RUN"
host wait --task checks-001 --timeout 60
```

Supply the canonical owner and repository spelling, 40 or 64 hexadecimal SHA digits and 1–16 distinct positive numeric run IDs. The supervisor uses read-only `gh run view` requests. Each request has a 30-second limit within a one-hour observation window. Pending runs are polled every 15 seconds. Each response must match the repository URL, run ID and full SHA. The supervisor reads completed runs again to confirm the attempt number and conclusion.

The terminal record includes `repo`, `sha`, `run_ids` and `ci`. All selected runs must succeed for `success`. A confirmed failure, cancellation, timeout, startup failure or action required yields `failure`. Inconclusive evidence, changed terminal snapshots, malformed responses, CLI errors or observation timeout yield `unknown`. A skipped or neutral result alone cannot establish success. No CI outcome accepts an artifact, merges a PR or triggers another run. This snapshot cannot prove that all required checks were selected or that the branch and checks remain unchanged. Recheck before a release or merge decision.

## Recover after interruption

Reconnect using the same state directory and task ID. A client disconnect need not stop a detached supervisor. A machine restart can stop every process. The host provides no automatic restart, replay or cross-machine coordination. If a supervisor loses its lock without writing a result, the next observation records `SUPERVISOR_LOST`. A worker task becomes `unknown` with `not_accepted` and requires reconciliation. A CI task records `ci: "unknown"`. Preserve state if submission acknowledgement is lost. Inspect process containment, descendants, Git, workspace, private reports, artifacts and external effects before considering another execution. Never bypass a duplicate ID or unresolved result by blindly creating a new task.
