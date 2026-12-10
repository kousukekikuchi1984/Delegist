"""Shared deterministic task workload. No network or agent credentials."""

import json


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
    if case != "failed":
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
        yield event(id=1, result={"stopReason": "end_turn"})
    else:
        yield event(id=1, error={"code": -32603, "message": "synthetic error"})


def lines(frames):
    return "".join(json.dumps(f, separators=(",", ":")) + "\n" for f in frames)
