#!/usr/bin/env python3
"""Local POSIX task supervisor. Keep state on a trusted private local filesystem."""

import argparse
import asyncio
import contextlib
import fcntl
import io
import json
import math
import os
from pathlib import Path
import re
import signal
import stat
import subprocess
import sys
import tempfile

import orchestrator

TASK = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}")
LIMIT = 2048


def arguments():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--state", required=True, type=Path)
    commands = p.add_subparsers(dest="command", required=True)
    worker = commands.add_parser("submit")
    orchestrator.worker_arguments(worker)
    worker.set_defaults(diagnostics=False, usage=False)
    ci = commands.add_parser("watch-ci")
    ci.add_argument("--repo", required=True)
    ci.add_argument("--sha", required=True)
    ci.add_argument("--run-id", dest="run_ids", type=int, action="append", required=True)
    ci.add_argument("--gh", default="gh")
    wait = commands.add_parser("wait")
    wait.add_argument("--timeout", type=float)
    for cmd in (ci, wait, commands.add_parser("get")):
        cmd.add_argument("--task", required=True)
    commands.add_parser("events")
    return p.parse_args()


def emit(record):
    print(json.dumps(record, separators=(",", ":")))


def save(directory, record):
    data = json.dumps(record, separators=(",", ":")).encode()
    if len(data) > LIMIT:
        raise ValueError
    with tempfile.NamedTemporaryFile(dir=directory, delete=False) as out:
        out.write(data)
        out.flush()
        os.fsync(out.fileno())
    os.replace(out.name, directory / "result")


def open_record(path):
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    info = os.fstat(fd)
    if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        os.close(fd)
        raise ValueError
    return os.fdopen(fd, "rb")


def load(file):
    data = file.read(LIMIT + 1)
    if len(data) > LIMIT:
        raise ValueError
    value = json.loads(data, object_pairs_hook=orchestrator.reject_duplicate_keys)
    if not isinstance(value, dict):
        raise ValueError
    return value


def worker_result(a):
    # Capture only the reference host's bounded JSON. Never forward peer fields.
    with contextlib.redirect_stdout(io.StringIO()) as output:
        asyncio.run(orchestrator.run(a))
    reply = json.loads(output.getvalue())
    status = reply.get("status", reply.get("execution_status"))
    if status == "rejected":
        return dict(execution=None, dispatch_attempted=False, acceptance="rejected",
                    error=reply["error"], reconciliation_required=False)
    accepted = "not_accepted"
    if status == "completed":
        accepted = "accepted" if reply["verified"] else "rejected"
    result = dict(execution=status, acceptance=accepted,
                  reconciliation_required=status in ("failed", "unknown"))
    if "id" in reply:
        result["id"] = reply["id"]
    # Only the host's completed-turn branch owns the verifier reason.
    reason = reply.get("acceptance_reason") if status == "completed" else reply.get("error")
    if reason:
        result["error"] = reason
    return result


def supervise(fd):
    # Only this process should keep the claim alive, even if its worker survives.
    os.set_inheritable(fd, False)
    a = arguments()
    directory = a.state / a.task
    (directory / "pid").write_text(str(os.getpid()))
    if a.command == "watch-ci":
        from ci_watch import watch_ci
        observation = watch_ci(a.gh, a.repo, a.sha, a.run_ids)
        verdict = observation["ci"]
        if verdict not in ("success", "failure", "unknown"):
            raise ValueError
        result = dict(ci=verdict, repo=a.repo, sha=a.sha, run_ids=a.run_ids)
    else:
        result = worker_result(a)
    save(directory, dict(task=a.task, lifecycle="finished", **result))


def launch(a):
    directory = a.state / a.task
    identity = {"task": a.task}
    if a.command == "watch-ci":
        from ci_watch import validate_ci
        validate_ci(a.repo, a.sha, a.run_ids)
        identity.update(repo=a.repo, sha=a.sha, run_ids=a.run_ids)
    if directory.exists() or directory.is_symlink():
        raise FileExistsError
    # Publish a nonempty directory with its claim already locked. Concurrent
    # renames onto this nonempty directory fail, including after supervisor loss.
    staging = Path(tempfile.mkdtemp(dir=a.state, prefix=".claim-"))
    with (staging / "lock").open("xb") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        lock.write(json.dumps(identity).encode())
        lock.flush()
        os.fsync(lock.fileno())
        try:
            staging.rename(directory)
        except OSError:
            (staging / "lock").unlink()
            staging.rmdir()
            if directory.exists():
                raise FileExistsError
            raise
        # Re-enter via a fixed isolated Python bootstrap, with no public
        # dispatch command that could bypass the atomic task claim.
        bootstrap = ("import sys; sys.path.insert(0, sys.argv.pop(1)); "
                     "import async_host; async_host.supervise(int(sys.argv.pop(1)))")
        subprocess.Popen(
            [sys.executable, "-I", "-c", bootstrap, str(Path(__file__).resolve().parent),
             str(lock.fileno()), *sys.argv[1:]],
            pass_fds=(lock.fileno(),), start_new_session=True,
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
    return dict(task=a.task, lifecycle="running")


def expired(*_):
    raise TimeoutError


def valid_result(identity, result):
    if result["lifecycle"] != "finished" or not identity.items() <= result.items():
        return False
    fields = set(result) - set(identity) - {"lifecycle"}
    if "repo" in identity:
        from ci_watch import validate_ci
        validate_ci(result["repo"], result["sha"], result["run_ids"])
        if fields == {"ci", "error"}:
            return result["ci"] == "unknown" and result["error"] == "SUPERVISOR_LOST"
        return fields == {"ci"} and result["ci"] in ("success", "failure", "unknown")

    fields -= {"execution", "acceptance", "reconciliation_required"}
    status, verdict = result["execution"], result["acceptance"]
    if result["reconciliation_required"] is not (status in ("failed", "unknown")):
        return False
    if "error" in fields and not re.fullmatch(r"[A-Z_]{1,40}", result["error"]):
        return False
    if "id" in fields and not re.fullmatch(r"exec-[A-Za-z0-9]{12}", result["id"]):
        return False
    if status is None:
        return (fields == {"dispatch_attempted", "error"} and result["dispatch_attempted"] is False
                and verdict == "rejected")
    if status == "completed":
        return (fields == {"id"} and verdict in ("accepted", "rejected")
                or fields == {"id", "error"} and verdict == "rejected")
    return (status in ("failed", "unknown") and verdict == "not_accepted"
            and fields in ({"error"}, {"id", "error"}))


def observe(root, task, timeout):
    directory = root / task
    if directory.is_symlink():
        raise ValueError
    with open_record(directory / "lock") as lock:
        identity = load(lock)
        if identity["task"] != task or set(identity) not in ({"task"}, {"task", "repo", "sha", "run_ids"}):
            raise ValueError
        if "repo" in identity:
            from ci_watch import validate_ci
            validate_ci(identity["repo"], identity["sha"], identity["run_ids"])
        try:
            if timeout:
                signal.signal(signal.SIGALRM, expired)
                signal.setitimer(signal.ITIMER_REAL, timeout)
            flags = fcntl.LOCK_NB if timeout == 0 else 0
            fcntl.flock(lock, fcntl.LOCK_EX | flags)
        except (BlockingIOError, TimeoutError):
            return dict(task=task, lifecycle="running")
        finally:
            signal.setitimer(signal.ITIMER_REAL, 0)
        try:
            with open_record(directory / "result") as stream:
                result = load(stream)
            if not valid_result(identity, result):
                raise ValueError
            return result
        except FileNotFoundError:
            # The supervisor exited without a durable result. No resubmission.
            result = dict(identity, lifecycle="finished", error="SUPERVISOR_LOST")
            if "repo" in identity:
                result.update(ci="unknown")
            else:
                result.update(execution="unknown", acceptance="not_accepted",
                              reconciliation_required=True)
            save(directory, result)
            return result


def main():
    os.umask(0o077)
    a = arguments()
    if a.command != "events" and not TASK.fullmatch(a.task):
        raise ValueError
    if a.command == "submit":
        state, workspace = a.state.resolve(), a.cwd.resolve()
        if state.is_relative_to(workspace) or workspace.is_relative_to(state):
            raise ValueError
    a.state.mkdir(mode=0o700, exist_ok=True)
    info = a.state.lstat()
    if (not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid()
            or stat.S_IMODE(info.st_mode) != 0o700):
        raise ValueError
    if a.command in ("submit", "watch-ci"):
        try:
            emit(launch(a))
        except FileExistsError:
            emit({"error": "DUPLICATE_TASK"})
            return 2
    elif a.command == "events":
        for entry in sorted(a.state.iterdir()):
            if TASK.fullmatch(entry.name):
                record = observe(a.state, entry.name, 0)
                if record["lifecycle"] == "finished":
                    emit(record)
    else:
        timeout = a.timeout if a.command == "wait" else 0
        if timeout is not None and (not math.isfinite(timeout) or timeout < 0):
            raise ValueError
        emit(observe(a.state, a.task, timeout))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, OverflowError, KeyError, TypeError, RuntimeError):
        emit({"error": "INVALID_REQUEST_OR_STATE"})
        sys.exit(2)
