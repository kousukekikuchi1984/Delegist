"""Run hermetic alpha.2 or alpha.3 fault fixtures. No provider or real adapter is invoked."""

import argparse
from contextlib import suppress
import fcntl
import json
import os
from pathlib import Path
import resource
import shlex
import signal
import subprocess
import sys
import tempfile
from time import monotonic, sleep

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "examples"))
from orchestrator import artifact_root, parse_receipt, report_metadata
from receipt import extract, inspect

OFFLINE_DELEGIST_VERSIONS = ("delegist 0.1.0-alpha.2", "delegist 0.1.0-alpha.3")

NATIVE = {
    "completion": (0, None),
    "rejected-acceptance": (0, None),
    "missing-adapter": (1, "AGENT_UNAVAILABLE"),
    "unsupported-version": (1, "UNSUPPORTED_VERSION"),
    "post-launch-failure": (1, "AGENT_ERROR"),
    "crash-after-write": (2, "EXECUTION_STATE_UNAVAILABLE"),
    "shutdown-timeout": (2, "EXECUTION_STATE_UNAVAILABLE"),
    "interruption-after-write": (2, "EXECUTION_STATE_UNAVAILABLE"),
    "report-persistence": (2, "ARTIFACT_UNAVAILABLE"),
    "permission-denial": (1, "PERMISSION_DENIED"),
    "containment": (2, "EXECUTION_STATE_UNAVAILABLE"),
}
FRAME = b'{"status":"completed","id":"exec-Abc123abc123","exit_code":0,"report":"exec-Abc123abc123/report.json"}\n'
HOST = {
    "missing-receipt": b"",
    "malformed-receipt": FRAME[:-1],
    "ambiguous-receipt": FRAME.replace(b'"status":', b'"status":"failed","status":'),
    "oversized-receipt": b" " * 384 + FRAME,
    "contradictory-receipt": FRAME.replace(b'"exit_code":0', b'"exit_code":false'),
    "invalid-utf8": FRAME.replace(b'"completed"', b'"\xff"'),
}


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def launcher(path, argv):
    path.write_text("#!/bin/sh\nexec " + shlex.join(map(str, argv)) + ' "$@"\n')
    path.chmod(0o700)


def wait_until(condition):
    deadline = monotonic() + 4
    while not condition():
        require(monotonic() < deadline, "fixture deadline exceeded")
        sleep(0.02)


def capped_file():
    signal.signal(signal.SIGXFSZ, signal.SIG_IGN)
    resource.setrlimit(resource.RLIMIT_FSIZE, (128, 128))


def contain(group, work):
    with (work / "child-lease").open("r+") as lease:
        def released():
            try:
                fcntl.flock(lease, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return False
            return True

        require(not released(), "descendant was not alive after parent exit")
        os.killpg(group, signal.SIGKILL)
        wait_until(released)
    return "fixture-descendant-lease-released"


def interrupt_host(binary, work, home, tools, env, prompt):
    verifier = tools / "verify"
    verifier.write_text('#!/bin/sh\n: > "./verifier-ran"\n')
    verifier.chmod(0o700)
    command = [sys.executable, ROOT / "examples/orchestrator.py", "--delegist", binary,
               "--agent", "codex", "--task", "orchestrator-interruption",
               "--cwd", work, "--prompt", prompt, "--verify", verifier]
    with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          env=env, start_new_session=True) as host:
        try:
            wait_until((work / "child-ready").exists)
            host.terminate()  # initially signal only the orchestrator
            require(host.wait(timeout=4) == -signal.SIGTERM, "host was not interrupted")
            containment = contain(host.pid, work)
        except BaseException:
            with suppress(ProcessLookupError):
                os.killpg(host.pid, signal.SIGKILL)
            raise
        raw, err = host.communicate(timeout=4)
        require(not raw and not err and not (work / "verifier-ran").exists(),
                "unexpected host output or acceptance")
    # Reconcile only this fresh fixture HOME. Never infer a receipt from a path.
    reports = list(artifact_root(home).glob("exec-*/report.json"))
    require(len(reports) == 1 and reports[0].stat().st_size == 0,
            "expected one unfinished report")
    require((work / "prompt-observed").read_bytes() == b"\n"
            and (work / "fixture-side-effect").read_text() == "synthetic change\n",
            "expected one dispatch and one effect")
    return {"path": "interrupted-reference-host", "execution": "unknown",
            "error": "UNREADABLE_RECEIPT", "receipt_bytes": None, "receipt_valid": False,
            "dispatch_exit_code": None, "host_exit_code": host.returncode, "acceptance": None,
            "observed_prompts": 1, "containment": containment, "side_effect_marker": True,
            "unfinished_reports": 1, "reconciliation_required": True}


def run_native(case, binary, work, home, tools, env):
    from shutil import copyfile

    if case != "missing-adapter":
        peer_root = tools / "peer"
        peer_root.mkdir()
        peer = peer_root / "codex-acp"
        copyfile(ROOT / "tests/fixtures/mock-acp", peer)
        copyfile(ROOT / "tests/fixtures/scenarios.py", peer_root / "scenarios.py")
        if case == "unsupported-version":
            peer.write_text(peer.read_text().replace('print("2.13.0")', 'print("0.0.0")'))
        launcher(tools / "codex-acp", [sys.executable, "-B", peer])
    prompt = work.parent / "prompt.txt"
    prompt.write_text(f"ops:{case}")
    if case == "orchestrator-interruption":
        return interrupt_host(binary, work, home, tools, env, prompt)
    command = [binary, "run", "--agent", "codex", "--task", case, "--cwd", work,
               "--prompt-file", prompt]
    containment_killed = False
    with subprocess.Popen(
        command, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        env=env, start_new_session=True,
        preexec_fn=capped_file if case == "report-persistence" else None,
    ) as proc:
        try:
            raw, err = proc.communicate(timeout=12)
            code, error = NATIVE[case]
            require(proc.returncode == code, f"{case}: unexpected exit {proc.returncode}: {raw!r}")
            require(not err and len(raw) <= 384 and raw.count(b"\n") == 1
                    and raw.endswith(b"\n"), f"{case}: invalid receipt framing")
            receipt, _ = parse_receipt(raw, proc.returncode)
            status = ("completed", "failed", "unknown")[code]
            require(receipt["status"] == status and receipt.get("error") == error,
                    f"{case}: unexpected receipt {receipt}")
            prompts = (work / "prompt-observed").read_bytes() if (work / "prompt-observed").exists() else b""
            expected = b"\n" if case not in ("missing-adapter", "unsupported-version") else b""
            require(prompts == expected, f"{case}: wrong observed prompt count ({receipt!r})")
            reports = artifact_root(home)
            if case == "report-persistence":
                require((work / "terminal-sent").is_file() and receipt["exit_code"] == 0
                        and "report" not in receipt and not list(reports.iterdir()),
                        "report fault did not follow clean terminal evidence")
            else:
                require(("report" in receipt) == bool(expected), f"{case}: wrong report presence")
                if expected:
                    require(receipt["report"] == f'{receipt["id"]}/report.json',
                            "incorrect report reference")
                    metadata = report_metadata(reports, receipt["id"])
                    if case == "shutdown-timeout":
                        require(metadata["stop_reason"] == "end_turn" and metadata["invalid_stream"],
                                "shutdown deadline did not follow terminal response")
            if case in ("interruption-after-write", "crash-after-write", "shutdown-timeout"):
                require((work / "fixture-side-effect").read_text() == "synthetic change\n",
                        "interruption did not follow a write")
            if case == "permission-denial":
                require((work / "denial-observed").is_file(), "peer did not observe denial")
            containment = None
            if case == "containment":
                containment = contain(proc.pid, work)
                containment_killed = True
            verdict = None
            if status == "completed":
                capture, answer = tools / "receipt", tools / "answer"
                capture.write_bytes(raw)
                intake, ident = inspect(capture, code)
                require(intake["receipt_valid"] and ident == receipt["id"], "receipt intake mismatch")
                extract(reports, ident, answer)
                require(answer.read_bytes() == b"Found one match.", "answer did not match ACP evidence")
                verdict = "pass" if (work / "accepted").is_file() else "fail"
                require(verdict == ("fail" if case == "rejected-acceptance" else "pass"),
                        "unexpected independent acceptance outcome")
            return {"path": "native-acp-with-mock-peer", "execution": status,
                    "error": error, "receipt_bytes": len(raw), "receipt_valid": True,
                    "dispatch_exit_code": code, "acceptance": verdict,
                    "observed_prompts": len(prompts), "containment": containment,
                    "side_effect_marker": (work / "fixture-side-effect").is_file(),
                    "reconciliation_required": status == "unknown" or status == "failed" and bool(expected)}
        finally:
            if (case == "containment" and not containment_killed) or proc.poll() is None:
                with suppress(ProcessLookupError):
                    os.killpg(proc.pid, signal.SIGKILL)


def run_host(case, work, tools, env):
    raw = HOST[case]
    capture = tools / "capture"
    capture.write_bytes(raw)
    fake = tools / "delegist"
    fake.write_text(f"#!/bin/sh\nexec /bin/cat {shlex.quote(str(capture))}\n")
    fake.chmod(0o700)
    verifier = tools / "verify"
    verifier.write_text('#!/bin/sh\n: > "./verifier-ran"\n')
    verifier.chmod(0o700)
    result = subprocess.run(
        [sys.executable, ROOT / "examples/orchestrator.py", "--delegist", fake,
         "--agent", "codex", "--task", case, "--cwd", work, "--prompt", capture,
         "--verify", verifier], env=env, capture_output=True, timeout=8,
    )
    intake, ident = inspect(capture, 0)
    require(not intake["receipt_valid"] and ident is None, f"{case}: capture reader trusted invalid receipt")
    require(result.returncode == 2 and not result.stderr
            and result.stdout == b'{"status":"unknown","error":"UNREADABLE_RECEIPT"}\n'
            and not (work / "verifier-ran").exists(), f"{case}: host trusted the receipt")
    return {"path": "host-receipt-injection", "execution": "unknown",
            "error": "UNREADABLE_RECEIPT", "receipt_bytes": len(raw) if raw else None,
            "receipt_valid": False, "dispatch_exit_code": 0, "acceptance": None,
            "observed_prompts": 0, "reconciliation_required": True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--delegist", type=Path, required=True)
    cases = [*NATIVE, "orchestrator-interruption", *HOST]
    parser.add_argument("--case", choices=cases, action="append")
    args = parser.parse_args()
    binary = args.delegist.resolve(strict=True)
    version = subprocess.check_output([binary, "--version"], timeout=5).decode().strip()
    require(version in OFFLINE_DELEGIST_VERSIONS,
            f"unexpected version {version!r}, use a trusted alpha.2 or alpha.3 executable")
    for case in args.case or cases:
        with tempfile.TemporaryDirectory(prefix="delegist-operational-") as temp:
            work, home, tools = (Path(temp) / name for name in ("workspace", "home", "bin"))
            for path in (work, home, tools):
                path.mkdir(mode=0o700)
            env = {"HOME": str(home), "PATH": str(tools), "PYTHONDONTWRITEBYTECODE": "1"}
            outcome = (run_native(case, binary, work, home, tools, env) if case not in HOST
                       else run_host(case, work, tools, env))
            print(json.dumps({"case": case, "fixture_verified": True, **outcome}), flush=True)


if __name__ == "__main__":
    main()
