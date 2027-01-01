//! How much of each subscription is used, as the agents' own programs report it.
//!
//! Codex answers through its app server. Claude Code has no such command, so the CodexBar
//! that 8i.app carries asks it. Antigravity is left out: its makers do not support other
//! apps that poll its usage, and an unknown value is better than a guess. The account
//! leaves this computer only as a digest, which tells 8i which agents share one.
use crate::{node_agents::Agent, node_sessions::codex_ask};
use anyhow::{ensure, Context, Result};
use serde_json::{json, Map, Value};
use sha2::{Digest, Sha256};
use std::{
    path::PathBuf,
    process::Stdio,
    time::{Duration, SystemTime, UNIX_EPOCH},
};
use tokio::{process::Command, time::timeout};

/// A reading starts a program, so it is repeated only this often.
pub const EVERY: Duration = Duration::from_secs(1800);

/// Reads every agent that can answer. One that cannot is simply absent.
pub async fn read(agents: Vec<Agent>) -> Map<String, Value> {
    let mut found = Map::new();
    for agent in agents.iter().filter(|a| a.signed_in != Some(false)) {
        let usage = match agent.id {
            "codex" => codex(agent).await,
            "claude" => claude(agent).await,
            _ => continue,
        };
        if let Ok(usage) = usage {
            found.insert(agent.id.into(), usage);
        }
    }
    found
}

async fn codex(agent: &Agent) -> Result<Value> {
    let account = codex_ask(Some(agent), "account/read", json!({"refreshToken":false})).await?;
    let limits = codex_ask(Some(agent), "account/rateLimits/read", json!({})).await?;
    from_codex(&account["account"], &limits, now())
}
fn from_codex(account: &Value, limits: &Value, now: u64) -> Result<Value> {
    ensure!(account["type"] == "chatgpt", "not a subscription");
    let rates = &limits["rateLimits"];
    let windows = ["primary", "secondary"].map(|k| {
        let w = &rates[k];
        window("", &w["windowDurationMins"], w, w["resetsAt"].as_i64())
    });
    let workspace = limits["accountId"].as_str().unwrap_or_default();
    record(
        "chatgpt",
        &account["planType"],
        &account["email"],
        workspace,
        windows.into_iter().flatten().collect(),
        !rates["rateLimitReachedType"].is_null(),
        now,
    )
}

/// The command line of the CodexBar next to this program in 8i.app.
fn codexbar() -> Option<PathBuf> {
    let cli = std::env::current_exe()
        .ok()?
        .parent()?
        .join("CodexBar.app/Contents/Helpers/CodexBarCLI");
    cli.is_file().then_some(cli)
}
async fn claude(agent: &Agent) -> Result<Value> {
    let asked = Command::new(codexbar().context("no CodexBar")?)
        .args(["usage", "--provider", "claude", "--format", "json"])
        .arg("--json-only")
        .env("PATH", &agent.search)
        // It must never open a Keychain question for something that nobody asked to see.
        .env("CODEXBAR_DISABLE_KEYCHAIN_ACCESS", "1")
        .stdin(Stdio::null())
        .stderr(Stdio::null())
        .kill_on_drop(true)
        .output();
    let out = timeout(Duration::from_secs(60), asked).await??;
    from_codexbar(&serde_json::from_slice(&out.stdout)?, now())
}
fn from_codexbar(answer: &Value, now: u64) -> Result<Value> {
    let answer = answer.get(0).unwrap_or(answer);
    let (usage, names) = (&answer["usage"], &answer["rateWindowLabels"]);
    let windows = ["primary", "secondary"].map(|k| {
        let w = &usage[k];
        let resets = w["resetsAt"].as_str().and_then(seconds);
        window(
            names[k].as_str().unwrap_or_default(),
            &w["windowMinutes"],
            w,
            resets,
        )
    });
    record(
        "claude",
        &usage["loginMethod"],
        &usage["accountEmail"],
        usage["accountOrganization"].as_str().unwrap_or_default(),
        windows.into_iter().flatten().collect(),
        false,
        now,
    )
}

fn window(name: &str, minutes: &Value, w: &Value, resets: Option<i64>) -> Option<Value> {
    let (minutes, used) = (minutes.as_u64()?, w["usedPercent"].as_f64()?);
    let mut out = json!({"minutes":minutes,"usedPercent":used,"resetsAt":resets?});
    if !name.is_empty() {
        out["name"] = json!(label(name));
    }
    Some(out)
}
fn record(
    service: &str,
    plan: &Value,
    email: &Value,
    workspace: &str,
    windows: Vec<Value>,
    reached: bool,
    now: u64,
) -> Result<Value> {
    ensure!(!windows.is_empty(), "no usage window");
    let email = email.as_str().context("no account")?.trim().to_lowercase();
    // runtime/agent-town/owner_lease.py makes the same digest for the hosted agents.
    let pool = Sha256::digest(format!("{service}\n{email}\n{workspace}"));
    Ok(
        json!({"service":service,"plan":label(plan.as_str().unwrap_or_default()),
        "pool":hex::encode(&pool[..8]),"windows":windows,"reached":reached,"readAt":now}),
    )
}
fn label(text: &str) -> String {
    text.chars()
        .filter(|c| c.is_ascii_alphanumeric() || " ._()+-".contains(*c))
        .take(60)
        .collect()
}
fn now() -> u64 {
    let now = SystemTime::now().duration_since(UNIX_EPOCH);
    now.unwrap_or_default().as_secs()
}
/// Seconds since 1970 for a UTC time such as 2027-01-01T06:40:00Z.
fn seconds(time: &str) -> Option<i64> {
    let parts: Vec<i64> = time
        .strip_suffix('Z')?
        .split(['-', 'T', ':', '.'])
        .map(|p| p.parse().ok())
        .collect::<Option<_>>()?;
    let [y, m, d, h, min, s] = *parts.get(..6)? else {
        return None;
    };
    // Count from March, so that a leap day is the last day of its year.
    let (y, m) = if m > 2 { (y, m - 3) } else { (y - 1, m + 9) };
    let days = y * 365 + y / 4 - y / 100 + y / 400 + (m * 153 + 2) / 5 + d - 719469;
    Some(((days * 24 + h) * 60 + min) * 60 + s)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn reads_codex_and_hides_the_account() {
        let account = json!({"type":"chatgpt","email":"Neo@Example.com","planType":"business"});
        let limits = json!({"accountId":"w-1","rateLimits":{"primary":{"usedPercent":2,
            "windowDurationMins":10080,"resetsAt":1799370721},"secondary":null,"rateLimitReachedType":null}});
        let usage = from_codex(&account, &limits, 5).unwrap();
        // The same account as in tests/test_owner_lease.py.
        assert_eq!(usage["pool"], "354ac558abe2abed");
        assert_eq!(
            usage["windows"],
            json!([{"minutes":10080,"usedPercent":2.0,"resetsAt":1799370721}])
        );
        assert!(!usage.to_string().to_lowercase().contains("example"));
        assert!(from_codex(&json!({"type":"apiKey"}), &limits, 5).is_err());
        let none = json!({"rateLimits":{"primary":null,"secondary":null}});
        assert!(from_codex(&account, &none, 5).is_err());
    }

    #[test]
    fn reads_claude_through_codexbar() {
        let answer = json!([{"provider":"claude","rateWindowLabels":{"primary":"Session","secondary":"Weekly"},
            "usage":{"loginMethod":"Max","accountEmail":"a@b.c","accountOrganization":"Org",
                "primary":{"resetsAt":"2027-01-01T06:40:00Z","windowMinutes":300,"usedPercent":10},
                "secondary":{"resetsAt":"2027-01-01T13:00:00Z","windowMinutes":10080,"usedPercent":64}}}]);
        let usage = from_codexbar(&answer, 5).unwrap();
        assert_eq!(usage["plan"], "Max");
        assert_eq!(
            usage["windows"][0],
            json!({"name":"Session","minutes":300,"usedPercent":10.0,"resetsAt":1798785600})
        );
        assert_eq!(usage["windows"][1]["resetsAt"], 1798808400);
        assert!(from_codexbar(&json!([{"error":{"message":"no"}}]), 5).is_err());
    }

    #[test]
    fn knows_dates() {
        assert_eq!(seconds("1970-01-01T00:00:00Z"), Some(0));
        assert_eq!(seconds("2028-02-29T12:00:00.123Z"), Some(1835438400));
        assert_eq!(seconds("soon"), None);
    }
}
