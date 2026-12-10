#!/usr/bin/env python3
"""One foreground delegation and an independent operator-supplied acceptance test."""

import argparse
import asyncio
import json
from pathlib import Path
import re
import sys


async def run(a):
    # The host can service other tasks while the OS delivers process completion.
    child = await asyncio.create_subprocess_exec(
        a.dispatch,
        "run",
        "--task",
        a.task,
        "--agent",
        a.agent,
        "--cwd",
        str(a.cwd),
        "--prompt-file",
        str(a.prompt),
        stdout=asyncio.subprocess.PIPE,
    )
    data = bytearray()
    while chunk := await child.stdout.read(8192):
        # Drain to EOF even on a contract violation. Retain only the first 385 bytes.
        data.extend(chunk[: 385 - len(data)])
    await child.wait()
    try:
        if len(data) > 384:
            raise ValueError
        reply = json.loads(data)
        if (
            reply["status"]
            != {0: "completed", 1: "failed", 2: "unknown"}[child.returncode]
        ):
            raise ValueError
        ident = reply.get("id", "")
        if "id" in reply and not re.fullmatch(r"exec-[A-Za-z0-9]{12}", ident):
            raise ValueError
        if "report" in reply and (
            not ident or reply["report"] != f"{ident}/report.json"
        ):
            raise ValueError
        if child.returncode == 0 and (
            "report" not in reply or reply.get("exit_code") != 0
        ):
            raise ValueError
        if child.returncode and not re.fullmatch(r"[A-Z_]{1,40}", reply["error"]):
            raise ValueError
    except (KeyError, TypeError, ValueError):
        print('{"status":"unknown","error":"UNREADABLE_RECEIPT"}')
        return 2
    if a.diagnostics and "report" in reply:
        root = Path.home() / ".agent-dispatcher"
        path = root / ident / "report.json"
        if path.resolve() != root.resolve() / ident / "report.json":
            raise ValueError("Unexpected report path")
        with path.open("rb") as f:
            diagnostic = f.read(8193)
        if len(diagnostic) > 8192:
            raise ValueError("Oversized report")
        report = json.loads(diagnostic)
        # Show safe fields only. Agent text stays outside the orchestrator context.
        print(
            json.dumps(
                {k: report[k] for k in ("events", "invalid_stream", "stop_reason")}
            ),
            file=sys.stderr,
        )
    if child.returncode:
        print(json.dumps(reply, separators=(",", ":")))
        return child.returncode
    # Provision the verifier outside the worktree. Its assertions and any isolation
    # requirements are the host's responsibility. Never execute a returned command.
    verifier = await asyncio.create_subprocess_exec(
        str(a.verify.resolve()),
        cwd=a.cwd,
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.DEVNULL,
    )
    passed = await verifier.wait() == 0
    print(
        json.dumps(
            {"id": reply["id"], "status": "completed", "verified": passed},
            separators=(",", ":"),
        )
    )
    return 0 if passed else 1


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--dispatch", default="dispatch")
    p.add_argument("--agent", required=True, choices=["codex", "claude", "opencode"])
    p.add_argument("--task", required=True)
    p.add_argument("--cwd", required=True, type=Path)
    p.add_argument("--prompt", required=True, type=Path)
    p.add_argument(
        "--verify", required=True, type=Path, help="Trusted executable acceptance test"
    )
    p.add_argument("--diagnostics", action="store_true")
    sys.exit(asyncio.run(run(p.parse_args())))
