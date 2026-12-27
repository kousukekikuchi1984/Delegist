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


def reject_duplicate_keys(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError("duplicate JSON key")
        obj[key] = value
    return obj


def usage_metadata(report):
    """Validate and expose only the known usage schema from a bounded report."""
    if type(report["version"]) is not int or report["version"] not in (1, 2):
        raise ValueError("unsupported report version")
    usage = report.get("worker_usage")
    if usage is None:
        return None

    adapters = {"codex-acp": ("root_thread_turn", "includes_reasoning"),
                "claude-agent-acp": ("main_agent_turn", "includes_reasoning"),
                "opencode": ("last_assistant_message", "excludes_reasoning")}
    identities = {"version", "adapter", "adapter_version", "completeness"}
    fields = identities | {"requested_model", "provider", "invalid_metadata",
                           "model_hint", "prompt_usage", "model_usage"}
    adapter = usage["adapter"]
    scope, output = adapters[adapter]
    if (type(usage["version"]) is not int or usage["version"] != 1
            or not re.fullmatch(r"[0-9]{1,6}\.[0-9]{1,6}\.[0-9]{1,6}", usage["adapter_version"])
            or usage["completeness"] not in ("reported", "partial", "unavailable")):
        raise ValueError("invalid worker usage header")
    if (set(usage) == identities | {"omitted"}
            and usage["omitted"] == "report_budget" and usage["completeness"] == "unavailable"):
        return usage
    if (set(usage) != fields or usage["requested_model"] is not None
            or usage["provider"] is not None or type(usage["invalid_metadata"]) is not bool):
        raise ValueError("invalid worker usage fields")

    def validate_model(model):
        if not re.fullmatch(r"[A-Za-z0-9._:/+@\[\]-]{1,96}", model):
            raise ValueError("invalid worker model identifier")

    def validate_counts(counts):
        if set(counts) != {"input_tokens", "cached_input_tokens", "cache_write_tokens",
                           "output_tokens", "reasoning_tokens", "total_tokens"} or any(
            x is not None and (type(x) is not int or not 0 <= x < 2**53) for x in counts.values()
        ):
            raise ValueError("invalid worker counters")

    hint = usage["model_hint"]
    if hint is not None:
        if adapter != "codex-acp" or set(hint) != {"model", "source"} or hint["source"] != "codex_acp_current_model":
            raise ValueError("invalid worker model hint")
        validate_model(hint["model"])
    prompt = usage["prompt_usage"]
    if prompt is not None:
        if (set(prompt) != {"source", "scope", "input", "output", "counts"}
                or (prompt["source"], prompt["scope"], prompt["input"], prompt["output"])
                != ("acp_prompt_response_usage", scope, "excludes_cache", output)):
            raise ValueError("invalid worker usage scope")
        validate_counts(prompt["counts"])
    model_usage = usage["model_usage"]
    if model_usage is not None:
        if (adapter != "claude-agent-acp"
                or set(model_usage) != {"source", "scope", "input", "output", "models"}
                or (model_usage["source"], model_usage["scope"], model_usage["input"], model_usage["output"])
                != ("claude_acp_quota_model_usage", "turn_including_subagents_and_internal_calls",
                    "excludes_cache", "includes_reasoning")
                or not isinstance(model_usage["models"], list)
                or not 1 <= len(model_usage["models"]) <= 4):
            raise ValueError("invalid worker model usage scope")
        seen = set()
        for row in model_usage["models"]:
            if set(row) != {"model", "counts"} or row["model"] in seen:
                raise ValueError("invalid worker model usage row")
            validate_model(row["model"])
            validate_counts(row["counts"])
            seen.add(row["model"])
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


ANSWER_MODES = ("short-answer", "complete-answer")


def artifact_bytes(cwd, path, *, preflight=False):
    # The host owns the workspace root. Walk untrusted descendants relative
    # to open directories so a rename cannot redirect the next component.
    relative = path.relative_to(cwd.absolute())
    if not relative.parts or ".." in relative.parts:
        raise ValueError("invalid artifact path")
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    directory = os.open(cwd, flags | os.O_DIRECTORY)
    try:
        for part in relative.parts[:-1]:
            child = os.open(part, flags | os.O_DIRECTORY, dir_fd=directory)
            os.close(directory)
            directory = child
        if preflight:
            info = os.stat(relative.name, dir_fd=directory, follow_symlinks=False)
            if not stat.S_ISREG(info.st_mode):
                raise ValueError("invalid artifact type")
            return
        fd = os.open(relative.name, flags, dir_fd=directory)
    except FileNotFoundError:
        if preflight:
            return  # A worker may create a new file or its parent directory.
        raise
    finally:
        os.close(directory)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= 65536:
            raise ValueError("invalid artifact")
        data = stream.read(65537)
    if len(data) != info.st_size:
        raise ValueError("artifact size changed")
    data.decode("utf-8")
    return data


def admission_error(a):
    if a.require_output in ANSWER_MODES and a.answer_channel == "none":
        return "UNAVAILABLE_OUTPUT_CHANNEL"
    if a.required_answer_bytes is not None and (
        a.require_output not in ANSWER_MODES or not 1 <= a.required_answer_bytes <= 1024
    ):
        return "INVALID_ANSWER_SIZE"
    if a.require_output == "artifact":
        if a.artifact_path is None:
            return "MISSING_ARTIFACT_PATH"
        try:
            artifact_bytes(a.cwd, a.artifact_path, preflight=True)
        except (OSError, ValueError):
            return "INVALID_ARTIFACT_PATH"
    return None


def read_answer(a, ident):
    try:
        root = artifact_root(Path.home(), os.environ.get("XDG_DATA_HOME"))
        report = read_report(root, ident, usage=True)  # Reject duplicate keys.
        text = report["untrusted_text_prefix"]
        if (type(report["version"]) is not int or report["version"] != 2
                or report["status"] != "completed" or report["agent"] != a.agent
                or report["task"] != a.task or report["error"] is not None
                or type(report["adapter_exit"]) is not int or report["adapter_exit"] != 0
                or report["invalid_stream"] is not False or report["stop_reason"] != "end_turn"
                or not isinstance(text, str) or type(report["text_truncated"]) is not bool):
            raise ValueError
        data = text.encode("utf-8")
        if len(data) > 1024:
            raise ValueError
    except (KeyError, OSError, TypeError, ValueError):
        return None, "UNREADABLE_REPORT"
    if report["text_truncated"]:
        return None, "TRUNCATED_ANSWER"
    if not text.strip():
        return None, "MISSING_ANSWER"
    if a.required_answer_bytes is not None and len(data) < a.required_answer_bytes:
        return None, "INSUFFICIENT_ANSWER"
    return data, None


async def verify_output(a, ident):
    result = {"id": ident, "execution_status": "completed"}
    if a.require_output == "artifact":
        try:
            data, reason = artifact_bytes(a.cwd, a.artifact_path), None
        except (OSError, ValueError):
            data, reason = None, "INVALID_ARTIFACT"
    else:
        data, reason = read_answer(a, ident)
        result["answer_available"] = data is not None
        if data is not None:
            result["answer_bytes"] = len(data)

    passed = False
    if data is not None:
        try:
            verifier = await asyncio.create_subprocess_exec(
                str(a.verify.resolve()), cwd=a.cwd, stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
            )
            await verifier.communicate(data)
            passed = verifier.returncode == 0
        except (OSError, RuntimeError, ValueError):
            pass
        if not passed:
            reason = "VERIFIER_REJECTED"
    result["verified"] = passed
    if a.require_output == "artifact":
        result["artifact_verified"] = passed
    result["acceptance"] = "accepted" if passed else "rejected"
    if reason:
        result["acceptance_reason"] = reason
    print(json.dumps(result, separators=(",", ":")))
    return 0 if passed else 1


async def run(a):
    rejection = admission_error(a)
    if rejection:
        print(json.dumps({"status": "rejected", "error": rejection, "dispatch_attempted": False},
                         separators=(",", ":")))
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
    if (a.diagnostics or a.usage) and "report" in reply:
        try:
            report = read_report(artifact_root(Path.home(), os.environ.get("XDG_DATA_HOME")),
                                 ident, usage=a.usage)
            metadata = execution_metadata(report) if a.diagnostics else {}
            if a.usage:
                metadata["worker_usage"] = usage_metadata(report)
        except (OSError, KeyError, TypeError, ValueError):
            metadata = {"error": "UNREADABLE_REPORT"}
        print(json.dumps(metadata), file=sys.stderr)
    elif a.usage:
        print('{"worker_usage":null}', file=sys.stderr)
    if child.returncode:
        if a.require_output != "execution":
            reply.update(execution_status=reply["status"], acceptance="not_accepted",
                         acceptance_reason="EXECUTION_NOT_COMPLETED")
        print(json.dumps(reply, separators=(",", ":")))
        return child.returncode
    if a.require_output != "execution":
        return await verify_output(a, ident)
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
    p.add_argument("--usage", action="store_true", help="Read bounded worker usage explicitly")
    p.add_argument("--require-output", choices=("execution", *ANSWER_MODES, "artifact"), default="execution")
    p.add_argument("--answer-channel", choices=("report-preview", "none"), default="report-preview")
    p.add_argument("--required-answer-bytes", type=int, help="Minimum required UTF-8 answer size")
    p.add_argument("--artifact-path", type=Path, help="Absolute file path under the trusted workspace")
    sys.exit(asyncio.run(run(p.parse_args())))
