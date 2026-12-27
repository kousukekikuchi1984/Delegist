//! Optional evidence from the pinned ACP v1 prompt responses.
use crate::Agent;
use serde::{Deserialize, Deserializer, Serialize, de};
use serde_json::value::RawValue;

const MAX_FIELD_BYTES: usize = 4096;
const MAX_MODEL_BYTES: usize = 96;
const MAX_MODELS: usize = 4;
// All three adapters serialize counters as JavaScript numbers.
const MAX_COUNTER: u64 = (1 << 53) - 1;

#[derive(Deserialize, Default, Serialize)]
struct Counts {
    #[serde(rename(deserialize = "inputTokens"))]
    input_tokens: Option<u64>,
    #[serde(rename(deserialize = "cachedReadTokens"))]
    cached_input_tokens: Option<u64>,
    #[serde(rename(deserialize = "cachedWriteTokens"))]
    cache_write_tokens: Option<u64>,
    #[serde(rename(deserialize = "outputTokens"))]
    output_tokens: Option<u64>,
    #[serde(rename(deserialize = "thoughtTokens"))]
    reasoning_tokens: Option<u64>,
    #[serde(rename(deserialize = "totalTokens"))]
    total_tokens: Option<u64>,
}

impl Counts {
    fn valid(&self, separate_reasoning: bool) -> bool {
        let [input, cached, write, output, reasoning, total] = [
            self.input_tokens,
            self.cached_input_tokens,
            self.cache_write_tokens,
            self.output_tokens,
            self.reasoning_tokens,
            self.total_tokens,
        ];
        if [input, cached, write, output, reasoning, total]
            .into_iter()
            .flatten()
            .any(|n| n > MAX_COUNTER)
        {
            return false;
        }
        if !separate_reasoning && output.zip(reasoning).is_some_and(|(o, r)| r > o) {
            return false;
        }
        let components = [
            input,
            cached,
            write,
            output,
            // Inclusive reasoning still bounds missing output from below.
            // Keep output absent so a larger reported total remains possible.
            if separate_reasoning || output.is_none() {
                reasoning
            } else {
                Some(0)
            },
        ];
        let Some(sum) = components
            .into_iter()
            .flatten()
            .try_fold(0_u64, u64::checked_add)
        else {
            return false;
        };
        sum <= MAX_COUNTER
            && total.is_none_or(|total| {
                sum <= total && (!components.iter().all(Option::is_some) || sum == total)
            })
    }

    fn any(&self) -> bool {
        self.input_tokens.is_some()
            || self.output_tokens.is_some()
            || self.total_tokens.is_some()
            || self.cached_input_tokens.is_some()
            || self.cache_write_tokens.is_some()
            || self.reasoning_tokens.is_some()
    }

    fn core_counts_present(&self) -> bool {
        self.input_tokens.is_some() && self.output_tokens.is_some() && self.total_tokens.is_some()
    }
}

#[derive(Serialize)]
struct CountsByModel {
    model: String,
    counts: Counts,
}

#[derive(Deserialize)]
struct ClaudeModel {
    model: String,
    token_count: ClaudeQuotaCounts,
}

#[derive(Deserialize)]
struct ClaudeQuotaCounts {
    #[serde(flatten)]
    counts: Counts,
    #[serde(rename = "cachedInputTokens")]
    cached_input_tokens: Option<u64>,
}

impl ClaudeModel {
    fn into_reading(self) -> CountsByModel {
        let mut counts = self.token_count.counts;
        counts.cached_input_tokens = self.token_count.cached_input_tokens;
        // The SDK's reasoning counter is an unconditional placeholder.
        counts.reasoning_tokens = None;
        CountsByModel {
            model: self.model,
            counts,
        }
    }
}

#[derive(Deserialize)]
struct ModelHint {
    model: String,
}

#[derive(Deserialize)]
struct RawUsage<'a> {
    #[serde(borrow)]
    usage: Option<&'a RawValue>,
    #[serde(rename = "_meta", borrow)]
    meta: Option<&'a RawValue>,
}

#[derive(Deserialize)]
struct Meta<'a> {
    #[serde(borrow)]
    quota: Option<Quota<'a>>,
}

#[derive(Deserialize)]
struct Quota<'a> {
    #[serde(borrow)]
    model_usage: Option<&'a RawValue>,
}

fn bounded_list<'de, T, D>(decoder: D) -> Result<Vec<T>, D::Error>
where
    T: Deserialize<'de>,
    D: Deserializer<'de>,
{
    struct Bounded<T>(std::marker::PhantomData<T>);
    impl<'de, T: Deserialize<'de>> de::Visitor<'de> for Bounded<T> {
        type Value = Vec<T>;

        fn expecting(&self, out: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
            write!(out, "at most {MAX_MODELS} model entries")
        }

        fn visit_seq<A: de::SeqAccess<'de>>(self, mut input: A) -> Result<Self::Value, A::Error> {
            let mut models = Vec::with_capacity(MAX_MODELS);
            while models.len() < MAX_MODELS {
                match input.next_element()? {
                    Some(model) => models.push(model),
                    None => return Ok(models),
                }
            }
            if input.next_element::<de::IgnoredAny>()?.is_some() {
                return Err(de::Error::invalid_length(MAX_MODELS + 1, &self));
            }
            Ok(models)
        }
    }
    decoder.deserialize_seq(Bounded(std::marker::PhantomData))
}

#[derive(Deserialize)]
#[serde(transparent)]
struct ModelList<T>(#[serde(deserialize_with = "bounded_list")] Vec<T>)
where
    T: de::DeserializeOwned;

fn safe_model(model: &str) -> bool {
    !model.is_empty()
        && model.len() <= MAX_MODEL_BYTES
        && model
            .bytes()
            .all(|c| c.is_ascii_alphanumeric() || b"._-:/+@[]".contains(&c))
}

fn bounded_decode<T: de::DeserializeOwned>(raw: &RawValue) -> Option<T> {
    (raw.get().len() <= MAX_FIELD_BYTES)
        .then(|| serde_json::from_str(raw.get()).ok())
        .flatten()
}

#[derive(Default)]
pub struct Observation {
    counts: Option<Counts>,
    codex_model_hint: Option<String>,
    claude_models: Vec<CountsByModel>,
    invalid: bool,
}

impl Observation {
    pub fn from_response(agent: Agent, raw: &RawValue) -> Self {
        let Ok(raw) = serde_json::from_str::<RawUsage<'_>>(raw.get()) else {
            return Self {
                invalid: true,
                ..Self::default()
            };
        };
        let mut result = Self::default();
        if let Some(raw) = raw.usage {
            let counts: Option<Counts> = bounded_decode(raw);
            if let Some(mut counts) = counts {
                // Claude Code includes thinking in output and never breaks it out.
                if matches!(agent, Agent::Claude) {
                    counts.reasoning_tokens = None;
                }
                if counts.valid(matches!(agent, Agent::OpenCode)) {
                    // Claude's initialized accumulator yields an all-zero result
                    // even when no SDK usage arrived.
                    let empty_claude =
                        matches!(agent, Agent::Claude) && counts.total_tokens == Some(0);
                    result.counts = (counts.any() && !empty_claude).then_some(counts);
                } else {
                    result.invalid = true;
                }
            } else {
                result.invalid = true;
            }
        }
        if let Some(meta) = raw.meta.filter(|_| !matches!(agent, Agent::OpenCode)) {
            match serde_json::from_str::<Meta<'_>>(meta.get()) {
                Ok(meta) => {
                    if let Some(models) = meta.quota.and_then(|quota| quota.model_usage) {
                        result.observe_models(agent, models);
                    }
                }
                Err(_) => result.invalid = true,
            }
        }
        result
    }

    fn observe_models(&mut self, agent: Agent, raw: &RawValue) {
        match agent {
            Agent::Codex => match bounded_decode::<ModelList<ModelHint>>(raw) {
                Some(ModelList(models)) if models.is_empty() => {}
                Some(ModelList(mut models))
                    if models.len() == 1 && safe_model(&models[0].model) =>
                {
                    // Upstream labels the aggregate with the session's current model.
                    // The label is useful context, but carries no per-model attribution.
                    self.codex_model_hint = models.pop().map(|hint| hint.model);
                }
                _ => self.invalid = true,
            },
            Agent::Claude => match bounded_decode::<ModelList<ClaudeModel>>(raw) {
                Some(ModelList(models)) => {
                    let models: Vec<_> =
                        models.into_iter().map(ClaudeModel::into_reading).collect();
                    if models.iter().enumerate().all(|(index, row)| {
                        safe_model(&row.model)
                            && row.counts.valid(false)
                            && row.counts.total_tokens.is_some_and(|total| total > 0)
                            && !models[..index].iter().any(|other| other.model == row.model)
                    }) {
                        self.claude_models = models;
                    } else {
                        self.invalid = true;
                    }
                }
                None => self.invalid = true,
            },
            Agent::OpenCode => {}
        }
    }

    pub fn observation_report(&self, agent: Agent, completed: bool) -> serde_json::Value {
        use serde_json::json;
        let (scope, output) = match agent {
            Agent::Codex => ("root_thread_turn", "includes_reasoning"),
            Agent::Claude => ("main_agent_turn", "includes_reasoning"),
            Agent::OpenCode => ("last_assistant_message", "excludes_reasoning"),
        };
        let evidence_present = self.counts.is_some()
            || self.codex_model_hint.is_some()
            || !self.claude_models.is_empty();
        let completeness = if !evidence_present {
            "unavailable"
        } else if !completed
            || self.invalid
            || !self
                .counts
                .as_ref()
                .is_some_and(Counts::core_counts_present)
            || matches!(agent, Agent::OpenCode)
        {
            "partial"
        } else {
            "reported"
        };
        json!({
            "version": 1,
            "adapter": agent.launcher(),
            "adapter_version": agent.pinned_version(),
            "requested_model": null,
            "provider": null,
            "completeness": completeness,
            "invalid_metadata": self.invalid,
            "model_hint": self.codex_model_hint.as_ref().map(|model| json!({
                "model": model, "source": "codex_acp_current_model"
            })),
            "prompt_usage": self.counts.as_ref().map(|counts| json!({
                "source": "acp_prompt_response_usage",
                "scope": scope,
                "input": "excludes_cache",
                "output": output,
                "counts": counts
            })),
            "model_usage": (!self.claude_models.is_empty()).then(|| json!({
                "source": "claude_acp_quota_model_usage",
                "scope": "turn_including_subagents_and_internal_calls",
                "input": "excludes_cache",
                "output": "includes_reasoning",
                "models": self.claude_models
            })),
        })
    }
}
