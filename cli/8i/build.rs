use std::process::Command;
fn git(args: &[&str]) -> Option<String> {
    let out = Command::new("git").args(args).output().ok()?;
    out.status
        .success()
        .then(|| String::from_utf8_lossy(&out.stdout).trim().to_owned())
}
fn main() {
    println!("cargo:rerun-if-env-changed=GITHUB_SHA");
    println!("cargo:rerun-if-changed=src");
    println!("cargo:rerun-if-changed=Cargo.toml");
    for name in ["HEAD", "index"] {
        if let Some(path) = git(&["rev-parse", "--git-path", name]) {
            println!("cargo:rerun-if-changed={path}");
        }
    }
    let source = git(&["rev-parse", "HEAD"])
        .filter(|s| s.len() == 40 && s.bytes().all(|c| c.is_ascii_hexdigit()));
    if let Ok(expected) = std::env::var("GITHUB_SHA") {
        assert_eq!(
            source.as_deref(),
            Some(expected.as_str()),
            "release source differs from checkout"
        );
    }
    let dirty = git(&["status", "--porcelain"]).is_none_or(|s| !s.is_empty());
    println!(
        "cargo:rustc-env=EIGHTI_BUILD_SOURCE={}",
        source.unwrap_or_else(|| "unknown".into())
    );
    println!("cargo:rustc-env=EIGHTI_BUILD_DIRTY={dirty}");
}
