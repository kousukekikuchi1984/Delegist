//! Local installation checks. A version probe never sends an ACP prompt.
use crate::{ACPX_VERSION, Agent, Host};
use serde::Serialize;
use std::{
    env,
    io::{Read, Seek},
    path::Path,
    process::{ExitCode, Stdio},
    thread,
    time::{Duration, Instant},
};

const DEPENDENCIES: [(&str, &str); 5] = [
    ("node", "24.16.0"),
    ("acpx", ACPX_VERSION),
    (Agent::Codex.launcher(), "1.1.5"),
    (Agent::Claude.launcher(), "0.95.0"),
    (Agent::OpenCode.launcher(), "1.19.6"),
];

#[derive(Serialize)]
#[serde(rename_all = "snake_case")]
enum DependencyStatus {
    Match,
    VersionMismatch,
    Missing,
    ProbeFailed,
    EnvironmentRejected,
}

#[derive(Serialize)]
struct Dependency {
    executable: &'static str,
    pinned_version: &'static str,
    status: DependencyStatus,
}

fn probe(host: &Host, cwd: &Path, executable: &str, expected: &str) -> DependencyStatus {
    let Some(exe) = host.binary(executable, cwd) else {
        return DependencyStatus::Missing;
    };
    let result = (|| {
        let mut output = tempfile::tempfile_in(&host.home).ok()?;
        let mut child = host
            .command(&exe)
            .arg("--version")
            .stdout(Stdio::from(output.try_clone().ok()?))
            .spawn()
            .ok()?;
        let deadline = Instant::now() + Duration::from_secs(3);
        let status = loop {
            match child.try_wait() {
                Ok(Some(status)) => break status,
                Ok(None) if Instant::now() < deadline => thread::sleep(Duration::from_millis(25)),
                _ => {
                    let _ = child.kill();
                    let _ = child.wait();
                    return None;
                }
            }
        };
        if !status.success() {
            return None;
        }
        output.rewind().ok()?;
        let mut text = String::new();
        output.take(257).read_to_string(&mut text).ok()?;
        if text.len() > 256 {
            return None;
        }
        let version = text.trim();
        let version = match executable {
            "node" => version.strip_prefix('v').unwrap_or(version),
            // Some Codex ACP versions prefix their version with the binary name.
            "codex-acp" => version
                .strip_prefix("@agentclientprotocol/codex-acp ")
                .or_else(|| version.strip_prefix("codex-acp "))
                .unwrap_or(version),
            _ => version,
        };
        Some(if version == expected {
            DependencyStatus::Match
        } else {
            DependencyStatus::VersionMismatch
        })
    })();
    result.unwrap_or(DependencyStatus::ProbeFailed)
}

pub fn run() -> ExitCode {
    let os = env::consts::OS;
    let arch = env::consts::ARCH;
    let supported = matches!(os, "linux" | "macos") && matches!(arch, "x86_64" | "aarch64");
    let cwd = env::current_dir().and_then(|dir| dir.canonicalize()).ok();
    let host = cwd.as_ref().and_then(|dir| Host::new(dir).ok());
    let dependencies = DEPENDENCIES.map(|(executable, pinned_version)| {
        let status = match (&host, &cwd) {
            (Some(host), Some(cwd)) => probe(host, cwd, executable, pinned_version),
            _ => DependencyStatus::EnvironmentRejected,
        };
        Dependency {
            executable,
            pinned_version,
            status,
        }
    });
    let ready = supported
        && dependencies
            .iter()
            .all(|item| matches!(item.status, DependencyStatus::Match));
    println!(
        "{}",
        serde_json::json!({
            "os": os,
            "arch": arch,
            "target_env": if cfg!(target_env = "musl") { "musl" } else if cfg!(target_env = "gnu") { "gnu" } else { "darwin" },
            "dispatcher_version": env!("CARGO_PKG_VERSION"),
            "platform_supported": supported,
            "environment_accepted": host.is_some(),
            "pinned_dependencies_available": ready,
            "dependencies": dependencies,
            "permissions": {
                "acp": "deny_all",
                "acp_filesystem": false,
                "acp_terminal": false,
                "os_isolation": "external_unverified"
            },
            "auth": "unchecked",
            "live_inference": "unchecked",
            "unsupported": ["workspace_write_profile", "read_only_profile", "model_override", "resume", "cancel", "status"]
        })
    );
    ExitCode::from(u8::from(!ready))
}
