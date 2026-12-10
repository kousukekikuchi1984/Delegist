"""Shared deterministic task workload. No network or agent credentials."""

import json
import signal

EXPECTED = {
    "short": ("completed", 0),
    "tools": ("completed", 0),
    "verbose": ("completed", 0),
    "failed": ("failed", 1),
    "terminated": ("unknown", -signal.SIGTERM),
    "interrupted": ("unknown", 0),
    "missing_terminal": ("unknown", 0),
    "malformed_terminal": ("unknown", 0),
    "timeout_after_write": ("unknown", 3),
    "backend_lost": ("unknown", 1),
}


def event(**fields):
    return {"jsonrpc": "2.0", **fields}


def answer(case):
    return (
        "The requested investigation is complete. " * 512
        if case == "verbose"
        else "Found one match."
    )


def frames(case):
    yield event(
        id=1,
        method="session/prompt",
        params={
            "sessionId": "fixture",
            "prompt": [{"type": "text", "text": "Find the matching entry."}],
        },
    )
    for i in range(128 if case in ("tools", "verbose") else 0):
        yield event(
            method="session/update",
            params={
                "sessionId": "fixture",
                "update": {
                    "sessionUpdate": "tool_call",
                    "toolCallId": str(i),
                    "title": "Read example",
                    "content": [
                        {
                            "type": "content",
                            "content": {"type": "text", "text": "entry " * 64},
                        }
                    ],
                },
            },
        )
    if case == "failed":
        yield event(id=1, error={"code": -32603, "message": "synthetic error"})
    else:
        yield event(
            method="session/update",
            params={
                "sessionId": "fixture",
                "update": {
                    "sessionUpdate": "agent_message_chunk",
                    "content": {"type": "text", "text": answer(case)},
                },
            },
        )
        if case in (
            "short",
            "tools",
            "verbose",
            "terminated",
            "interrupted",
            "malformed_terminal",
        ):
            yield event(id=1, result={"stopReason": "end_turn"})


def lines(frames):
    return "".join(json.dumps(f, separators=(",", ":")) + "\n" for f in frames)


def upstream_stdout(case):
    wire = lines(frames(case)).encode()
    if case == "interrupted":
        return wire[:-1]
    if case == "malformed_terminal":
        return wire.replace(
            b'"stopReason":"end_turn"',
            b'"stopReason":"refusal","stopReason":"end_turn"',
        )
    return wire


def upstream_stderr(case):
    return b"untrusted diagnostic\n" * 1024 if case == "verbose" else b""


def native_setup():
    return (
        lines([event(id=0, result={"protocolVersion": 1})]).encode(),
        lines([event(id=1, result={"sessionId": "fixture"})]).encode(),
    )


def native_prompt_stdout(case):
    # Group C exchanges real ACP messages with the mock peer. Only the
    # peer's responses and notifications travel on the measured input pipe.
    wire = upstream_stdout(case).split(b"\n", 1)[1]
    return wire.replace(b'"id":1', b'"id":2')
