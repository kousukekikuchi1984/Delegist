#!/usr/bin/env python3
"""Offline benchmark. Supply the upstream skill to independently verify its frozen counts."""

import argparse
import hashlib
import json
import os
import platform
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path
import tiktoken

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "examples"))
from orchestrator import artifact_root

FIX = ROOT / "tests/fixtures"
sys.path.insert(0, str(FIX))
from scenarios import answer, frames, lines

encoding = tiktoken.get_encoding("cl100k_base")


def tokens(data):
    return len(encoding.encode_ordinary(data.decode("utf8")))


def skill(path):
    data = path.read_bytes()
    meta, body = data.split(b"\n---\n", 1)
    return [tokens(meta + b"\n---\n"), tokens(body), tokens(data)]


def measured(args, data, env, cwd):
    # wait4 reports per-invocation OS accounting. RSS accounting of descendants
    # differs by kernel. Exclude the caller, tokenizer and captured stdout.
    with tempfile.TemporaryFile() as inp, tempfile.TemporaryFile() as out:
        inp.write(data)
        inp.seek(0)
        start = time.perf_counter_ns()
        with subprocess.Popen(
            args, stdin=inp, stdout=out, stderr=subprocess.DEVNULL, env=env, cwd=cwd
        ) as p:
            _, status, usage = os.wait4(p.pid, 0)
            p.returncode = os.waitstatus_to_exitcode(status)
        elapsed = (time.perf_counter_ns() - start) / 1e6
        out.seek(0)
        rss = usage.ru_maxrss / (1024 if sys.platform == "darwin" else 1)
        return p.returncode, out.read(), elapsed, rss


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--official-skill", type=Path)
    ap.add_argument("--binary", type=Path, default=ROOT / "target/release/delegist")
    ap.add_argument("--repeats", type=int, default=5)
    a = ap.parse_args()
    if a.repeats < 1 or tiktoken.__version__ != "0.12.0":
        ap.error("use positive repeats and tiktoken 0.12.0")
    binary = a.binary.resolve(strict=True)
    sizes = {
        "A": [0, 0, 0],
        "B": [67, 10273, 10339],
        "C": skill(ROOT / "benchmarks/minimal-acpx/SKILL.md"),
        "D": skill(ROOT / "skills/delegist/SKILL.md"),
    }
    if a.official_skill:
        assert (
            hashlib.sha256(a.official_skill.read_bytes()).hexdigest()
            == "f741b6a02edc526060b94df3e4a80890030dbc1b2ea36023a4eeccd369349064"
        )
        assert skill(a.official_skill) == sizes["B"]
    assert sizes["D"][0] <= 50 and sizes["D"][2] <= 200 and sizes["C"][2] <= 200
    print("Skill tokens [front matter, body, whole file]", json.dumps(sizes))
    print(platform.system(), platform.machine(), "cl100k_base; repeats", a.repeats)
    print(
        "case group raw_bytes raw_tokens reply_bytes reply_tokens_range median_ms peak_KiB report_bytes"
    )
    with tempfile.TemporaryDirectory() as td:
        base = Path(td).resolve()
        home, work, bin = (base / n for n in ("home", "work", "bin"))
        for p in (home, work, bin):
            p.mkdir()
        (bin / "python3").symlink_to(sys.executable)
        for n in ("acpx", "codex", "codex-acp"):
            (bin / n).symlink_to(FIX / "fake-cli")
        env = {"HOME": str(home), "PATH": str(bin)}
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
            str(bin / "acpx"),
            "--cwd",
            str(work),
            "--agent",
            str(bin / "codex-acp"),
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
            "A": [str(bin / "codex"), "exec", "-"],
            "B": common + ["json", "--json-strict", "exec", "--file", "-"],
            "C": common + ["quiet", "exec", "--file", "-"],
            "D": run,
        }
        startup = [
            measured([str(binary), "--help"], b"", env, work)[2]
            for _ in range(a.repeats)
        ]
        print("startup median ms", round(statistics.median(startup), 2))
        for case in ("short", "tools", "verbose", "failed"):
            raw = lines(frames(case)).encode()
            for group, cmd in commands.items():
                times, mem, counts = [], [], []
                for _ in range(a.repeats):
                    rc, out, ms, rss = measured(cmd, case.encode(), env, work)
                    assert rc == (1 if case == "failed" else 0)
                    storage = 0
                    if group == "D":
                        v = json.loads(out)
                        assert v["status"] == ("failed" if rc else "completed")
                        report = (artifact_root(home) / v["report"]).read_bytes()
                        r = json.loads(report)
                        assert not r["task_verified"] and r["upstream_bytes"] == len(
                            raw
                        )
                        assert r["untrusted_text_prefix"] == (
                            "" if rc else answer(case)[:1024]
                        )
                        assert (
                            len(out) <= 384
                            and len(report) <= 8192
                            and tokens(out) <= (300 if rc else 200)
                        )
                        storage = len(report)
                    elif group == "B":
                        assert out == raw
                    else:
                        assert out == (b"" if rc else (answer(case) + "\n").encode())
                    times.append(ms)
                    mem.append(rss)
                    counts.append(tokens(out))
                received = raw if group == "D" else out
                print(
                    case,
                    group,
                    len(received),
                    tokens(received),
                    len(out),
                    f"{min(counts)}..{max(counts)}",
                    round(statistics.median(times), 2),
                    round(max(mem)),
                    storage,
                )
        for cmd, budget in [([str(binary), "status"], 300), (run, 300)]:
            rc, out, _, _ = measured(cmd, b"", env, work)
            assert (
                rc and tokens(out) <= budget and json.loads(out)["status"] == "failed"
            )


if __name__ == "__main__":
    main()
