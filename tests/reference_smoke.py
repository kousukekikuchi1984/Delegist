"""Check the reference host with fake acpx, including a verifier that rejects completed work."""

import argparse
import json, os, subprocess, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "examples"))
from orchestrator import artifact_root

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--delegist", type=Path, default=ROOT / "target/release/delegist")
binary = parser.parse_args().delegist.resolve(strict=True)
with tempfile.TemporaryDirectory() as td:
    base = Path(td).resolve()
    home, work, bin = (base / n for n in ("home", "work", "bin"))
    for path in (home, work, bin):
        path.mkdir()
    for name in ("acpx", "codex-acp"):
        (bin / name).symlink_to(ROOT / "tests/fixtures/fake-cli")
    (bin / "python3").symlink_to(sys.executable)
    (base / "prompt").write_text("short")
    verifier = base / "verify"
    verifier.write_text("#!/bin/sh\n[ -f verified-output ]\n")
    verifier.chmod(0o700)
    args = [
        sys.executable,
        ROOT / "examples/orchestrator.py",
        "--delegist",
        binary,
        "--agent",
        "codex",
        "--task",
        "demo",
        "--cwd",
        work,
        "--prompt",
        base / "prompt",
        "--verify",
        verifier,
        "--diagnostics",
    ]
    env = {"HOME": str(home), "PATH": str(bin)}
    for rc in (1, 0):
        if rc == 0:
            (work / "verified-output").write_text("prearranged fixture")
        r = subprocess.run(args, env=env, capture_output=True, timeout=20)
        v = json.loads(r.stdout)
        assert r.returncode == rc and v["verified"] == (rc == 0)
        assert json.loads(r.stderr)["stop_reason"] == "end_turn"
    (base / "prompt").write_text("failed")
    r = subprocess.run(args, env=env, capture_output=True, timeout=20)
    assert r.returncode == 1 and json.loads(r.stdout)["error"] == "AGENT_ERROR"
    broken = base / "broken"
    broken.write_text("""#!/bin/sh
echo '{"status":"completed"}'
""")
    broken.chmod(0o700)
    args[3] = broken
    r = subprocess.run(args, env=env, capture_output=True, timeout=20)
    assert r.returncode == 2 and json.loads(r.stdout)["status"] == "unknown"

    # Receipt framing is strict, and malformed framing must not reach the verifier.
    # Use an id distinct from the metadata check below so both fixtures can coexist.
    framing_ident = "exec-Frm456frm456"
    framing_report = artifact_root(home) / framing_ident / "report.json"
    framing_report.parent.mkdir(parents=True)
    framing_report.write_text(
        json.dumps({"events": 1, "invalid_stream": False, "stop_reason": "end_turn"})
    )
    framing_body = json.dumps(
        {
            "status": "completed",
            "id": framing_ident,
            "exit_code": 0,
            "report": f"{framing_ident}/report.json",
        },
        separators=(",", ":"),
    ).encode()
    framing_cases = {
        "one-final-newline": (framing_body + b"\n", 0, 1),
        "no-final-newline": (framing_body, 2, 0),
        "extra-blank-line": (framing_body + b"\n\n", 2, 0),
        "boolean-exit-code": (
            framing_body.replace(b'"exit_code":0', b'"exit_code":false') + b"\n",
            2,
            0,
        ),
        "float-exit-code": (
            framing_body.replace(b'"exit_code":0', b'"exit_code":0.0') + b"\n",
            2,
            0,
        ),
        "duplicate-status": (
            framing_body.replace(b'"status":"completed"', b'"status":"completed","status":"completed"')
            + b"\n",
            2,
            0,
        ),
        "duplicate-exit-code": (
            framing_body.replace(b'"exit_code":0', b'"exit_code":0,"exit_code":0')
            + b"\n",
            2,
            0,
        ),
    }
    for name, (receipt, expected_rc, expected_runs) in framing_cases.items():
        receipt_file = base / f"{name}.receipt"
        receipt_file.write_bytes(receipt)
        framing_delegist = base / f"{name}-delegist"
        # PATH is restricted to the fixture bin, so do not rely on external tools.
        framing_delegist.write_text(
            f"#!{sys.executable}\nimport sys\n"
            f"sys.stdout.buffer.write(open({str(receipt_file)!r}, 'rb').read())\n"
        )
        framing_delegist.chmod(0o700)
        marker = base / f"{name}.verifier-runs"
        framing_verifier = base / f"{name}-verify"
        framing_verifier.write_text(f"#!/bin/sh\necho run >> '{marker}'\n")
        framing_verifier.chmod(0o700)
        case_args = list(args)
        case_args[3] = framing_delegist
        case_args[case_args.index("--verify") + 1] = framing_verifier
        r = subprocess.run(case_args, env=env, capture_output=True, timeout=20)
        runs = marker.read_text().count("run\n") if marker.exists() else 0
        assert r.returncode == expected_rc, (name, r.returncode)
        assert runs == expected_runs, f"verifier ran {runs} times for {name}"
        if expected_rc == 0:
            assert json.loads(r.stdout) == {
                "id": framing_ident,
                "status": "completed",
                "verified": True,
            }
        else:
            assert json.loads(r.stdout) == {
                "status": "unknown",
                "error": "UNREADABLE_RECEIPT",
            }
        print(f"framing {name}: rc={r.returncode} verifier_runs={runs}")

    print(
        "Reference host passed acceptance, rejection, failure and malformed receipt checks."
    )

    # A bounded report is still untrusted. Reject agent-controlled metadata.
    sys.path.insert(0, str(ROOT / "examples"))
    from orchestrator import report_metadata

    ident = "exec-Abc123abc123"
    directory = artifact_root(home) / ident
    directory.mkdir()
    report = directory / "report.json"
    report.write_text(
        json.dumps(
            {
                "events": "private agent text",
                "invalid_stream": False,
                "stop_reason": None,
            }
        )
    )
    try:
        report_metadata(directory.parent, ident)
    except ValueError:
        pass
    else:
        raise AssertionError("untrusted metadata admitted")

    # Diagnostic reports must be UTF-8, while the completed receipt remains valid
    # and independently accepted for every report encoding.
    encoding_ident = "exec-Enc123enc123"
    encoding_report = artifact_root(home) / encoding_ident / "report.json"
    encoding_report.parent.mkdir()
    encoding_receipt = base / "encoding.receipt"
    encoding_receipt.write_bytes(
        json.dumps(
            {
                "status": "completed",
                "id": encoding_ident,
                "exit_code": 0,
                "report": f"{encoding_ident}/report.json",
            },
            separators=(",", ":"),
        ).encode()
        + b"\n"
    )
    encoding_delegist = base / "encoding-delegist"
    encoding_delegist.write_text(
        f"#!{sys.executable}\nimport sys\n"
        f"sys.stdout.buffer.write(open({str(encoding_receipt)!r}, 'rb').read())\n"
    )
    encoding_delegist.chmod(0o700)
    encoding_verifier = base / "encoding-verify"
    encoding_verifier.write_text("#!/bin/sh\nexit 0\n")
    encoding_verifier.chmod(0o700)
    encoding_args = list(args)
    encoding_args[3] = encoding_delegist
    encoding_args[encoding_args.index("--verify") + 1] = encoding_verifier
    report_json = json.dumps(
        {"events": 7, "invalid_stream": False, "stop_reason": "end_turn"}
    )
    for encoding, expected_diagnostics in (
        ("utf-8", {"events": 7, "invalid_stream": False, "stop_reason": "end_turn"}),
        ("utf-16", {"error": "UNREADABLE_REPORT"}),
        ("utf-32", {"error": "UNREADABLE_REPORT"}),
    ):
        encoding_report.write_bytes(report_json.encode(encoding))
        r = subprocess.run(encoding_args, env=env, capture_output=True, timeout=20)
        assert r.returncode == 0
        assert json.loads(r.stdout) == {
            "id": encoding_ident,
            "status": "completed",
            "verified": True,
        }
        assert json.loads(r.stderr) == expected_diagnostics
