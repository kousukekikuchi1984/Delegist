//! One foreground turn over ACP v1 stdio.
use crate::{
    Agent,
    events::{Evidence, FRAME, Frame, Init, RpcError, Session, Terminal},
};
use rustix::{
    event::{PollFd, PollFlags, Timespec, poll},
    fs::{OFlags, fcntl_getfl, fcntl_setfl},
    io::Errno,
};
use serde::de::DeserializeOwned;
use serde_json::{Value, json};
use std::{
    io::{self, BufRead, BufReader, Write},
    os::fd::AsFd,
    path::Path,
    process::{Child, ChildStdin, ChildStdout},
    thread,
    time::{Duration, Instant},
};

const SETUP: Duration = Duration::from_secs(15);
const WRITE: Duration = Duration::from_secs(3);
const SHUTDOWN: Duration = Duration::from_secs(3);

pub fn turn(
    mut child: Child,
    cwd: &Path,
    prompt: Option<&str>,
    agent: Agent,
    model: Option<String>,
) -> (Option<i32>, Evidence) {
    let mut evidence = Evidence::default();
    evidence.model.requested = model;
    let exchange = (|| {
        let mut input = child.stdin.take().expect("ACP stdin is piped");
        let stdout = child.stdout.take().expect("ACP stdout is piped");
        nonblocking(&input)?;
        nonblocking(&stdout)?;
        let mut output = BufReader::new(stdout);
        let mut line = Vec::new();
        let mut peer = Peer {
            agent,
            input: &mut input,
            output: &mut output,
            line: &mut line,
            evidence: &mut evidence,
        };
        if let Err(error) = peer.prompt(cwd, prompt)
            && !peer.evidence.model.stopped()
        {
            return Err(error);
        }

        // EOF tells stdio adapters to shut down. Drain their remaining output
        // and reject contradictory responses before classifying a completion.
        drop(input);
        let deadline = Instant::now() + SHUTDOWN;
        while read_frame(&mut output, &mut line, &mut evidence, Some(deadline))? {
            let frame = Frame::parse(&line).ok_or_else(invalid)?;
            if frame.method.as_deref() == Some("session/update")
                && evidence.model.session.is_some()
                && !evidence.model.stopped()
            {
                let result = evidence.model.update(
                    frame.params.ok_or_else(invalid)?,
                    agent,
                    prompt.is_some(),
                );
                if prompt.is_none() {
                    result?
                }
            }
            if frame.method.is_none() || frame.id.is_some() {
                return Err(invalid());
            }
        }
        wait_for_exit(&mut child, deadline)
    })();
    match exchange {
        Ok(code) => (code, evidence),
        Err(_) => {
            evidence.invalid = true;
            let _ = child.kill();
            let code = child.wait().ok().and_then(|status| status.code());
            (code, evidence)
        }
    }
}

struct Peer<'a> {
    agent: Agent,
    input: &'a mut ChildStdin,
    output: &'a mut BufReader<ChildStdout>,
    line: &'a mut Vec<u8>,
    evidence: &'a mut Evidence,
}

impl Peer<'_> {
    fn prompt(&mut self, cwd: &Path, prompt: Option<&str>) -> io::Result<()> {
        let init: Init = self
            .request(
                0,
                "initialize",
                json!({
                    "protocolVersion": 1,
                    "clientCapabilities": {
                        "fs": {"readTextFile": false, "writeTextFile": false},
                        "terminal": false
                    },
                    "clientInfo": {"name": "delegist", "version": env!("CARGO_PKG_VERSION")}
                }),
                None,
            )?
            .ok_or_else(invalid)?;
        if init.protocol_version != 1 {
            return Err(invalid());
        }

        let raw: Box<serde_json::value::RawValue> = self
            .request(
                1,
                "session/new",
                json!({"cwd": cwd, "mcpServers": []}),
                None,
            )?
            .ok_or_else(invalid)?;
        let session: Session = decode(&raw)?;
        if session.session_id.is_empty() || session.session_id.len() > 256 {
            return Err(invalid());
        }

        if prompt.is_none() || self.evidence.model.requested.is_some() {
            self.evidence.model.session = Some(session.session_id.clone());
            if self.evidence.model.requested.is_some() {
                self.evidence.model.error = Some(crate::ErrorCode::ModelInvalid);
            }
            self.evidence
                .model
                .check(decode::<crate::models::Snapshot>(&raw)?.catalog()?, true)?;
        }
        let Some(prompt) = prompt else { return Ok(()) };
        if let Some(wanted) = self.evidence.model.requested.clone() {
            self.select(&session.session_id, &wanted)?;
            self.evidence.model.error = None;
        }
        self.evidence.model.attempted = true;
        let result: Option<Terminal> = self.request(
            2,
            "session/prompt",
            json!({
                "sessionId": session.session_id,
                "prompt": [{"type": "text", "text": prompt}]
            }),
            Some(&session.session_id),
        )?;
        self.evidence.stop = result.map(|terminal| terminal.stop_reason);
        Ok(())
    }

    fn select(&mut self, session: &str, wanted: &str) -> io::Result<()> {
        use crate::ErrorCode::*;
        let c = self.evidence.model.catalog.as_ref().ok_or_else(invalid)?;
        if c.current != wanted {
            let params = json!({"sessionId":session,"configId":c.config_id,"value":wanted});
            self.evidence.model.error = Some(ModelStateUnavailable);
            let reply: Option<Box<serde_json::value::RawValue>> =
                self.request(3, "session/set_config_option", params, None)?;
            let Some(raw) = reply else {
                if !self.evidence.model.stopped() {
                    self.evidence.model.error = Some(ModelRejected);
                }
                return Err(invalid());
            };
            self.evidence.model.error = Some(ModelInvalid);
            self.evidence
                .model
                .check(decode::<crate::models::Snapshot>(&raw)?.catalog()?, false)?;
        }
        // Consume queued notifications, including those sharing the reply's read.
        // An incomplete frame cannot be ignored at this boundary.
        let deadline = Instant::now() + SETUP;
        self.evidence.model.error = Some(ModelStateUnavailable);
        loop {
            match self.output.fill_buf() {
                Err(e) if e.kind() == io::ErrorKind::WouldBlock => return Ok(()),
                Err(e) => return Err(e),
                Ok([]) => return Err(invalid()),
                Ok(_) => {}
            }
            if !read_frame(self.output, self.line, self.evidence, Some(deadline))? {
                return Err(invalid());
            }
            let frame = Frame::parse(self.line).ok_or_else(invalid)?;
            if frame.method.is_none() || frame.id.is_some() {
                return Err(invalid());
            }
            if frame.method.as_deref() == Some("session/update") {
                self.evidence
                    .model
                    .update(frame.params.ok_or_else(invalid)?, self.agent, false)?;
                self.evidence.model.error = Some(ModelStateUnavailable);
            }
        }
    }

    fn request<T: DeserializeOwned>(
        &mut self,
        id: u64,
        method: &str,
        params: Value,
        session: Option<&str>,
    ) -> io::Result<Option<T>> {
        send(
            self.input,
            json!({"jsonrpc":"2.0", "id":id, "method":method, "params":params}),
        )?;
        let mut deadline = session.is_none().then(|| Instant::now() + SETUP);
        while read_frame(self.output, self.line, self.evidence, deadline)? {
            let frame = Frame::parse(self.line).ok_or_else(invalid)?;
            match (frame.method.as_deref(), frame.id) {
                (Some("session/request_permission"), Some(request_id)) => {
                    let params: Session = decode(frame.params.ok_or_else(invalid)?)?;
                    if Some(params.session_id.as_str()) != session {
                        return Err(invalid());
                    }
                    send(
                        self.input,
                        json!({
                            "jsonrpc": "2.0", "id": request_id,
                            "result": {"outcome": {"outcome": "cancelled"}}
                        }),
                    )?;
                    if !self.evidence.denied {
                        self.evidence.denied = true;
                        send(
                            self.input,
                            json!({
                                "jsonrpc": "2.0", "method": "session/cancel",
                                "params": {"sessionId": params.session_id}
                            }),
                        )?;
                        deadline = Some(Instant::now() + SHUTDOWN);
                    }
                }
                (Some(_), Some(request_id)) => {
                    send(
                        self.input,
                        json!({
                            "jsonrpc": "2.0", "id": request_id,
                            "error": {"code": -32601, "message": "Method not available"}
                        }),
                    )?;
                }
                (Some("session/update"), None) => {
                    if self.evidence.model.requested.is_some() && method != "initialize" {
                        let result = self.evidence.model.update(
                            frame.params.ok_or_else(invalid)?,
                            self.agent,
                            session.is_some(),
                        );
                        if session.is_none() {
                            result?;
                        }
                    }
                    if let Some(session) = session {
                        self.evidence
                            .observe_update(frame.params.ok_or_else(invalid)?, session)
                            .ok_or_else(invalid)?;
                    }
                }
                (Some(_), None) => {}
                (None, Some(reply_id)) if reply_id.as_u64() == Some(id) => {
                    if frame.error.is_some() {
                        let error: RpcError = decode(frame.error.ok_or_else(invalid)?)?;
                        if method == "session/set_config_option" && error.code == -32601 {
                            self.evidence.model.error = Some(crate::ErrorCode::ModelUnsupported);
                        }
                        self.evidence.prompt_error = session.is_some();
                        return Ok(None);
                    }
                    let raw = frame.result.ok_or_else(invalid)?;
                    let response = decode(raw)?;
                    if method == "session/prompt" {
                        self.evidence.usage =
                            crate::usage::Observation::from_response(self.agent, raw);
                    }
                    return Ok(Some(response));
                }
                (None, _) => return Err(invalid()),
            }
        }
        Err(invalid())
    }
}

fn decode<T: DeserializeOwned>(raw: &serde_json::value::RawValue) -> io::Result<T> {
    serde_json::from_str(raw.get()).map_err(|_| invalid())
}

fn nonblocking(fd: &impl AsFd) -> io::Result<()> {
    Ok(fcntl_setfl(fd, fcntl_getfl(fd)? | OFlags::NONBLOCK)?)
}

fn send(input: &mut ChildStdin, message: Value) -> io::Result<()> {
    let mut bytes = serde_json::to_vec(&message)?;
    bytes.push(b'\n');
    let deadline = Instant::now() + WRITE;
    let mut pending = bytes.as_slice();
    while !pending.is_empty() {
        remaining(Some(deadline))?;
        match input.write(pending) {
            Ok(0) => return Err(io::ErrorKind::WriteZero.into()),
            Ok(n) => pending = &pending[n..],
            Err(e) if e.kind() == io::ErrorKind::Interrupted => {}
            Err(e) if e.kind() == io::ErrorKind::WouldBlock => {
                ready(input, PollFlags::OUT, Some(deadline))?;
            }
            Err(e) => return Err(e),
        }
    }
    Ok(())
}

fn read_frame(
    reader: &mut BufReader<ChildStdout>,
    line: &mut Vec<u8>,
    evidence: &mut Evidence,
    deadline: Option<Instant>,
) -> io::Result<bool> {
    line.clear();
    loop {
        remaining(deadline)?;
        let available = match reader.fill_buf() {
            Ok(bytes) => bytes,
            Err(e) if e.kind() == io::ErrorKind::Interrupted => continue,
            Err(e) if e.kind() == io::ErrorKind::WouldBlock => {
                ready(reader.get_ref(), PollFlags::IN, deadline)?;
                continue;
            }
            Err(e) => return Err(e),
        };
        if available.is_empty() {
            return if line.is_empty() {
                Ok(false)
            } else {
                Err(invalid())
            };
        }
        let newline = available.iter().position(|&b| b == b'\n');
        let size = newline.unwrap_or(available.len());
        let consumed = size + usize::from(newline.is_some());
        evidence.bytes = evidence.bytes.saturating_add(consumed as u64);
        if line.len() + size > FRAME {
            return Err(invalid());
        }
        line.extend_from_slice(&available[..size]);
        reader.consume(consumed);
        if newline.is_some() {
            evidence.events = evidence.events.saturating_add(1);
            return Ok(true);
        }
    }
}

fn invalid() -> io::Error {
    io::ErrorKind::InvalidData.into()
}

fn remaining(deadline: Option<Instant>) -> io::Result<Option<Duration>> {
    deadline
        .map(|when| {
            when.checked_duration_since(Instant::now())
                .filter(|left| !left.is_zero())
                .ok_or_else(|| io::ErrorKind::TimedOut.into())
        })
        .transpose()
}

fn ready(fd: &impl AsFd, flags: PollFlags, deadline: Option<Instant>) -> io::Result<()> {
    loop {
        let timeout = remaining(deadline)?
            .map(Timespec::try_from)
            .transpose()
            .map_err(|_| invalid())?;
        match poll(&mut [PollFd::new(fd, flags)], timeout.as_ref()) {
            Ok(0) | Err(Errno::INTR) => continue,
            Ok(_) => return Ok(()),
            Err(e) => return Err(e.into()),
        }
    }
}

fn wait_for_exit(child: &mut Child, deadline: Instant) -> io::Result<Option<i32>> {
    loop {
        if let Some(status) = child.try_wait()? {
            return Ok(status.code());
        }
        let left = remaining(Some(deadline))?.expect("shutdown has a deadline");
        thread::sleep(left.min(Duration::from_millis(5)));
    }
}
