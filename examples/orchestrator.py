#!/usr/bin/env python3
"""One foreground delegation and an independent operator-supplied acceptance test."""

import argparse
import asyncio
import json
import os
from pathlib import Path
import re
import sys
import stat


def artifact_root(home, xdg_data_home=None):
    if sys.platform == "darwin":
        return home / "Library/Application Support/delegist"
    base = Path(xdg_data_home) if xdg_data_home else None
    if base is None or not base.is_absolute():
        base = home / ".local/share"
    return base / "delegist"


def report_metadata(root, ident):
    directory = root / ident
    if root.is_symlink() or directory.is_symlink():
        raise ValueError("symlink in report path")
    fd = os.open(directory / "report.json", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise ValueError("report is not a regular file")
        data = stream.read(8193)
    if len(data) > 8192:
        raise ValueError("oversized report")
    report = json.loads(data.decode("utf-8"))
    events, invalid, stop = (
        report[key] for key in ("events", "invalid_stream", "stop_reason")
    )
    if (
        type(events) is not int
        or not 0 <= events < 2**64
        or type(invalid) is not bool
        or stop
        not in (
            None,
            "end_turn",
            "max_tokens",
            "max_turn_requests",
            "refusal",
            "cancelled",
        )
    ):
        raise ValueError("invalid report metadata")
    return {"events": events, "invalid_stream": invalid, "stop_reason": stop}


def reject_duplicate_keys(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError("duplicate receipt key")
        obj[key] = value
    return obj


def parse_receipt(data, returncode):
    if len(data) > 384 or data.count(b"\n") != 1 or not data.endswith(b"\n"):
        raise ValueError
    reply = json.loads(
        data[:-1].decode("utf-8"),
        object_pairs_hook=reject_duplicate_keys,
    )
    if (
        reply["status"]
        != {0: "completed", 1: "failed", 2: "unknown"}[returncode]
    ):
        raise ValueError
    ident = reply.get("id", "")
    if "id" in reply and not re.fullmatch(r"exec-[A-Za-z0-9]{12}", ident):
        raise ValueError
    if "report" in reply and (
        not ident or reply["report"] != f"{ident}/report.json"
    ):
        raise ValueError
    if returncode == 0 and (
        "report" not in reply
        or type(reply.get("exit_code")) is not int
        or reply["exit_code"] != 0
    ):
        raise ValueError
    if returncode and not re.fullmatch(r"[A-Z_]{1,40}", reply["error"]):
        raise ValueError
    return reply, ident


async def run(a):
    # The host can service other tasks while the OS delivers process completion.
    child = await asyncio.create_subprocess_exec(
        a.delegist,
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
        stderr=asyncio.subprocess.DEVNULL,
    )
    data = bytearray()
    while chunk := await child.stdout.read(8192):
        # Drain to EOF even on a contract violation. Retain only the first 385 bytes.
        data.extend(chunk[: 385 - len(data)])
    await child.wait()
    try:
        reply, ident = parse_receipt(data, child.returncode)
    except (KeyError, TypeError, ValueError):
        print('{"status":"unknown","error":"UNREADABLE_RECEIPT"}')
        return 2
    if a.diagnostics and "report" in reply:
        try:
            metadata = report_metadata(
                artifact_root(Path.home(), os.environ.get("XDG_DATA_HOME")), ident
            )
        except (OSError, KeyError, TypeError, ValueError):
            metadata = {"error": "UNREADABLE_REPORT"}
        print(json.dumps(metadata), file=sys.stderr)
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
    p.add_argument("--delegist", default="delegist")
    p.add_argument("--agent", required=True, choices=["codex", "claude", "opencode"])
    p.add_argument("--task", required=True)
    p.add_argument("--cwd", required=True, type=Path)
    p.add_argument("--prompt", required=True, type=Path)
    p.add_argument(
        "--verify", required=True, type=Path, help="Trusted executable acceptance test"
    )
    p.add_argument("--diagnostics", action="store_true")
    sys.exit(asyncio.run(run(p.parse_args())))
