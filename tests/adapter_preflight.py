"""Verify real ACP launchers without authentication or a session/prompt request."""

import argparse
from contextlib import suppress
import json
import os
from pathlib import Path
import shutil
import select
import signal
import subprocess
import tempfile
import time

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--dispatch", type=Path, required=True)
args = parser.parse_args()
binary = args.dispatch.resolve(strict=True)

with tempfile.TemporaryDirectory() as directory:
    base = Path(directory)
    home, workspace = base / "home", base / "workspace"
    home.mkdir(mode=0o700)
    workspace.mkdir()
    env = {"HOME": str(home), "PATH": os.environ["PATH"]}
    result = subprocess.run(
        [binary, "doctor"], cwd=workspace, env=env, capture_output=True, timeout=25
    )
    diagnosis = json.loads(result.stdout)
    assert (
        result.returncode == 0 and diagnosis["pinned_dependencies_available"]
    ), diagnosis
    for command in (["codex", "--version"], ["claude-agent-acp", "--cli", "--version"]):
        version = subprocess.run(
            command, env=env, cwd=workspace, check=True, capture_output=True, timeout=20
        )
        assert version.stdout.strip(), command
    init = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": 1,
            "clientCapabilities": {
                "fs": {"readTextFile": False, "writeTextFile": False},
                "terminal": False,
            },
            "clientInfo": {"name": "delegist-preflight", "version": "1"},
        },
    }
    env.update(
        OPENCODE_DISABLE_AUTOUPDATE="true",
        OPENCODE_DISABLE_DEFAULT_PLUGINS="true",
        npm_config_offline="true",
    )
    for command in (["codex-acp"], ["claude-agent-acp"], ["opencode", "acp"]):
        executable = shutil.which(command[0], path=env["PATH"])
        assert executable, command
        with subprocess.Popen(
            [executable, *command[1:]],
            cwd=workspace,
            env=env,
            start_new_session=True,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        ) as child:
            try:
                child.stdin.write((json.dumps(init) + "\n").encode())
                child.stdin.flush()
                deadline = time.monotonic() + 15
                data = bytearray()
                while b"\n" not in data and len(data) < 65536:
                    remaining = deadline - time.monotonic()
                    assert (
                        remaining > 0
                        and select.select([child.stdout], [], [], remaining)[0]
                    ), command
                    chunk = os.read(child.stdout.fileno(), min(4096, 65536 - len(data)))
                    assert chunk, command
                    data.extend(chunk)
                line, newline, _ = data.partition(b"\n")
                assert newline, command
                message = json.loads(line)
                assert (
                    message["id"] == 1 and message["result"]["protocolVersion"] == 1
                ), command
            finally:
                if child.poll() is None:
                    with suppress(ProcessLookupError):
                        os.killpg(child.pid, signal.SIGKILL)
        print(command[0], "ACP initialization passed (no prompt)")
