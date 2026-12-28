"""Compare actual quiet acpx and Delegist clients with no model or credentials."""

import argparse
import json
import os
from pathlib import Path
import platform
import random
from statistics import median
import subprocess
import tempfile
from time import monotonic_ns

from arms import ROOT, command, digest, exact_versions, mock_tools, run_bounded
from faults import artifact_root
from receipt import extract, inspect, read_report

# Freeze an independent full-answer oracle, including the final space.
CASES = {b"matched-probe": b"Found one match.",
         b"matched-verbose": b"The requested investigation is complete. " * 512}


def trial(base, group, prompt, oracle, binaries, adapter, env):
    home, work = base / "home", base / "work"
    home.mkdir(mode=0o700)
    work.mkdir(mode=0o700)
    env = dict(env, HOME=str(home))
    delegist, acpx, _ = binaries
    argv = command(group, acpx, delegist, adapter, work, prompt, "matched")
    row = dict(group=group, status="unknown", exit_code=None, stdout_bytes=None,
               stderr_bytes=None, receipt_bytes=None, report_bytes=None, answer_bytes=None,
               host_tokens=None, worker_tokens=None, prompt_matched=False,
               full_answer_recovered=False, accepted=False, error=None)
    start = monotonic_ns()
    try:
        code, out, err = run_bounded(argv, env)
        row.update(dispatch_ns=monotonic_ns() - start, exit_code=code,
                   stdout_bytes=len(out), stderr_bytes=len(err))
        capture = base / "stdout"
        capture.write_bytes(out)
        marker = work / "delivered-prompt"
        row["prompt_matched"] = marker.is_file() and marker.read_bytes() == prompt.read_bytes()
        if group == "B":
            row["status"] = "exit_zero" if code == 0 else "exit_nonzero"
            answer = capture.read_bytes().removesuffix(b"\n")
        else:
            intake, ident = inspect(capture, code)
            row.update(status=intake["status"], receipt_bytes=intake["receipt_bytes"],
                       error=intake["error"])
            if not ident or intake["status"] != "completed":
                return row
            root = artifact_root(home)
            row["report_bytes"] = (root / ident / "report.json").stat().st_size
            try:
                extract(root, ident, base / "answer")
            except ValueError:
                # Diagnose truncation only with explicit report evidence.
                report = read_report(root, ident, usage=True)
                if (report.get("text_truncated") is True and
                        report.get("untrusted_text_prefix") == oracle[:1024].decode()):
                    row["error"] = "TRUNCATED_ANSWER"
                    return row
                raise
            answer = (base / "answer").read_bytes()
        row.update(answer_bytes=len(answer), full_answer_recovered=answer == oracle)
        row["accepted"] = code == 0 and row["prompt_matched"] and row["full_answer_recovered"]
    except (OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired) as exc:
        row["error"] = type(exc).__name__
    finally:
        row["elapsed_ns"] = monotonic_ns() - start
        row.setdefault("dispatch_ns", row["elapsed_ns"])
    return row


def summary(rows):
    def spread(values):
        return dict(min=min(values), median=median(values), max=max(values))
    stats = {}
    for group in "BC":
        arm = [pair[group] for pair in rows]
        stats[group] = dict(attempts=len(arm), accepted=sum(r["accepted"] for r in arm),
                            recovered=sum(r["full_answer_recovered"] for r in arm),
                            elapsed_ns=spread([r["elapsed_ns"] for r in arm]))
    stats["C_minus_B_ns"] = spread([pair["C"]["elapsed_ns"] - pair["B"]["elapsed_ns"]
                                    for pair in rows])
    return stats


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("delegist", "acpx", "node"):
        parser.add_argument("--" + key, type=Path, required=True)
    parser.add_argument("--seed", type=int, default=26)
    args = parser.parse_args()
    binaries = [getattr(args, key).resolve(strict=True) for key in ("delegist", "acpx", "node")]
    rng = random.Random(args.seed)
    failures = 0
    with tempfile.TemporaryDirectory(prefix="delegist-paired-") as directory:
        base = Path(directory)
        tools, native = mock_tools(base)
        adapters = {"B": tools / "acpx-fixture-peer/peer", "C": native / "codex-acp"}
        env = {"HOME": str(base), "PATH": os.pathsep.join(map(str, (
            native, binaries[2].parent, "/usr/bin", "/bin")))}
        versions = {g: exact_versions(*binaries, adapters[g], env, offline=True) for g in "BC"}
        files = dict(zip(("delegist", "acpx_entry", "node"), binaries),
                     peer=ROOT / "tests/fixtures/mock-acp", scenarios=ROOT / "tests/fixtures/scenarios.py")
        print(json.dumps(dict(mode="synthetic", seed=args.seed, platform=platform.platform(),
                              versions=versions, timeout_seconds=25,
                              sha256={k: digest(v.read_bytes()) for k, v in files.items()})), flush=True)
        for task, oracle in CASES.items():
            prompt = base / task.decode()
            prompt.write_bytes(task)
            rows = []
            for rep in range(3):
                pair = {}
                for order, group in enumerate(rng.sample("BC", 2)):
                    with tempfile.TemporaryDirectory(dir=base) as scratch:
                        row = trial(Path(scratch), group, prompt, oracle, binaries, adapters[group], env)
                    # Regression expectations do not override the task verdict.
                    truncated = group == "C" and len(oracle) > 1024
                    expected = (row["exit_code"] == 0 and row["prompt_matched"]
                                and row["accepted"] == (not truncated)
                                and row["error"] == ("TRUNCATED_ANSWER" if truncated else None))
                    failures += int(not expected)
                    pair[group] = row
                    print(json.dumps(dict(task=task.decode(), prompt_sha256=digest(task),
                                          rep=rep, order=order, fixture_expected=expected, **row)), flush=True)
                rows.append(pair)
            print(json.dumps(dict(task=task.decode(), summary=summary(rows))), flush=True)

    if failures:
        raise SystemExit(f"{failures} unexpected fixture results")


if __name__ == "__main__":
    main()
