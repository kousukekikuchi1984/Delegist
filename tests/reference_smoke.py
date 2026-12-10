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
