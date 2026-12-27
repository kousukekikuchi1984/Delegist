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


def read_report(root, ident, *, usage=False):
    if not re.fullmatch(r"exec-[A-Za-z0-9]{12}", ident):
        raise ValueError("invalid report identifier")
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
    try:
        return json.loads(
            data.decode("utf-8"),
            object_pairs_hook=reject_duplicate_keys if usage else None,
        )
    except RecursionError as error:
        raise ValueError("excessively nested report") from error


def report_metadata(root, ident):
    return execution_metadata(read_report(root, ident))


def execution_metadata(report):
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


def answer_metadata(report):
    prefix = report["untrusted_text_prefix"]
    truncated = report["text_truncated"]
    if not isinstance(prefix, str) or type(truncated) is not bool:
        raise ValueError("invalid answer metadata")
    if len(prefix.encode("utf-8")) > 1024:
        raise ValueError("invalid answer metadata")
    return {"untrusted_text_prefix": prefix, "text_truncated": truncated}


def reject_duplicate_keys(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError("duplicate JSON key")
        obj[key] = value
    return obj


def usage_metadata(report):
    """Validate and expose only the known v1 usage schema from a bounded report."""
    if report["version"] != 1:
        raise ValueError("unsupported report version")
    usage = report.get("worker_usage")
    if usage is None:
        return None
    if not isinstance(usage, dict):
        raise ValueError("invalid worker usage")
    expected = {
        "version",
        "adapter",
        "adapter_version",
        "completeness",
        "provider",
        "requested_model",
        "invalid_metadata",
        "model_hint",
        "prompt_usage",
    }
    if set(usage) != expected:
        raise ValueError("invalid worker usage fields")
    if (
        usage["version"] != 1
        or usage["adapter"] != "codex-acp"
        or usage["adapter_version"] != "2.13.0"
        or usage["completeness"] not in ("reported", "partial", "unavailable")
        or usage["provider"] is not None
        or usage["requested_model"] is not None
        or type(usage["invalid_metadata"]) is not bool
    ):
        raise ValueError("invalid worker usage header")
    hint = usage["model_hint"]
    if hint is not None:
        if (
            not isinstance(hint, dict)
            or set(hint) != {"model", "source"}
            or hint["source"] != "codex_acp_current_model"
            or not re.fullmatch(r"[A-Za-z0-9._:/+@\[\]-]{1,96}", hint["model"])
        ):
            raise ValueError("invalid worker model hint")
    prompt = usage["prompt_usage"]
    if prompt is not None:
        if not isinstance(prompt, dict) or set(prompt) != {
            "source",
            "scope",
            "input",
            "output",
            "counts",
        }:
            raise ValueError("invalid worker usage scope")
        if prompt["source"] != "acp_prompt_response_usage" or prompt["scope"] != "root_thread_turn":
            raise ValueError("invalid worker usage scope")
        if prompt["input"] != "excludes_cache" or prompt["output"] != "includes_reasoning":
            raise ValueError("invalid worker usage scope")
        counts = prompt["counts"]
        if not isinstance(counts, dict) or set(counts) != {
            "input_tokens",
            "cached_input_tokens",
            "cache_write_tokens",
            "output_tokens",
            "reasoning_tokens",
            "total_tokens",
        }:
            raise ValueError("invalid worker counters")
        for name, value in counts.items():
            if value is None:
                continue
            if type(value) is not int or value < 0 or value >= 2**53:
                raise ValueError("invalid worker counters")
        input_tokens = counts["input_tokens"]
        cached = counts["cached_input_tokens"]
        cache_write = counts["cache_write_tokens"]
        output_tokens = counts["output_tokens"]
        reasoning = counts["reasoning_tokens"]
        total = counts["total_tokens"]
        if (
            all(v is None for v in counts.values())
            or (cached is not None and input_tokens is not None and cached > input_tokens)
            or (total is not None and input_tokens is not None and total < input_tokens)
            or (total is not None and output_tokens is not None and total < output_tokens)
            or (cache_write is not None and input_tokens is not None and cache_write > input_tokens)
            or (
                total is not None
                and input_tokens is not None
                and output_tokens is not None
                and total < input_tokens + output_tokens
            )
            or (reasoning is not None and output_tokens is not None and reasoning > output_tokens)
        ):
            raise ValueError("inconsistent worker counters")
    if prompt is None and hint is None:
        expected_completeness = "unavailable"
    elif (
        report.get("status") == "completed"
        and not usage["invalid_metadata"]
        and prompt is not None
        and prompt["counts"]["input_tokens"] is not None
        and prompt["counts"]["output_tokens"] is not None
        and prompt["counts"]["total_tokens"] is not None
    ):
        expected_completeness = "reported"
    else:
        expected_completeness = "partial"
    if usage["completeness"] != expected_completeness:
        raise ValueError("inconsistent usage completeness")
    return usage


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


def admission_error(a):
    if a.require_output == "artifact":
        if a.artifact_path is None:
            return "MISSING_ARTIFACT_PATH"
        if not a.artifact_path.is_absolute():
            return "INVALID_ARTIFACT_PATH"
    if a.require_output in ("short-answer", "complete-answer") and a.answer_channel == "none":
        return "UNAVAILABLE_OUTPUT_CHANNEL"
    return None


def extract_answer(report):
    meta = answer_metadata(report)
    prefix = meta["untrusted_text_prefix"]
    if meta["text_truncated"]:
        return None, "TRUNCATED_ANSWER"
    if not prefix.strip():
        return None, "MISSING_ANSWER"
    return prefix, None


def verify_artifact(path, cwd):
    try:
        # Host-owned path only. Never follow a symlink and never read outside the approved file.
        if path.is_symlink() or not path.is_absolute():
            return False, "INVALID_ARTIFACT"
        resolved = path.resolve()
        cwd_resolved = cwd.resolve()
        if cwd_resolved not in resolved.parents and resolved != cwd_resolved:
            return False, "ARTIFACT_OUTSIDE_WORKSPACE"
        fd = os.open(resolved, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as stream:
            st = os.fstat(stream.fileno())
            if not stat.S_ISREG(st.st_mode) or st.st_size <= 0:
                return False, "INVALID_ARTIFACT"
            data = stream.read(65537)
        if len(data) == 0 or len(data) > 65536:
            return False, "INVALID_ARTIFACT"
        data.decode("utf-8")
    except (OSError, UnicodeDecodeError, ValueError):
        return False, "INVALID_ARTIFACT"
    return True, None


async def run(a):
    rejection = admission_error(a)
    if rejection:
        print(json.dumps({"status": "rejected", "error": rejection, "dispatch_attempted": False}, separators=(",", ":")))
        return 2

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
    report = None
    report_error = None
    need_report = a.diagnostics or a.usage or a.require_output in ("short-answer", "complete-answer")
    if need_report and "report" in reply:
        try:
            report = read_report(artifact_root(Path.home(), os.environ.get("XDG_DATA_HOME")),
                                 ident, usage=a.usage)
        except (OSError, KeyError, TypeError, ValueError):
            report_error = "UNREADABLE_REPORT"
    elif need_report:
        report_error = "UNREADABLE_REPORT"
    if a.diagnostics or a.usage:
        if report is None:
            metadata = {"error": report_error or "UNREADABLE_REPORT"}
        else:
            try:
                metadata = execution_metadata(report) if a.diagnostics else {}
                if a.usage:
                    metadata["worker_usage"] = usage_metadata(report)
            except (KeyError, TypeError, ValueError):
                metadata = {"error": "UNREADABLE_REPORT"}
        print(json.dumps(metadata), file=sys.stderr)

    if child.returncode:
        out = dict(reply)
        if a.require_output != "execution":
            out["execution_status"] = reply["status"]
            out["acceptance"] = "not_accepted"
            out["acceptance_reason"] = "EXECUTION_NOT_COMPLETED"
        print(json.dumps(out, separators=(",", ":")))
        return child.returncode

    # Default mode preserves existing behavior.
    if a.require_output == "execution":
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

    # Post-execution validation keeps execution outcome separate from acceptance.
    if a.require_output in ("short-answer", "complete-answer"):
        if report is None:
            print(json.dumps({"id": reply["id"], "execution_status": "completed", "acceptance": "rejected",
                              "acceptance_reason": report_error or "UNREADABLE_REPORT"}, separators=(",", ":")))
            return 1
        answer, reason = extract_answer(report)
        if reason == "TRUNCATED_ANSWER" and a.require_output == "short-answer":
            # A short-answer contract accepts a non-empty bounded prefix; truncation means not short.
            pass
        if reason:
            print(json.dumps({"id": reply["id"], "execution_status": "completed", "acceptance": "rejected",
                              "acceptance_reason": reason, "answer_available": False}, separators=(",", ":")))
            return 1
        # complete-answer: answer was recovered fully (not truncated) and non-empty.
        print(json.dumps({"id": reply["id"], "execution_status": "completed", "acceptance": "accepted",
                          "answer_available": True, "answer_bytes": len(answer.encode("utf-8"))}, separators=(",", ":")))
        return 0

    # artifact mode: execution completed, but acceptance depends on independent artifact verification.
    ok, reason = verify_artifact(a.artifact_path, a.cwd)
    if not ok:
        print(json.dumps({"id": reply["id"], "execution_status": "completed", "acceptance": "rejected",
                          "acceptance_reason": reason}, separators=(",", ":")))
        return 1
    # Run the independent verifier as an additional host-owned acceptance check when provided.
    verifier = await asyncio.create_subprocess_exec(
        str(a.verify.resolve()),
        cwd=a.cwd,
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.DEVNULL,
    )
    passed = await verifier.wait() == 0
    print(json.dumps({"id": reply["id"], "execution_status": "completed", "acceptance": "accepted" if passed else "rejected",
                      "artifact_verified": ok, "verified": passed,
                      **({} if passed else {"acceptance_reason": "VERIFIER_REJECTED"})}, separators=(",", ":")))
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
    p.add_argument("--usage", action="store_true", help="Read bounded worker usage explicitly")
    p.add_argument("--require-output", choices=["execution", "short-answer", "complete-answer", "artifact"], default="execution")
    p.add_argument("--answer-channel", choices=["report-preview", "none"], default="report-preview")
    p.add_argument("--artifact-path", type=Path)
    sys.exit(asyncio.run(run(p.parse_args())))
