pub mod ai_run;
pub mod build_info;
pub mod client;
pub mod delivery;
pub mod installer;
pub mod kube;
pub mod mailbox;
use serde_json::Value;
use sha2::{Digest, Sha256};
pub fn commitment(v: &Value) -> String {
    format!(
        "sha256:{}",
        hex::encode(Sha256::digest(
            serde_json::to_vec(v).expect("JSON serializable")
        ))
    )
}
