//! JSON-RPC envelope validation and bounded report evidence.
use serde::{Deserialize, Deserializer};
use serde_json::{Value, value::RawValue};

pub const FRAME: usize = 1024 * 1024;
const PREVIEW: usize = 1024;

#[derive(Deserialize)]
pub struct Frame<'a> {
    jsonrpc: String,
    #[serde(default, deserialize_with = "present")]
    pub id: Option<Value>,
    #[serde(default, deserialize_with = "present")]
    pub method: Option<String>,
    #[serde(borrow, default, deserialize_with = "present")]
    pub params: Option<&'a RawValue>,
    #[serde(borrow, default, deserialize_with = "present")]
    pub result: Option<&'a RawValue>,
    #[serde(borrow, default, deserialize_with = "present")]
    pub error: Option<&'a RawValue>,
}

// Distinguish omitted fields from explicit null values.
fn present<'de, D: Deserializer<'de>, T: Deserialize<'de>>(d: D) -> Result<Option<T>, D::Error> {
    T::deserialize(d).map(Some)
}

impl Frame<'_> {
    pub fn parse(bytes: &[u8]) -> Option<Frame<'_>> {
        let frame: Frame<'_> = serde_json::from_slice(bytes).ok()?;
        if frame.jsonrpc != "2.0" {
            return None;
        }
        let valid_id =
            |id: &Value| id.is_i64() || id.is_u64() || id.as_str().is_some_and(|s| s.len() <= 128);
        let valid = if frame.method.is_some() {
            frame.id.as_ref().is_none_or(valid_id)
                && frame.result.is_none()
                && frame.error.is_none()
                && frame.params.is_none_or(|p| p.get().starts_with(['{', '[']))
        } else {
            frame.id.as_ref().is_some_and(valid_id)
                && frame.params.is_none()
                && (frame.result.is_some() != frame.error.is_some())
        };
        valid.then_some(frame)
    }
}

#[derive(Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct Init {
    pub protocol_version: u16,
}

#[derive(Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct Session {
    pub session_id: String,
}

#[derive(Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Stop {
    EndTurn,
    MaxTokens,
    MaxTurnRequests,
    Refusal,
    Cancelled,
}

impl Stop {
    pub fn label(&self) -> &'static str {
        match self {
            Self::EndTurn => "end_turn",
            Self::MaxTokens => "max_tokens",
            Self::MaxTurnRequests => "max_turn_requests",
            Self::Refusal => "refusal",
            Self::Cancelled => "cancelled",
        }
    }
}

#[derive(Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct Terminal {
    pub stop_reason: Stop,
}

#[derive(Deserialize)]
pub struct RpcError {
    #[serde(rename = "code")]
    _code: i64,
    #[serde(rename = "message")]
    _message: String,
}

#[derive(Deserialize)]
#[serde(rename_all = "camelCase")]
struct Update<'a> {
    session_id: String,
    #[serde(borrow)]
    update: &'a RawValue,
}

#[derive(Deserialize)]
#[serde(tag = "sessionUpdate", rename_all = "snake_case")]
enum UpdateKind {
    AgentMessageChunk {
        content: Content,
    },
    #[serde(other)]
    Other,
}

#[derive(Deserialize)]
#[serde(tag = "type", rename_all = "snake_case")]
enum Content {
    Text {
        text: String,
    },
    #[serde(other)]
    Other,
}

#[derive(Default)]
pub struct Evidence {
    pub catalog: Option<crate::models::Catalog>,
    pub bytes: u64,
    pub events: u64,
    pub invalid: bool,
    pub stop: Option<Stop>,
    pub prompt_error: bool,
    pub denied: bool,
    pub preview: String,
    pub truncated: bool,
    pub usage: crate::usage::Observation,
}

impl Evidence {
    pub fn observe_update(&mut self, params: &RawValue, session: &str) -> Option<()> {
        let update: Update<'_> = serde_json::from_str(params.get()).ok()?;
        if update.session_id != session || self.truncated {
            return Some(());
        }
        let kind = serde_json::from_str(update.update.get()).ok()?;
        if let UpdateKind::AgentMessageChunk {
            content: Content::Text { text },
        } = kind
        {
            let mut n = (PREVIEW - self.preview.len()).min(text.len());
            while !text.is_char_boundary(n) {
                n -= 1;
            }
            self.preview.push_str(&text[..n]);
            self.truncated = n < text.len();
        }
        Some(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn preview_is_utf8_bounded_and_scoped_to_assistant_text_in_the_active_session() {
        let mut evidence = Evidence::default();
        let mut observe = |session_id, kind, text: String| {
            let params = serde_json::value::to_raw_value(&json!({
                "sessionId": session_id,
                "update": {"sessionUpdate": kind, "content": {"type": "text", "text": text}}
            }))
            .unwrap();
            evidence.observe_update(&params, "fixture").unwrap();
        };
        observe("other", "agent_message_chunk", "other session".into());
        observe("fixture", "agent_thought_chunk", "private thought".into());
        observe("fixture", "agent_message_chunk", "終".repeat(1000));
        observe("fixture", "agent_message_chunk", "x".into());
        assert_eq!(evidence.preview, "終".repeat(341));
        assert!(evidence.truncated);
    }
}
