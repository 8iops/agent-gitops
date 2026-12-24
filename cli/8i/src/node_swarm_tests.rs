use super::*;

fn members() -> Vec<Member> {
    ["codex", "claude", "cloud:minerva"]
        .map(|id| Member {
            id: id.into(),
            name: id.to_uppercase(),
        })
        .into()
}
const PLAN: &str = r#"Here it is {not json}:
```json
{"steps":[{"title":"look","agent":"codex","prompt":"read it","after":[]},
 {"title":"ask","agent":"cloud:minerva","prompt":"research","state":"completed","taskRef":"x"},
 {"title":"write","agent":"claude","prompt":"write it","after":[0,1]}]}
```"#;
fn slot(turn: u32, part: Part) -> Slot {
    Slot {
        swarm: "s1".into(),
        turn,
        part,
    }
}
fn planned(folder: &Path) -> Swarms {
    let mut all = Swarms::open(folder);
    let acts = all.plan(
        "s1".into(),
        "ship".into(),
        "codex".into(),
        members(),
        "/w".into(),
    );
    assert!(
        matches!(&acts[..], [Act::Local { slot, prompt, .. }] if slot.part == Part::Plan && prompt.contains("ship"))
    );
    // The plan alone starts nothing.
    assert_eq!(all.done(&slot(0, Part::Plan), "completed", PLAN), vec![]);
    assert_eq!(all.all[0].state, "planned");
    all
}

#[test]
fn a_plan_runs_in_order_and_ends_with_a_summary() {
    let dir = tempfile::tempdir().unwrap();
    let mut all = planned(dir.path());
    assert_eq!(all.all[0].steps[1].state, "", "a plan cannot claim results");
    assert_eq!(all.all[0].steps[1].task_ref, None);
    let acts = all.run("s1", None);
    assert_eq!(acts.len(), 2, "steps without needs start together");
    let Act::Hosted { key, to, .. } = &acts[1] else {
        panic!("{acts:?}")
    };
    assert_eq!(to, "minerva");
    assert!(all.run("s1", None).is_empty(), "a running plan starts once");
    assert!(all
        .done(&slot(0, Part::Step(0)), "completed", "old")
        .is_empty());
    assert!(all
        .done(&slot(1, Part::Step(0)), "completed", "found A")
        .is_empty());
    assert!(all.hosted(key, "queued", "", Some("m1".into())).is_empty());
    let acts = all.hosted(key, "completed", "found B", Some("m1".into()));
    assert!(
        matches!(&acts[..], [Act::Local { slot, agent, prompt, .. }] if slot.part == Part::Step(2)
        && agent == "claude" && prompt.contains("found A") && prompt.contains("found B"))
    );
    let acts = all.done(&slot(1, Part::Step(2)), "completed", "written");
    assert!(
        matches!(&acts[..], [Act::Local { slot, prompt, .. }] if slot.part == Part::Sum && prompt.contains("written"))
    );
    all.done(&slot(1, Part::Sum), "completed", "all good");
    assert_eq!(
        (&*all.all[0].state, &*all.all[0].summary),
        ("completed", "all good")
    );
}

#[test]
fn a_restart_waits_for_the_person_and_never_resends() {
    let dir = tempfile::tempdir().unwrap();
    let mut all = planned(dir.path());
    let acts = all.run("s1", None);
    let Act::Hosted { key, .. } = &acts[1] else {
        panic!("{acts:?}")
    };
    all.done(&slot(1, Part::Step(0)), "completed", "found A");
    all.hosted(key, "queued", "", Some("m1".into()));
    let mut all = Swarms::open(dir.path());
    assert_eq!(all.all[0].state, "interrupted");
    let acts = all.run("s1", None);
    assert!(
        matches!(&acts[..], [Act::Hosted { key: k, task_ref: Some(t), .. }] if k == key && t == "m1")
    );
    // A failed need skips what depends on it, and the rest is still summed up.
    let acts = all.hosted(key, "failed", "no", Some("m1".into()));
    assert_eq!(all.all[0].steps[2].state, "skipped");
    assert!(matches!(&acts[..], [Act::Local { slot, .. }] if slot.part == Part::Sum));
    assert_eq!(all.stop("s1"), Vec::<String>::new());
    assert_eq!(all.all[0].state, "stopped");
    // Going on asks anew for what failed and keeps what is done.
    let acts = all.run("s1", None);
    assert!(matches!(&acts[..], [Act::Hosted { key: k, task_ref: None, .. }] if k != key));
    let mode = std::os::unix::fs::PermissionsExt::mode(
        &dir.path()
            .join("swarms.json")
            .metadata()
            .unwrap()
            .permissions(),
    );
    assert_eq!(mode & 0o777, 0o600);
}

#[test]
fn a_bad_plan_is_refused() {
    for bad in [
        "no plan",
        r#"{"steps":[]}"#,
        r#"{"steps":[{"agent":"grok","prompt":"x"}]}"#,
        r#"{"steps":[{"agent":"codex","prompt":" "}]}"#,
        r#"{"steps":[{"agent":"codex","prompt":"x","after":[0]}]}"#,
    ] {
        assert!(read_plan(bad, &members()).is_err(), "{bad}");
    }
    let long = "长".repeat(4000);
    let hosted = json!({"steps":[{"agent":"cloud:minerva","prompt":long}]}).to_string();
    assert!(read_plan(&hosted, &members()).is_err());
}
