use crate::client::ProductClient;
use anyhow::{ensure, Context, Result};
use serde::Deserialize;
use serde_json::{json, Value};
use std::path::Path;

#[derive(Deserialize)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
struct Enrollment {
    connection_ref: String,
    domain_id: String,
    email: String,
    // An explicit "new" prevents an omitted UID from creating a second user.
    uid: String,
    idempotency_key: String,
    resume_mailbox_ref: Option<String>,
}

fn single(result: &Value) -> Result<&Value> {
    let rows = result["list"]
        .as_array()
        .context("management list absent")?;
    ensure!(rows.len() == 1, "expected exactly one management record");
    Ok(&rows[0])
}

async fn get_user(client: &ProductClient, uid: &str) -> Result<Value> {
    ensure!(
        uuid::Uuid::parse_str(uid)?.to_string() == uid,
        "canonical UID required"
    );
    let user = client
        .call("getUser", &json!({"path":{"userId":uid}}), false)
        .await?;
    ensure!(
        user["id"] == uid && user["deleted"] == false,
        "UID not active"
    );
    Ok(user)
}

pub async fn provision(stalwart: &Path, idp: &Path, input: Value) -> Result<Value> {
    let e: Enrollment = serde_json::from_value(input)?;
    let (name, domain) = e
        .email
        .split_once('@')
        .context("expected mailbox address")?;
    ensure!(
        !domain.is_empty()
            && !domain.contains('@')
            && !name.is_empty()
            && name.len() <= 64
            && name
                .bytes()
                .all(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || b"._-".contains(&c))
            && !e.idempotency_key.trim().is_empty()
            && e.idempotency_key.len() <= 200,
        "invalid enrollment"
    );
    let mail = ProductClient::from_file(stalwart, "stalwart")?;
    let auth = ProductClient::from_file(idp, "biziops")?;
    let new = e.uid == "new";
    if !new {
        let user = get_user(&auth, &e.uid).await?;
        ensure!(
            user["email"] == "" || user["email"] == e.email,
            "UID already has a different email"
        );
    }
    let read = |object: &str, id: &str| json!({"body":{"connectionRef":e.connection_ref,"object":object,"id":id}});
    let d = mail
        .call("admin_read", &read("Domain", &e.domain_id), true)
        .await?;
    let d = single(&d)?;
    ensure!(
        d["id"] == e.domain_id && d["name"] == domain && d["enable"] != false,
        "mail domain mismatch or disabled"
    );
    let mailbox = if let Some(id) = &e.resume_mailbox_ref {
        ensure!(!id.is_empty(), "missing resume mailbox reference");
        id.clone()
    } else {
        let plan=mail.call("admin_provision_plan",&json!({"body":{"connectionRef":e.connection_ref,"domainId":e.domain_id,"name":name}}),true).await?;
        ensure!(
            plan["operation"] == "admin.provision"
                && plan["connectionRef"] == e.connection_ref
                && plan["arguments"]["domainId"] == e.domain_id
                && plan["arguments"]["name"] == name,
            "mail plan differs"
        );
        let receipt=mail.call("admin_provision_apply",&json!({"body":{"connectionRef":e.connection_ref,"planHash":plan["planHash"],"idempotencyKey":e.idempotency_key}}),true).await.context("inspect mailbox outcome before retry")?;
        ensure!(receipt["status"] == "verified", "mailbox not verified");
        receipt["id"]
            .as_str()
            .filter(|x| !x.is_empty())
            .context("mailbox id absent")?
            .to_owned()
    };
    eprintln!("{}", json!({"resumeMailboxRef":mailbox}));
    let account = mail
        .call("admin_read", &read("Account", &mailbox), true)
        .await?;
    let a = single(&account)?;
    ensure!(
        a["id"] == mailbox
            && a["@type"] == "User"
            && a["name"] == name
            && a["domainId"] == e.domain_id
            && a["emailAddress"] == e.email,
        "Stalwart mailbox mismatch"
    );
    let uid = if new {
        let u = auth
            .call(
                "createUser",
                &json!({"body":{"email":e.email,"emailConfirmed":true}}),
                true,
            )
            .await
            .context("inspect UID creation before retry")?;
        u["id"].as_str().context("missing created UID")?.to_owned()
    } else {
        let result=auth.call("bindManagedUserEmail",&json!({"path":{"userId":e.uid},"body":{"expectedEmail":e.email,"mailboxRef":mailbox}}),true).await?;
        ensure!(
            result["userId"] == e.uid
                && result["email"] == e.email
                && result["mailboxRef"] == mailbox
                && result["verified"] == true
                && result["bound"] == true,
            "binding receipt mismatch"
        );
        e.uid
    };
    let user = get_user(&auth, &uid).await?;
    ensure!(
        user["email"] == e.email && user["emailConfirmed"] == true,
        "confirmed email readback differs"
    );
    Ok(
        json!({"userId":uid,"mailboxRef":mailbox,"email":e.email,"verified":true,"loginVerified":false}),
    )
}
