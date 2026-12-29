"""Exercise opt-in delivery across process exits without credentials or a network."""

from contextlib import contextmanager
import fcntl
import json
from pathlib import Path
import select
import shutil
import subprocess
import sys
import tempfile
from time import monotonic, sleep

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"

# Replace the entire transport module in an isolated copy of the CLI. The crash
# fixture stops after the simulated remote effect but before the response.
TRANSPORT = """
import json
from pathlib import Path
from time import sleep

def load_config(path):
    return json.loads(Path(path).read_text())

def deliver(config, payload):
    task = payload["task"]
    intent = Path(config["log"]).parent / "state" / ".delivery" / task
    assert json.loads(intent.read_text()) == dict(task=task, delivery="sending", action=payload["action"])
    with Path(config["log"]).open("a") as stream:
        print(json.dumps(payload), file=stream)
    if task == "crash":
        sleep(30)
    return config.get(task, "accepted")
"""


def wait_until(check):
    deadline = monotonic() + 8
    while not check():
        assert monotonic() < deadline, "delivery deadline exceeded"
        sleep(0.05)


def main(base):
    state = base / "state"
    state.mkdir(mode=0o700)
    for module in ("dedicated_host", "async_host", "ci_watch", "orchestrator"):
        shutil.copyfile(EXAMPLES / f"{module}.py", base / f"{module}.py")
    (base / "grok_routine.py").write_text(TRANSPORT)
    log, config = base / "calls", base / "config"
    log.touch()
    config.write_text(json.dumps(dict(log=str(log), failed="rejected", lost="unknown")))
    config.chmod(0o600)
    host = [sys.executable, "-E", "-s", base / "dedicated_host.py", "--state", state]
    service = [*host, "serve", "--config", config, "--interval", "0.1"]
    env = {"HOME": str(base), "PATH": str(base)}

    def check(command, task, delivery, action=None):
        r = subprocess.run([*host, command, "--task", task], env=env,
                           capture_output=True, timeout=8)
        assert r.returncode == (2 if delivery == "invalid" else 0), r
        result = json.loads(r.stdout)
        assert result["task"] == task and result["delivery"] == delivery, result
        if action:
            assert result["action"] == action, result

    def transition(task, delivery="accepted", action="review"):
        row = dict(task=task, delivery=delivery)
        if action is not None:
            row["action"] = action
        return row

    def scan(*events, code=0):
        r = subprocess.run([*service, "--once"], env=env, capture_output=True, timeout=8)
        assert r.returncode == code and b"Traceback" not in r.stderr, r
        rows = [json.loads(line) for line in r.stdout.splitlines()]
        assert sorted(rows, key=lambda row: row["task"]) == sorted(events, key=lambda row: row["task"]), rows

    def receive(proc, task):
        assert select.select([proc.stdout], [], [], 8)[0], "missing terminal event"
        assert json.loads(proc.stdout.readline()) == transition(task)

    @contextmanager
    def resident():
        with subprocess.Popen(service, env=env, stdout=subprocess.PIPE, bufsize=0) as proc:
            try:
                yield proc
                assert proc.poll() is None, proc.returncode
            finally:
                proc.kill()
                proc.wait(timeout=5)
                assert proc.stdout.read() == b"", "unexpected terminal events"

    def record(path, value):
        path.write_text(json.dumps(value))
        path.chmod(0o600)

    def fixture(task, execution="completed", acceptance="accepted", ci=None):
        directory = state / task
        directory.mkdir(mode=0o700)
        identity = {"task": task}
        if ci:
            identity.update(repo="owner/project", sha="a" * 64, run_ids=[13])
            outcome = dict(ci=ci)
        else:
            outcome = dict(execution=execution, acceptance=acceptance,
                           reconciliation_required=execution in ("failed", "unknown"))
            if execution == "completed":
                outcome["id"] = "exec-Abc123abc123"
            elif execution is None:
                outcome.update(dispatch_attempted=False, error="INVALID_ANSWER_SIZE")
            else:
                outcome["error"] = "EXECUTION_STATE_UNAVAILABLE"
        record(directory / "lock", identity)
        record(directory / "result", dict(identity, lifecycle="finished", **outcome))
        return directory

    expected = {}

    def assert_calls():
        rows = [json.loads(line) for line in log.read_text().splitlines()]
        assert len(rows) == len(expected) and {r["task"]: r for r in rows} == expected, rows

    check("arm", "absent", "invalid")
    fixture("unarmed")
    check("status", "unarmed", "invalid")
    for task, execution, acceptance, action in (
        ("ok", "completed", "accepted", "review"),
        ("bad", "completed", "rejected", "investigate"),
        ("denied", None, "rejected", "investigate"),
        ("failed", "failed", "not_accepted", "reconcile"),
        ("lost", "unknown", "not_accepted", "reconcile"),
    ):
        fixture(task, execution, acceptance)
        expected[task] = dict(task=task, execution=execution, acceptance=acceptance, action=action)
    for ci, action in (("success", "check_merge"), ("failure", "investigate"), ("unknown", "reconcile")):
        task = f"ci-{ci}"
        fixture(task, ci=ci)
        expected[task] = dict(task=task, ci=ci, action=action)

    # Neither corrupt delivery metadata nor invalid execution evidence may
    # prevent delivery for other tasks, trigger a send or be reset by arm.
    for task in ("broken", "contradiction"):
        directory = fixture(task)
        check("arm", task, "pending")
        if task == "broken":
            (state / ".delivery" / task).write_text("{")
        else:
            path = directory / "result"
            record(path, dict(json.loads(path.read_text()), execution="unknown"))
    for task in expected:
        check("arm", task, "pending")
        check("arm", task, "pending")
    assert not log.read_bytes()
    outcomes = {"failed": "rejected", "lost": "unknown"}
    scan(transition("contradiction", "invalid", None),
         *(transition(task, outcomes.get(task, "accepted"), item["action"])
           for task, item in expected.items()))
    for task in ("broken", "contradiction"):
        check("status", task, "invalid")
        check("arm", task, "invalid")
    for task, payload in expected.items():
        delivery = outcomes.get(task, "accepted")
        check("status", task, delivery, payload["action"])
        check("arm", task, delivery, payload["action"])
    scan()
    assert_calls()

    # One locked task remains pending while a different delivery is in flight.
    running = fixture("running")
    fixture("crash")
    with (running / "lock").open("rb") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        (running / "result").rename(running / "draft")
        check("arm", "running", "pending")
        scan()
        check("status", "running", "pending")
        assert_calls()
        check("arm", "crash", "pending")
        with resident():
            wait_until(lambda: '"crash"' in log.read_text())
            check("status", "crash", "sending", "review")
            scan(code=2)
        expected["crash"] = dict(task="crash", action="review", execution="completed", acceptance="accepted")
        scan(transition("crash", "unknown"))
        check("status", "crash", "unknown", "review")
        check("arm", "crash", "unknown", "review")
        assert_calls()
        with resident() as proc:
            # A second ready task proves this service has scanned before unlock.
            fixture("ready")
            check("arm", "ready", "pending")
            receive(proc, "ready")
            check("status", "running", "pending")
            (running / "draft").rename(running / "result")
            fcntl.flock(lock, fcntl.LOCK_UN)
            receive(proc, "running")
    for task in ("ready", "running"):
        expected[task] = dict(task=task, action="review", execution="completed", acceptance="accepted")
        check("status", task, "accepted", "review")
    scan()
    assert_calls()
    for path in (state / ".delivery", *(state / ".delivery").iterdir()):
        assert not path.is_symlink() and path.stat().st_mode & 0o077 == 0, path
    print("dedicated host: ok")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as td:
        main(Path(td).resolve())
