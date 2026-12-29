"""Check detached reference-host tasks using a real Delegist and a synthetic ACP peer."""

import argparse
import fcntl
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
from time import monotonic, sleep

ROOT = Path(__file__).resolve().parents[1]


def wait_until(check):
    deadline = monotonic() + 8
    while not check():
        assert monotonic() < deadline, f"fixture deadline exceeded: {check}"
        sleep(0.02)


def executable(path, script):
    path.write_text("#!/bin/sh\nset -e\n" + script + "\n")
    path.chmod(0o700)
    return path


def main(binary):
    with tempfile.TemporaryDirectory() as td:
        base = Path(td).resolve()
        state, home, tools = (base / name for name in ("state", "home", "tools"))
        home.mkdir()
        tools.mkdir()
        (tools / "codex-acp").symlink_to(ROOT / "tests/fixtures/mock-acp")
        (tools / "python3").symlink_to(sys.executable)
        env = {"PATH": str(tools), "HOME": str(home)}
        host = [sys.executable, ROOT / "examples/async_host.py", "--state", state]
        verify = executable(tools / "verify", """
echo run >> verification
if [ -f hold ]; then
    i=0
    while [ ! -f release ] && [ "$i" -lt 150 ]; do
        /bin/sleep 0.1
        i=$((i+1))
    done
    [ -f release ]
fi
[ -f accepted ]
""")

        def call(*args, code=0):
            r = subprocess.run([*host, *args], env=env, capture_output=True, timeout=12)
            assert r.returncode == code and b"Traceback" not in r.stderr, r
            if args[0] == "events":
                return [json.loads(row) for row in r.stdout.splitlines()]
            if code == 0:
                return json.loads(r.stdout)

        def submission(task, scenario="completion", *extra, cli=binary, verifier=verify):
            work = base / task
            work.mkdir()
            prompt = base / f"{task}.txt"
            prompt.write_text("ops:" + scenario)
            return ["submit", "--task", task, "--delegist", cli, "--agent", "codex",
                    "--cwd", work, "--prompt", prompt, "--verify", verifier, *extra]

        results = {}

        def finish(task, execution, acceptance, reconcile):
            row = call("wait", "--task", task, "--timeout", "8")
            assert row["task"] == task and row["lifecycle"] == "finished", row
            assert (row["execution"], row["acceptance"]) == (execution, acceptance), row
            assert row["reconciliation_required"] is reconcile, row
            assert call("get", "--task", task) == row
            assert call("wait", "--task", task) == row
            results[task] = row

        # Two clients race for the same ID. Both clients exit before either verifier can finish.
        first = submission("first")
        second = submission("second", "rejected-acceptance")
        for task in ("first", "second"):
            (base / task / "hold").touch()
        try:
            with subprocess.Popen([*host, *first], env=env, stdout=subprocess.PIPE) as left, \
                 subprocess.Popen([*host, *first], env=env, stdout=subprocess.PIPE) as right:
                responses = {}
                for client in (left, right):
                    raw, _ = client.communicate(timeout=8)
                    responses[client.returncode] = json.loads(raw)
                assert responses[0]["lifecycle"] == "running", responses
                assert responses[2]["error"] == "DUPLICATE_TASK", responses
            assert call(*second)["lifecycle"] == "running"
            for task in ("first", "second"):
                wait_until((base / task / "verification").exists)
                assert call("get", "--task", task)["lifecycle"] == "running"
            assert call("wait", "--task", "first", "--timeout", "0.1")["lifecycle"] == "running"
            assert call("events") == []
            (base / "second/release").touch()
            finish("second", "completed", "rejected", False)
            assert call("get", "--task", "first")["lifecycle"] == "running"
        finally:
            for task in ("first", "second"):
                (base / task / "release").touch()
        finish("first", "completed", "accepted", False)
        call(*first, code=2)
        for task in ("first", "second"):
            assert (base / task / "prompt-observed").read_bytes() == b"\n"
            assert (base / task / "verification").read_bytes() == b"run\n"

        for task, raw in (("missing", ""), ("malformed", 'echo \'{"status":"completed"}\'')):
            cli = executable(tools / task, 'echo run >> "$HOME/attempts"\n' + raw)
            call(*submission(task, cli=cli))
            finish(task, "unknown", "not_accepted", True)
            assert not (base / task / "verification").exists()
        call(*submission("inadmissible", "completion", "--require-output", "complete-answer",
                         "--required-answer-bytes", "1025", cli=cli))
        finish("inadmissible", None, "rejected", False)
        assert results["inadmissible"]["dispatch_attempted"] is False
        assert results["inadmissible"]["error"] == "INVALID_ANSWER_SIZE"
        assert (home / "attempts").read_bytes() == b"run\nrun\n"

        failed = executable(tools / "failed", """
printf '%s\\n' "$@" > "$HOME/args"
echo '{"status":"failed","error":"AGENT_ERROR"}'
exit 1
""")
        call(*submission("failed", "completion", "--model", "exact-id", cli=failed))
        finish("failed", "failed", "not_accepted", True)
        argv = (home / "args").read_text().splitlines()
        assert argv.count("--model") == 1 and argv[argv.index("--model") + 1] == "exact-id"
        assert not (base / "failed/verification").exists()

        answer_check = executable(tools / "answer-check", """
/bin/cat > verification
[ "$(/bin/cat verification)" = "Found one match." ]
""")
        call(*submission("answer", "completion", "--require-output", "complete-answer",
                         verifier=answer_check))
        finish("answer", "completed", "accepted", False)
        assert (base / "answer/verification").read_bytes() == b"Found one match."

        # Verifier startup can fail after Delegist has already issued a valid receipt.
        call(*submission("no-verifier", verifier=tools / "nonexistent"))
        finish("no-verifier", "completed", "rejected", False)
        reports = [p for p in home.rglob("report.json") if json.loads(p.read_bytes())["task"] == "no-verifier"]
        assert len(reports) == 1 and results["no-verifier"]["id"] == reports[0].parent.name
        assert (base / "no-verifier/prompt-observed").read_bytes() == b"\n"

        # Interrupt only our own detached supervisor. Verify the mock peer's lease survives,
        # then clean up the isolated fixture group before leaving the temporary workspace.
        lost = submission("lost", "orchestrator-interruption")
        work = base / "lost"
        call(*lost)
        wait_until((work / "child-ready").exists)
        pid = int((state / "lost/pid").read_text())
        assert pid > 1 and os.getpgid(pid) == pid and pid != os.getpgrp()
        with (work / "child-lease").open("r+") as lease:
            def released():
                try:
                    fcntl.flock(lease, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    return False
                return True

            try:
                os.kill(pid, signal.SIGKILL)
                finish("lost", "unknown", "not_accepted", True)
                assert not released()
            finally:
                os.killpg(pid, signal.SIGKILL)
            wait_until(released)
        assert results["lost"]["error"] == "SUPERVISOR_LOST"
        call(*lost, code=2)
        assert (work / "prompt-observed").read_bytes() == b"\n"
        assert (work / "fixture-side-effect").read_text() == "synthetic change\n"
        assert not (work / "verification").exists()

        for _ in range(2):
            events = call("events")
            assert len(events) == len(results) and {r["task"]: r for r in events} == results
        call("get", "--task", "../home", code=2)
        call("get", "--task", "absent", code=2)
        for path in (state, *state.rglob("*")):
            assert not path.is_symlink() and path.stat().st_mode & 0o077 == 0, path
            if path.is_file():
                data = path.read_bytes()
                assert b"ops:" not in data and b"Found one match." not in data, path
        # A contradictory terminal record must never become evidence of acceptance.
        damaged = state / "lost/result"
        damaged.write_text(json.dumps(dict(results["lost"], acceptance="accepted")))
        for command in ("get", "wait"):
            call(command, "--task", "lost", code=2)
        call("events", code=2)
        damaged.write_text(json.dumps(results["lost"]))

        host[-1] = base / "state-link"
        host[-1].symlink_to(state)
        call("events", code=2)
        host[-1] = state
        state.chmod(0o755)
        call("events", code=2)
    print("async host: ok")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--delegist", type=Path, default=ROOT / "target/release/delegist")
    main(parser.parse_args().delegist.resolve(strict=True))
