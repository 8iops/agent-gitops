pub mod ai_run;
pub mod build_info;
pub mod client;
pub mod delivery;
pub mod installer;
pub mod kube;
pub mod mailbox;
#[cfg(unix)]
pub mod node;
#[cfg(unix)]
pub mod node_agents;
#[cfg(unix)]
pub mod node_cloud;
pub mod node_sessions;
pub mod node_swarm;
#[cfg(unix)]
pub mod node_usage;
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
