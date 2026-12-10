"""Opt-in billable adapter check. Run with an operator-provisioned isolated HOME."""

import argparse
import json
from pathlib import Path
import subprocess
import tempfile

if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--authorize-paid-run", required=True, action="store_true")
    p.add_argument("--agent", choices=["codex", "claude", "opencode"], required=True)
    p.add_argument("--dispatch", default="dispatch")
    a = p.parse_args()
    with tempfile.TemporaryDirectory() as work:
        r = subprocess.run(
            [
                a.dispatch,
                "run",
                "--agent",
                a.agent,
                "--task",
                "smoke",
                "--cwd",
                work,
                "--prompt-file",
                "-",
            ],
            input=b"Reply with exactly DISPATCH_SMOKE_OK. Do not use tools.",
            capture_output=True,
        )
        print(r.stdout.decode(), end="")
        if r.returncode:
            raise SystemExit(r.returncode)
        receipt = json.loads(r.stdout)
        report = json.loads(
            (Path.home() / ".agent-dispatcher" / receipt["report"]).read_bytes()
        )
        if report["untrusted_text_prefix"].strip() != "DISPATCH_SMOKE_OK":
            raise SystemExit("Independent smoke assertion failed")
