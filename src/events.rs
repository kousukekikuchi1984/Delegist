//! Read the acpx 0.23.0 JSON-RPC stream with a fixed per-frame allocation limit.
use serde_json::Value;
use std::io::{self, BufRead};

pub const FRAME: usize = 1024 * 1024;
const PREVIEW: usize = 1024;

#[derive(Default)]
pub struct Evidence {
    pub bytes: u64,
    pub events: u64,
    pub invalid: bool,
    pub stop: Option<&'static str>,
    pub prompt_error: bool,
    pub preview: String,
    pub truncated: bool,
    prompt: Option<(Value, String)>,
}

impl Evidence {
    fn observe(&mut self, m: Value) -> Option<()> {
        self.events += 1;
        if m.get("jsonrpc")? != "2.0" {
            return None;
        }
        let id = m.get("id");
        if let Some(method) = m.get("method") {
            let method = method.as_str()?;
            if id.is_some_and(|i| !valid_id(i))
                || m.get("result").is_some()
                || m.get("error").is_some()
            {
                return None;
            }
            if method == "session/prompt" {
                let id = id?;
                let session = m.pointer("/params/sessionId")?.as_str()?;
                if self.prompt.is_some()
                    || session.is_empty()
                    || session.len() > 256
                    || m.pointer("/params/prompt")?.as_array()?.is_empty()
                {
                    return None;
                }
                self.prompt = Some((id.clone(), session.to_owned()));
            } else if let Some((expected, session)) = &self.prompt {
                // The NDJSON transport omits direction. An overlapping peer ID is ambiguous.
                if Some(expected) == id {
                    return None;
                }
                if method == "session/update"
                    && self.stop.is_none()
                    && !self.prompt_error
                    && m.pointer("/params/sessionId").and_then(Value::as_str) == Some(session)
                    && m.pointer("/params/update/sessionUpdate")
                        .and_then(Value::as_str)
                        == Some("agent_message_chunk")
                    && m.pointer("/params/update/content/type")
                        .and_then(Value::as_str)
                        == Some("text")
                {
                    let text = m.pointer("/params/update/content/text")?.as_str()?;
                    if !self.truncated {
                        let mut n = (PREVIEW - self.preview.len()).min(text.len());
                        while !text.is_char_boundary(n) {
                            n -= 1
                        }
                        self.preview.push_str(&text[..n]);
                        self.truncated = n < text.len();
                    }
                }
            }
        } else {
            let id = id?;
            let result = m.get("result");
            let error = m.get("error");
            if result.is_some() == error.is_some() {
                return None;
            }
            if self.prompt.as_ref().is_some_and(|(p, _)| p == id) {
                if self.stop.is_some() || self.prompt_error {
                    return None;
                }
                if let Some(error) = error {
                    error.get("code")?.as_i64()?;
                    error.get("message")?.as_str()?;
                    self.prompt_error = true;
                } else {
                    self.stop = Some(match result?.get("stopReason")?.as_str()? {
                        "end_turn" => "end_turn",
                        "max_tokens" => "max_tokens",
                        "max_turn_requests" => "max_turn_requests",
                        "refusal" => "refusal",
                        "cancelled" => "cancelled",
                        _ => return None,
                    });
                }
            }
        }
        Some(())
    }
}

fn valid_id(id: &Value) -> bool {
    id.is_i64() || id.is_u64() || id.as_str().is_some_and(|s| s.len() <= 128)
}

pub fn consume(mut input: impl BufRead) -> io::Result<Evidence> {
    let mut e = Evidence::default();
    let mut line = Vec::new();
    loop {
        let buf = input.fill_buf()?;
        if buf.is_empty() {
            break;
        }
        let end = buf.iter().position(|b| *b == b'\n');
        let take = end.unwrap_or(buf.len());
        let used = take + usize::from(end.is_some());
        e.bytes = e.bytes.saturating_add(used as u64);
        if !e.invalid {
            if line.len() + take > FRAME {
                e.invalid = true
            } else {
                line.extend_from_slice(&buf[..take]);
                if end.is_some() {
                    if serde_json::from_slice(&line)
                        .ok()
                        .and_then(|v| e.observe(v))
                        .is_none()
                    {
                        e.invalid = true
                    }
                    line.clear();
                }
            }
        }
        input.consume(used);
    }
    if !line.is_empty() {
        e.invalid = true
    }
    Ok(e)
}
impl Evidence {
    pub fn invalid_stream() -> Self {
        Self {
            invalid: true,
            ..Self::default()
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::{BufReader, Cursor};
    const SAMPLE: &str = include_str!("../tests/fixtures/acpx-0.23.0.ndjson");
    fn parse(s: &str) -> Evidence {
        consume(BufReader::with_capacity(11, Cursor::new(s))).unwrap()
    }
    #[test]
    fn released_contract() {
        let e = parse(SAMPLE);
        assert!(!e.invalid);
        assert_eq!(e.events, 7);
        assert_eq!(e.preview, "Found one match.");
        assert_eq!(e.stop, Some("end_turn"));
    }
    #[test]
    fn ambiguity_never_completes() {
        for s in [
            SAMPLE.trim_end().into(),
            format!("{SAMPLE}garbage\n"),
            SAMPLE.replace(
                "\"id\":2,\"result\"",
                "\"id\":2,\"method\":\"peer/request\"}\n{\"jsonrpc\":\"2.0\",\"id\":2,\"result\"",
            ),
            SAMPLE.repeat(2),
            SAMPLE.replace("end_turn", "unrecognized"),
        ] {
            assert!(parse(&s).invalid);
        }
        assert!(
            parse(&SAMPLE.replace("\"id\":2,\"result\"", "\"id\":3,\"result\""))
                .stop
                .is_none()
        );
    }
    #[test]
    fn oversized_frame_is_drained() {
        let input = format!("{}\n{SAMPLE}", "x".repeat(FRAME * 4));
        let e = consume(BufReader::new(input.as_bytes())).unwrap();
        assert!(e.invalid);
        assert_eq!(e.bytes, input.len() as u64);
    }
    #[test]
    fn preview_is_bounded_utf8_and_scoped() {
        let e = parse(&SAMPLE.replace("Found one match.", &"終".repeat(1000)));
        assert!(!e.invalid && e.truncated);
        assert_eq!(e.preview.len(), 1023);
        assert!(
            parse(&SAMPLE.replace("agent_message_chunk", "agent_thought_chunk"))
                .preview
                .is_empty()
        );
        assert!(
            parse(&SAMPLE.replace(
                "\"sessionId\":\"fixture\",\"update\"",
                "\"sessionId\":\"other\",\"update\""
            ))
            .preview
            .is_empty()
        );
    }
}
