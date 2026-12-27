#!/usr/bin/env python3
"""Host-side admission and answer-acceptance checks (no real inference)."""

import json
import os
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "examples"))
from orchestrator import (  # noqa: E402
    admission_error,
    answer_metadata,
    artifact_root,
    extract_answer,
    verify_artifact,
)


class Args:
    require_output = "execution"
    artifact_path = None
    answer_channel = "report-preview"


def fake_delegist(path: Path, receipt: dict, *, exit_code=0):
    payload = json.dumps(receipt, separators=(",", ":"))
    path.write_text(
        "#!/bin/sh\n"
        f"printf '%s\\n' '{payload}'\n"
        f"exit {exit_code}\n"
    )
    path.chmod(path.stat().st_mode | stat.S_IEXEC)


def run_host(home: Path, work: Path, delegist: Path, prompt: Path, verify: Path, *extra):
    env = os.environ.copy()
    env["HOME"] = str(home)
    # Keep PATH minimal but include python/sh for the fake delegist.
    env["PATH"] = str(Path(sys.executable).parent) + os.pathsep + "/usr/bin:/bin"
    return subprocess.run(
        [sys.executable, str(ROOT / "examples/orchestrator.py"),
         "--delegist", str(delegist), "--agent", "codex", "--task", "T-1",
         "--cwd", str(work), "--prompt", str(prompt), "--verify", str(verify), *extra],
        env=env, capture_output=True, text=True,
    )


def write_report(home: Path, ident: str, **fields):
    report = {
        "version": 1,
        "agent": "codex",
        "task": "T-1",
        "status": "completed",
        "error": None,
        "acpx_exit": 0,
        "upstream_bytes": 1,
        "events": 1,
        "invalid_stream": False,
        "stop_reason": "end_turn",
        "untrusted_text_prefix": "",
        "text_truncated": False,
        "task_verified": False,
    }
    report.update(fields)
    root = artifact_root(home)
    path = root / ident / "report.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report))
    return path


def main():
    with tempfile.TemporaryDirectory() as td:
        base = Path(td)
        home = base / "home"
        work = base / "work"
        home.mkdir()
        work.mkdir()
        prompt = base / "prompt.txt"
        prompt.write_text("answer")
        verify = base / "verify.sh"
        verify.write_text("#!/bin/sh\nexit 0\n")
        verify.chmod(0o755)
        delegist = base / "delegist"
        ident = "exec-Ab12Cd34Ef56"
        receipt = {"status": "completed", "id": ident, "exit_code": 0, "report": f"{ident}/report.json"}

        # Pre-dispatch rejection: complete answer but unavailable channel.
        marker = base / "marker"
        counting = base / "counting-delegist"
        payload = json.dumps(receipt, separators=(",", ":"))
        counting.write_text(f"#!/bin/sh\necho x > {marker}\nprintf '%s\\n' '{payload}'\nexit 0\n")
        counting.chmod(0o755)
        r = run_host(home, work, counting, prompt, verify, "--require-output", "complete-answer", "--answer-channel", "none")
        assert r.returncode == 2
        out = json.loads(r.stdout)
        assert out["dispatch_attempted"] is False
        assert out["error"] == "UNAVAILABLE_OUTPUT_CHANNEL"
        assert not marker.exists(), "worker launched after definitive admission rejection"

        # Short answer / complete answer unavailable channel also rejected pre-dispatch.
        a = Args(); a.require_output = "short-answer"; a.answer_channel = "none"
        assert admission_error(a) == "UNAVAILABLE_OUTPUT_CHANNEL"

        # Complete short answer.
        fake_delegist(delegist, receipt)
        write_report(home, ident, untrusted_text_prefix="ok", text_truncated=False)
        r = run_host(home, work, delegist, prompt, verify, "--require-output", "complete-answer")
        assert r.returncode == 0, r.stdout + r.stderr
        out = json.loads(r.stdout)
        assert out["execution_status"] == "completed"
        assert out["acceptance"] == "accepted"
        assert out["answer_available"] is True

        # Exactly-at-boundary answer (1024 bytes UTF-8).
        boundary = "a" * 1024
        write_report(home, ident, untrusted_text_prefix=boundary, text_truncated=False)
        r = run_host(home, work, delegist, prompt, verify, "--require-output", "complete-answer")
        out = json.loads(r.stdout)
        assert r.returncode == 0 and out["acceptance"] == "accepted"
        assert out["answer_bytes"] == 1024

        # UTF-8 multibyte boundary: 341 chars of "終" is 1023 bytes; valid.
        multibyte = "終" * 341
        assert len(multibyte.encode("utf-8")) == 1023
        write_report(home, ident, untrusted_text_prefix=multibyte, text_truncated=False)
        r = run_host(home, work, delegist, prompt, verify, "--require-output", "complete-answer")
        out = json.loads(r.stdout)
        assert r.returncode == 0 and out["acceptance"] == "accepted"

        # Over-boundary/truncated answer: execution completed, acceptance rejected.
        write_report(home, ident, untrusted_text_prefix="a" * 1024, text_truncated=True)
        r = run_host(home, work, delegist, prompt, verify, "--require-output", "complete-answer")
        out = json.loads(r.stdout)
        assert r.returncode == 1
        assert out["execution_status"] == "completed"
        assert out["acceptance"] == "rejected"
        assert out["acceptance_reason"] == "TRUNCATED_ANSWER"
        assert out["answer_available"] is False

        # Missing answer.
        write_report(home, ident, untrusted_text_prefix="   ", text_truncated=False)
        r = run_host(home, work, delegist, prompt, verify, "--require-output", "short-answer")
        out = json.loads(r.stdout)
        assert r.returncode == 1 and out["acceptance_reason"] == "MISSING_ANSWER"

        # Missing report.
        (artifact_root(home) / ident / "report.json").unlink()
        r = run_host(home, work, delegist, prompt, verify, "--require-output", "complete-answer")
        out = json.loads(r.stdout)
        assert r.returncode == 1
        assert out["execution_status"] == "completed"
        assert out["acceptance"] == "rejected"
        assert out["acceptance_reason"] == "UNREADABLE_REPORT"

        # Invalid report.
        (artifact_root(home) / ident).mkdir(parents=True, exist_ok=True)
        (artifact_root(home) / ident / "report.json").write_text("{")
        r = run_host(home, work, delegist, prompt, verify, "--require-output", "complete-answer")
        out = json.loads(r.stdout)
        assert r.returncode == 1 and out["acceptance_reason"] == "UNREADABLE_REPORT"

        # Unknown execution: no automatic retry / not accepted.
        unknown = {"status": "unknown", "id": ident, "error": "EXECUTION_STATE_UNAVAILABLE", "report": f"{ident}/report.json"}
        fake_delegist(delegist, unknown, exit_code=2)
        r = run_host(home, work, delegist, prompt, verify, "--require-output", "complete-answer")
        out = json.loads(r.stdout)
        assert r.returncode == 2
        assert out["execution_status"] == "unknown"
        assert out["acceptance"] == "not_accepted"
        assert out["acceptance_reason"] == "EXECUTION_NOT_COMPLETED"

        # Artifact mode: missing artifact path pre-dispatch rejection.
        fake_delegist(delegist, receipt)
        r = run_host(home, work, delegist, prompt, verify, "--require-output", "artifact")
        out = json.loads(r.stdout)
        assert r.returncode == 2 and out["dispatch_attempted"] is False
        assert out["error"] == "MISSING_ARTIFACT_PATH"

        # Missing artifact after completed execution.
        artifact = work / "out.txt"
        if artifact.exists():
            artifact.unlink()
        r = run_host(home, work, delegist, prompt, verify, "--require-output", "artifact", "--artifact-path", str(artifact))
        out = json.loads(r.stdout)
        assert r.returncode == 1
        assert out["execution_status"] == "completed"
        assert out["acceptance"] == "rejected"
        assert out["acceptance_reason"] == "INVALID_ARTIFACT"

        # Rejected artifact (symlink).
        real = base / "real.txt"
        real.write_text("ok")
        link = work / "link.txt"
        link.symlink_to(real)
        r = run_host(home, work, delegist, prompt, verify, "--require-output", "artifact", "--artifact-path", str(link))
        out = json.loads(r.stdout)
        assert r.returncode == 1 and out["acceptance"] == "rejected"

        # Valid independently verified artifact.
        good = work / "result.txt"
        good.write_text("result\n")
        ok_verify = base / "ok-verify.sh"
        ok_verify.write_text("#!/bin/sh\nexit 0\n")
        ok_verify.chmod(0o755)
        r = run_host(home, work, delegist, prompt, ok_verify, "--require-output", "artifact", "--artifact-path", str(good))
        out = json.loads(r.stdout)
        assert r.returncode == 0
        assert out["execution_status"] == "completed"
        assert out["acceptance"] == "accepted"
        assert out["artifact_verified"] is True
        assert out["verified"] is True

        # Verifier rejects artifact.
        bad_verify = base / "bad-verify.sh"
        bad_verify.write_text("#!/bin/sh\nexit 1\n")
        bad_verify.chmod(0o755)
        r = run_host(home, work, delegist, prompt, bad_verify, "--require-output", "artifact", "--artifact-path", str(good))
        out = json.loads(r.stdout)
        assert r.returncode == 1
        assert out["execution_status"] == "completed"
        assert out["acceptance"] == "rejected"
        assert out["acceptance_reason"] == "VERIFIER_REJECTED"

        # Direct function checks for UTF-8 boundary and over-boundary metadata.
        meta = answer_metadata({"untrusted_text_prefix": "終" * 341, "text_truncated": False})
        assert len(meta["untrusted_text_prefix"].encode()) == 1023
        try:
            answer_metadata({"untrusted_text_prefix": "x" * 1025, "text_truncated": False})
        except ValueError:
            pass
        else:
            raise AssertionError("oversized prefix accepted")

    print("answer admission: ok")


if __name__ == "__main__":
    main()
