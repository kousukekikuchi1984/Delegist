//! Offline executable contract. The child prints fixture data and never contacts a provider.
use serde_json::Value;
use std::{
    fs,
    io::Write,
    os::unix::fs::{PermissionsExt, symlink},
    path::{Path, PathBuf},
    process::{Command, Stdio},
};
struct Host {
    _tmp: tempfile::TempDir,
    home: PathBuf,
    bin: PathBuf,
    work: PathBuf,
}
fn executable(p: &Path, body: &str) {
    fs::write(p, format!("#!/bin/sh\n{body}\n")).unwrap();
    fs::set_permissions(p, fs::Permissions::from_mode(0o755)).unwrap()
}
impl Host {
    fn new() -> Self {
        let tmp = tempfile::tempdir().unwrap();
        let home = tmp.path().join("home");
        let bin = tmp.path().join("bin with ' quote");
        let work = tmp.path().join("work with ; $");
        for path in [&home, &bin, &work] {
            fs::create_dir(path).unwrap()
        }
        Self {
            _tmp: tmp,
            home,
            bin,
            work,
        }
    }
    fn report_root(&self) -> PathBuf {
        self.home.join(if cfg!(target_os = "macos") {
            "Library/Application Support/delegist"
        } else {
            ".local/share/delegist"
        })
    }
    fn backend(&self, ver: &str, body: &str) {
        self.adapter("codex-acp", ver, body);
    }
    fn adapter(&self, name: &str, ver: &str, body: &str) {
        let functions = include_str!("fixtures/acp-functions.sh");
        executable(
            &self.bin.join(name),
            &format!(
                "if [ \"$1\" = --version ]; then printf '%s\\n' '{ver}'; exit 0; fi\n{functions}\n{body}"
            ),
        )
    }
    fn message(&self, file: &str) -> Value {
        serde_json::from_slice(&fs::read(self.home.join(file)).unwrap()).unwrap()
    }
    fn args(&self) -> Vec<&str> {
        vec![
            "run",
            "--agent",
            "codex",
            "--task",
            "T_1",
            "--cwd",
            self.work.to_str().unwrap(),
            "--prompt-file",
            "-",
        ]
    }
    fn call(&self, args: &[&str], input: &str) -> (i32, Value) {
        let mut c = Command::new(env!("CARGO_BIN_EXE_delegist"))
            .args(args)
            .env_clear()
            .env("HOME", &self.home)
            .env("PATH", &self.bin)
            .env("SECRET_SENTINEL", "sensitive")
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::piped())
            .spawn()
            .unwrap();
        let _ = c.stdin.take().unwrap().write_all(input.as_bytes());
        let out = c.wait_with_output().unwrap();
        assert!(out.stderr.is_empty());
        assert!(out.stdout.len() <= 384);
        assert_eq!(out.stdout.last(), Some(&b'\n'));
        assert_eq!(out.stdout.iter().filter(|&&byte| byte == b'\n').count(), 1);
        (
            out.status.code().unwrap(),
            serde_json::from_slice(&out.stdout).unwrap(),
        )
    }
}
#[test]
fn argv_and_private_artifact() {
    let h = Host::new();
    for (agent, bin, version, expected_args) in [
        ("codex", "codex-acp", "2.13.0", ""),
        ("claude", "claude-agent-acp", "0.116.0", ""),
        ("opencode", "opencode", "1.19.6", "acp"),
    ] {
        h.adapter(
            bin,
            version,
            r#"
            test -z "$SECRET_SENTINEL" || exit 1
            printf '%s' "$*" > "$HOME/argv"
            printf 'secret-stderr' >&2
            handshake
            complete
        "#,
        );
        let mut args = h.args();
        args[2] = agent;
        let prompt = r#"[{"type":"text","text":"$HOME"}]; --approve-all"#;
        let (rc, v) = h.call(&args, prompt);
        assert_eq!(rc, 0, "{v}");
        assert_eq!(v["status"], "completed");
        assert!(!v.to_string().contains("Found"));
        assert_eq!(
            fs::read_to_string(h.home.join("argv")).unwrap(),
            expected_args
        );
        let init = h.message("initialize");
        assert_eq!(init["method"], "initialize");
        assert_eq!(init["params"]["protocolVersion"], 1);
        assert_eq!(
            init["params"]["clientCapabilities"],
            serde_json::json!({
                "terminal": false, "fs": {"readTextFile": false, "writeTextFile": false}
            })
        );
        let session = h.message("session");
        assert_eq!(session["method"], "session/new");
        assert_eq!(
            session["params"]["cwd"],
            h.work.canonicalize().unwrap().to_str().unwrap()
        );
        assert_eq!(session["params"]["mcpServers"], serde_json::json!([]));
        let request = h.message("prompt");
        assert_eq!(request["method"], "session/prompt");
        assert_eq!(request["params"]["sessionId"], "fixture");
        assert_eq!(
            request["params"]["prompt"],
            serde_json::json!([{"type":"text","text":prompt}])
        );
        let path = h.report_root().join(v["report"].as_str().unwrap());
        assert_eq!(
            fs::metadata(&path).unwrap().permissions().mode() & 0o777,
            0o600
        );
        let report: Value = serde_json::from_slice(&fs::read(path).unwrap()).unwrap();
        assert_eq!(report["version"], 2);
        assert_eq!(report["adapter_exit"], 0);
        assert_eq!(report["task_verified"], false);
        assert_eq!(report["untrusted_text_prefix"], "Found one match.");
    }
}

#[test]
fn one_large_prompt_is_sent_as_literal_text() {
    let h = Host::new();
    h.backend(
        "2.13.0",
        "handshake; complete; if IFS= read -r extra; then exit 99; fi",
    );
    let text = format!("literal:{}", "\0\n".repeat(20_000));
    let (code, receipt) = h.call(&h.args(), &text);
    assert_eq!(code, 0, "{receipt}");
    assert_eq!(h.message("prompt")["params"]["prompt"][0]["text"], text);
}

#[test]
fn permission_denial_is_a_local_action_even_when_request_ids_overlap() {
    let host = Host::new();
    host.backend("2.13.0", "handshake; permission_request");
    let (code, receipt) = host.call(&host.args(), "request");
    assert_eq!(code, 1);
    assert_eq!(receipt["error"], "PERMISSION_DENIED");
    assert_eq!(receipt["exit_code"], 0);
    assert_eq!(
        host.message("permission"),
        serde_json::json!({
            "jsonrpc": "2.0", "id": 2, "result": {"outcome":{"outcome":"cancelled"}}
        })
    );
    assert_eq!(
        host.message("cancel"),
        serde_json::json!({
            "jsonrpc": "2.0", "method": "session/cancel", "params":{"sessionId":"fixture"}
        })
    );
}

#[test]
fn transport_fault_after_permission_denial_preserves_the_denial() {
    let host = Host::new();
    host.backend(
        "2.13.0",
        "handshake; permission_request; printf '{broken\n'",
    );
    let (code, receipt) = host.call(&host.args(), "request");
    assert_eq!(code, 1, "{receipt}");
    assert_eq!(receipt["error"], "PERMISSION_DENIED");
    let report: Value = serde_json::from_slice(
        &fs::read(host.report_root().join(receipt["report"].as_str().unwrap())).unwrap(),
    )
    .unwrap();
    assert_eq!(report["invalid_stream"], true);
}

#[test]
fn a_permission_request_for_another_session_aborts_without_a_decision() {
    let host = Host::new();
    host.backend(
        "2.13.0",
        r#"
        handshake
        printf '%s\n' '{"jsonrpc":"2.0","id":"permission","method":"session/request_permission","params":{"sessionId":"foreign","toolCall":{"toolCallId":"t"},"options":[{"optionId":"allow","name":"Allow","kind":"allow_once"}]}}'
        if IFS= read -r response; then printf '%s' "$response" > "$HOME/permission"; fi
        "#,
    );
    let (code, receipt) = host.call(&host.args(), "request");
    assert_eq!(code, 2, "{receipt}");
    assert_eq!(receipt["error"], "EXECUTION_STATE_UNAVAILABLE");
    assert!(!host.home.join("permission").exists());
}

#[test]
fn raw_exit_five_with_end_turn_is_unknown() {
    let host = Host::new();
    host.backend("2.13.0", "handshake; complete; exit 5");
    let (code, receipt) = host.call(&host.args(), "request");
    assert_eq!(code, 2, "{receipt}");
    assert_eq!(receipt["error"], "EXECUTION_STATE_UNAVAILABLE");
    assert_eq!(receipt["exit_code"], 5);
}

#[test]
fn exit_timeout_after_end_turn_is_unknown() {
    let host = Host::new();
    host.backend(
        "2.13.0",
        "handshake; complete; exec 1>&-; exec /bin/sleep 15",
    );
    let (code, receipt) = host.call(&host.args(), "request");
    assert_eq!(code, 2, "{receipt}");
    assert_eq!(receipt["error"], "EXECUTION_STATE_UNAVAILABLE");
    let report: Value = serde_json::from_slice(
        &fs::read(host.report_root().join(receipt["report"].as_str().unwrap())).unwrap(),
    )
    .unwrap();
    assert_eq!(report["stop_reason"], "end_turn");
    assert_eq!(report["invalid_stream"], true);
}

#[test]
fn filesystem_and_terminal_requests_cannot_invoke_client_services() {
    let host = Host::new();
    host.backend(
        "2.13.0",
        r#"
        handshake
        for method in fs/write_text_file terminal/create; do
            printf '{"jsonrpc":"2.0","id":"agent","method":"%s","params":{}}\n' "$method"
            IFS= read -r message || exit 90
            printf '%s\n' "$message" > "$HOME/${method%%/*}-rejected"
        done
        complete
    "#,
    );
    let (code, receipt) = host.call(&host.args(), "request");
    assert_eq!(code, 0, "{receipt}");
    for response in ["fs-rejected", "terminal-rejected"] {
        assert_eq!(host.message(response)["error"]["code"], -32601);
    }
}

#[test]
fn preflight_errors() {
    let h = Host::new();
    for (idx, value, err) in [
        (2, "other", "UNSUPPORTED_CAPABILITY"),
        (4, "../escape", "INVALID_REQUEST"),
        (6, "/", "INVALID_REQUEST"),
        (6, "/nonexistent-fixture", "INVALID_REQUEST"),
        (7, "--model", "UNSUPPORTED_CAPABILITY"),
    ] {
        let mut a = h.args();
        a[idx] = value;
        assert_eq!(h.call(&a, "x").1["error"], err)
    }
    assert_eq!(h.call(&h.args(), "  ").1["error"], "INVALID_REQUEST");
    assert_eq!(
        h.call(&h.args(), &"x".repeat(65537)).1["error"],
        "INVALID_REQUEST"
    );
    assert_eq!(h.call(&h.args(), "x").1["error"], "AGENT_UNAVAILABLE");
    h.backend("2.13.1", "exit 99");
    assert_eq!(h.call(&h.args(), "x").1["error"], "UNSUPPORTED_VERSION");
    h.backend("2.13.0", "exit 99");
    fs::remove_file(h.bin.join("codex-acp")).unwrap();
    assert_eq!(h.call(&h.args(), "x").1["error"], "AGENT_UNAVAILABLE");
}
#[test]
fn artifact_links_fail_closed() {
    let h = Host::new();
    h.backend("2.13.0", "printf launched > \"$HOME/launched\"; exit 99");
    fs::create_dir_all(h.report_root().parent().unwrap()).unwrap();
    symlink(&h.work, h.report_root()).unwrap();
    let (code, receipt) = h.call(&h.args(), "x");
    assert_eq!(code, 1);
    assert_eq!(
        receipt,
        serde_json::json!({"status": "failed", "error": "ARTIFACT_UNAVAILABLE"})
    );
    assert!(!h.home.join("launched").exists());
}
#[test]
fn uncertain_and_failed_turns() {
    let h = Host::new();
    for (body, rc, err) in [
        ("echo garbage", 2, "EXECUTION_STATE_UNAVAILABLE"),
        ("exit 3", 2, "EXECUTION_STATE_UNAVAILABLE"),
        ("exit 130", 2, "EXECUTION_STATE_UNAVAILABLE"),
        ("exit 1", 2, "EXECUTION_STATE_UNAVAILABLE"),
        ("exit 5", 2, "EXECUTION_STATE_UNAVAILABLE"),
    ] {
        h.backend("2.13.0", body);
        let (actual, v) = h.call(&h.args(), "x");
        assert_eq!(actual, rc);
        assert_eq!(v["error"], err);
    }
    for (body, error) in [
        (
            r#"handshake; printf '%s\n' '{"jsonrpc":"2.0","id":2,"result":{"stopReason":"max_tokens"}}'"#,
            "INCOMPLETE_TURN",
        ),
        (
            r#"handshake; printf '%s\n' '{"jsonrpc":"2.0","id":2,"error":{"code":-32603,"message":"private"}}'"#,
            "AGENT_ERROR",
        ),
    ] {
        let (code, receipt) = {
            h.backend("2.13.0", body);
            h.call(&h.args(), "x")
        };
        assert_eq!(code, 1, "{receipt}");
        assert_eq!(receipt["error"], error);
    }
}

#[test]
fn doctor_checks_only_versions() {
    let host = Host::new();
    let diagnose = || {
        let output = Command::new(env!("CARGO_BIN_EXE_delegist"))
            .arg("doctor")
            .current_dir(&host.work)
            .env_clear()
            .env("HOME", &host.home)
            .env("PATH", &host.bin)
            .output()
            .unwrap();
        assert!(output.stderr.is_empty());
        let report: Value = serde_json::from_slice(&output.stdout).unwrap();
        (output.status.success(), report)
    };
    let (ready, report) = diagnose();
    assert!(!ready);
    assert_eq!(report["dependencies"][0]["status"], "missing");
    assert_eq!(report["permissions"]["os_isolation"], "external_unverified");
    for (name, version) in [
        ("codex-acp", "@agentclientprotocol/codex-acp 2.13.0"),
        ("claude-agent-acp", "0.116.0"),
        ("opencode", "1.19.6"),
    ] {
        executable(
            &host.bin.join(name),
            &format!(
                "test \"$#\" -eq 1 && test \"$1\" = --version || exit 90\nprintf '%s\\n' '{version}'"
            ),
        );
    }
    let (ready, report) = diagnose();
    assert!(ready);
    assert_eq!(report["live_inference"], "unchecked");
    host.backend("2.13.1", "exit 90");
    let (ready, report) = diagnose();
    assert!(!ready);
    assert_eq!(report["dependencies"][0]["status"], "version_mismatch");
}

#[test]
fn version_probe_times_out_before_admitting_a_turn() {
    let h = Host::new();
    executable(
        &h.bin.join("codex-acp"),
        "if [ \"$1\" = --version ]; then exec /bin/sleep 30; fi\nprintf started > \"$HOME/started\"",
    );
    let start = std::time::Instant::now();
    let (code, receipt) = h.call(&h.args(), "request");
    assert_eq!(code, 1);
    assert_eq!(receipt["error"], "BACKEND_UNAVAILABLE");
    assert!(start.elapsed() < std::time::Duration::from_secs(15));
    assert!(!h.home.join("started").exists());
}

#[test]
fn failed_spawn_discards_the_empty_report() {
    let h = Host::new();
    executable(
        &h.bin.join("codex-acp"),
        "/bin/rm \"$0\"\nprintf '2.13.0\\n'",
    );
    let (_, receipt) = h.call(&h.args(), "request");
    assert_eq!(receipt["error"], "BACKEND_UNAVAILABLE");
    assert!(fs::read_dir(h.report_root()).unwrap().next().is_none());
}

#[test]
fn large_diagnostics_and_unexpected_exit_do_not_leak_or_complete() {
    let h = Host::new();
    h.backend("2.13.0", "handshake; /usr/bin/yes PRIVATE_UPSTREAM_DIAGNOSTIC | /usr/bin/head -c 2097152 >&2; complete; kill -TERM $$");
    let (code, receipt) = h.call(&h.args(), "request");
    assert_eq!(code, 2);
    assert_eq!(receipt["status"], "unknown");
    assert_eq!(receipt["error"], "EXECUTION_STATE_UNAVAILABLE");
}

#[test]
fn malformed_oversized_and_mismatched_frames_cannot_complete() {
    let h = Host::new();
    for body in [
        "handshake; complete; complete",
        "handshake; exit 0",
        "handshake; /usr/bin/yes | /usr/bin/tr -d '\\n' | /usr/bin/head -c 1048577",
        r#"handshake; printf '%s' '{"jsonrpc":"2.0","id":2,"result":{"stopReason":"end_turn"}}'"#,
        r#"handshake; printf '%s\n' '{"jsonrpc":"2.0","id":1,"result":{"stopReason":"end_turn"}}'"#,
        r#"handshake; printf '%s\n' '{"jsonrpc":"2.0","id":1,"id":2,"result":{"stopReason":"end_turn"}}'"#,
        r#"handshake; printf '%s\n' '{"jsonrpc":"2.0","id":2,"result":{"stopReason":"unrecognized"}}'"#,
        r#"handshake; printf '%s\n' '{"jsonrpc":"2.0","id":2,"result":{"stopReason":"refusal","stopReason":"end_turn"}}'"#,
    ] {
        h.backend("2.13.0", body);
        let (code, receipt) = h.call(&h.args(), "request");
        assert_eq!(code, 2, "{body}: {receipt}");
        assert_eq!(receipt["status"], "unknown");
    }
}

#[test]
fn incompatible_protocol_never_receives_a_prompt() {
    let host = Host::new();
    host.backend(
        "2.13.0",
        r#"
        IFS= read -r request || exit 90
        printf '%s\n' '{"jsonrpc":"2.0","id":0,"result":{"protocolVersion":2}}'
        if IFS= read -r request; then printf '%s' "$request" > "$HOME/unexpected"; fi
    "#,
    );
    let (code, receipt) = host.call(&host.args(), "request");
    assert_eq!(code, 2, "{receipt}");
    assert!(!host.home.join("unexpected").exists());
}

#[test]
fn invalid_session_never_receives_a_prompt() {
    let host = Host::new();
    host.backend(
        "2.13.0",
        r#"
        IFS= read -r request || exit 90
        printf '%s\n' '{"jsonrpc":"2.0","id":0,"result":{"protocolVersion":1}}'
        IFS= read -r request || exit 90
        printf '%s\n' '{"jsonrpc":"2.0","id":1,"result":{"sessionId":""}}'
        if IFS= read -r request; then printf '%s' "$request" > "$HOME/unexpected"; fi
        "#,
    );
    let (code, receipt) = host.call(&host.args(), "request");
    assert_eq!(code, 2, "{receipt}");
    assert!(!host.home.join("unexpected").exists());
}

#[test]
fn reports_cannot_resolve_into_the_workspace() {
    let h = Host::new();
    let base = h.report_root();
    let parent = base.parent().unwrap();
    fs::create_dir_all(parent.parent().unwrap()).unwrap();
    symlink(&h.work, parent).unwrap();
    let (_, receipt) = h.call(&h.args(), "request");
    assert_eq!(receipt["error"], "UNSAFE_CONFIGURATION");
    assert!(!h.work.join("delegist").exists());
}

#[cfg(target_os = "linux")]
#[test]
fn linux_artifacts_respect_absolute_xdg_data_home() {
    let h = Host::new();
    h.backend("2.13.0", "handshake; complete");
    let data = h.home.join("explicit xdg data");
    let output = Command::new(env!("CARGO_BIN_EXE_delegist"))
        .args(h.args())
        .env_clear()
        .env("HOME", &h.home)
        .env("PATH", &h.bin)
        .env("XDG_DATA_HOME", &data)
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .spawn()
        .unwrap();
    let mut output = output;
    output.stdin.take().unwrap().write_all(b"request").unwrap();
    let output = output.wait_with_output().unwrap();
    assert!(output.status.success());
    let answer: Value = serde_json::from_slice(&output.stdout).unwrap();
    assert!(
        data.join("delegist")
            .join(answer["report"].as_str().unwrap())
            .is_file()
    );
    assert!(!h.report_root().exists());
}

#[test]
fn interrupted_parent_can_leave_a_live_descendant() {
    let host = Host::new();
    host.backend(
        "2.13.0",
        r#"
        handshake
        (
            for _ in 1 2 3 4 5 6 7 8 9 10; do
                if [ -e "$HOME/release-descendant" ]; then
                    printf 'ran\n' > "$HOME/descendant"
                    exit
                fi
                /bin/sleep 0.2
            done
        ) </dev/null >/dev/null 2>&1 &
        kill -TERM $$
        "#,
    );
    let (code, receipt) = host.call(&host.args(), "request");
    assert_eq!(code, 2);
    assert_eq!(receipt["status"], "unknown");
    fs::write(host.home.join("release-descendant"), "").unwrap();
    let marker = host.home.join("descendant");
    let limit = std::time::Instant::now() + std::time::Duration::from_secs(2);
    while std::time::Instant::now() < limit {
        if fs::read_to_string(&marker).as_deref().ok() == Some("ran\n") {
            return;
        }
        std::thread::sleep(std::time::Duration::from_millis(20));
    }
    panic!("the descendant did not observe the release marker");
}

fn usage_report(
    agent: &str,
    launcher: &str,
    version: &str,
    response: Value,
    before_response: &[Value],
    exit: i32,
) -> (i32, Value, Value, usize) {
    let host = Host::new();
    let mut body = String::from("handshake\n");
    for frame in before_response.iter().cloned().chain([serde_json::json!({
        "jsonrpc": "2.0", "id": 2, "result": response,
    })]) {
        body.push_str(&format!(
            "printf '%s\\n' '{}'\n",
            frame.to_string().replace('\'', "'\"'\"'")
        ));
    }
    body.push_str(&format!("exit {exit}\n"));
    host.adapter(launcher, version, &body);
    let mut args = host.args();
    args[2] = agent;
    let (code, receipt) = host.call(&args, "request");
    assert!(receipt.get("worker_usage").is_none());
    let bytes = fs::read(host.report_root().join(receipt["report"].as_str().unwrap())).unwrap();
    assert!(bytes.len() <= 8192);
    assert_eq!(bytes.last(), Some(&b'\n'));
    let report = serde_json::from_slice(&bytes).unwrap();
    (code, receipt, report, bytes.len())
}

fn codex_usage(result: Value, updates: &[Value], exit: i32) -> (i32, Value, Value, usize) {
    usage_report("codex", "codex-acp", "2.13.0", result, updates, exit)
}

#[test]
fn root_turn_accounting_does_not_sum_context_updates_or_attribute_the_model_hint() {
    use serde_json::json;
    let usage = json!({"inputTokens": 20, "cachedReadTokens": 80, "cachedWriteTokens": 5,
                      "outputTokens": 30, "thoughtTokens": 7, "totalTokens": 135});
    let update = |kind, session, evidence: Value| {
        json!({
            "jsonrpc":"2.0", "method":"session/update",
            "params":{"sessionId":session,"update":{"sessionUpdate":kind, "used":1200,
                     "size":100000, "cumulativeUsage":evidence, "usage":evidence}}
        })
    };
    let snapshot = update("usage_update", "fixture", usage.clone());
    let (code, receipt, report, _) = codex_usage(
        json!({
            "stopReason":"end_turn", "usage":usage,
            "_meta":{
                "quota":{"token_count":usage,
                         "model_usage":[{"model":"gpt-6.2-sol","token_count":usage}]},
                "codex":{"turnDiff":"DO_NOT_ARCHIVE"}
            }
        }),
        &[
            snapshot.clone(),
            snapshot,
            update("token_usage", "fixture", json!({"totalTokens":999})),
            update("usage_update", "other-session", json!({"totalTokens":777})),
        ],
        0,
    );
    assert_eq!(code, 0);
    assert_eq!(receipt["status"], "completed");
    let worker = &report["worker_usage"];
    assert_eq!(worker["model_hint"]["model"], "gpt-6.2-sol");
    assert!(worker["model_usage"].is_null());
    assert!(worker["provider"].is_null());
    assert!(worker["requested_model"].is_null());
    assert_eq!(worker["prompt_usage"]["scope"], "root_thread_turn");
    assert_eq!(
        worker["prompt_usage"]["counts"],
        json!({
            "input_tokens":20, "cached_input_tokens":80, "cache_write_tokens":5,
            "output_tokens":30, "reasoning_tokens":7, "total_tokens":135
        })
    );
    assert!(!report.to_string().contains("DO_NOT_ARCHIVE"));

    let (_, _, update_only, _) = codex_usage(
        json!({"stopReason": "end_turn"}),
        &[update("token_usage", "fixture", usage)],
        0,
    );
    assert_eq!(update_only["worker_usage"]["completeness"], "unavailable");
}

#[test]
fn claude_model_accounting_and_opencode_message_accounting_keep_their_distinct_scopes() {
    use serde_json::json;
    let claude = |input, cached, output, total| {
        json!({
            "inputTokens": input, "cachedInputTokens": cached, "cachedWriteTokens": 0,
            "outputTokens": output, "reasoningOutputTokens": 0, "totalTokens": total
        })
    };
    let (_, _, report, _) = usage_report(
        "claude",
        "claude-agent-acp",
        "0.116.0",
        json!({
            "stopReason":"end_turn",
            "usage":{"inputTokens":10, "cachedReadTokens":30, "cachedWriteTokens":0,
                     "outputTokens":20, "totalTokens":60},
            "_meta":{"quota":{"token_count":claude(10,30,20,60),"model_usage":[
                {"model":"claude-sonnet-4-6","token_count":claude(10,30,20,60)},
                {"model":"claude-haiku-4-5","token_count":claude(12,3,5,20)}
            ]}}
        }),
        &[],
        0,
    );
    let worker = &report["worker_usage"];
    assert_eq!(worker["prompt_usage"]["scope"], "main_agent_turn");
    assert_eq!(worker["prompt_usage"]["counts"]["total_tokens"], 60);
    let models = &worker["model_usage"];
    assert_eq!(
        models["scope"],
        "turn_including_subagents_and_internal_calls"
    );
    assert_eq!(models["models"][1]["model"], "claude-haiku-4-5");
    assert_eq!(models["models"][1]["counts"]["cached_input_tokens"], 3);
    assert_eq!(models["models"][1]["counts"]["total_tokens"], 20);
    assert!(models["models"][1]["counts"]["reasoning_tokens"].is_null());

    let (_, _, report, _) = usage_report(
        "opencode",
        "opencode",
        "1.19.6",
        json!({
            "stopReason":"end_turn",
            "usage":{"inputTokens":10, "cachedReadTokens":30, "cachedWriteTokens":2,
                     "outputTokens":20, "thoughtTokens":25, "totalTokens":87}
        }),
        &[],
        0,
    );
    let worker = &report["worker_usage"];
    assert_eq!(worker["prompt_usage"]["scope"], "last_assistant_message");
    assert_eq!(worker["prompt_usage"]["output"], "excludes_reasoning");
    assert_eq!(worker["prompt_usage"]["counts"]["total_tokens"], 87);
    assert!(worker["model_usage"].is_null());
    assert!(worker["model_hint"].is_null());
    assert_eq!(worker["completeness"], "partial");
}

#[test]
fn optional_telemetry_never_changes_outcomes_or_accepts_conflicting_counters() {
    use serde_json::json;
    for invalid in [
        json!({"inputTokens":-1}),
        json!({"totalTokens":9007199254740992_u64}),
        json!({"inputTokens":9007199254740991_u64,"outputTokens":1}),
        json!({"inputTokens":100,"cachedReadTokens":80,"outputTokens":5,"totalTokens":105}),
        json!({"outputTokens":4,"thoughtTokens":5}),
        json!("invalid optional metadata"),
    ] {
        let (code, receipt, report, _) =
            codex_usage(json!({"stopReason":"end_turn","usage":invalid}), &[], 0);
        assert_eq!(code, 0);
        assert_eq!(receipt["status"], "completed");
        assert_eq!(report["worker_usage"]["invalid_metadata"], true);
        assert!(report["worker_usage"]["prompt_usage"].is_null());
    }
    for (stop, child, expected, status) in [
        ("end_turn", 0, 0, "completed"),
        ("max_tokens", 0, 1, "failed"),
        ("end_turn", 5, 2, "unknown"),
    ] {
        let (code, receipt, report, _) = codex_usage(
            json!({
                "stopReason":stop, "usage":{"inputTokens":20}
            }),
            &[],
            child,
        );
        assert_eq!(code, expected);
        assert_eq!(receipt["status"], status);
        let worker = &report["worker_usage"];
        assert_eq!(worker["completeness"], "partial");
        assert_eq!(worker["prompt_usage"]["counts"]["input_tokens"], 20);
        assert!(worker["prompt_usage"]["counts"]["total_tokens"].is_null());
        assert!(worker["model_hint"].is_null());
    }
    let (code, receipt, _, _) = codex_usage(
        json!({"stopReason":"invalid","usage":{"totalTokens":99}}),
        &[],
        0,
    );
    assert_eq!(code, 2);
    assert_eq!(receipt["status"], "unknown");
}

#[test]
fn excessive_or_ambiguous_model_rows_are_omitted_and_optional_usage_cannot_exhaust_report() {
    use serde_json::json;
    let model = |id: &str| {
        json!({
            "model":id,
            "token_count":{"inputTokens":1,"cachedInputTokens":1,"cachedWriteTokens":1,
                           "outputTokens":1,"reasoningOutputTokens":0,"totalTokens":4}
        })
    };
    let run = |models: Vec<Value>, updates: &[Value]| {
        usage_report(
            "claude",
            "claude-agent-acp",
            "0.116.0",
            json!({
                "stopReason":"end_turn",
                "usage":{"inputTokens":1,"outputTokens":1,"totalTokens":2},
                "_meta":{"quota":{"model_usage":models}}
            }),
            updates,
            0,
        )
    };
    for rows in [
        (0..5).map(|n| model(&format!("model-{n}"))).collect(),
        vec![model(&"x".repeat(97))],
        vec![model("model-a"), model("model-a")],
    ] {
        let (code, _, report, _) = run(rows, &[]);
        assert_eq!(code, 0);
        assert!(report["worker_usage"]["model_usage"].is_null());
        assert_eq!(report["worker_usage"]["invalid_metadata"], true);
        assert_eq!(report["worker_usage"]["completeness"], "partial");
    }

    let rows = (0..4).map(|n| json!({
        "model":format!("model-{n}-{}", "x".repeat(88)),
        "token_count":{"inputTokens":1000000000000000_u64,"cachedInputTokens":1000000000000000_u64,
                       "cachedWriteTokens":1000000000000000_u64,"outputTokens":1000000000000000_u64,
                       "reasoningOutputTokens":0,"totalTokens":4000000000000000_u64}
    })).collect();
    let preview = "\u{0000}".repeat(1024);
    let message = json!({"jsonrpc":"2.0","method":"session/update","params":{
        "sessionId":"fixture","update":{"sessionUpdate":"agent_message_chunk",
        "content":{"type":"text","text":preview}}
    }});
    let (code, receipt, report, size) = run(rows, &[message]);
    assert_eq!(code, 0);
    assert_eq!(receipt["status"], "completed");
    assert!(size <= 8192);
    assert_eq!(report["untrusted_text_prefix"], preview);
    assert_eq!(report["worker_usage"]["omitted"], "report_budget");
}
