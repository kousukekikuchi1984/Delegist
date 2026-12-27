#!/usr/bin/env python3
"""Exercise the reference host's output admission and verifier with a mock CLI."""

import json
import shlex
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "examples"))
from orchestrator import artifact_root  # noqa: E402


def main():
    with tempfile.TemporaryDirectory() as td:
        base = Path(td).resolve()
        home, work = base / "home", base / "work"
        home.mkdir()
        work.mkdir()
        ident = "exec-Ab12Cd34Ef56"
        report = artifact_root(home) / ident / "report.json"
        report.parent.mkdir(parents=True)
        receipt = {"status": "completed", "id": ident, "exit_code": 0,
                   "report": f"{ident}/report.json"}
        prompt = base / "prompt"
        prompt.write_text("answer")
        dispatch = base / "dispatches"
        captured = base / "verifier-input"
        verdict = base / "verdict"
        verifier = base / "verify"
        verifier.write_text(
            '#!/bin/sh\nset -e\n'
            'cat >> "$CAPTURED"\n'
            'exit "$(cat "$VERDICT")"\n'
        )
        verifier.chmod(0o700)
        delegist = base / "delegist"

        def worker(reply=receipt, code=0, action=""):
            delegist.write_text(
                '#!/bin/sh\nset -e\n'
                'echo run >> "$DISPATCH"\n'
                f'{action}\n'
                f'printf "%s\\n" {shlex.quote(json.dumps(reply))}\n'
                f'exit {code}\n'
            )
            delegist.chmod(0o700)

        def write_report(text="valid answer", **overrides):
            fields = {"version": 2, "agent": "codex", "task": "T-1", "status": "completed",
                      "error": None, "adapter_exit": 0, "events": 1, "invalid_stream": False,
                      "stop_reason": "end_turn", "untrusted_text_prefix": text,
                      "text_truncated": False, "task_verified": False}
            report.write_text(json.dumps({**fields, **overrides}))

        def run(mode, *args, code=0, reason=None, stdin=None, reject=False, launch=True):
            dispatch.unlink(missing_ok=True)
            captured.unlink(missing_ok=True)
            verdict.write_text("1" if reject else "0")
            result = subprocess.run(
                [sys.executable, ROOT / "examples/orchestrator.py", "--delegist", delegist,
                 "--agent", "codex", "--task", "T-1", "--cwd", work, "--prompt", prompt,
                 "--verify", verifier, "--require-output", mode, *args],
                env={"HOME": str(home), "PATH": "/usr/bin:/bin", "DISPATCH": str(dispatch),
                     "VERDICT": str(verdict), "CAPTURED": str(captured)},
                stdin=subprocess.DEVNULL, capture_output=True, timeout=10,
            )
            assert not result.stderr and result.returncode == code, result
            out = json.loads(result.stdout)
            assert (captured.read_bytes() if captured.exists() else None) == stdin, out
            if not launch:
                assert not dispatch.exists(), "worker launched after admission rejection"
                assert out["dispatch_attempted"] is False and out["error"] == reason, out
                return
            assert dispatch.read_bytes() == b"run\n", "expected one dispatch without retries"
            assert out["execution_status"] == ("unknown" if code == 2 else "completed"), out
            assert out["acceptance"] == ("accepted", "rejected", "not_accepted")[code], out
            if reason:
                assert out["acceptance_reason"] == reason, out
            return out

        worker()
        for mode in ("short-answer", "complete-answer"):
            run(mode, "--answer-channel", "none", launch=False, code=2,
                reason="UNAVAILABLE_OUTPUT_CHANNEL")
            for size in ("0", "-1", "1025"):
                run(mode, "--required-answer-bytes", size, launch=False,
                    code=2, reason="INVALID_ANSWER_SIZE")
            for answer in ("  exact 終\n", "終" * 341, "終" * 341 + "a"):
                data = answer.encode()
                write_report(answer)
                out = run(mode, "--required-answer-bytes", str(len(data)), stdin=data)
                assert out["answer_available"] is True and out["answer_bytes"] == len(data)
                assert out["verified"] is True and answer not in out.values()
            out = run(mode, stdin=data, reject=True, code=1, reason="VERIFIER_REJECTED")
            assert out["verified"] is False
            write_report("a")
            run(mode, "--required-answer-bytes", "2", code=1, reason="INSUFFICIENT_ANSWER")
            write_report("a" * 1024, text_truncated=True)
            out = run(mode, code=1, reason="TRUNCATED_ANSWER")
            assert out["answer_available"] is False
            write_report("  ")
            run(mode, code=1, reason="MISSING_ANSWER")

        # A valid-looking answer must never override missing or contradictory evidence.
        report.unlink()
        run("complete-answer", code=1, reason="UNREADABLE_REPORT")
        write_report()
        valid = report.read_bytes()
        for raw in (b"{", b"[]", b"null", b"\xff", b" " * 8193 + valid,
                    b'{"status":"failed",' + valid[1:],
                    b'{"untrusted_text_prefix":"other",' + valid[1:]):
            report.write_bytes(raw)
            run("complete-answer", code=1, reason="UNREADABLE_REPORT")
        for key in ("task", "invalid_stream", "error", "stop_reason", "text_truncated"):
            fields = json.loads(valid)
            del fields[key]
            report.write_text(json.dumps(fields))
            run("complete-answer", code=1, reason="UNREADABLE_REPORT")
        for bad in ({"task": "T-2"}, {"invalid_stream": True}, {"invalid_stream": 0},
                    {"stop_reason": "refusal"}, {"error": "AGENT_ERROR"},
                    {"version": 1}, {"version": 2.0}, {"status": "failed"},
                    {"agent": "claude"}, {"text_truncated": 0},
                    {"untrusted_text_prefix": []}, {"untrusted_text_prefix": "a" * 1025},
                    {"untrusted_text_prefix": "\ud800"}):
            write_report(**bad)
            run("short-answer", code=1, reason="UNREADABLE_REPORT")

        write_report()
        worker({"status": "unknown", "id": ident, "error": "EXECUTION_STATE_UNAVAILABLE",
                "report": receipt["report"]}, code=2)
        run("complete-answer", code=2, reason="EXECUTION_NOT_COMPLETED")

        worker()
        run("artifact", launch=False, code=2, reason="MISSING_ARTIFACT_PATH")
        folder = work / "nested"
        folder.mkdir()
        artifact = folder / "answer"
        parent_link = work / "linked"
        parent_link.symlink_to(folder)
        leaf_link = work / "leaf"
        leaf_link.symlink_to(prompt)
        for path in ("relative", prompt, work / ".." / "prompt", parent_link / "answer", leaf_link):
            run("artifact", "--artifact-path", path, launch=False, code=2,
                reason="INVALID_ARTIFACT_PATH")

        def check_artifact(**options):
            return run("artifact", "--artifact-path", artifact, **options)

        check_artifact(code=1, reason="INVALID_ARTIFACT")
        for invalid in (b"", b"\xff", b"a" * 65537):
            artifact.write_bytes(invalid)
            check_artifact(code=1, reason="INVALID_ARTIFACT")
        content = "結果\n".encode() + b" " * 65529
        assert len(content) == 65536
        artifact.write_bytes(content)
        for reject in (False, True):
            out = check_artifact(stdin=content, reject=reject, code=int(reject),
                                 reason="VERIFIER_REJECTED" if reject else None)
            assert out["artifact_verified"] is (not reject) and out["verified"] is (not reject)

        # A worker can replace an admitted parent with a link even inside the workspace.
        worker(action=f"cd {shlex.quote(str(work))}\nmv nested moved\nln -s moved nested")
        check_artifact(code=1, reason="INVALID_ARTIFACT")

    print("answer admission: ok")


if __name__ == "__main__":
    main()
