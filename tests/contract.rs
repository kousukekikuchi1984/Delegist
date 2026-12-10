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
        for name in ["codex-acp", "claude-agent-acp", "opencode"] {
            executable(&bin.join(name), "exit 90")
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
        executable(
            &self.bin.join("acpx"),
            &format!("if [ \"$1\" = --version ]; then printf '%s\\n' '{ver}'; exit 0; fi\n{body}"),
        )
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
const SAMPLE: &str = include_str!("fixtures/acpx-0.23.0.ndjson");
#[test]
fn argv_and_private_artifact() {
    let h = Host::new();
    h.backend("0.23.0",&format!("test -z \"$SECRET_SENTINEL\" || exit 1\nprintf '%s\\n' \"$@\" > \"$HOME/argv\"\n/bin/cat > \"$HOME/input\"\nprintf 'secret-stderr' >&2\n/bin/cat <<'END'\n{SAMPLE}END"));
    for (agent, bin, suffix) in [
        ("codex", "codex-acp", ""),
        ("claude", "claude-agent-acp", ""),
        ("opencode", "opencode", " acp"),
    ] {
        let mut args = h.args();
        args[2] = agent;
        let (rc, v) = h.call(&args, "[$HOME]; --approve-all");
        assert_eq!(rc, 0);
        assert_eq!(v["status"], "completed");
        assert!(!v.to_string().contains("Found"));
        let cmd = fs::read_to_string(h.home.join("argv")).unwrap();
        let argv: Vec<_> = cmd.lines().collect();
        let expected_adapter = format!(
            "'{}'{suffix}",
            h.bin
                .canonicalize()
                .unwrap()
                .join(bin)
                .display()
                .to_string()
                .replace('\'', "'\\''")
        );
        assert_eq!(
            argv,
            [
                "--cwd",
                h.work.canonicalize().unwrap().to_str().unwrap(),
                "--agent",
                &expected_adapter,
                "--deny-all",
                "--non-interactive-permissions",
                "fail",
                "--no-fs",
                "--no-terminal",
                "--prompt-retries",
                "0",
                "--format",
                "json",
                "--json-strict",
                "exec",
                "--file",
                "-"
            ]
        );
        let sent: Value = serde_json::from_slice(&fs::read(h.home.join("input")).unwrap()).unwrap();
        assert_eq!(sent[0]["text"], "[$HOME]; --approve-all");
        let path = h.report_root().join(v["report"].as_str().unwrap());
        assert_eq!(
            fs::metadata(&path).unwrap().permissions().mode() & 0o777,
            0o600
        );
        let report: Value = serde_json::from_slice(&fs::read(path).unwrap()).unwrap();
        assert_eq!(report["task_verified"], false);
        assert_eq!(report["untrusted_text_prefix"], "Found one match.");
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
    assert_eq!(h.call(&h.args(), "x").1["error"], "BACKEND_UNAVAILABLE");
    h.backend("0.24.0", "exit 99");
    assert_eq!(h.call(&h.args(), "x").1["error"], "UNSUPPORTED_VERSION");
    h.backend("0.23.0", "exit 99");
    fs::remove_file(h.bin.join("codex-acp")).unwrap();
    assert_eq!(h.call(&h.args(), "x").1["error"], "AGENT_UNAVAILABLE");
}
#[test]
fn config_and_artifact_links_fail_closed() {
    let h = Host::new();
    h.backend("0.23.0", "printf launched > \"$HOME/launched\"; exit 99");
    symlink(h.work.join("missing"), h.work.join(".acpxrc.json")).unwrap();
    assert_eq!(h.call(&h.args(), "x").1["error"], "UNSAFE_CONFIGURATION");
    fs::remove_file(h.work.join(".acpxrc.json")).unwrap();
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
        ("exit 5", 1, "PERMISSION_DENIED"),
    ] {
        h.backend("0.23.0", body);
        let (actual, v) = h.call(&h.args(), "x");
        assert_eq!(actual, rc);
        assert_eq!(v["error"], err);
    }
    h.backend(
        "0.23.0",
        &format!(
            "/bin/cat <<'END'\n{}END",
            SAMPLE.replace("end_turn", "max_tokens")
        ),
    );
    assert_eq!(h.call(&h.args(), "x").1["error"], "INCOMPLETE_TURN");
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
        ("node", "v24.16.0"),
        ("acpx", "0.23.0"),
        ("codex-acp", "@agentclientprotocol/codex-acp 1.1.5"),
        ("claude-agent-acp", "0.95.0"),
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
    host.backend("0.24.0", "exit 90");
    let (ready, report) = diagnose();
    assert!(!ready);
    assert_eq!(report["dependencies"][1]["status"], "version_mismatch");
}

#[test]
fn version_probe_times_out_before_admitting_a_turn() {
    let h = Host::new();
    executable(
        &h.bin.join("acpx"),
        "if [ \"$1\" = --version ]; then exec /bin/sleep 30; fi\nprintf started > \"$HOME/started\"",
    );
    let start = std::time::Instant::now();
    let (code, receipt) = h.call(&h.args(), "request");
    assert_eq!(code, 1);
    assert_eq!(receipt["error"], "UNSUPPORTED_VERSION");
    assert!(start.elapsed() < std::time::Duration::from_secs(15));
    assert!(!h.home.join("started").exists());
}

#[test]
fn failed_spawn_discards_the_empty_report() {
    let h = Host::new();
    executable(&h.bin.join("acpx"), "/bin/rm \"$0\"\nprintf '0.23.0\\n'");
    let (_, receipt) = h.call(&h.args(), "request");
    assert_eq!(receipt["error"], "BACKEND_UNAVAILABLE");
    assert!(fs::read_dir(h.report_root()).unwrap().next().is_none());
}

#[test]
fn large_diagnostics_and_unexpected_exit_do_not_leak_or_complete() {
    let h = Host::new();
    h.backend("0.23.0", &format!(
        "/usr/bin/yes PRIVATE_UPSTREAM_DIAGNOSTIC | /usr/bin/head -c 2097152 >&2\n/bin/cat <<'END'\n{SAMPLE}END\nkill -TERM $$"
    ));
    let (code, receipt) = h.call(&h.args(), "request");
    assert_eq!(code, 2);
    assert_eq!(receipt["status"], "unknown");
    assert_eq!(receipt["error"], "EXECUTION_STATE_UNAVAILABLE");
}

#[test]
fn duplicate_protocol_result_cannot_complete_even_on_exit_zero() {
    let h = Host::new();
    let wire = SAMPLE.replace(
        r#""stopReason":"end_turn""#,
        r#""stopReason":"refusal","stopReason":"end_turn""#,
    );
    h.backend("0.23.0", &format!("/bin/cat <<'END'\n{wire}END"));
    let (code, receipt) = h.call(&h.args(), "request");
    assert_eq!(code, 2);
    assert_eq!(receipt["status"], "unknown");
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
    h.backend("0.23.0", &format!("/bin/cat <<'END'\n{SAMPLE}END"));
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
fn formal_outcome_vectors_at_the_cli_boundary() {
    let (prefix, _) = SAMPLE.trim_end().rsplit_once('\n').unwrap();
    for row in include_str!("fixtures/formal-outcomes.tsv").lines() {
        let fields: Vec<_> = row.split('\t').collect();
        let [exit, terminal, validity, status, error] = fields[..] else {
            panic!("invalid outcome vector {row:?}");
        };
        let response = match terminal {
            "absent" => String::new(),
            "prompt_error" => {
                r#"{"jsonrpc":"2.0","id":2,"error":{"code":-32603,"message":"private"}}"#.to_owned()
            }
            reason => serde_json::json!({
                "jsonrpc": "2.0", "id": 2, "result": {"stopReason": reason}
            })
            .to_string(),
        };
        let invalid = match validity {
            "valid" => "",
            "invalid" => "{malformed\n",
            _ => panic!("invalid stream validity in {row:?}"),
        };
        let response = if response.is_empty() {
            response
        } else {
            format!("{response}\n")
        };
        let exit = if exit == "signal" {
            "kill -TERM $$".to_owned()
        } else {
            format!("exit {}", exit.parse::<u8>().unwrap())
        };

        let host = Host::new();
        host.backend(
            "0.23.0",
            &format!(
                "printf 'launch\\n' >> \"$HOME/launches\"\n/bin/cat <<'END'\n{prefix}\n{invalid}{response}END\n{exit}"
            ),
        );
        let (code, receipt) = host.call(&host.args(), "request");
        assert_eq!(receipt["status"], status, "{row}");
        assert_eq!(
            receipt["error"].as_str(),
            (error != "-").then_some(error),
            "{row}"
        );
        assert_eq!(
            code,
            match status {
                "completed" => 0,
                "failed" => 1,
                "unknown" => 2,
                _ => panic!("unexpected status in {row:?}"),
            },
            "{row}"
        );
        assert_eq!(
            fs::read_to_string(host.home.join("launches")).unwrap(),
            "launch\n",
            "{row}"
        );
    }
}

#[test]
fn interrupted_parent_can_leave_a_live_descendant() {
    let host = Host::new();
    host.backend(
        "0.23.0",
        r#"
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
