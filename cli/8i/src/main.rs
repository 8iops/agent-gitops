use anyhow::{ensure, Context, Result};
use eighti::{
    commitment,
    installer::{Installer, Target},
    kube::Kube,
};
use serde_json::Value;
use std::{collections::BTreeMap, path::PathBuf};
fn read(path: &str) -> Result<Value> {
    Ok(serde_json::from_slice(
        &std::fs::read(path).context("read local input")?,
    )?)
}
#[tokio::main]
async fn main() -> Result<()> {
    let mut args = std::env::args().skip(1);
    let action=args.next().context("usage: eighti plan|install|reconcile|status|revoke --kubeconfig PATH --context NAME --identity FILE --package FILE --runtime-lock FILE [--action install|reconcile|revoke] [--expect-plan SHA --approve]")?;
    #[cfg(unix)]
    if action == "node" {
        return eighti::node::cli(args.collect()).await;
    }
    let mut flags = BTreeMap::new();
    while let Some(key) = args.next() {
        ensure!(key.starts_with("--"), "named options required");
        let value = if key == "--approve" || key == "--list" {
            "true".to_string()
        } else {
            args.next().context("option value absent")?
        };
        ensure!(flags.insert(key, value).is_none(), "duplicate option");
    }
    let required = |key: &str| -> Result<&str> {
        flags
            .get(key)
            .map(String::as_str)
            .context("required option absent")
    };
    if action == "ai-run" {
        ensure!(
            flags
                .keys()
                .all(|k| ["--profile", "--prompt-file"].contains(&k.as_str())),
            "unknown AI option"
        );
        let profile = eighti::ai_run::AiRun::from_file(&PathBuf::from(required("--profile")?))?;
        let prompt =
            eighti::ai_run::AiRun::read_prompt(&PathBuf::from(required("--prompt-file")?))?;
        let result = profile.run(&prompt).await?;
        println!("{}", serde_json::to_string_pretty(&result)?);
        return Ok(());
    }
    if action == "delivery" {
        let result = eighti::delivery::cli(&flags).await?;
        println!("{}", serde_json::to_string_pretty(&result)?);
        ensure!(
            flags.get("--action").is_none_or(|a| a != "wait")
                || result["state"] != "WorkflowFailed",
            "workflow failed; application and business results remain unverified"
        );
        return Ok(());
    }
    if action == "agent-mailbox" {
        ensure!(
            flags
                .keys()
                .all(|k| ["--stalwart", "--idp", "--input", "--approve"].contains(&k.as_str())),
            "unknown mailbox option"
        );
        ensure!(
            flags.contains_key("--approve"),
            "explicit --approve required"
        );
        let receipt = eighti::mailbox::provision(
            required("--stalwart")?.as_ref(),
            required("--idp")?.as_ref(),
            read(required("--input")?)?,
        )
        .await?;
        println!("{}", serde_json::to_string_pretty(&receipt)?);
        return Ok(());
    }
    if action == "api" {
        let service = required("--service")?;
        if flags.contains_key("--list") {
            println!(
                "{}",
                serde_json::to_string_pretty(&eighti::client::ProductClient::operations(service)?)?
            );
            return Ok(());
        }
        let client = eighti::client::ProductClient::from_file(
            &PathBuf::from(required("--connection")?),
            service,
        )?;
        let input = if let Some(path) = flags.get("--input") {
            read(path)?
        } else {
            serde_json::json!({})
        };
        let result = client
            .call(
                required("--operation")?,
                &input,
                flags.contains_key("--approve"),
            )
            .await?;
        println!("{}", serde_json::to_string_pretty(&result)?);
        return Ok(());
    }
    let api = Kube::load(
        &PathBuf::from(required("--kubeconfig")?),
        required("--context")?,
    )?;
    let target: Target = serde_json::from_value(read(required("--identity")?)?)?;
    let package = if action == "status" {
        Value::Null
    } else {
        read(required("--package")?)?
    };
    let lock = if action == "status" {
        Value::Null
    } else {
        read(required("--runtime-lock")?)?
    };
    let mut installer = Installer::new(api, target, package, lock)?;
    let output = match action.as_str() {
        "status" => installer.status().await?,
        "plan" => {
            let p = installer.plan(required("--action")?).await?;
            serde_json::json!({"planDigest":commitment(&p),"plan":p})
        }
        "install" | "reconcile" | "revoke" => {
            ensure!(
                required("--approve")? == "true",
                "explicit approval required"
            );
            installer
                .execute(&action, required("--expect-plan")?)
                .await?
        }
        _ => anyhow::bail!("unknown command"),
    };
    println!("{}", serde_json::to_string_pretty(&output)?);
    Ok(())
}
