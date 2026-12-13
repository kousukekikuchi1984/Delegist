#![forbid(unsafe_code)]
mod acp;
mod doctor;
mod events;
mod models;
mod usage;
mod version;

use ErrorCode::*;
use events::{Evidence, Stop};
use serde::Serialize;
use std::{
    env,
    fs::{self, DirBuilder, File, OpenOptions},
    io::{self, Read, Write},
    os::unix::fs::{DirBuilderExt, OpenOptionsExt, PermissionsExt},
    path::{Path, PathBuf},
    process::{Command, ExitCode, Stdio},
};

#[derive(Clone, Copy, Debug, Serialize)]
#[serde(rename_all = "SCREAMING_SNAKE_CASE")]
enum ErrorCode {
    ModelUnsupported,
    ModelInvalid,
    ModelUnavailable,
    ModelMismatch,
    ModelRejected,
    ModelStateUnavailable,
    InvalidRequest,
    UnsupportedCapability,
    UnsafeConfiguration,
    BackendUnavailable,
    UnsupportedVersion,
    AgentUnavailable,
    ArtifactUnavailable,
    PermissionDenied,
    AgentError,
    IncompleteTurn,
    ExecutionStateUnavailable,
}
#[derive(Clone, Copy, Serialize)]
#[serde(rename_all = "lowercase")]
enum Status {
    Completed,
    Failed,
    Unknown,
}
#[derive(Serialize)]
struct Reply {
    status: Status,
    #[serde(skip_serializing_if = "Option::is_none")]
    id: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    error: Option<ErrorCode>,
    #[serde(skip_serializing_if = "Option::is_none")]
    exit_code: Option<i32>,
    #[serde(skip_serializing_if = "Option::is_none")]
    report: Option<String>,
}
type Res<T> = Result<T, ErrorCode>;
const HELP: &str = "delegist --version\ndelegist doctor\ndelegist models --agent codex|claude|opencode --cwd DIR\ndelegist run --agent codex|claude|opencode [--model ID] --task ID --cwd DIR --prompt-file FILE\nUse - for stdin. Foreground only. JSON on stdout. A completed turn requires independent verification.";
const MAX_REPLY: usize = 384;

#[derive(Clone, Copy, Serialize)]
#[serde(rename_all = "lowercase")]
enum Agent {
    Codex,
    Claude,
    OpenCode,
}
impl Agent {
    const fn launcher(self) -> &'static str {
        match self {
            Self::Codex => "codex-acp",
            Self::Claude => "claude-agent-acp",
            Self::OpenCode => "opencode",
        }
    }
}
struct Request {
    agent: Agent,
    task: String,
    cwd: PathBuf,
    prompt: String,
    model: Option<String>,
}

fn parse(args: Vec<String>) -> Res<Request> {
    if args.first().map(String::as_str) != Some("run") {
        return Err(UnsupportedCapability);
    }
    let mut opts = [None, None, None, None, None];
    for pair in args[1..].chunks(2) {
        let idx = ["--agent", "--task", "--cwd", "--prompt-file", "--model"]
            .iter()
            .position(|k| k == &pair[0])
            .ok_or(UnsupportedCapability)?;
        if pair.len() != 2 || opts[idx].replace(&pair[1]).is_some() {
            return Err(InvalidRequest);
        }
    }
    let [Some(agent), Some(task), Some(cwd), Some(file), model] = opts else {
        return Err(InvalidRequest);
    };
    if model.is_some_and(|m| !models::valid(m)) {
        return Err(InvalidRequest);
    }
    let agent = parse_agent(agent)?;
    if task.is_empty()
        || task.len() > 64
        || !task
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || b == b'-' || b == b'_')
    {
        return Err(InvalidRequest);
    }
    let cwd = workspace(cwd)?;
    let input: Box<dyn Read> = if file == "-" {
        Box::new(io::stdin())
    } else {
        if !fs::metadata(file).is_ok_and(|m| m.is_file()) {
            return Err(InvalidRequest);
        }
        Box::new(File::open(file).map_err(|_| InvalidRequest)?)
    };
    let mut prompt = String::new();
    input
        .take(65537)
        .read_to_string(&mut prompt)
        .map_err(|_| InvalidRequest)?;
    if prompt.trim().is_empty() || prompt.len() > 65536 {
        return Err(InvalidRequest);
    }
    Ok(Request {
        model: model.cloned(),
        agent,
        task: task.clone(),
        cwd,
        prompt,
    })
}

// Resolve existing parent symlinks before creating any directories. Keep the
// application directory itself separate so artifact creation can reject symlinks.
fn future_directory(path: &Path) -> io::Result<PathBuf> {
    let mut prefix = path;
    let mut missing = Vec::new();
    loop {
        match fs::symlink_metadata(prefix) {
            Ok(_) => {
                let mut resolved = prefix.canonicalize()?;
                resolved.extend(missing.into_iter().rev());
                return Ok(resolved);
            }
            Err(e) if e.kind() == io::ErrorKind::NotFound => {
                missing.push(prefix.file_name().ok_or(e)?);
                prefix = prefix.parent().expect("absolute non-root path");
            }
            Err(e) => return Err(e),
        }
    }
}

fn report_root(home: &Path) -> Res<PathBuf> {
    let base = if cfg!(target_os = "macos") {
        home.join("Library/Application Support")
    } else {
        env::var_os("XDG_DATA_HOME")
            .map(PathBuf::from)
            .filter(|p| p.is_absolute())
            .unwrap_or_else(|| home.join(".local/share"))
    };
    if base
        .components()
        .any(|part| part == std::path::Component::ParentDir)
    {
        return Err(UnsafeConfiguration);
    }
    Ok(future_directory(&base)
        .map_err(|_| ArtifactUnavailable)?
        .join("delegist"))
}

struct Host {
    home: PathBuf,
    reports: PathBuf,
    dirs: Vec<PathBuf>,
    path: std::ffi::OsString,
}
impl Host {
    fn new(cwd: &Path) -> Res<Self> {
        let home = env::var_os("HOME")
            .map(PathBuf::from)
            .filter(|p| p.is_absolute())
            .and_then(|p| p.canonicalize().ok())
            .ok_or(UnsafeConfiguration)?;
        let reports = report_root(&home)?;
        if !home.is_dir()
            || home.starts_with(cwd)
            || reports.starts_with(cwd)
            || cwd.starts_with(&reports)
        {
            return Err(UnsafeConfiguration);
        }
        let path = env::var_os("PATH").ok_or(UnsafeConfiguration)?;
        let dirs: Vec<_> = env::split_paths(&path)
            .filter(|p| p.is_absolute())
            .filter_map(|p| p.canonicalize().ok())
            .filter(|p| p.is_dir() && !p.starts_with(cwd))
            .collect();
        let path = env::join_paths(&dirs).map_err(|_| UnsafeConfiguration)?;
        Ok(Self {
            home,
            reports,
            dirs,
            path,
        })
    }
    fn binary(&self, name: &str, cwd: &Path) -> Option<PathBuf> {
        self.dirs.iter().map(|p| p.join(name)).find(|p| {
            p.metadata()
                .is_ok_and(|m| m.is_file() && m.permissions().mode() & 0o111 != 0)
                && p.canonicalize().is_ok_and(|p| !p.starts_with(cwd))
        })
    }
    fn command(&self, exe: &Path) -> Command {
        let mut c = Command::new(exe);
        c.env_clear()
            .env("HOME", &self.home)
            .env("PATH", &self.path)
            .current_dir(&self.home)
            .stdin(Stdio::null())
            .stderr(Stdio::null())
            .stdout(Stdio::piped());
        c
    }
}
fn artifact(root: &Path) -> Res<(tempfile::TempDir, File)> {
    DirBuilder::new()
        .recursive(true)
        .mode(0o700)
        .create(root.parent().expect("absolute report root"))
        .map_err(|_| ArtifactUnavailable)?;
    match DirBuilder::new().mode(0o700).create(root) {
        Err(e) if e.kind() != io::ErrorKind::AlreadyExists => return Err(ArtifactUnavailable),
        _ => (),
    }
    let m = fs::symlink_metadata(root).map_err(|_| ArtifactUnavailable)?;
    if !m.is_dir() || m.permissions().mode() & 0o077 != 0 {
        return Err(ArtifactUnavailable);
    }
    let dir = tempfile::Builder::new()
        .prefix("exec-")
        .rand_bytes(12)
        .permissions(fs::Permissions::from_mode(0o700))
        .tempdir_in(root)
        .map_err(|_| ArtifactUnavailable)?;
    let f = OpenOptions::new()
        .write(true)
        .create_new(true)
        .mode(0o600)
        .open(dir.path().join("report.json"))
        .map_err(|_| ArtifactUnavailable)?;
    Ok((dir, f))
}

#[derive(Clone, Copy)]
enum OutcomeEvidence {
    Clean,
    PromptError,
    Denied,
    Other,
}

fn outcome(end: OutcomeEvidence, e: &Evidence) -> (Status, Option<ErrorCode>) {
    match end {
        OutcomeEvidence::Denied => (Status::Failed, Some(PermissionDenied)),
        OutcomeEvidence::PromptError if !e.invalid && e.prompt_error => {
            (Status::Failed, Some(AgentError))
        }
        OutcomeEvidence::Clean if !e.invalid => match e.stop {
            Some(Stop::EndTurn) => (Status::Completed, None),
            Some(Stop::Cancelled) | None => (Status::Unknown, Some(ExecutionStateUnavailable)),
            Some(_) => (Status::Failed, Some(IncompleteTurn)),
        },
        _ => (Status::Unknown, Some(ExecutionStateUnavailable)),
    }
}

fn classify_exit(code: Option<i32>, e: &Evidence) -> OutcomeEvidence {
    match code {
        _ if e.denied => OutcomeEvidence::Denied,
        Some(0 | 1) if e.prompt_error => OutcomeEvidence::PromptError,
        Some(0) => OutcomeEvidence::Clean,
        _ => OutcomeEvidence::Other,
    }
}

const MAX_REPORT: usize = 8192;

fn write_report(output: &mut impl Write, report: &serde_json::Value) -> bool {
    serde_json::to_vec(report)
        .is_ok_and(|bytes| bytes.len() < MAX_REPORT && output.write_all(&bytes).is_ok())
        && output.write_all(b"\n").is_ok()
}

fn store_report(mut file: File, report: &serde_json::Value) -> bool {
    write_report(&mut file, report) && file.sync_data().is_ok()
}

fn launcher(h: &Host, agent: Agent, cwd: &Path) -> Res<Command> {
    let bin = h.binary(agent.launcher(), cwd).ok_or(AgentUnavailable)?;
    doctor::check(h, agent, &bin)?;
    let mut command = h.command(&bin);
    match agent {
        Agent::Codex => {}
        Agent::Claude => {
            command.env("DISABLE_AUTOUPDATER", "1");
        }
        Agent::OpenCode => {
            command
                .env("OPENCODE_DISABLE_AUTOUPDATE", "true")
                .env("OPENCODE_DISABLE_DEFAULT_PLUGINS", "true")
                .arg("acp");
        }
    }
    Ok(command)
}
fn spawn(mut command: Command) -> Res<std::process::Child> {
    command
        .stdin(Stdio::piped())
        .spawn()
        .map_err(|_| BackendUnavailable)
}

fn discover(args: &[String]) -> Res<serde_json::Value> {
    let mut agent = None;
    let mut cwd = None;
    for pair in args.chunks(2) {
        let [key, val] = pair else {
            return Err(InvalidRequest);
        };
        match key.as_str() {
            "--agent" if agent.is_none() => agent = Some(parse_agent(val)?),
            "--cwd" if cwd.is_none() => cwd = Some(workspace(val)?),
            _ => return Err(InvalidRequest),
        }
    }
    let agent = agent.ok_or(InvalidRequest)?;
    let cwd = cwd.ok_or(InvalidRequest)?;
    let host = Host::new(&cwd)?;
    let child = spawn(launcher(&host, agent, &cwd)?)?;
    let (code, e) = acp::turn(child, &cwd, None, agent, None);
    if code != Some(0) || e.invalid {
        return Err(ExecutionStateUnavailable);
    }
    Ok(models::output(agent, e.model.catalog))
}
fn parse_agent(agent: &str) -> Res<Agent> {
    let agent = match agent {
        "codex" => Agent::Codex,
        "claude" => Agent::Claude,
        "opencode" => Agent::OpenCode,
        _ => return Err(UnsupportedCapability),
    };
    Ok(agent)
}
fn workspace(cwd: &str) -> Res<PathBuf> {
    let cwd = fs::canonicalize(cwd).map_err(|_| InvalidRequest)?;
    if !cwd.is_dir() || cwd.parent().is_none() || cwd.to_str().is_none() {
        return Err(InvalidRequest);
    }
    Ok(cwd)
}
fn run(r: Request) -> Res<Reply> {
    let host = Host::new(&r.cwd)?;
    execute(r, &host, store_report)
}

fn execute(
    r: Request,
    h: &Host,
    store: impl FnOnce(File, &serde_json::Value) -> bool,
) -> Res<Reply> {
    let command = launcher(h, r.agent, &r.cwd)?;
    let (dir, file) = artifact(&h.reports)?;
    let id = dir.path().file_name().unwrap().to_str().unwrap().to_owned();
    let child = spawn(command)?;
    let (code, e) = acp::turn(child, &r.cwd, Some(&r.prompt), r.agent, r.model);
    let (status, mut error) = outcome(classify_exit(code, &e), &e);
    // Preserve post-launch uncertainty. A selection stop refines only the reason.
    if matches!(status, Status::Unknown) && e.model.error.is_some() {
        error = e.model.error;
    }
    let mut report = serde_json::json!({
        "version":2, "agent":r.agent, "task":r.task, "status":status, "error":error,
        "adapter_exit":code, "upstream_bytes":e.bytes, "events":e.events,
        "invalid_stream":e.invalid, "stop_reason":e.stop.as_ref().map(Stop::label),
        "untrusted_text_prefix":e.preview, "text_truncated":e.truncated, "task_verified":false
    });
    report["worker_usage"] = e
        .usage
        .observation_report(r.agent, matches!(status, Status::Completed));
    if serde_json::to_vec(&report).map_or(true, |bytes| bytes.len() >= MAX_REPORT) {
        // The existing execution evidence always fits on its own. A larger
        // optional reading must not turn a valid result into a write failure.
        report["worker_usage"] = serde_json::json!({
            "version": 1, "adapter": r.agent.launcher(), "adapter_version": r.agent.pinned_version(),
            "completeness": "unavailable", "omitted": "report_budget"
        });
    }
    if e.model.requested.is_some() {
        report["model_selection"] = e.model.report();
        if serde_json::to_vec(&report).map_or(true, |bytes| bytes.len() >= MAX_REPORT) {
            report["model_selection"] = serde_json::json!({"version":1,"omitted":"report_budget","compliance":report["model_selection"]["compliance"]});
            if serde_json::to_vec(&report).map_or(true, |bytes| bytes.len() >= MAX_REPORT) {
                report.as_object_mut().unwrap().remove("model_selection");
            }
        }
    }
    let report_path = format!("{id}/report.json");
    Ok(if store(file, &report) {
        let _ = dir.keep();
        Reply {
            status,
            id: Some(id),
            error,
            exit_code: code,
            report: Some(report_path),
        }
    } else {
        Reply {
            status: Status::Unknown,
            id: Some(id),
            error: Some(ArtifactUnavailable),
            exit_code: code,
            report: None,
        }
    })
}

fn main() -> ExitCode {
    let args: Result<Vec<_>, _> = env::args_os().skip(1).map(|s| s.into_string()).collect();
    if args
        .as_ref()
        .is_ok_and(|a| a == &["--help"] || a == &["run", "--help"])
    {
        println!("{HELP}");
        return ExitCode::SUCCESS;
    }
    if args.as_ref().is_ok_and(|a| a == &["--version"]) {
        println!("delegist {}", env!("CARGO_PKG_VERSION"));
        return ExitCode::SUCCESS;
    }
    if args.as_ref().is_ok_and(|a| a == &["doctor"]) {
        return doctor::run();
    }
    if let Ok(a) = &args
        && a.first().is_some_and(|x| x == "models")
    {
        return match discover(&a[1..]) {
            Ok(out) => {
                println!("{out}");
                ExitCode::SUCCESS
            }
            Err(error) => {
                println!("{}", serde_json::json!({"error":error}));
                ExitCode::FAILURE
            }
        };
    }
    let reply = args
        .map_err(|_| InvalidRequest)
        .and_then(parse)
        .and_then(run)
        .unwrap_or_else(|error| Reply {
            status: Status::Failed,
            id: None,
            error: Some(error),
            exit_code: None,
            report: None,
        });
    reply.emit(io::stdout())
}

impl Reply {
    fn emit(mut self, mut output: impl Write) -> ExitCode {
        let code = match self.status {
            Status::Completed => 0,
            Status::Failed => 1,
            Status::Unknown => 2,
        };
        if output.write_all(&self.encode()).is_err() {
            return ExitCode::from(2);
        }
        ExitCode::from(code)
    }

    fn encode(&mut self) -> Vec<u8> {
        let mut bytes = serde_json::to_vec(&*self).unwrap();
        if bytes.len() >= MAX_REPLY {
            // Keep the recorded outcome and code if an optional reference is too large.
            self.report = None;
            self.id = None;
            bytes = serde_json::to_vec(&*self).unwrap();
        }
        bytes.push(b'\n');
        bytes
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    struct FaultingWriter {
        file: File,
        bytes_before_error: usize,
        error: rustix::io::Errno,
    }

    impl Write for FaultingWriter {
        fn write(&mut self, bytes: &[u8]) -> io::Result<usize> {
            if self.bytes_before_error == 0 {
                return Err(self.error.into());
            }
            let written = self
                .file
                .write(&bytes[..bytes.len().min(self.bytes_before_error)])?;
            self.bytes_before_error -= written;
            Ok(written)
        }

        fn flush(&mut self) -> io::Result<()> {
            self.file.flush()
        }
    }

    #[test]
    fn report_write_failure_overrides_terminal_evidence() {
        use rustix::io::Errno;

        let functions = include_str!("../tests/fixtures/acp-functions.sh");
        for (exit, fault, expected_status, expected_error, expected_code) in [
            (
                0,
                Some((0, Errno::NOSPC)),
                "unknown",
                Some("ARTIFACT_UNAVAILABLE"),
                2,
            ),
            (
                5,
                Some((0, Errno::IO)),
                "unknown",
                Some("ARTIFACT_UNAVAILABLE"),
                2,
            ),
            (
                0,
                Some((16, Errno::IO)),
                "unknown",
                Some("ARTIFACT_UNAVAILABLE"),
                2,
            ),
            (0, None, "completed", None, 0),
            (5, None, "failed", Some("PERMISSION_DENIED"), 1),
        ] {
            let temp = tempfile::tempdir().unwrap();
            let home = temp.path().to_owned();
            let reports = home.join("reports");
            let work = home.join("work");
            fs::create_dir(&work).unwrap();
            let launches = home.join("launches");
            let host = Host {
                reports: reports.clone(),
                dirs: vec![home.clone()],
                path: home.clone().into_os_string(),
                home,
            };
            let backend = host.home.join("codex-acp");
            let turn = if exit == 0 {
                "complete"
            } else {
                "permission_request"
            };
            fs::write(
                &backend,
                format!(
                    "#!/bin/sh\nif [ \"$1\" = --version ]; then printf '2.13.0\\n'; exit 0; fi\n\
                     {functions}\n                     printf 'launch\\n' >> \"$HOME/launches\"\n\
                     handshake\n{turn}\nexit {exit}\n"
                ),
            )
            .unwrap();
            fs::set_permissions(&backend, fs::Permissions::from_mode(0o700)).unwrap();
            let receipt = execute(
                Request {
                    model: None,
                    agent: Agent::Codex,
                    task: "report-test".into(),
                    cwd: work,
                    prompt: "test".into(),
                },
                &host,
                |file, report| {
                    assert_eq!(fs::read_to_string(&launches).unwrap(), "launch\n");
                    assert_eq!(report["adapter_exit"], exit);
                    assert_eq!(
                        report["stop_reason"],
                        if exit == 0 { "end_turn" } else { "cancelled" }
                    );
                    assert_eq!(
                        report["status"],
                        if exit == 0 { "completed" } else { "failed" }
                    );
                    let Some((bytes_before_error, error)) = fault else {
                        return store_report(file, report);
                    };
                    let mut writer = FaultingWriter {
                        file,
                        bytes_before_error,
                        error,
                    };
                    let saved = write_report(&mut writer, report);
                    assert!(!saved);
                    assert_eq!(writer.bytes_before_error, 0);
                    assert_eq!(
                        writer.file.metadata().unwrap().len(),
                        bytes_before_error as u64
                    );
                    saved
                },
            )
            .unwrap();

            let mut stdout = Vec::new();
            assert_eq!(receipt.emit(&mut stdout), ExitCode::from(expected_code));
            assert!(stdout.len() <= 384);
            assert_eq!(stdout.last(), Some(&b'\n'));
            assert_eq!(stdout.iter().filter(|&&byte| byte == b'\n').count(), 1);
            let receipt: serde_json::Value = serde_json::from_slice(&stdout).unwrap();
            assert_eq!(receipt["status"], expected_status);
            assert_eq!(receipt["error"].as_str(), expected_error);
            assert_eq!(receipt["exit_code"], exit);
            assert_eq!(fs::read_to_string(launches).unwrap(), "launch\n");
            if fault.is_some() {
                assert!(receipt.get("report").is_none());
                assert!(fs::read_dir(reports).unwrap().next().is_none());
            } else {
                let saved = fs::read(reports.join(receipt["report"].as_str().unwrap())).unwrap();
                let report: serde_json::Value = serde_json::from_slice(&saved).unwrap();
                assert_eq!(report["status"], expected_status);
            }
        }
    }

    #[test]
    fn classifier_matches_the_formal_outcome_vectors() {
        for row in include_str!("../tests/fixtures/formal-outcomes.tsv").lines() {
            let fields: Vec<_> = row.split('\t').collect();
            let [
                exit,
                terminal,
                validity,
                denial,
                expected_status,
                expected_error,
            ] = fields[..]
            else {
                panic!("invalid outcome vector {row:?}");
            };
            let code = if exit == "signal" {
                None
            } else {
                Some(exit.parse::<i32>().unwrap())
            };
            let evidence = Evidence {
                invalid: match validity {
                    "valid" => false,
                    "invalid" => true,
                    _ => panic!("invalid stream flag {row:?}"),
                },
                denied: match denial {
                    "denied" => true,
                    "no_denial" => false,
                    _ => panic!("invalid denial flag {row:?}"),
                },
                prompt_error: terminal == "prompt_error",
                stop: match terminal {
                    "absent" | "prompt_error" => None,
                    label => Some(serde_json::from_value(serde_json::json!(label)).unwrap()),
                },
                ..Evidence::default()
            };
            let (status, error) = outcome(classify_exit(code, &evidence), &evidence);
            assert_eq!(serde_json::json!(status), expected_status, "{row}");
            assert_eq!(
                serde_json::json!(error).as_str(),
                (expected_error != "-").then_some(expected_error),
                "{row}"
            );
        }
    }

    #[test]
    fn receipt_budget_counts_utf8_and_preserves_classification() {
        let mut reply = Reply {
            status: Status::Unknown,
            id: Some("exec-012345abcdef".into()),
            error: Some(ExecutionStateUnavailable),
            exit_code: Some(i32::MIN),
            report: Some("exec-012345abcdef/report.json".into()),
        };
        let bytes = reply.encode();
        assert!(bytes.len() <= 152 && bytes.ends_with(b"\n"));
        assert_eq!(
            serde_json::from_slice::<serde_json::Value>(&bytes).unwrap()["id"],
            "exec-012345abcdef"
        );

        reply.report = Some("🦀\\\"\n".repeat(384));
        reply.id = Some("x".repeat(384));
        let bytes = reply.encode();
        assert!(bytes.len() <= MAX_REPLY && bytes.ends_with(b"\n"));
        let value: serde_json::Value = serde_json::from_slice(&bytes).unwrap();
        assert_eq!(
            value,
            serde_json::json!({
                "status": "unknown", "error": "EXECUTION_STATE_UNAVAILABLE", "exit_code": i32::MIN
            })
        );
    }
}
