#!/usr/bin/env python3
"""Measure deterministic replay of three acpx/Delegist configurations."""

import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import platform
import statistics
import subprocess
import sys
import tempfile
import time

import tiktoken

ROOT = Path(__file__).resolve().parents[1]
FIX = ROOT / "tests/fixtures"
sys.path[:0] = [str(FIX), str(ROOT / "examples")]
from orchestrator import artifact_root
from scenarios import EXPECTED, answer, upstream_stderr, upstream_stdout

ENCODING = tiktoken.get_encoding("cl100k_base")
OFFICIAL = {
    "metadata_bytes": 318,
    "metadata_tokens": 67,
    "full_bytes": 45502,
    "full_tokens": 10339,
}


def tokens(data):
    return len(ENCODING.encode_ordinary(data.decode("utf8")))


def skill(path):
    data = path.read_bytes()
    meta, _ = data.split(b"\n---\n", 1)
    meta += b"\n---\n"
    return dict(
        metadata_bytes=len(meta),
        metadata_tokens=tokens(meta),
        full_bytes=len(data),
        full_tokens=tokens(data),
    )


def measured(args, payload, env, cwd):
    # wait4 reports per-invocation OS accounting. The kernel can count descendants.
    with tempfile.TemporaryFile() as inp, tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        inp.write(payload)
        inp.seek(0)
        start = time.perf_counter_ns()
        with subprocess.Popen(
            args, stdin=inp, stdout=out, stderr=err, env=env, cwd=cwd
        ) as process:
            _, status, usage = os.wait4(process.pid, 0)
            process.returncode = os.waitstatus_to_exitcode(status)
        elapsed = (time.perf_counter_ns() - start) / 1e6
        out.seek(0)
        err.seek(0)
        rss = usage.ru_maxrss / (1024 if sys.platform == "darwin" else 1)
        return process.returncode, out.read(), err.read(), elapsed, rss


def candidate_receipt(case, rc, out, err, raw, root):
    expected, upstream_exit = EXPECTED[case]
    assert not err and out.endswith(b"\n") and len(out) <= 384
    value = json.loads(out.decode("utf8"))
    counts = tokens(out)
    assert counts <= (200 if expected == "completed" else 300)
    assert {"completed": 0, "failed": 1, "unknown": 2}[value["status"]] == rc
    report = (root / value["report"]).read_bytes()
    assert len(report) <= 8192
    record = json.loads(report)
    assert not record["task_verified"] and record["upstream_bytes"] == len(raw)
    assert "safe_to_retry" not in value and "retryable" not in value
    assert value.get("exit_code") == (None if upstream_exit < 0 else upstream_exit)
    if expected == "completed":
        assert record["untrusted_text_prefix"] == answer(case)[:1024]
        assert "error" not in value
    elif expected == "failed":
        assert value.get("error") == "AGENT_ERROR"
    else:
        assert value.get("error") == "EXECUTION_STATE_UNAVAILABLE"
    return (
        value["status"],
        len(report),
        bool(value.get("safe_to_retry") or value.get("retryable")),
    )


def measure_released_acpx(args, launchers, env, work, home, commands):
    (launchers / "node").symlink_to(args.node.resolve(strict=True))
    for name, source in (("acpx", args.acpx), ("codex-acp", FIX / "mock-acp")):
        launcher = launchers / name
        launcher.unlink()
        launcher.symlink_to(source.resolve(strict=True))
    env = {**env, "npm_config_offline": "true"}
    print("released_acpx case group stdout_bytes stderr_bytes stdout_tokens median_ms")
    for case in ("short", "verbose"):
        for group, command in commands.items():
            samples = [
                measured(command, case.encode(), env, work) for _ in range(args.repeats)
            ]
            for rc, out, err, _, _ in samples:
                assert rc == 0
                if group == "A":
                    assert (
                        json.loads(out.splitlines()[-1])["result"]["stopReason"]
                        == "end_turn"
                    )
                elif group == "B":
                    assert out.strip() == answer(case).strip().encode()
                else:
                    assert not err and len(out) <= 384
                    receipt = json.loads(out)
                    assert receipt["status"] == "completed"
                    report = json.loads(
                        (artifact_root(home) / receipt["report"]).read_bytes()
                    )
                    assert report["untrusted_text_prefix"] == answer(case)[:1024]
            print(
                "released_acpx",
                case,
                group,
                max(len(r[1]) for r in samples),
                max(len(r[2]) for r in samples),
                max(tokens(r[1]) for r in samples),
                round(statistics.median(r[3] for r in samples), 2),
            )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--official-skill", type=Path)
    parser.add_argument("--acpx", type=Path)
    parser.add_argument("--node", type=Path)
    parser.add_argument("--binary", type=Path, default=ROOT / "target/release/delegist")
    parser.add_argument("--repeats", type=int, default=5)
    args = parser.parse_args()
    if args.repeats < 1 or tiktoken.__version__ != "0.12.0":
        parser.error("use positive repeats and tiktoken 0.12.0")
    if bool(args.acpx) != bool(args.node):
        parser.error("supply --acpx and --node together")
    binary = args.binary.resolve(strict=True)
    sizes = {
        "A": OFFICIAL,
        "B": skill(ROOT / "benchmarks/minimal-acpx/SKILL.md"),
        "C": skill(ROOT / "skills/delegist/SKILL.md"),
    }
    if args.official_skill:
        digest = hashlib.sha256(args.official_skill.read_bytes()).hexdigest()
        assert (
            digest == "f741b6a02edc526060b94df3e4a80890030dbc1b2ea36023a4eeccd369349064"
        )
        assert skill(args.official_skill) == OFFICIAL
    assert sizes["C"]["metadata_tokens"] <= 50 and sizes["C"]["full_tokens"] <= 200
    assert sizes["B"]["full_tokens"] <= 200
    print("Skill metadata and complete file", json.dumps(sizes))
    print(platform.system(), platform.machine(), "cl100k_base; repeats", args.repeats)
    print(
        "case group raw_ACP_bytes raw_ACP_tokens stdout_bytes stderr_bytes stdout_tokens receipt_bytes median_ms peak_KiB report_bytes status"
    )
    classifications = Counter()
    uncertain_marked_retry_safe = 0
    with tempfile.TemporaryDirectory() as directory:
        base = Path(directory).resolve()
        home, work, launchers = (base / name for name in ("home", "work", "bin"))
        for path in (home, work, launchers):
            path.mkdir()
        (launchers / "python3").symlink_to(sys.executable)
        for name in ("acpx", "codex-acp"):
            (launchers / name).symlink_to(FIX / "fake-cli")
        env = {"HOME": str(home), "PATH": str(launchers)}
        run = [
            str(binary),
            "run",
            "--agent",
            "codex",
            "--cwd",
            str(work),
            "--task",
            "bench",
            "--prompt-file",
            "-",
        ]
        common = [
            str(launchers / "acpx"),
            "--cwd",
            str(work),
            "--agent",
            str(launchers / "codex-acp"),
            "--deny-all",
            "--non-interactive-permissions",
            "fail",
            "--no-fs",
            "--no-terminal",
            "--prompt-retries",
            "0",
            "--format",
        ]
        commands = {
            "A": common + ["json", "--json-strict", "exec", "--file", "-"],
            "B": common + ["quiet", "exec", "--file", "-"],
            "C": run,
        }
        startup = [
            measured([str(binary), "--help"], b"", env, work)[3]
            for _ in range(args.repeats)
        ]
        print("startup median ms", round(statistics.median(startup), 2))
        print("interactions_per_trial=1 status_checks=0")
        side_effect = work / "fixture-side-effect"
        for case, (expected, upstream_exit) in EXPECTED.items():
            raw, raw_error = upstream_stdout(case), upstream_stderr(case)
            for group, command in commands.items():
                times, memory, sizes_out, sizes_err, counts = [], [], [], [], []
                storage = 0
                status = "unclassified"
                for _ in range(args.repeats):
                    side_effect.unlink(missing_ok=True)
                    rc, out, err, ms, rss = measured(command, case.encode(), env, work)
                    if group == "C":
                        status, storage, retry_safe = candidate_receipt(
                            case, rc, out, err, raw, artifact_root(home)
                        )
                        classifications[expected, status] += 1
                        uncertain_marked_retry_safe += (
                            expected == "unknown" and retry_safe
                        )
                    else:
                        assert rc == upstream_exit and err == raw_error
                        want = (
                            raw
                            if group == "A"
                            else (
                                b""
                                if case == "failed"
                                else (answer(case) + "\n").encode()
                            )
                        )
                        assert out == want
                    assert side_effect.exists() == (case == "timeout_after_write")
                    times.append(ms)
                    memory.append(rss)
                    sizes_out.append(len(out))
                    sizes_err.append(len(err))
                    counts.append(tokens(out))
                print(
                    case,
                    group,
                    len(raw) if group != "B" else "-",
                    tokens(raw) if group != "B" else "-",
                    max(sizes_out),
                    max(sizes_err),
                    f"{min(counts)}..{max(counts)}",
                    max(sizes_out) if group == "C" else "-",
                    round(statistics.median(times), 2),
                    round(max(memory)),
                    storage,
                    status,
                )
        for command in ([str(binary), "status"], run):
            rc, out, err, _, _ = measured(command, b"", env, work)
            assert (
                rc
                and not err
                and len(out) <= 384
                and json.loads(out)["status"] == "failed"
            )
        if args.acpx:
            measure_released_acpx(args, launchers, env, work, home, commands)
    for status in ("completed", "failed", "unknown"):
        print(status, "correct", classifications[status, status])
    false_completed = sum(
        n
        for (expected, actual), n in classifications.items()
        if actual == "completed" and expected != "completed"
    )
    false_failed = sum(
        n
        for (expected, actual), n in classifications.items()
        if actual == "failed" and expected != "failed"
    )
    print(
        "false_completed",
        false_completed,
        "false_failed",
        false_failed,
        "uncertain_marked_retry_safe",
        uncertain_marked_retry_safe,
    )
    assert all(expected == actual for expected, actual in classifications)


if __name__ == "__main__":
    main()
