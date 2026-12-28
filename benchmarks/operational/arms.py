"""Print matched arm commands or exercise both commands against a credential-free peer."""

import argparse
from contextlib import suppress
import json
import os
from pathlib import Path
import platform
import shlex
from shutil import copyfile
import signal
import subprocess
import sys
import tempfile

from faults import OFFLINE_DELEGIST_VERSIONS, ROOT, launcher, require
from tasks import digest

PLAN_DELEGIST_VERSION = "delegist 0.1.0-alpha.2"
ACP_VERSION = "2.13.0"
ACPX_VERSION = "0.23.0"
RELEASE_COMMIT = "48c74a6bd429a11bdeb02026fb3a1377121e052881228e2fa9ac874c296a3199"
SKILLS = {"B": ROOT / "benchmarks/minimal-acpx/SKILL.md",
          "C": ROOT / "skills/delegist/SKILL.md"}


def command(group, acpx, delegist, adapter, workspace, prompt, trial_id):
    if group == "B":
        return [str(acpx), "--cwd", str(workspace), "--agent", shlex.quote(str(adapter)),
                "--deny-all", "--non-interactive-permissions", "fail", "--no-fs",
                "--no-terminal", "--prompt-retries", "0", "--format", "quiet",
                "exec", "--file", str(prompt)]
    return [str(delegist), "run", "--agent", "codex", "--task", trial_id,
            "--cwd", str(workspace), "--prompt-file", str(prompt)]


def exact_versions(delegist, acpx, node, adapter, env, *, offline=False):
    def version(binary):
        return subprocess.check_output([binary, "--version"], env=env, timeout=8).decode().strip()

    values = {"delegist": version(delegist), "acpx": version(acpx), "node": version(node),
              "adapter": version(adapter)}
    for key, allowed in (
        ("delegist", OFFLINE_DELEGIST_VERSIONS if offline else (PLAN_DELEGIST_VERSION,)),
        ("acpx", {ACPX_VERSION}),
        ("adapter", {ACP_VERSION, f"@agentclientprotocol/codex-acp {ACP_VERSION}"}),
    ):
        require(values[key] in allowed, f"{key}: unexpected version {values[key]!r}, expected one of {sorted(allowed)}")
    return values


def run_bounded(argv, env):
    with subprocess.Popen(argv, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          stdin=subprocess.DEVNULL, start_new_session=True) as child:
        try:
            out, err = child.communicate(timeout=25)
        finally:
            with suppress(ProcessLookupError):
                os.killpg(child.pid, signal.SIGKILL)
        return child.returncode, out, err


def mock_tools(base):
    tools = base / "tools"
    tools.mkdir()
    # Keep both mock peers on the same fixture workload and use the actual
    # executable paths for the two client commands.
    for adapter_name in ("acpx-fixture-peer", "codex-acp"):
        peer_root = tools / adapter_name
        peer_root.mkdir()
        copyfile(ROOT / "tests/fixtures/mock-acp", peer_root / adapter_name)
        copyfile(ROOT / "tests/fixtures/scenarios.py", peer_root / "scenarios.py")
        launcher(peer_root / "peer", [sys.executable, "-B", peer_root / adapter_name])
    native = tools / "native"
    native.mkdir()
    launcher(native / "codex-acp", [tools / "codex-acp/peer"])
    return tools, native


def self_test(delegist, acpx, node):
    with tempfile.TemporaryDirectory(prefix="delegist-matched-") as directory:
        base = Path(directory)
        tools, native = mock_tools(base)
        prompt = base / "prompt.txt"
        prompt.write_bytes(b"matched-probe")
        for group in ("B", "C"):
            home, work = base / f"home-{group}", base / f"work-{group}"
            home.mkdir(mode=0o700)
            work.mkdir(mode=0o700)
            env = {"HOME": str(home), "PATH": os.pathsep.join(map(str, (native, node.parent, "/usr/bin", "/bin"))),
                   "PYTHONDONTWRITEBYTECODE": "1"}
            adapter = tools / "acpx-fixture-peer/peer" if group == "B" else native / "codex-acp"
            versions = exact_versions(delegist, acpx, node, adapter, env, offline=True)
            argv = command(group, acpx, delegist, adapter, work, prompt, "matched-probe")
            rc, out, err = run_bounded(argv, env)
            require(rc == 0, f"{group}: mocked compatibility failed ({rc}): {err[:600]!r}")
            if group == "B":
                require(out.strip() == b"Found one match." and not err
                        and (work / "baseline-prompt-observed").read_bytes() == b"1\n",
                        "quiet acpx did not produce the expected single-turn result")
            else:
                require(not err and len(out) <= 384 and out.count(b"\n") == 1
                        and json.loads(out)["status"] == "completed",
                        "native client did not produce a completed receipt")
            if group == "B":
                denial_prompt = base / "denial.txt"
                denial_prompt.write_bytes(b"baseline-denial")
                denied = command(group, acpx, delegist, adapter, work, denial_prompt, "denial-probe")
                denied_rc, denied_stdout, denied_stderr = run_bounded(denied, env)
                require(denied_rc == 5 and not denied_stdout.strip() and b"PERMISSION_DENIED" in denied_stderr
                        and (work / "baseline-permission-requested").is_file()
                        and not (work / "baseline-permission-granted").exists(),
                        f"quiet acpx did not fail closed: {denied_rc}, "
                        f"{denied_stdout[:120]!r}, {denied_stderr[:180]!r}, "
                        f"markers={sorted(p.name for p in work.iterdir())}")
            require((work / "delivered-prompt").read_bytes() == prompt.read_bytes(),
                    f"{group}: client changed the prompt bytes")
            print(json.dumps({"group": group, "mode": "credential-free-mock-acp",
                              "versions": versions, "prompt_sha256": digest(prompt.read_bytes()),
                              "status": "passed", "acpx_mock_denial_checked": group == "B",
                              "real_model_checked": False}), flush=True)


def plan(args, delegist, acpx, node):
    adapter = args.adapter.resolve(strict=True)
    trial = args.trial.resolve(strict=True)
    prompt = trial / "host/prompt.txt"
    manifest = json.loads((trial / "host/manifest.json").read_bytes())
    require(args.adapter.name == "codex-acp", "install adapter as codex-acp in trusted PATH")
    require(digest(prompt.read_bytes()) == manifest["prompt_sha256"], "frozen prompt changed")
    with tempfile.TemporaryDirectory(prefix="delegist-version-probe-") as home:
        tool_path = os.pathsep.join(map(str, (args.adapter.absolute().parent, node.parent, "/usr/bin", "/bin")))
        versions = exact_versions(delegist, acpx, node, adapter, {"HOME": home, "PATH": tool_path})
    skill = SKILLS[args.group]
    provenance = {
        "fixture_commit": manifest["commit"], "prompt_sha256": manifest["prompt_sha256"],
        "fixture_sha256": manifest["fixture_sha256"], "verifier_sha256": manifest["verifier_sha256"],
        "skill_sha256": digest(skill.read_bytes()),
        "platform": f"{platform.system()} {platform.release()} {platform.machine()}",
        "policy": args.policy, "configuration": args.configuration, **versions,
    }
    identity_files = {"delegist": delegist, "acpx_entry": acpx, "node": node, "adapter_entry": adapter}
    print(json.dumps({
        "group": args.group, "task": manifest["task"], "trial_id": args.trial_id,
        "expected_release_commit": RELEASE_COMMIT, "provenance": provenance,
        "entry_sha256": {key: digest(path.read_bytes()) for key, path in identity_files.items()},
        "requested_model": args.model, "skill": str(skill), "trusted_path": tool_path,
        "argv": command(args.group, acpx, delegist, adapter, trial / "work", prompt, args.trial_id),
        "scope": manifest["allowed_changes"], "dispatched": False,
        "equivalence_established": False,
    }))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for tool in ("delegist", "acpx", "node"):
        p.add_argument(f"--{tool}", required=True, type=Path)
    commands = p.add_subparsers(dest="action", required=True)
    commands.add_parser("self-test")
    planner = commands.add_parser("plan")
    planner.add_argument("group", choices=["B", "C"])
    planner.add_argument("trial", type=Path)
    planner.add_argument("--trial-id", required=True)
    planner.add_argument("--adapter", type=Path, required=True)
    planner.add_argument("--model", required=True)
    planner.add_argument("--policy", required=True, help="Identifier of frozen effective policy")
    planner.add_argument("--configuration", required=True, help="Identifier of frozen shared runtime config")
    args = p.parse_args()
    binaries = [getattr(args, key).resolve(strict=True) for key in ("delegist", "acpx", "node")]
    if args.action == "self-test":
        self_test(*binaries)
    else:
        plan(args, *binaries)


if __name__ == "__main__":
    main()
