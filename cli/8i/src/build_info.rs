//! Immutable metadata of this executable, never the reporter's checkout HEAD.
use serde_json::{json, Value};
pub fn build_info() -> Value {
    json!({"version":env!("CARGO_PKG_VERSION"),"sourceRevision":env!("EIGHTI_BUILD_SOURCE"),"dirty":env!("EIGHTI_BUILD_DIRTY")=="true"})
}
