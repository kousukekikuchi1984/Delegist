"""Opt-in billable adapter check. Run with an operator-provisioned isolated HOME."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "examples"))
from orchestrator import artifact_root, parse_receipt, read_report, usage_metadata

if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--authorize-paid-run", required=True, action="store_true")
    p.add_argument("--agent", choices=["codex", "claude", "opencode"], required=True)
    p.add_argument("--delegist", default="delegist")
    p.add_argument("--usage", action="store_true", help="Print explicit worker usage to stderr")
    a = p.parse_args()
    with tempfile.TemporaryDirectory() as work:
        r = subprocess.run(
            [
                a.delegist,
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
        sys.stdout.buffer.write(r.stdout)
        if r.returncode and not a.usage:
            raise SystemExit(r.returncode)
        try:
            receipt, ident = parse_receipt(r.stdout, r.returncode)
        except (KeyError, TypeError, ValueError):
            if a.usage:
                print('{"worker_usage":null,"usage_error":"UNREADABLE_RECEIPT"}', file=sys.stderr)
            raise SystemExit(r.returncode or "Invalid completed receipt")
        root = artifact_root(Path.home(), os.environ.get("XDG_DATA_HOME"))
        report = None
        if a.usage:
            diagnostic = {"worker_usage": None}
            if "report" in receipt:
                try:
                    report = read_report(root, ident, usage=True)
                    if "worker_usage" in report and report["agent"] != a.agent:
                        raise ValueError("unexpected worker")
                    diagnostic["worker_usage"] = usage_metadata(report, status=receipt["status"])
                except (OSError, KeyError, TypeError, ValueError):
                    diagnostic["usage_error"] = "UNREADABLE_REPORT"
            print(json.dumps(diagnostic, separators=(",", ":")), file=sys.stderr)
        if r.returncode:
            raise SystemExit(r.returncode)
        if report is None:
            report = read_report(root, ident)
        if report["untrusted_text_prefix"].strip() != "DISPATCH_SMOKE_OK":
            raise SystemExit("Independent smoke assertion failed")
