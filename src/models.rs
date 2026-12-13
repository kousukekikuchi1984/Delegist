//! Narrow projection of ACP v1 configuration. Never copy arbitrary metadata.
use crate::Agent;
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use std::{collections::HashSet, io};

pub fn valid(s: &str) -> bool {
    !s.is_empty() && s.len() <= 256 && !s.chars().any(char::is_control)
}
fn require(ok: bool) -> io::Result<()> {
    ok.then_some(()).ok_or(io::ErrorKind::InvalidData.into())
}

#[derive(Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct Snapshot {
    #[serde(default)]
    config_options: Vec<Config>,
}
#[derive(Deserialize)]
#[serde(rename_all = "camelCase")]
struct Config {
    id: String,
    name: String,
    category: Option<String>,
    r#type: String,
    current_value: Value,
    options: Option<Vec<Item>>,
}
#[derive(Deserialize)]
struct Item {
    name: String,
    value: Option<String>,
    group: Option<String>,
    options: Option<Vec<Item>>,
}
#[derive(Serialize)]
struct Model {
    id: String,
    name: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    group: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    group_name: Option<String>,
}
pub struct Catalog {
    pub config_id: String,
    pub current: String,
    models: Vec<Model>,
}
impl Snapshot {
    pub fn catalog(self) -> io::Result<Option<Catalog>> {
        let mut ids = HashSet::new();
        let mut found = None;
        for c in self.config_options {
            require(ids.insert(c.id.clone()))?;
            if c.category.as_deref() != Some("model") {
                continue;
            }
            require(found.is_none() && valid(&c.id) && !c.name.is_empty() && c.r#type == "select")?;
            let Value::String(current) = c.current_value else {
                return Err(io::ErrorKind::InvalidData.into());
            };
            require(valid(&current))?;
            let items = c.options.ok_or(io::ErrorKind::InvalidData)?;
            let grouped = items.first().is_some_and(|i| i.group.is_some());
            let mut groups = HashSet::new();
            let mut values = HashSet::new();
            let mut models = vec![];
            for item in items {
                let (group, name, entries) = if grouped {
                    let g = item.group.ok_or(io::ErrorKind::InvalidData)?;
                    require(
                        valid(&g)
                            && groups.insert(g.clone())
                            && item.value.is_none()
                            && valid(&item.name),
                    )?;
                    (
                        Some(g),
                        Some(item.name),
                        item.options.ok_or(io::ErrorKind::InvalidData)?,
                    )
                } else {
                    (None, None, vec![item])
                };
                for entry in entries {
                    let id = entry.value.ok_or(io::ErrorKind::InvalidData)?;
                    require(
                        entry.group.is_none()
                            && entry.options.is_none()
                            && valid(&id)
                            && values.insert(id.clone()),
                    )?;
                    models.push(Model {
                        id,
                        name: entry.name,
                        group: group.clone(),
                        group_name: name.clone(),
                    });
                }
            }
            found = Some(Catalog {
                config_id: c.id,
                current,
                models,
            });
        }
        Ok(found)
    }
}
pub fn output(agent: Agent, catalog: Option<Catalog>) -> Value {
    let mut out = json!({"agent":agent,"adapter_version":agent.pinned_version(),"source":"acp_config_options","selection_supported":catalog.is_some(),"current_model":null,"models":[],"complete":false});
    if let Some(c) = catalog {
        out["current_model"] = json!(c.current);
        out["config_id"] = json!(c.config_id);
        out["total"] = json!(c.models.len());
        let mut rows = vec![];
        let mut remaining = 14000;
        for model in c.models.iter().take(64) {
            let size = serde_json::to_vec(model).unwrap().len() + 1;
            if size > remaining {
                break;
            }
            remaining -= size;
            rows.push(model);
        }
        out["complete"] = json!(rows.len() == c.models.len());
        out["models"] = json!(rows);
    }
    out
}

#[derive(Default)]
pub struct State {
    pub attempted: bool,
    effective: Option<String>,
    first_mismatch: Option<String>,

    pub session: Option<String>,
    pub requested: Option<String>,
    pub error: Option<crate::ErrorCode>,
    pub before: Option<String>,
    pub after: Option<String>,
    pub changed: bool,
    pub catalog: Option<Catalog>,
}
#[derive(Deserialize)]
#[serde(rename_all = "camelCase")]
struct Notification<'a> {
    session_id: String,
    #[serde(borrow)]
    update: &'a serde_json::value::RawValue,
}
#[derive(Deserialize)]
struct Kind {
    #[serde(rename = "sessionUpdate")]
    kind: String,
}
impl State {
    // A valid refusal does not make the JSON-RPC stream malformed.
    pub fn stopped(&self) -> bool {
        use crate::ErrorCode::*;
        matches!(
            self.error,
            Some(ModelMismatch | ModelRejected | ModelUnavailable | ModelUnsupported)
        )
    }

    pub fn check(&mut self, next: Option<Catalog>, initial: bool) -> io::Result<()> {
        use crate::ErrorCode::*;
        let Some(wanted) = &self.requested else {
            self.catalog = next;
            return Ok(());
        };
        let previous = self.error.replace(ModelInvalid);
        let Some(c) = next else {
            if initial {
                self.error = Some(ModelUnsupported)
            }
            return require(false);
        };
        if let Some(old) = &self.catalog {
            require(old.config_id == c.config_id)?
        }
        self.before = Some(c.current.clone());
        if !c.models.iter().any(|m| &m.id == wanted) {
            if initial {
                self.error = Some(ModelUnavailable)
            }
            return require(false);
        }
        if !initial && &c.current != wanted {
            self.error = Some(ModelMismatch);
            return require(false);
        }
        self.error = previous;
        self.catalog = Some(c);
        Ok(())
    }
    pub fn update(
        &mut self,
        raw: &serde_json::value::RawValue,
        agent: Agent,
        dispatched: bool,
    ) -> io::Result<()> {
        let n: Notification = serde_json::from_str(raw.get())?;
        if dispatched && self.session.as_ref() == Some(&n.session_id) {
            self.observe_assistant(agent, n.update);
        }
        let k: Kind = serde_json::from_str(n.update.get())?;
        if k.kind != "config_option_update" {
            return Ok(());
        }
        require(self.session.as_ref() == Some(&n.session_id))?;
        let next = serde_json::from_str::<Snapshot>(n.update.get())?.catalog()?;
        if dispatched {
            self.after = next.map(|c| c.current);
            self.changed |= self.after != self.before;
            Ok(())
        } else {
            self.check(next, false)
        }
    }
}

impl State {
    pub fn report(&self) -> Value {
        json!({
            "version":1,
            "requested":self.requested,
            "selected_before":self.before,
            "selected_after":self.after,
            "selection_changed":self.changed,
            "dispatch_attempted":self.attempted,
            "effective":self.effective,
            "effective_source":self.effective.as_ref().map(|_|"claude_usage_update_last_assistant"),
            "first_effective_mismatch":self.first_mismatch,
            "compliance":if self.first_mismatch.is_some() {"violation"}else{"unverified"},
            "strict_enforcement":false
        })
    }

    fn observe_assistant(&mut self, agent: Agent, raw: &serde_json::value::RawValue) {
        if !matches!(agent, Agent::Claude) || self.requested.is_none() {
            return;
        }
        #[derive(Deserialize)]
        struct UsageUpdate {
            #[serde(rename = "sessionUpdate")]
            kind: String,
            #[serde(rename = "_meta")]
            meta: Assistant,
        }
        #[derive(Deserialize)]
        struct Assistant {
            #[serde(rename = "_claude/model")]
            model: String,
        }
        let Ok(event) = serde_json::from_str::<UsageUpdate>(raw.get()) else {
            return;
        };
        if event.kind == "usage_update" && valid(&event.meta.model) {
            if self.requested.as_ref() != Some(&event.meta.model) {
                self.first_mismatch
                    .get_or_insert_with(|| event.meta.model.clone());
            }
            self.effective = Some(event.meta.model);
        }
    }
}
