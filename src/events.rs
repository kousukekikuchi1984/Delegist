//! Read the acpx 0.23.0 JSON-RPC stream with a fixed per-frame allocation limit.
use serde::{Deserialize, Deserializer, de::IgnoredAny};
use serde_json::{Value, value::RawValue};
use std::io::{self, BufRead};

pub const FRAME: usize = 1024 * 1024;
const PREVIEW: usize = 1024;
const MAX_PENDING: usize = 64;

#[derive(Deserialize)]
struct Frame<'a> {
    jsonrpc: String,
    #[serde(default, deserialize_with = "present")]
    id: Option<Value>,
    #[serde(default, deserialize_with = "present")]
    method: Option<String>,
    #[serde(borrow, default, deserialize_with = "present")]
    params: Option<&'a RawValue>,
    #[serde(borrow, default, deserialize_with = "present")]
    result: Option<&'a RawValue>,
    #[serde(borrow, default, deserialize_with = "present")]
    error: Option<&'a RawValue>,
}

// A present null must still count as a field for the envelope shape check.
fn present<'de, D: Deserializer<'de>, T: Deserialize<'de>>(d: D) -> Result<Option<T>, D::Error> {
    T::deserialize(d).map(Some)
}

#[derive(Deserialize)]
#[serde(rename_all = "camelCase")]
struct Prompt {
    session_id: String,
    prompt: Vec<IgnoredAny>,
}

#[derive(Deserialize)]
#[serde(rename_all = "camelCase")]
struct Terminal {
    stop_reason: String,
}

#[derive(Deserialize)]
struct RpcError {
    #[serde(rename = "code")]
    _code: i64,
    #[serde(rename = "message")]
    _message: String,
}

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
    pending_before_prompt: Vec<Value>,
}

impl Evidence {
    fn observe(&mut self, frame: Frame<'_>) -> Option<()> {
        self.events += 1;
        if frame.jsonrpc != "2.0" {
            return None;
        }
        let id = frame.id;
        if let Some(method) = frame.method {
            if id.as_ref().is_some_and(|i| !valid_id(i))
                || frame.result.is_some()
                || frame.error.is_some()
            {
                return None;
            }
            if method == "session/prompt" {
                let id = id?;
                let prompt: Prompt = serde_json::from_str(frame.params?.get()).ok()?;
                if self.prompt.is_some()
                    || self.pending_before_prompt.contains(&id)
                    || prompt.session_id.is_empty()
                    || prompt.session_id.len() > 256
                    || prompt.prompt.is_empty()
                {
                    return None;
                }
                self.pending_before_prompt.clear();
                self.prompt = Some((id, prompt.session_id));
            } else if let Some((expected, session)) = &self.prompt {
                // acpx omits direction. Two requests with the prompt ID are ambiguous.
                if Some(expected) == id.as_ref() {
                    return None;
                }
                if method == "session/update" && self.stop.is_none() && !self.prompt_error {
                    let params: Value = serde_json::from_str(frame.params?.get()).ok()?;
                    if params.get("sessionId").and_then(Value::as_str) == Some(session)
                        && params
                            .pointer("/update/sessionUpdate")
                            .and_then(Value::as_str)
                            == Some("agent_message_chunk")
                        && params
                            .pointer("/update/content/type")
                            .and_then(Value::as_str)
                            == Some("text")
                    {
                        let text = params.pointer("/update/content/text")?.as_str()?;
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
            } else if let Some(id) = id {
                if self.pending_before_prompt.len() == MAX_PENDING
                    || self.pending_before_prompt.contains(&id)
                {
                    return None;
                }
                self.pending_before_prompt.push(id);
            }
        } else {
            let id = id?;
            if !(valid_id(&id) || id.is_null() && frame.error.is_some()) {
                return None;
            }
            if frame.result.is_some() == frame.error.is_some() {
                return None;
            }
            if self.prompt.as_ref().is_some_and(|(p, _)| *p == id) {
                if self.stop.is_some() || self.prompt_error {
                    return None;
                }
                if let Some(error) = frame.error {
                    serde_json::from_str::<RpcError>(error.get()).ok()?;
                    self.prompt_error = true;
                } else {
                    let result: Terminal = serde_json::from_str(frame.result?.get()).ok()?;
                    self.stop = Some(match result.stop_reason.as_str() {
                        "end_turn" => "end_turn",
                        "max_tokens" => "max_tokens",
                        "max_turn_requests" => "max_turn_requests",
                        "refusal" => "refusal",
                        "cancelled" => "cancelled",
                        _ => return None,
                    });
                }
            } else if let Some(index) = self.pending_before_prompt.iter().position(|p| *p == id) {
                self.pending_before_prompt.swap_remove(index);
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
    fn duplicate_terminal_fields_and_inflight_ids_are_ambiguous() {
        let duplicate_stop = SAMPLE.replace(
            r#""stopReason":"end_turn""#,
            r#""stopReason":"refusal","stopReason":"end_turn""#,
        );
        let duplicate_id = SAMPLE.replace(r#""id":2,"result""#, r#""id":3,"id":2,"result""#);
        let overlap = SAMPLE.replace(
            r#"{"jsonrpc":"2.0","id":2,"method":"session/prompt""#,
            concat!(
                r#"{"jsonrpc":"2.0","id":2,"method":"peer/request"}"#,
                "\n",
                r#"{"jsonrpc":"2.0","id":2,"method":"session/prompt""#,
            ),
        );
        for wire in [duplicate_stop, duplicate_id, overlap] {
            let evidence = parse(&wire);
            assert!(evidence.invalid && evidence.stop.is_none());
        }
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
