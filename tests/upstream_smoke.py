"""Run real acpx with a mock adapter under each supported launcher name. No provider."""

import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "examples"))
from orchestrator import artifact_root


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--acpx", type=Path, required=True)
    p.add_argument(
        "--node",
        type=Path,
        required=True,
        help="Actual Node executable, not a version-manager shim",
    )
    p.add_argument("--delegist", type=Path, default=ROOT / "target/release/delegist")
    a = p.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp).resolve()
        home, work, bin = (base / n for n in ("home", "work", "bin dir's"))
        for path in (home, work, bin):
            path.mkdir()
        for name, src in [
            ("acpx", a.acpx),
            ("node", a.node),
            ("python3", Path(sys.executable)),
        ]:
            (bin / name).symlink_to(src.resolve(strict=True))
        for name in ("codex-acp", "claude-agent-acp", "opencode"):
            shutil.copy2(ROOT / "tests/fixtures/mock-acp", bin / name)
        prompt = base / "request.md"
        prompt.write_text("Count matches in the fixture.")
        for agent in ("codex", "claude", "opencode"):
            r = subprocess.run(
                [
                    a.delegist.resolve(),
                    "run",
                    "--agent",
                    agent,
                    "--task",
                    "mock",
                    "--cwd",
                    work,
                    "--prompt-file",
                    prompt,
                ],
                capture_output=True,
                env={"HOME": str(home), "PATH": str(bin)},
                timeout=30,
            )
            receipt = json.loads(r.stdout)
            assert r.returncode == 0 and receipt["status"] == "completed", receipt
            artifact = json.loads(
                (artifact_root(home) / receipt["report"]).read_bytes()
            )
            assert (
                artifact["stop_reason"] == "end_turn"
                and artifact["untrusted_text_prefix"] == "Found one match."
            )
            print(agent, "mock turn passed")
        prompt.write_text("Request permission.")
        r = subprocess.run(
            [
                a.delegist.resolve(),
                "run",
                "--agent",
                "codex",
                "--task",
                "denial",
                "--cwd",
                work,
                "--prompt-file",
                prompt,
            ],
            capture_output=True,
            env={"HOME": str(home), "PATH": str(bin)},
            timeout=30,
        )
        receipt = json.loads(r.stdout)
        assert (work / "denial-observed").read_text() == "mock received denial"
        assert r.returncode == 1 and receipt["error"] == "PERMISSION_DENIED", receipt
        print("Mock ACP permission denial passed")


if __name__ == "__main__":
    main()
