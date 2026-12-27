"""Check the reference host with a mock ACP peer, including a verifier that rejects completed work."""

import argparse
import json, os, subprocess, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "examples"))
from orchestrator import artifact_root

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--delegist", type=Path, default=ROOT / "target/release/delegist")
binary = parser.parse_args().delegist.resolve(strict=True)
with tempfile.TemporaryDirectory() as td:
    base = Path(td).resolve()
    home, work, bin = (base / n for n in ("home", "work", "bin"))
    for path in (home, work, bin):
        path.mkdir()
    (bin / "codex-acp").symlink_to(ROOT / "tests/fixtures/mock-acp")
    (bin / "python3").symlink_to(sys.executable)
    (base / "prompt").write_text("short")
    verifier = base / "verify"
    verifier.write_text("#!/bin/sh\n[ -f verified-output ]\n")
    verifier.chmod(0o700)
    args = [
        sys.executable,
        ROOT / "examples/orchestrator.py",
        "--delegist",
        binary,
        "--agent",
        "codex",
        "--task",
        "demo",
        "--cwd",
        work,
        "--prompt",
        base / "prompt",
        "--verify",
        verifier,
        "--diagnostics",
    ]
    env = {"HOME": str(home), "PATH": str(bin)}
    for rc in (1, 0):
        if rc == 0:
            (work / "verified-output").write_text("prearranged fixture")
        r = subprocess.run(args, env=env, capture_output=True, timeout=20)
        v = json.loads(r.stdout)
        assert r.returncode == rc and v["verified"] == (rc == 0)
        assert json.loads(r.stderr)["stop_reason"] == "end_turn"
    (base / "prompt").write_text("failed")
    r = subprocess.run(args, env=env, capture_output=True, timeout=20)
    assert r.returncode == 1 and json.loads(r.stdout)["error"] == "AGENT_ERROR"
    broken = base / "broken"
    broken.write_text("""#!/bin/sh
echo '{"status":"completed"}'
""")
    broken.chmod(0o700)
    args[3] = broken
    r = subprocess.run(args, env=env, capture_output=True, timeout=20)
    assert r.returncode == 2 and json.loads(r.stdout)["status"] == "unknown"

    # Receipt framing is strict, and malformed framing must not reach the verifier.
    # Use an id distinct from the metadata check below so both fixtures can coexist.
    framing_ident = "exec-Frm456frm456"
    framing_report = artifact_root(home) / framing_ident / "report.json"
    framing_report.parent.mkdir(parents=True)
    framing_report.write_text(
        json.dumps({"events": 1, "invalid_stream": False, "stop_reason": "end_turn"})
    )
    framing_body = json.dumps(
        {
            "status": "completed",
            "id": framing_ident,
            "exit_code": 0,
            "report": f"{framing_ident}/report.json",
        },
        separators=(",", ":"),
    ).encode()
    framing_cases = {
        "one-final-newline": (framing_body + b"\n", 0, 1),
        "no-final-newline": (framing_body, 2, 0),
        "extra-blank-line": (framing_body + b"\n\n", 2, 0),
        "boolean-exit-code": (
            framing_body.replace(b'"exit_code":0', b'"exit_code":false') + b"\n",
            2,
            0,
        ),
        "float-exit-code": (
            framing_body.replace(b'"exit_code":0', b'"exit_code":0.0') + b"\n",
            2,
            0,
        ),
        "duplicate-status": (
            framing_body.replace(b'"status":"completed"', b'"status":"completed","status":"completed"')
            + b"\n",
            2,
            0,
        ),
        "duplicate-exit-code": (
            framing_body.replace(b'"exit_code":0', b'"exit_code":0,"exit_code":0')
            + b"\n",
            2,
            0,
        ),
    }
    for name, (receipt, expected_rc, expected_runs) in framing_cases.items():
        receipt_file = base / f"{name}.receipt"
        receipt_file.write_bytes(receipt)
        framing_delegist = base / f"{name}-delegist"
        # PATH is restricted to the fixture bin, so do not rely on external tools.
        framing_delegist.write_text(
            f"#!{sys.executable}\nimport sys\n"
            f"sys.stdout.buffer.write(open({str(receipt_file)!r}, 'rb').read())\n"
        )
        framing_delegist.chmod(0o700)
        marker = base / f"{name}.verifier-runs"
        framing_verifier = base / f"{name}-verify"
        framing_verifier.write_text(f"#!/bin/sh\necho run >> '{marker}'\n")
        framing_verifier.chmod(0o700)
        case_args = list(args)
        case_args[3] = framing_delegist
        case_args[case_args.index("--verify") + 1] = framing_verifier
        r = subprocess.run(case_args, env=env, capture_output=True, timeout=20)
        runs = marker.read_text().count("run\n") if marker.exists() else 0
        assert r.returncode == expected_rc, (name, r.returncode)
        assert runs == expected_runs, f"verifier ran {runs} times for {name}"
        if expected_rc == 0:
            assert json.loads(r.stdout) == {
                "id": framing_ident,
                "status": "completed",
                "verified": True,
            }
        else:
            assert json.loads(r.stdout) == {
                "status": "unknown",
                "error": "UNREADABLE_RECEIPT",
            }
        print(f"framing {name}: rc={r.returncode} verifier_runs={runs}")

    print(
        "Reference host passed acceptance, rejection, failure and malformed receipt checks."
    )

    # A bounded report is still untrusted. Reject agent-controlled metadata.
    sys.path.insert(0, str(ROOT / "examples"))
    from orchestrator import report_metadata

    ident = "exec-Abc123abc123"
    directory = artifact_root(home) / ident
    directory.mkdir()
    report = directory / "report.json"
    report.write_text(
        json.dumps(
            {
                "events": "private agent text",
                "invalid_stream": False,
                "stop_reason": None,
            }
        )
    )
    try:
        report_metadata(directory.parent, ident)
    except ValueError:
        pass
    else:
        raise AssertionError("untrusted metadata admitted")

    # Diagnostic reports must be UTF-8, while the completed receipt remains valid
    # and independently accepted for every report encoding.
    encoding_ident = "exec-Enc123enc123"
    encoding_report = artifact_root(home) / encoding_ident / "report.json"
    encoding_report.parent.mkdir()
    encoding_receipt = base / "encoding.receipt"
    encoding_receipt.write_bytes(
        json.dumps(
            {
                "status": "completed",
                "id": encoding_ident,
                "exit_code": 0,
                "report": f"{encoding_ident}/report.json",
            },
            separators=(",", ":"),
        ).encode()
        + b"\n"
    )
    encoding_delegist = base / "encoding-delegist"
    encoding_delegist.write_text(
        f"#!{sys.executable}\nimport sys\n"
        f"sys.stdout.buffer.write(open({str(encoding_receipt)!r}, 'rb').read())\n"
    )
    encoding_delegist.chmod(0o700)
    encoding_verifier = base / "encoding-verify"
    encoding_verifier.write_text("#!/bin/sh\nexit 0\n")
    encoding_verifier.chmod(0o700)
    encoding_args = list(args)
    encoding_args[3] = encoding_delegist
    encoding_args[encoding_args.index("--verify") + 1] = encoding_verifier
    report_json = json.dumps(
        {"events": 7, "invalid_stream": False, "stop_reason": "end_turn"}
    )
    for encoding, expected_diagnostics in (
        ("utf-8", {"events": 7, "invalid_stream": False, "stop_reason": "end_turn"}),
        ("utf-16", {"error": "UNREADABLE_REPORT"}),
        ("utf-32", {"error": "UNREADABLE_REPORT"}),
    ):
        encoding_report.write_bytes(report_json.encode(encoding))
        r = subprocess.run(encoding_args, env=env, capture_output=True, timeout=20)
        assert r.returncode == 0
        assert json.loads(r.stdout) == {
            "id": encoding_ident,
            "status": "completed",
            "verified": True,
        }
        assert json.loads(r.stderr) == expected_diagnostics

    usage_args = [arg for arg in encoding_args if arg != "--diagnostics"]
    for version, exit_field in ((1, "acpx_exit"), (2, "adapter_exit")):
        encoding_report.write_text(json.dumps({"version": version, exit_field: 0}))
        legacy = subprocess.run([*usage_args, "--usage"], env=env, capture_output=True, timeout=20)
        assert legacy.returncode == 0 and json.loads(legacy.stderr) == {"worker_usage": None}

    worker_usage = {
        "version": 1, "adapter": "codex-acp", "adapter_version": "2.13.0",
        "completeness": "reported", "provider": None, "requested_model": None,
        "invalid_metadata": False, "model_hint": None, "model_usage": None,
        "prompt_usage": {
            "source": "acp_prompt_response_usage", "scope": "root_thread_turn",
            "input": "excludes_cache", "output": "includes_reasoning",
            "counts": {"input_tokens": 4, "output_tokens": 1, "total_tokens": 8,
                       "cached_input_tokens": 3, "cache_write_tokens": None, "reasoning_tokens": None},
        },
    }
    encoding_report.write_text(json.dumps({"version": 2, "agent": "codex", "status": "completed", "worker_usage": worker_usage,
                                           "untrusted_text_prefix": "untrusted context"}))
    normal = subprocess.run(usage_args, env=env, capture_output=True, timeout=20)
    explicit = subprocess.run([*usage_args, "--usage"], env=env, capture_output=True, timeout=20)
    assert normal.returncode == explicit.returncode == 0
    assert normal.stdout == explicit.stdout and not normal.stderr
    assert json.loads(explicit.stderr) == {"worker_usage": worker_usage}

    # A forged session-scoped total cannot be interpreted as a delegated turn.
    worker_usage["prompt_usage"]["scope"] = "session"
    encoding_report.write_text(json.dumps({"version": 2, "agent": "codex", "status": "completed", "worker_usage": worker_usage}))
    rejected = subprocess.run([*usage_args, "--usage"], env=env, capture_output=True, timeout=20)
    assert rejected.returncode == 0 and rejected.stdout == normal.stdout
    assert json.loads(rejected.stderr) == {"error": "UNREADABLE_REPORT"}

    # The opt-in reader's machine-facing schema is also available on saved captures.
    captured = [sys.executable, ROOT / "benchmarks/operational/receipt.py", encoding_receipt, "0",
                "--report-root", artifact_root(home), "--usage"]
    worker_usage["prompt_usage"]["scope"] = "root_thread_turn"
    encoding_report.write_text(json.dumps({"version": 2, "agent": "codex", "status": "completed", "worker_usage": worker_usage}))
    saved = subprocess.run(captured, env=env, capture_output=True, timeout=20)
    assert saved.returncode == 0 and not saved.stderr
    assert json.loads(saved.stdout)["worker_usage"] == worker_usage

    # A completed turn can violate the exact-ID policy. A later match must not
    # erase the first disagreement or relabel the SDK accounting rows.
    peer = bin / "claude-agent-acp"
    peer.write_text(f"#!{sys.executable}\n" + """
import json, sys
if sys.argv[1:] == ["--version"]:
    print("0.116.0")
    sys.exit()
def send(**msg):
    print(json.dumps(dict(jsonrpc="2.0", **msg)), flush=True)
for line in sys.stdin:
    req = json.loads(line)
    if req["method"] == "initialize":
        result = {"protocolVersion": 1}
    elif req["method"] == "session/new":
        result = {"sessionId": "s", "configOptions": [{
            "id": "model", "category": "model", "name": "Model", "type": "select",
            "currentValue": "wanted", "options": [{"name": "Wanted", "value": "wanted"}]}]}
    else:
        assert req["method"] == "session/prompt"
        for label in ("other", "wanted"):
            send(method="session/update", params={"sessionId": "s", "update": {
                "sessionUpdate": "usage_update", "_meta": {"_claude/model": label}}})
        result = {"stopReason": "end_turn", "usage": {"inputTokens": 4, "outputTokens": 1,
                  "totalTokens": 5}, "_meta": {"quota": {"model_usage": [
                  {"model": "sdk-label", "token_count": {"totalTokens": 7}}]}}}
    send(id=req["id"], result=result)
""")
    peer.chmod(0o700)
    run = subprocess.run([binary, "run", "--agent", "claude", "--model", "wanted",
                          "--cwd", work, "--prompt-file", base / "prompt", "--task", "selection"],
                         env=env, capture_output=True, timeout=20, check=True)
    assert len(run.stdout) <= 384 and b"wanted" not in run.stdout
    encoding_receipt.write_bytes(run.stdout)
    source = artifact_root(home) / json.loads(run.stdout)["report"]
    report = json.loads(source.read_bytes())
    selection = report["model_selection"]
    assert selection["compliance"] == "violation" and selection["first_effective_mismatch"] == "other"
    assert selection["effective"] == selection["selected_before"] == selection["requested"] == "wanted"

    def inspect_saved(options, code=0):
        r = subprocess.run([*captured[:-1], *options], capture_output=True, timeout=20)
        assert r.returncode == code and not r.stderr, (r.stdout, r.stderr)
        data = json.loads(r.stdout)
        assert data["status"] == "completed" and data["receipt_valid"]
        return data

    assert "model_selection" not in inspect_saved(["--usage"])
    assert "worker_usage" not in inspect_saved(["--model-selection"])
    both = ["--usage", "--model-selection"]
    observed = inspect_saved(both)
    assert observed["model_selection"] == selection
    assert observed["worker_usage"]["model_usage"]["models"][0]["model"] == "sdk-label"
    for change in ({"compliance": "verified"}, {"strict_enforcement": True},
                   {"selected_before": "other"}, {"selection_changed": 0},
                   {"first_effective_mismatch": None}, {"effective": "界" * 86},
                   {"requested": "hidden\n"}, {"extra": "hidden"}, {"dispatch_attempted": False}):
        source.write_text(json.dumps(report | {"model_selection": selection | change}))
        data = inspect_saved(both, 2)
        assert data["model_selection"] is None and data["worker_usage"] == observed["worker_usage"]
    marker = {"version": 1, "omitted": "report_budget", "compliance": "violation"}
    source.write_text(json.dumps(report | {"model_selection": marker}))
    assert inspect_saved(both)["model_selection"] == marker
    usage = report["worker_usage"]
    prompt = usage["prompt_usage"]
    for change in ({"adapter_version": "2.5.1"}, {"adapter": "opencode"},
                   {"completeness": "unavailable"}, {"invalid_metadata": True},
                   {"prompt_usage": prompt | {"counts": prompt["counts"] | {"total_tokens": 2}}},
                   {"prompt_usage": prompt | {"counts": prompt["counts"] | {"reasoning_tokens": 0}}}):
        source.write_text(json.dumps(report | {"worker_usage": usage | change}))
        data = inspect_saved(both, 2)
        assert data["worker_usage"] is None and data["model_selection"] == selection
    for change in ({"agent": "codex"}, {"version": 1}, {"status": "unknown"}):
        source.write_text(json.dumps(report | change))
        data = inspect_saved(both, 2)
        assert data["worker_usage"] is data["model_selection"] is None

    # Missing inclusive output can cover more than the known reasoning subset.
    prompt = worker_usage["prompt_usage"]
    for total, code in ((10, 2), (12, 0), (15, 0)):
        counts = dict(input_tokens=9, output_tokens=None, cached_input_tokens=0,
                      cache_write_tokens=0, reasoning_tokens=3, total_tokens=total)
        partial = worker_usage | {"completeness": "partial", "prompt_usage": prompt | {"counts": counts}}
        source.write_text(json.dumps({"version": 2, "status": "completed", "agent": "codex",
                                      "worker_usage": partial}))
        data = inspect_saved(["--usage"], code)
        assert data["worker_usage"] == (partial if code == 0 else None)
