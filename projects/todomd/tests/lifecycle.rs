#![cfg(unix)]

use std::{
    fs,
    io::{BufRead, BufReader, Read, Write},
    os::unix::fs::PermissionsExt,
    path::{Path, PathBuf},
    process::{ChildStdin, ChildStdout, Command, Output, Stdio},
    sync::{
        Arc,
        atomic::{AtomicBool, Ordering},
    },
    thread,
    time::{Duration, Instant},
};

use serde_json::{Value, json};
use tempfile::TempDir;
use todomd::{
    config::Config,
    edit::{
        self,
        session::{self, SESSION_FORMAT_VERSION, Session, SessionMetadata},
    },
    repository::{self, Scope},
};

struct Case {
    _root: TempDir,
    calendars: PathBuf,
    config: PathBuf,
    hook_log: PathBuf,
    runtime: PathBuf,
}

impl Case {
    fn new(after_apply_status: i32) -> Self {
        let root = tempfile::tempdir().unwrap();
        let calendars = root.path().join("calendars");
        copy_tree(&fixture_root(), &calendars);
        let runtime = root.path().join("runtime");
        fs::create_dir(&runtime).unwrap();
        let hook_log = root.path().join("hooks.log");
        let hook = root.path().join("hook");
        write_executable(
            &hook,
            "#!/bin/sh\nprintf 'apply\\n' >> \"$1\"\nexit \"$2\"\n",
        );
        let config = root.path().join("config.toml");
        fs::write(
            &config,
            format!(
                "calendar_roots = [{calendars:?}]\n\
                 [views.default]\n\
                 group_by = [\"list\"]\n\
                 sort_by = [\"completed\", \"priority\", \"summary\"]\n\
                 [views.flat]\n\
                 group_by = []\n\
                 sort_by = [\"due\", \"summary\"]\n\
                 [hooks]\n\
                 after_apply = [\"sh\", {hook:?}, {log:?}, \"{after_apply_status}\"]\n",
                calendars = calendars.to_string_lossy(),
                hook = hook.to_string_lossy(),
                log = hook_log.to_string_lossy(),
            ),
        )
        .unwrap();

        Self {
            _root: root,
            calendars,
            config,
            hook_log,
            runtime,
        }
    }

    fn base(&self, editor: &str) -> Command {
        let mut command = Command::new(env!("CARGO_BIN_EXE_todomd"));
        command
            .args(["--config", self.config.to_str().unwrap()])
            .env("VISUAL", editor)
            .env_remove("EDITOR")
            .env("XDG_RUNTIME_DIR", &self.runtime);
        command
    }

    fn edit_command(&self, editor: &str) -> Command {
        let mut command = self.base(editor);
        command.args(["edit", "Postgrad", "Personal"]);
        command
    }

    fn hooks(&self) -> String {
        fs::read_to_string(&self.hook_log).unwrap()
    }
}

fn fish_completions(words: &[&str]) -> Vec<String> {
    let output = Command::new(env!("CARGO_BIN_EXE_todomd"))
        .env("XDG_CONFIG_HOME", "/definitely/missing")
        .env("TODOMD_COMPLETE", "fish")
        .env_remove("_CLAP_COMPLETE_INDEX")
        .args(["--", "todomd"])
        .args(words)
        .output()
        .unwrap();
    assert!(output.status.success(), "{}", output_text(&output));
    assert!(output.stderr.is_empty(), "{}", output_text(&output));
    String::from_utf8(output.stdout)
        .unwrap()
        .lines()
        .map(|line| line.split('\t').next().unwrap().to_owned())
        .collect()
}

#[test]
fn generates_completions_without_loading_configuration() {
    for shell in ["bash", "fish", "zsh"] {
        let output = Command::new(env!("CARGO_BIN_EXE_todomd"))
            .args([
                "--config",
                "/definitely/missing",
                "--generate-completion",
                shell,
            ])
            .output()
            .unwrap();
        assert!(output.status.success(), "{}", output_text(&output));
        let script = String::from_utf8(output.stdout).unwrap();
        assert!(script.contains("TODOMD_COMPLETE"));
        assert!(script.contains("todomd --") || script.contains("\"todomd\" --"));
    }

    assert_eq!(fish_completions(&["ed"]), ["edit"]);
    assert_eq!(fish_completions(&["ses"]), ["session"]);
    assert_eq!(fish_completions(&["session", "ap"]), ["apply"]);
    let options = fish_completions(&["show", "--"]);
    for option in ["--completed", "--view", "--group-by", "--sort-by"] {
        assert!(options.iter().any(|opt| opt == option));
    }
    assert!(!options.iter().any(|opt| opt == "--watch"));
    assert!(fish_completions(&["show", "P"]).is_empty());
}

#[test]
fn completes_live_list_names_only_in_list_positions() {
    let case = Case::new(0);
    let config = case.config.to_str().unwrap();
    let extra = case.calendars.join("extra");
    fs::create_dir(&extra).unwrap();
    fs::write(extra.join("displayname"), "Reading List\n").unwrap();
    fs::write(extra.join("broken.ics"), [0xff]).unwrap();

    assert_eq!(
        fish_completions(&["--config", config, "edit", "Re"]),
        ["Reading List"]
    );
    assert_eq!(
        fish_completions(&["show", "--config", config, "--completed", "P"]),
        ["Personal", "Postgrad"]
    );
    assert_eq!(
        fish_completions(&[
            "session",
            "create",
            &format!("--config={config}"),
            "--no-hooks",
            "Personal",
            "P"
        ]),
        ["Postgrad"]
    );
    assert!(fish_completions(&["--config", config, "show", "Reading List", "R"]).is_empty());
    assert!(fish_completions(&["--config", config, "show", "--view", "Re"]).is_empty());
    assert_eq!(
        fish_completions(&["--config", config, "show", "--sort-by", "due,p"]),
        ["due,priority"]
    );
    assert!(fish_completions(&["--config", config, "session", "apply", "Reading"]).is_empty());
    assert_eq!(
        fish_completions(&["--config", config, "show", r"Reading\ L"]),
        ["Reading List"]
    );

    fs::write(extra.join("displayname"), "Recipes").unwrap();
    assert_eq!(
        fish_completions(&["--config", config, "show", "Re"]),
        ["Recipes"]
    );
    assert!(!case.hook_log.exists());
}

#[test]
fn show_prints_every_list_as_json_without_hooks_or_a_terminal() {
    let case = Case::new(0);
    let output = case.base("false").arg("show").output().unwrap();

    assert!(output.status.success(), "{}", output_text(&output));
    assert!(!case.hook_log.exists());

    let tasks: Value = serde_json::from_slice(&output.stdout).unwrap();
    let tasks = tasks.as_array().unwrap();
    assert_eq!(tasks.len(), 2);
    assert_eq!(tasks[0]["list"], "Personal");
    assert_eq!(tasks[0]["summary"], "Buy milk, bread");
    assert_eq!(
        tasks[0]["file"],
        case.calendars
            .join("Personal/groceries.ics")
            .to_str()
            .unwrap()
    );
    assert_eq!(tasks[1]["uid"], "write@example.test");
}

#[test]
fn show_reports_unrepresentable_tasks_without_breaking_json() {
    let case = Case::new(0);
    let output = case
        .base("false")
        .args(["show", "Postgrad"])
        .output()
        .unwrap();

    assert!(output.status.success(), "{}", output_text(&output));
    let stderr = String::from_utf8_lossy(&output.stderr);
    assert!(stderr.contains("1 task without a summary not shown"));
    assert!(stderr.contains("nosummary.ics"));
    let tasks: Value = serde_json::from_slice(&output.stdout).unwrap();
    assert_eq!(tasks.as_array().unwrap().len(), 1);
}

#[test]
fn show_view_selection_and_overrides_work() {
    let case = Case::new(0);
    let output = case
        .base("false")
        .args(["show", "--view", "flat"])
        .output()
        .unwrap();

    assert!(output.status.success(), "{}", output_text(&output));
    let tasks: Value = serde_json::from_slice(&output.stdout).unwrap();
    assert_eq!(tasks[0]["uid"], "write@example.test");
    assert_eq!(tasks[1]["uid"], "groceries@example.test");

    let duplicate = case
        .base("false")
        .args(["show", "--group-by", "list,list"])
        .output()
        .unwrap();
    assert!(!duplicate.status.success());
    assert!(output_text(&duplicate).contains("must not contain duplicate keys"));
}

#[test]
fn show_sorts_by_completion_time_newest_first_then_missing() {
    let case = Case::new(0);
    let list = case.calendars.join("Postgrad");
    let read = fs::read_to_string(list.join("read.ics")).unwrap();
    fs::write(
        list.join("recent.ics"),
        read.replace("read@example.test", "recent@example.test")
            .replace("120000Z", "120001Z"),
    )
    .unwrap();
    let output = case
        .base("false")
        .args([
            "show",
            "--completed",
            "--sort-by",
            "completed-at",
            "Postgrad",
        ])
        .output()
        .unwrap();

    assert!(output.status.success(), "{}", output_text(&output));
    let tasks: Value = serde_json::from_slice(&output.stdout).unwrap();
    assert_eq!(tasks[0]["uid"], "recent@example.test");
    assert_eq!(tasks[1]["uid"], "read@example.test");
    assert_eq!(tasks[2]["uid"], "write@example.test");
}

#[test]
fn show_sorts_by_creation_and_modification_independently() {
    let case = Case::new(0);
    let list = case.calendars.join("Postgrad");
    for (uid, created, modified) in [("a", 1, 4), ("b", 2, 3)] {
        fs::write(
            list.join(format!("{uid}.ics")),
            format!(
                "BEGIN:VCALENDAR\r\nBEGIN:VTODO\r\nUID:{uid}\r\nSUMMARY:{uid}\r\n\
                 CREATED:2026090{created}T120000Z\r\nLAST-MODIFIED:2026090{modified}T120000Z\r\n\
                 END:VTODO\r\nEND:VCALENDAR\r\n"
            ),
        )
        .unwrap();
    }
    for (key, first, second) in [("created-at", "b", "a"), ("modified-at", "a", "b")] {
        let output = case
            .base("false")
            .args(["show", "--sort-by", key, "Postgrad"])
            .output()
            .unwrap();
        assert!(output.status.success(), "{}", output_text(&output));
        let tasks: Value = serde_json::from_slice(&output.stdout).unwrap();
        assert_eq!(tasks[0]["uid"], first);
        assert_eq!(tasks[1]["uid"], second);
        assert_eq!(tasks[2]["uid"], "write@example.test");
    }
}

#[test]
fn show_completed_and_selected_lists_work() {
    let case = Case::new(0);
    let output = case
        .base("false")
        .args(["show", "--completed", "Postgrad"])
        .output()
        .unwrap();

    assert!(output.status.success(), "{}", output_text(&output));
    let tasks: Value = serde_json::from_slice(&output.stdout).unwrap();
    let tasks = tasks.as_array().unwrap();
    assert_eq!(tasks.len(), 2);
    assert!(
        tasks
            .iter()
            .any(|task| task["uid"] == "read@example.test" && task["completed"] == true)
    );
    assert!(tasks.iter().all(|task| task["list"] == "Postgrad"));
}

#[test]
fn a_list_name_is_not_mistaken_for_a_subcommand() {
    let case = Case::new(0);
    let output = case.base("true").arg("Postgrad").output().unwrap();

    assert!(!output.status.success());
    assert!(String::from_utf8_lossy(&output.stderr).contains("unrecognized subcommand"));
}

#[test]
fn explicit_session_create_apply_and_close_work_without_an_editor() {
    let case = Case::new(0);
    let created = case
        .base("false")
        .args(["session", "create", "Postgrad", "Personal"])
        .output()
        .unwrap();
    assert!(created.status.success(), "{}", output_text(&created));
    let session = PathBuf::from(String::from_utf8(created.stdout).unwrap().trim());
    assert!(session.join("tasks.md").is_file());
    assert!(session.join("accepted.md").is_file());

    let tasks = fs::read_to_string(session.join("tasks.md")).unwrap();
    fs::write(
        session.join("tasks.md"),
        tasks.replace("Write paper draft", "Applied manually"),
    )
    .unwrap();
    let applied = Command::new(env!("CARGO_BIN_EXE_todomd"))
        .args([
            "--config",
            "/definitely/missing",
            "session",
            "apply",
            session.to_str().unwrap(),
        ])
        .output()
        .unwrap();
    assert!(applied.status.success(), "{}", output_text(&applied));
    assert!(String::from_utf8_lossy(&applied.stderr).contains("1 updated"));
    assert_eq!(case.hooks(), "apply\n");
    assert!(
        fs::read_to_string(case.calendars.join("Postgrad/write.ics"))
            .unwrap()
            .contains("SUMMARY:Applied manually")
    );
    assert_eq!(
        fs::read(session.join("tasks.md")).unwrap(),
        fs::read(session.join("accepted.md")).unwrap()
    );

    let closed = case
        .base("false")
        .args(["session", "close", session.to_str().unwrap()])
        .output()
        .unwrap();
    assert!(closed.status.success(), "{}", output_text(&closed));
    assert!(!session.exists());
}

#[test]
fn explicit_session_close_protects_unapplied_changes() {
    let case = Case::new(0);
    let fake = case.runtime.join("session-unrelated");
    fs::create_dir(&fake).unwrap();
    let rejected = case
        .base("false")
        .args(["session", "close", "--force", fake.to_str().unwrap()])
        .output()
        .unwrap();
    assert!(!rejected.status.success());
    assert!(output_text(&rejected).contains("is not a todomd session"));
    assert!(fake.is_dir());

    let created = case
        .base("false")
        .args(["session", "create", "Personal"])
        .output()
        .unwrap();
    assert!(created.status.success(), "{}", output_text(&created));
    let session = PathBuf::from(String::from_utf8(created.stdout).unwrap().trim());
    fs::write(session.join("tasks.md"), "unapplied\n").unwrap();

    let lock = session::lock(&session).unwrap();
    let in_use = case
        .base("false")
        .args(["session", "close", "--force", session.to_str().unwrap()])
        .output()
        .unwrap();
    assert!(!in_use.status.success());
    assert!(output_text(&in_use).contains("already in use"));
    assert!(session.is_dir());
    drop(lock);

    let refused = case
        .base("false")
        .args(["session", "close", session.to_str().unwrap()])
        .output()
        .unwrap();
    assert!(!refused.status.success());
    assert!(output_text(&refused).contains("session has unapplied changes"));
    assert!(session.is_dir());

    let forced = case
        .base("false")
        .args(["session", "close", "--force", session.to_str().unwrap()])
        .output()
        .unwrap();
    assert!(forced.status.success(), "{}", output_text(&forced));
    assert!(!session.exists());
}

#[test]
fn explicit_session_can_create_and_delete_a_task() {
    let case = Case::new(0);
    let created = case
        .base("false")
        .args(["session", "create", "Personal"])
        .output()
        .unwrap();
    assert!(created.status.success(), "{}", output_text(&created));
    let session = PathBuf::from(String::from_utf8(created.stdout).unwrap().trim());
    let tasks_path = session.join("tasks.md");
    let mut tasks = fs::read_to_string(&tasks_path).unwrap();
    tasks.push_str("- [ ] Created manually\n");
    fs::write(&tasks_path, tasks).unwrap();

    let applied = case
        .base("false")
        .args(["session", "apply", session.to_str().unwrap()])
        .output()
        .unwrap();
    assert!(applied.status.success(), "{}", output_text(&applied));
    assert!(output_text(&applied).contains("1 created"));
    let canonical = fs::read_to_string(&tasks_path).unwrap();
    let created_line = canonical
        .lines()
        .find(|line| line.contains("Created manually"))
        .unwrap();
    assert!(created_line.contains("<!--t"));
    let created_source = fs::read_dir(case.calendars.join("Personal"))
        .unwrap()
        .filter_map(|entry| entry.ok())
        .map(|entry| entry.path())
        .find(|path| {
            path.extension().is_some_and(|extension| extension == "ics")
                && fs::read_to_string(path)
                    .is_ok_and(|contents| contents.contains("SUMMARY:Created manually"))
        })
        .unwrap();

    let retained = canonical
        .lines()
        .filter(|line| !line.contains("Created manually"))
        .collect::<Vec<_>>()
        .join("\n")
        + "\n";
    fs::write(&tasks_path, retained).unwrap();
    let deleted = case
        .base("false")
        .args(["session", "apply", session.to_str().unwrap()])
        .output()
        .unwrap();
    assert!(deleted.status.success(), "{}", output_text(&deleted));
    assert!(output_text(&deleted).contains("1 deleted"));
    assert!(!created_source.exists());
    assert_eq!(case.hooks(), "apply\napply\n");
}

#[test]
fn session_round_trips_descriptions_without_touching_alarm_notes() {
    let case = Case::new(0);
    let source = case.calendars.join("Postgrad/write.ics");
    let raw = "Description;LANGUAGE=en:Old\\Nfolded\r\n note";
    let contents = fs::read_to_string(&source).unwrap();
    fs::write(
        &source,
        contents.replace("BEGIN:VALARM", &format!("{raw}\r\nBEGIN:VALARM")),
    )
    .unwrap();
    let run = |args: &[&str]| {
        let output = case.base("false").args(args).output().unwrap();
        assert!(output.status.success(), "{}", output_text(&output));
        String::from_utf8(output.stdout).unwrap()
    };
    let session = run(&["session", "create", "Postgrad"]);
    let tasks = Path::new(session.trim()).join("tasks.md");
    let apply = |text: String| {
        fs::write(&tasks, text).unwrap();
        run(&["session", "apply", session.trim()]);
        fs::read_to_string(&tasks).unwrap()
    };

    let initial = fs::read_to_string(&tasks).unwrap();
    let old = "  > Old\n  > foldednote\n";
    assert!(initial.ends_with(old), "{initial}");
    let renamed = apply(initial.replace("Write paper draft", "Write paper"));
    assert!(fs::read_to_string(&source).unwrap().contains(raw));

    let note = "  > # Notes, with a semicolon; and a literal \\n\n  >\n  > - [ ] Not a child <!--t42-->\n  >\n";
    let nested = "  - [ ] Real child\n    > Child note\n";
    let canonical = apply(renamed.replace(old, note) + nested);
    assert!(canonical.contains(note), "{canonical}");
    assert!(canonical.ends_with("    > Child note\n"));
    let shown: Vec<Value> = serde_json::from_str(&run(&["show", "Postgrad"])).unwrap();
    assert_eq!(shown.len(), 2);
    assert_eq!(
        shown[0]["description"],
        "# Notes, with a semicolon; and a literal \\n\n\n- [ ] Not a child <!--t42-->\n"
    );
    assert_eq!(shown[1]["description"], "Child note");

    apply(canonical.replace(note, ""));
    let cleared = fs::read_to_string(&source).unwrap();
    assert_eq!(cleared.matches("DESCRIPTION").count(), 1);
    assert!(cleared.contains("DESCRIPTION:Reminder"));
}

#[test]
fn explicit_session_infers_the_sole_ungrouped_list() {
    let case = Case::new(0);
    let created = case
        .base("false")
        .args(["session", "create", "--no-group", "Personal"])
        .output()
        .unwrap();
    assert!(created.status.success(), "{}", output_text(&created));
    let session = PathBuf::from(String::from_utf8(created.stdout).unwrap().trim());
    let tasks_path = session.join("tasks.md");
    let mut tasks = fs::read_to_string(&tasks_path).unwrap();
    assert!(!tasks.contains("@Personal"), "{tasks}");
    tasks.push_str("- [ ] Inferred list\n");
    fs::write(&tasks_path, tasks).unwrap();

    let applied = case
        .base("false")
        .args(["session", "apply", session.to_str().unwrap()])
        .output()
        .unwrap();
    assert!(applied.status.success(), "{}", output_text(&applied));
    assert!(output_text(&applied).contains("1 created"));
    let canonical = fs::read_to_string(&tasks_path).unwrap();
    assert!(!canonical.contains("@Personal"), "{canonical}");
    assert!(
        canonical.contains("- [ ] Inferred list <!--t"),
        "{canonical}"
    );
    assert!(
        fs::read_dir(case.calendars.join("Personal"))
            .unwrap()
            .filter_map(|entry| entry.ok())
            .any(|entry| fs::read_to_string(entry.path())
                .is_ok_and(|contents| contents.contains("SUMMARY:Inferred list")))
    );

    // A document written before markers became optional still carries them.
    fs::write(
        &tasks_path,
        canonical.replace("- [ ] Inferred list", "- [ ] @Personal Inferred list"),
    )
    .unwrap();
    let noop = case
        .base("false")
        .args(["session", "apply", session.to_str().unwrap()])
        .output()
        .unwrap();
    assert!(noop.status.success(), "{}", output_text(&noop));
    assert!(output_text(&noop).contains("no changes"));
    assert_eq!(fs::read_to_string(&tasks_path).unwrap(), canonical);

    let multi = case
        .base("false")
        .args(["session", "create", "--no-group", "Personal", "Postgrad"])
        .output()
        .unwrap();
    assert!(multi.status.success(), "{}", output_text(&multi));
    let multi_session = PathBuf::from(String::from_utf8(multi.stdout).unwrap().trim());
    let multi_tasks_path = multi_session.join("tasks.md");
    let multi_tasks = fs::read_to_string(&multi_tasks_path).unwrap();
    assert!(multi_tasks.contains("@Personal"), "{multi_tasks}");
    fs::write(&multi_tasks_path, multi_tasks + "- [ ] Ambiguous\n").unwrap();
    let rejected = case
        .base("false")
        .args(["session", "apply", multi_session.to_str().unwrap()])
        .output()
        .unwrap();
    assert!(!rejected.status.success());
    assert!(
        output_text(&rejected).contains("when editing multiple lists"),
        "{}",
        output_text(&rejected)
    );
}

#[test]
fn explicit_session_creates_checked_roots_and_subtasks() {
    let case = Case::new(0);
    let created = case
        .base("false")
        .args(["session", "create", "--no-group", "Personal"])
        .output()
        .unwrap();
    assert!(created.status.success(), "{}", output_text(&created));
    let session = PathBuf::from(String::from_utf8(created.stdout).unwrap().trim());
    let tasks_path = session.join("tasks.md");
    let tasks = fs::read_to_string(&tasks_path).unwrap();
    fs::write(
        &tasks_path,
        tasks + "- [x] Finished root\n- [ ] Open root\n  - [x] Finished child\n",
    )
    .unwrap();

    let apply = || {
        case.base("false")
            .args(["session", "apply", session.to_str().unwrap()])
            .output()
            .unwrap()
    };
    let applied = apply();
    assert!(applied.status.success(), "{}", output_text(&applied));
    assert!(output_text(&applied).contains("3 created"));
    let canonical = fs::read_to_string(&tasks_path).unwrap();
    assert!(
        canonical.contains("- [x] Finished root <!--t"),
        "{canonical}"
    );
    assert!(
        canonical.contains("  - [x] Finished child <!--t"),
        "{canonical}"
    );

    let todos: Vec<_> = fs::read_dir(case.calendars.join("Personal"))
        .unwrap()
        .map(|entry| fs::read_to_string(entry.unwrap().path()).unwrap())
        .collect();
    for summary in ["Finished root", "Finished child"] {
        let todo = todos
            .iter()
            .find(|todo| todo.contains(&format!("SUMMARY:{summary}\r\n")))
            .unwrap();
        assert!(todo.contains("STATUS:COMPLETED\r\n"), "{todo}");
        assert!(todo.contains("PERCENT-COMPLETE:100\r\n"), "{todo}");
        let timestamp = todo
            .lines()
            .find_map(|line| line.strip_prefix("CREATED:"))
            .unwrap();
        assert!(
            todo.contains(&format!("COMPLETED:{timestamp}\r\n")),
            "{todo}"
        );
    }

    let noop = apply();
    assert!(noop.status.success(), "{}", output_text(&noop));
    assert!(output_text(&noop).contains("no changes"));
    assert_eq!(fs::read_to_string(&tasks_path).unwrap(), canonical);
}

#[test]
fn explicit_session_can_reopen_a_task_completed_in_active_scope() {
    let case = Case::new(0);
    let created = case
        .base("false")
        .args(["session", "create", "Postgrad"])
        .output()
        .unwrap();
    assert!(created.status.success(), "{}", output_text(&created));
    let session = PathBuf::from(String::from_utf8(created.stdout).unwrap().trim());
    let tasks_path = session.join("tasks.md");
    let tasks = fs::read_to_string(&tasks_path).unwrap();
    fs::write(
        &tasks_path,
        tasks.replace("- [ ] -2026-09-10", "- [x] -2026-09-10"),
    )
    .unwrap();

    let completed = case
        .base("false")
        .args(["session", "apply", session.to_str().unwrap()])
        .output()
        .unwrap();
    assert!(completed.status.success(), "{}", output_text(&completed));
    let tasks = fs::read_to_string(&tasks_path).unwrap();
    assert!(tasks.contains("- [x] -2026-09-10"));
    fs::write(
        &tasks_path,
        tasks.replace("- [x] -2026-09-10", "- [ ] -2026-09-10"),
    )
    .unwrap();

    let reopened = case
        .base("false")
        .args(["session", "apply", session.to_str().unwrap()])
        .output()
        .unwrap();
    assert!(reopened.status.success(), "{}", output_text(&reopened));
    assert!(
        !fs::read_to_string(case.calendars.join("Postgrad/write.ics"))
            .unwrap()
            .contains("STATUS:COMPLETED")
    );
    assert_eq!(case.hooks(), "apply\napply\n");
}

#[test]
fn explicit_session_apply_accepts_inbound_and_canonicalizes_noop_edits() {
    let case = Case::new(0);
    let created = case
        .base("false")
        .args(["session", "create", "Personal"])
        .output()
        .unwrap();
    assert!(created.status.success(), "{}", output_text(&created));
    let session = PathBuf::from(String::from_utf8(created.stdout).unwrap().trim());
    let source_path = case.calendars.join("Personal/groceries.ics");
    let source = fs::read_to_string(&source_path).unwrap();
    fs::write(
        &source_path,
        source.replace("SUMMARY:Buy milk\\, bread", "SUMMARY:Changed externally"),
    )
    .unwrap();

    let inbound = case
        .base("false")
        .args(["session", "apply", session.to_str().unwrap()])
        .output()
        .unwrap();
    assert!(inbound.status.success(), "{}", output_text(&inbound));
    assert!(output_text(&inbound).contains("source changes loaded"));
    assert!(
        fs::read_to_string(session.join("tasks.md"))
            .unwrap()
            .contains("Changed externally")
    );
    assert!(!case.hook_log.exists());

    let tasks_path = session.join("tasks.md");
    let tasks = fs::read_to_string(&tasks_path).unwrap();
    fs::write(
        &tasks_path,
        tasks.replace(
            "- [ ] Changed externally",
            "- [ ] @Personal Changed externally",
        ),
    )
    .unwrap();
    let noop = case
        .base("false")
        .args(["session", "apply", session.to_str().unwrap()])
        .output()
        .unwrap();
    assert!(noop.status.success(), "{}", output_text(&noop));
    assert!(output_text(&noop).contains("no changes"));
    assert!(
        !fs::read_to_string(&tasks_path)
            .unwrap()
            .contains("@Personal")
    );
    assert_eq!(
        fs::read(&tasks_path).unwrap(),
        fs::read(session.join("accepted.md")).unwrap()
    );
    assert!(!case.hook_log.exists());
}

#[test]
fn deferred_and_due_window_headings_do_not_supply_or_override_dates() {
    let case = Case::new(0);
    fs::write(
        case.calendars.join("Personal/later.ics"),
        "BEGIN:VCALENDAR\r\nBEGIN:VTODO\r\nUID:later\r\nSUMMARY:Later\r\n\
         DTSTART;VALUE=DATE:99991231\r\nDUE;VALUE=DATE:99991231\r\n\
         END:VTODO\r\nEND:VCALENDAR\r\n",
    )
    .unwrap();
    let created = case
        .base("false")
        .args([
            "session",
            "create",
            "--group-by",
            "deferred,due-window",
            "--sort-by",
            "due-window,smart",
            "Personal",
        ])
        .output()
        .unwrap();
    assert!(created.status.success(), "{}", output_text(&created));
    let session = PathBuf::from(String::from_utf8(created.stdout).unwrap().trim());
    let path = session.join("tasks.md");
    let original = fs::read_to_string(&path).unwrap();
    assert!(original.starts_with("# Current\n\n## No due date\n"));
    assert!(original.contains("# Deferred\n\n## Later\n\n- [ ] -9999-12-31 +9999-12-31 Later"));

    let swapped = original
        .replacen("# Deferred", "# Current", 1)
        .replacen("# Current", "# Deferred", 1)
        .replace("## No due date", "## Tomorrow")
        .replace("## Later", "## No due date");
    fs::write(&path, swapped).unwrap();
    let applied = case
        .base("false")
        .args(["session", "apply", session.to_str().unwrap()])
        .output()
        .unwrap();
    assert!(applied.status.success(), "{}", output_text(&applied));
    assert!(output_text(&applied).contains("no changes"));
    assert_eq!(fs::read_to_string(&path).unwrap(), original);
    assert!(!case.hook_log.exists());
}

#[test]
fn explicit_session_apply_preserves_conflicts() {
    let case = Case::new(0);
    let created = case
        .base("false")
        .args(["session", "create", "Postgrad"])
        .output()
        .unwrap();
    assert!(created.status.success(), "{}", output_text(&created));
    let session = PathBuf::from(String::from_utf8(created.stdout).unwrap().trim());
    let tasks_path = session.join("tasks.md");
    let tasks = fs::read_to_string(&tasks_path).unwrap();
    fs::write(
        &tasks_path,
        tasks.replace("Write paper draft", "Changed in Markdown"),
    )
    .unwrap();
    let source_path = case.calendars.join("Postgrad/write.ics");
    let source = fs::read_to_string(&source_path).unwrap();
    fs::write(
        &source_path,
        source.replace("SUMMARY:Write paper draft", "SUMMARY:Changed in ICS"),
    )
    .unwrap();

    let applied = case
        .base("false")
        .args(["session", "apply", session.to_str().unwrap()])
        .output()
        .unwrap();
    assert!(!applied.status.success());
    assert!(output_text(&applied).contains("both changed"));
    assert!(session.is_dir());
    assert!(
        fs::read_to_string(tasks_path)
            .unwrap()
            .contains("Changed in Markdown")
    );
    assert!(
        fs::read_to_string(source_path)
            .unwrap()
            .contains("SUMMARY:Changed in ICS")
    );
    assert!(!case.hook_log.exists());
}

#[test]
fn edit_requires_an_attached_language_server() {
    let case = Case::new(0);
    let output = case.edit_command("true").output().unwrap();
    let text = output_text(&output);

    assert!(!output.status.success());
    assert!(!case.hook_log.exists());
    assert!(text.contains("editor closed before todomd lsp attached"));
    assert!(text.contains("live session retained at"));
}

#[test]
fn lsp_applies_saves_and_loads_source_changes() {
    let case = Case::new(0);
    fs::write(case.calendars.join("Postgrad/color"), "#336699\n").unwrap();
    let config = Config::load(Some(&case.config)).unwrap();
    let lists = vec!["Postgrad".to_owned(), "Personal".to_owned()];
    let rendered = edit::render_lists(&config, &lists, Scope::Active).unwrap();
    let recovery = repository::load_lists(&config, &lists, Scope::All)
        .unwrap()
        .0;
    let metadata = SessionMetadata {
        format_version: SESSION_FORMAT_VERSION,
        view: config.view(None).unwrap(),
        config,
        lists,
        scope: Scope::Active,
        hooks_enabled: true,
    };
    let session = Session::create(&rendered, &metadata, &recovery).unwrap();
    let uri = format!("file://{}", session.tasks_path().display());
    let edited = rendered.markdown.replace("Write paper draft", "LSP paper");

    let mut child = Command::new(env!("CARGO_BIN_EXE_todomd"))
        .arg("lsp")
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .unwrap();
    let mut peer = LspPeer {
        stdin: child.stdin.take().unwrap(),
        stdout: BufReader::new(child.stdout.take().unwrap()),
    };
    peer.send(json!({
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {"capabilities": {
            "workspace": {
                "applyEdit": true,
                "workspaceEdit": {"documentChanges": true}
            },
            "window": {"workDoneProgress": true}
        }}
    }));
    let initialize = peer.read();
    assert_eq!(initialize["id"], 1);
    assert_eq!(initialize["result"]["capabilities"]["colorProvider"], true);
    assert_eq!(
        initialize["result"]["capabilities"]["inlayHintProvider"],
        true
    );
    assert_eq!(
        initialize["result"]["capabilities"]["executeCommandProvider"]["commands"],
        json!(["todomd.changeView"])
    );
    peer.send(json!({"jsonrpc": "2.0", "method": "initialized", "params": {}}));
    peer.send(json!({
        "jsonrpc": "2.0",
        "method": "textDocument/didOpen",
        "params": {"textDocument": {
            "uri": uri,
            "languageId": "markdown",
            "version": 1,
            "text": rendered.markdown
        }}
    }));
    peer.send(json!({
        "jsonrpc": "2.0",
        "id": 2,
        "method": "textDocument/documentColor",
        "params": {"textDocument": {"uri": uri}}
    }));
    let colors = read_response(&mut peer, 2);
    assert_eq!(colors["result"].as_array().unwrap().len(), 1);
    assert_eq!(
        colors["result"][0]["range"]["start"],
        json!({"line": 0, "character": 2})
    );
    assert_eq!(
        colors["result"][0]["range"]["end"],
        json!({"line": 0, "character": 10})
    );
    let color = &colors["result"][0]["color"];
    assert!((color["red"].as_f64().unwrap() - 0.2).abs() < 1e-6);
    assert!((color["green"].as_f64().unwrap() - 0.4).abs() < 1e-6);
    assert!((color["blue"].as_f64().unwrap() - 0.6).abs() < 1e-6);
    assert_eq!(color["alpha"], 1.0);

    peer.send(json!({
        "jsonrpc": "2.0", "id": 200, "method": "textDocument/inlayHint",
        "params": {
            "textDocument": {"uri": uri},
            "range": {"start": {"line": 0, "character": 0}, "end": {"line": 100, "character": 0}}
        }
    }));
    let hints = read_response(&mut peer, 200);
    let hints = hints["result"].as_array().unwrap();
    assert!(!hints.is_empty());
    for hint in hints {
        assert!(hint["label"].is_string());
        assert_eq!(hint["paddingLeft"], true);
        assert!(hint.get("textEdits").is_none());
        let line = rendered
            .markdown
            .lines()
            .nth(hint["position"]["line"].as_u64().unwrap() as usize)
            .unwrap();
        let prefix = line
            .encode_utf16()
            .take(hint["position"]["character"].as_u64().unwrap() as usize)
            .collect::<Vec<_>>();
        assert!(
            String::from_utf16(&prefix)
                .unwrap()
                .ends_with("-2026-09-10")
        );
    }

    peer.send(json!({
        "jsonrpc": "2.0",
        "method": "textDocument/didChange",
        "params": {
            "textDocument": {"uri": uri, "version": 2},
            "contentChanges": [{"text": edited}]
        }
    }));
    peer.send(json!({
        "jsonrpc": "2.0",
        "method": "textDocument/didSave",
        "params": {"textDocument": {"uri": uri}}
    }));

    let (canonical, events) = receive_workspace_edit(&mut peer, "LSP paper");
    assert_hook_follows_workspace_edit(&mut peer, &events);
    assert!(canonical.contains("<!--t"));
    assert!(session.is_attached());
    assert_eq!(case.hooks(), "apply\n");
    let source_path = case.calendars.join("Postgrad/write.ics");
    let source = fs::read_to_string(&source_path).unwrap();
    assert!(source.contains("SUMMARY:LSP paper"));

    let completed = canonical.replace("- [ ] -2026-09-10 LSP paper", "- [x] -2026-09-10 LSP paper");
    peer.send(json!({
        "jsonrpc": "2.0",
        "method": "textDocument/didChange",
        "params": {
            "textDocument": {"uri": uri, "version": 3},
            "contentChanges": [{"text": completed}]
        }
    }));
    peer.send(json!({
        "jsonrpc": "2.0",
        "method": "textDocument/didSave",
        "params": {"textDocument": {"uri": uri}}
    }));
    let (canonical, events) = receive_workspace_edit(&mut peer, "LSP paper");
    assert_hook_follows_workspace_edit(&mut peer, &events);
    assert!(canonical.contains("- [x] -2026-09-10 LSP paper"));
    assert!(
        fs::read_to_string(&source_path)
            .unwrap()
            .contains("STATUS:COMPLETED")
    );

    peer.send(json!({
        "jsonrpc": "2.0",
        "method": "textDocument/didChange",
        "params": {
            "textDocument": {"uri": uri, "version": 4},
            "contentChanges": [{"text": canonical}]
        }
    }));
    let source = fs::read_to_string(&source_path).unwrap();
    fs::write(
        &source_path,
        source.replace("SUMMARY:LSP paper", "SUMMARY:Changed externally"),
    )
    .unwrap();
    let (canonical, progress) = receive_workspace_edit(&mut peer, "Changed externally");
    let (token, message) = receive_progress_end(&mut peer);
    assert_eq!(message.as_deref(), Some("ICS changes loaded"));
    assert!(progress.iter().any(|progress| {
        progress["params"]["token"] == token
            && progress["params"]["value"]["kind"] == "begin"
            && progress["params"]["value"]["message"] == "Updating Markdown from ICS"
    }));
    assert!(canonical.contains("- [x] -2026-09-10 Changed externally"));

    peer.send(json!({
        "jsonrpc": "2.0",
        "method": "textDocument/didChange",
        "params": {
            "textDocument": {"uri": uri, "version": 5},
            "contentChanges": [{"text": canonical}]
        }
    }));
    // Reject an inbound update: reloading tasks.md must still recover the
    // accepted document, without losing the buffer that failed to refresh.
    let source = fs::read_to_string(&source_path).unwrap();
    fs::write(
        &source_path,
        source.replace("SUMMARY:Changed externally", "SUMMARY:Rejected update"),
    )
    .unwrap();
    let (accepted, _) = receive_workspace_edit_result(&mut peer, "Rejected update", false);
    receive_progress_end(&mut peer);
    assert_eq!(fs::read_to_string(session.tasks_path()).unwrap(), accepted);
    assert_eq!(
        fs::read_to_string(session.path().join("unaccepted.md")).unwrap(),
        canonical
    );

    // Saving the stale buffer rewrites the file. The out-of-sync guard must
    // restore it again so the instruction to reload remains actionable.
    fs::write(session.tasks_path(), &canonical).unwrap();
    peer.send(json!({
        "jsonrpc": "2.0",
        "method": "textDocument/didSave",
        "params": {"textDocument": {"uri": uri}, "text": canonical}
    }));
    loop {
        let message = peer.read();
        if message["method"] == "window/showMessage"
            && message["params"]["message"]
                .as_str()
                .is_some_and(|text| text.contains("live document is out of sync"))
        {
            break;
        }
    }
    assert_eq!(fs::read_to_string(session.tasks_path()).unwrap(), accepted);
    assert_eq!(
        fs::read_to_string(session.path().join("unaccepted.md")).unwrap(),
        canonical
    );
    peer.send(json!({
        "jsonrpc": "2.0",
        "method": "textDocument/didChange",
        "params": {
            "textDocument": {"uri": uri, "version": 6},
            "contentChanges": [{"text": accepted}]
        }
    }));
    peer.send(json!({
        "jsonrpc": "2.0",
        "id": 50,
        "method": "workspace/executeCommand",
        "params": {"command": "todomd.changeView", "arguments": []}
    }));
    loop {
        let message = peer.read();
        if message["method"] == "window/showMessageRequest" {
            assert!(
                message["params"]["actions"]
                    .as_array()
                    .unwrap()
                    .iter()
                    .any(|action| action["title"] == "flat")
            );
            peer.send(json!({
                "jsonrpc": "2.0",
                "id": message["id"],
                "result": {"title": "flat"}
            }));
            break;
        }
    }
    let (flat, _) = receive_workspace_edit(&mut peer, "@Postgrad");
    assert!(!flat.contains("# Postgrad"));
    let response = read_response(&mut peer, 50);
    assert_eq!(response["result"], Value::Null);
    assert_eq!(case.hooks(), "apply\napply\n");

    peer.send(json!({
        "jsonrpc": "2.0",
        "method": "textDocument/didChange",
        "params": {
            "textDocument": {"uri": uri, "version": 7},
            "contentChanges": [{"text": flat}]
        }
    }));
    peer.send(json!({
        "jsonrpc": "2.0",
        "id": 51,
        "method": "workspace/executeCommand",
        "params": {"command": "todomd.changeView", "arguments": []}
    }));
    loop {
        let message = peer.read();
        if message["method"] == "window/showMessageRequest" {
            peer.send(json!({
                "jsonrpc": "2.0",
                "id": message["id"],
                "error": {"code": -32601, "message": "Method not found"}
            }));
            break;
        }
    }
    let (default_view, _) = receive_workspace_edit(&mut peer, "# Postgrad");
    let response = read_response(&mut peer, 51);
    assert_eq!(response["result"], Value::Null);
    assert_eq!(case.hooks(), "apply\napply\n");

    peer.send(json!({
        "jsonrpc": "2.0",
        "method": "textDocument/didChange",
        "params": {
            "textDocument": {"uri": uri, "version": 8},
            "contentChanges": [{"text": default_view}]
        }
    }));
    peer.send(json!({
        "jsonrpc": "2.0",
        "method": "textDocument/didClose",
        "params": {"textDocument": {"uri": uri}}
    }));
    peer.send(json!({"jsonrpc": "2.0", "id": 99, "method": "shutdown"}));
    while peer.read()["id"] != 99 {}
    peer.send(json!({"jsonrpc": "2.0", "method": "exit"}));
    drop(peer);
    let output = child.wait_with_output().unwrap();
    assert!(output.status.success(), "{}", output_text(&output));
}

#[test]
fn lsp_reconciles_while_hooks_run_and_serializes_queued_hooks() {
    let case = Case::new(0);
    let mut config = Config::load(Some(&case.config)).unwrap();
    let release = case._root.path().join("release-hook");
    let hook = case._root.path().join("slow-hook");
    write_executable(
        &hook,
        "#!/bin/sh\nfirst=false\n[ -e \"$1\" ] || first=true\nprintf 'start\\n' >> \"$1\"\nwhile [ ! -e \"$2\" ]; do sleep 0.02; done\nprintf 'end\\n' >> \"$1\"\nif $first; then exit 1; fi\n",
    );
    config.hooks.after_apply = Some(vec![
        "sh".into(),
        hook.to_string_lossy().into_owned(),
        case.hook_log.to_string_lossy().into_owned(),
        release.to_string_lossy().into_owned(),
    ]);
    let lists = vec!["Postgrad".to_owned()];
    let rendered = edit::render_lists(&config, &lists, Scope::Active).unwrap();
    let recovery = repository::load_lists(&config, &lists, Scope::All)
        .unwrap()
        .0;
    let metadata = SessionMetadata {
        format_version: SESSION_FORMAT_VERSION,
        view: config.view(None).unwrap(),
        config,
        lists,
        scope: Scope::Active,
        hooks_enabled: true,
    };
    let session = Session::create(&rendered, &metadata, &recovery).unwrap();
    let uri = format!("file://{}", session.tasks_path().display());
    let mut child = Command::new(env!("CARGO_BIN_EXE_todomd"))
        .arg("lsp")
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .unwrap();
    let mut peer = LspPeer {
        stdin: child.stdin.take().unwrap(),
        stdout: BufReader::new(child.stdout.take().unwrap()),
    };
    peer.send(json!({
        "jsonrpc": "2.0", "id": 1, "method": "initialize",
        "params": {"capabilities": {
            "workspace": {"applyEdit": true, "workspaceEdit": {"documentChanges": true}},
            "window": {"workDoneProgress": true}
        }}
    }));
    read_response(&mut peer, 1);
    peer.send(json!({"jsonrpc": "2.0", "method": "initialized", "params": {}}));
    peer.send(json!({
        "jsonrpc": "2.0", "method": "textDocument/didOpen",
        "params": {"textDocument": {
            "uri": uri, "languageId": "markdown", "version": 1, "text": rendered.markdown
        }}
    }));

    let edited = rendered.markdown.replace("Write paper draft", "First save");
    send_buffer_change(&mut peer, &uri, 2, &edited);
    send_buffer_save(&mut peer, &uri);
    let (canonical, _) = receive_workspace_edit_checked(&mut peer, "First save", true, Some(2));
    send_buffer_change(&mut peer, &uri, 3, &canonical);
    loop {
        let message = peer.read();
        if message["method"] == "window/workDoneProgress/create" {
            peer.send(json!({"jsonrpc": "2.0", "id": message["id"], "result": null}));
        } else if message["method"] == "$/progress"
            && message["params"]["value"]["message"] == "Running after_apply hook"
        {
            break;
        }
    }

    // A watchdog releases a regressed blocking hook, turning deadlock into a
    // bounded failure. The test must reconcile before this fallback fires.
    let timed_out = Arc::new(AtomicBool::new(false));
    let watchdog_timeout = Arc::clone(&timed_out);
    let watchdog_release = release.clone();
    let watchdog = thread::spawn(move || {
        let deadline = Instant::now() + Duration::from_secs(5);
        while !watchdog_release.exists() {
            if Instant::now() >= deadline {
                watchdog_timeout.store(true, Ordering::Relaxed);
                fs::write(&watchdog_release, "").unwrap();
                break;
            }
            thread::sleep(Duration::from_millis(10));
        }
    });

    let edited = canonical.replace("First save", "Second save");
    send_buffer_change(&mut peer, &uri, 4, &edited);
    send_buffer_save(&mut peer, &uri);
    let (canonical, _) = receive_workspace_edit_checked(&mut peer, "Second save", true, Some(4));
    send_buffer_change(&mut peer, &uri, 5, &canonical);

    // Source watching must also keep working during a hook, and may not start
    // another after_apply for an inbound update.
    let source_path = case.calendars.join("Postgrad/write.ics");
    let source = fs::read_to_string(&source_path).unwrap();
    fs::write(
        &source_path,
        source.replace("SUMMARY:Second save", "SUMMARY:Inbound during hook"),
    )
    .unwrap();
    let (canonical, _) =
        receive_workspace_edit_checked(&mut peer, "Inbound during hook", true, Some(5));
    receive_progress_end(&mut peer);
    send_buffer_change(&mut peer, &uri, 6, &canonical);
    let edited = canonical.replace("Inbound during hook", "Third save");
    send_buffer_change(&mut peer, &uri, 7, &edited);

    // At least one hook has actually reached the shell, and the second must
    // remain queued until the first exits.
    let deadline = Instant::now() + Duration::from_secs(1);
    while !case.hook_log.exists() && Instant::now() < deadline {
        thread::sleep(Duration::from_millis(10));
    }
    let blocked_log = case.hooks();
    fs::write(&release, "").unwrap();
    watchdog.join().unwrap();
    assert!(
        !timed_out.load(Ordering::Relaxed),
        "reconciliation blocked behind a hook"
    );
    assert_eq!(blocked_log, "start\n", "hooks overlapped");

    // A failed first hook reports its error without poisoning reconciliation
    // or stopping the queued second hook.
    let mut ended = 0;
    let mut reported_failure = false;
    while ended < 2 || !reported_failure {
        let message = peer.read();
        if message["method"] == "window/workDoneProgress/create" {
            peer.send(json!({"jsonrpc": "2.0", "id": message["id"], "result": null}));
        } else if message["method"] == "$/progress" && message["params"]["value"]["kind"] == "end" {
            ended += 1;
        } else if message["method"] == "window/showMessage" && message["params"]["type"] == 1 {
            assert!(
                message["params"]["message"]
                    .as_str()
                    .unwrap()
                    .contains("after_apply hook exited unsuccessfully")
            );
            reported_failure = true;
        }
    }
    assert_eq!(case.hooks(), "start\nend\nstart\nend\n");
    send_buffer_save(&mut peer, &uri);
    let (canonical, events) =
        receive_workspace_edit_checked(&mut peer, "Third save", true, Some(7));
    assert_hook_follows_workspace_edit(&mut peer, &events);
    assert!(
        fs::read_to_string(&source_path)
            .unwrap()
            .contains("SUMMARY:Third save")
    );
    assert_eq!(case.hooks(), "start\nend\nstart\nend\nstart\nend\n");
    send_buffer_change(&mut peer, &uri, 8, &canonical);
    peer.send(json!({"jsonrpc": "2.0", "method": "textDocument/didClose", "params": {"textDocument": {"uri": uri}}}));
    peer.send(json!({"jsonrpc": "2.0", "id": 99, "method": "shutdown"}));
    read_response(&mut peer, 99);
    peer.send(json!({"jsonrpc": "2.0", "method": "exit"}));
    drop(peer);
    let output = child.wait_with_output().unwrap();
    assert!(output.status.success(), "{}", output_text(&output));
}

fn send_buffer_change(peer: &mut LspPeer, uri: &str, version: i32, text: &str) {
    peer.send(json!({
        "jsonrpc": "2.0", "method": "textDocument/didChange",
        "params": {
            "textDocument": {"uri": uri, "version": version},
            "contentChanges": [{"text": text}]
        }
    }));
}

fn send_buffer_save(peer: &mut LspPeer, uri: &str) {
    peer.send(json!({
        "jsonrpc": "2.0", "method": "textDocument/didSave",
        "params": {"textDocument": {"uri": uri}}
    }));
}

fn read_response(peer: &mut LspPeer, id: u64) -> Value {
    loop {
        let message = peer.read();
        if message["id"] == id {
            return message;
        }
    }
}

fn receive_workspace_edit(peer: &mut LspPeer, expected: &str) -> (String, Vec<Value>) {
    receive_workspace_edit_result(peer, expected, true)
}

fn receive_workspace_edit_result(
    peer: &mut LspPeer,
    expected: &str,
    applied: bool,
) -> (String, Vec<Value>) {
    receive_workspace_edit_checked(peer, expected, applied, None)
}

fn receive_workspace_edit_checked(
    peer: &mut LspPeer,
    expected: &str,
    applied: bool,
    version: Option<i32>,
) -> (String, Vec<Value>) {
    let mut events = Vec::new();
    for _ in 0..32 {
        let message = peer.read();
        if message["method"] == "window/workDoneProgress/create" {
            peer.send(json!({"jsonrpc": "2.0", "id": message["id"], "result": null}));
            continue;
        }
        if matches!(
            message["method"].as_str(),
            Some("$/progress" | "window/showMessage")
        ) {
            events.push(message);
            continue;
        }
        if message["method"] != "workspace/applyEdit" {
            continue;
        }
        if let Some(version) = version {
            assert_eq!(
                message["params"]["edit"]["documentChanges"][0]["textDocument"]["version"],
                version
            );
        }
        let new_text = message["params"]["edit"]["documentChanges"][0]["edits"][0]["newText"]
            .as_str()
            .unwrap()
            .to_owned();
        assert!(new_text.contains(expected));
        peer.send(json!({
            "jsonrpc": "2.0",
            "id": message["id"],
            "result": {"applied": applied}
        }));
        return (new_text, events);
    }
    panic!("server did not send a workspace edit");
}

fn assert_hook_follows_workspace_edit(peer: &mut LspPeer, earlier_events: &[Value]) {
    assert!(!earlier_events.iter().any(|event| {
        event["method"] == "$/progress"
            && event["params"]["value"]["message"] == "Running after_apply hook"
    }));

    let mut applied_message = false;
    let mut progress_started = false;
    for _ in 0..16 {
        let message = peer.read();
        if message["method"] == "window/workDoneProgress/create" {
            peer.send(json!({"jsonrpc": "2.0", "id": message["id"], "result": null}));
        } else if message["method"] == "window/showMessage"
            && message["params"]["message"]
                .as_str()
                .is_some_and(|text| text.starts_with("todomd: changes applied"))
        {
            applied_message = true;
        } else if message["method"] == "$/progress"
            && message["params"]["value"]["kind"] == "begin"
            && message["params"]["value"]["message"] == "Running after_apply hook"
        {
            assert!(applied_message);
            progress_started = true;
        } else if message["method"] == "$/progress"
            && message["params"]["value"]["kind"] == "end"
            && message["params"]["value"]["message"] == "after_apply hook finished"
        {
            assert!(progress_started);
            return;
        }
    }
    panic!("server did not finish after_apply progress");
}

fn receive_progress_end(peer: &mut LspPeer) -> (Value, Option<String>) {
    for _ in 0..16 {
        let message = peer.read();
        if message["method"] == "window/workDoneProgress/create" {
            peer.send(json!({"jsonrpc": "2.0", "id": message["id"], "result": null}));
            continue;
        }
        if message["method"] == "$/progress" && message["params"]["value"]["kind"] == "end" {
            return (
                message["params"]["token"].clone(),
                message["params"]["value"]["message"]
                    .as_str()
                    .map(str::to_owned),
            );
        }
    }
    panic!("server did not end work-done progress");
}

struct LspPeer {
    stdin: ChildStdin,
    stdout: BufReader<ChildStdout>,
}

impl LspPeer {
    fn send(&mut self, message: Value) {
        let body = serde_json::to_vec(&message).unwrap();
        write!(self.stdin, "Content-Length: {}\r\n\r\n", body.len()).unwrap();
        self.stdin.write_all(&body).unwrap();
        self.stdin.flush().unwrap();
    }

    fn read(&mut self) -> Value {
        let mut content_length = None;
        loop {
            let mut line = String::new();
            self.stdout.read_line(&mut line).unwrap();
            assert!(!line.is_empty(), "LSP server closed its output");
            if line == "\r\n" {
                break;
            }
            if let Some(value) = line.strip_prefix("Content-Length: ") {
                content_length = Some(value.trim().parse::<usize>().unwrap());
            }
        }
        let mut body = vec![0; content_length.expect("LSP message has a content length")];
        self.stdout.read_exact(&mut body).unwrap();
        serde_json::from_slice(&body).unwrap()
    }
}

fn fixture_root() -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("tests/fixtures/calendars")
}

fn copy_tree(source: &Path, destination: &Path) {
    fs::create_dir(destination).unwrap();
    for entry in fs::read_dir(source).unwrap() {
        let entry = entry.unwrap();
        let destination = destination.join(entry.file_name());
        if entry.file_type().unwrap().is_dir() {
            copy_tree(&entry.path(), &destination);
        } else {
            fs::copy(entry.path(), destination).unwrap();
        }
    }
}

fn write_executable(path: &Path, contents: &str) {
    fs::write(path, contents).unwrap();
    fs::set_permissions(path, fs::Permissions::from_mode(0o700)).unwrap();
}

fn output_text(output: &Output) -> String {
    format!(
        "{}{}",
        String::from_utf8_lossy(&output.stdout),
        String::from_utf8_lossy(&output.stderr)
    )
}
