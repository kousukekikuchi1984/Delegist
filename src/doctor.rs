//! Local installation checks. A version probe never sends an ACP prompt.
use crate::{Agent, ErrorCode, Host, Res, version};
use serde::Serialize;
use std::{env, path::Path, process::ExitCode};

const AGENTS: [Agent; 3] = [Agent::Codex, Agent::Claude, Agent::OpenCode];

impl Agent {
    pub(crate) const fn pinned_version(self) -> &'static str {
        match self {
            Self::Codex => "2.13.0",
            Self::Claude => "0.116.0",
            Self::OpenCode => "1.19.6",
        }
    }
}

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

fn probe(host: &Host, agent: Agent, exe: &Path) -> DependencyStatus {
    let result = (|| {
        let text = String::from_utf8(version::read(host.command(exe)).ok()??).ok()?;
        let version = text.trim();
        let version = version
            .strip_prefix(agent.launcher())
            .and_then(|suffix| suffix.strip_prefix(' '))
            .or_else(|| match agent {
                Agent::Codex => version.strip_prefix("@agentclientprotocol/codex-acp "),
                _ => None,
            })
            .unwrap_or(version);
        let version = version.strip_prefix('v').unwrap_or(version);
        Some(if version == agent.pinned_version() {
            DependencyStatus::Match
        } else {
            DependencyStatus::VersionMismatch
        })
    })();
    result.unwrap_or(DependencyStatus::ProbeFailed)
}

pub fn check(host: &Host, agent: Agent, exe: &Path) -> Res<()> {
    match probe(host, agent, exe) {
        DependencyStatus::Match => Ok(()),
        DependencyStatus::VersionMismatch => Err(ErrorCode::UnsupportedVersion),
        _ => Err(ErrorCode::BackendUnavailable),
    }
}

pub fn run() -> ExitCode {
    let os = env::consts::OS;
    let arch = env::consts::ARCH;
    let supported = matches!(os, "linux" | "macos") && matches!(arch, "x86_64" | "aarch64");
    let cwd = env::current_dir().and_then(|dir| dir.canonicalize()).ok();
    let host = cwd.as_ref().and_then(|dir| Host::new(dir).ok());
    let dependencies = AGENTS.map(|agent| {
        let executable = agent.launcher();
        let status = match (&host, &cwd) {
            (Some(host), Some(cwd)) => host
                .binary(executable, cwd)
                .map_or(DependencyStatus::Missing, |exe| probe(host, agent, &exe)),
            _ => DependencyStatus::EnvironmentRejected,
        };
        Dependency {
            executable,
            pinned_version: agent.pinned_version(),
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
            "delegist_version": env!("CARGO_PKG_VERSION"),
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
