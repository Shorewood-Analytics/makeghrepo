use std::fs;
use std::path::Path;
use std::process::{Command, Output};

fn binary() -> Command {
    Command::new(env!("CARGO_BIN_EXE_makeghrepo"))
}

fn output_text(output: &Output) -> String {
    format!(
        "{}{}",
        String::from_utf8_lossy(&output.stdout),
        String::from_utf8_lossy(&output.stderr)
    )
}

#[test]
fn help_lists_every_registry_language() {
    let output = binary().arg("--help").env("PATH", "").output().unwrap();
    assert!(output.status.success(), "{}", output_text(&output));
    let text = output_text(&output);
    let registry = Path::new(env!("CARGO_MANIFEST_DIR")).join("src/makeghrepo/langs");
    for entry in fs::read_dir(registry).unwrap() {
        let path = entry.unwrap().path();
        if path.extension().is_some_and(|ext| ext == "toml") {
            assert!(text.contains(path.file_stem().unwrap().to_str().unwrap()));
        }
    }
}

#[test]
fn offline_render_normalizes_names_and_keeps_files_inside_destination() {
    let temp = tempfile::tempdir().unwrap();
    for (raw, normalized) in [("My Repo", "my_repo"), ("../../escaped", "escaped")] {
        let dest = temp.path().join(normalized);
        let output = binary()
            .args([raw, "python", "--render"])
            .arg(&dest)
            .env("PATH", "")
            .output()
            .unwrap();
        assert!(output.status.success(), "{}", output_text(&output));
        assert!(dest.join(format!("src/{normalized}/__init__.py")).is_file());
    }
    assert!(!temp.path().join("escaped/__init__.py").exists());
}

#[test]
fn invalid_offline_inputs_write_nothing() {
    let temp = tempfile::tempdir().unwrap();
    for args in [
        vec!["..", "python"],
        vec!["7up", "rust"],
        vec!["sample", "python", "--owner", "../other"],
    ] {
        let dest = temp.path().join("output");
        let output = binary()
            .args(args)
            .arg("--render")
            .arg(&dest)
            .env("PATH", "")
            .output()
            .unwrap();
        assert!(!output.status.success(), "{}", output_text(&output));
        assert!(!dest.exists());
    }
}

#[test]
fn every_snapshot_matches_the_shared_templates() {
    let snapshots = Path::new(env!("CARGO_MANIFEST_DIR")).join("tests/golden");
    let mut cases = 0;
    for entry in fs::read_dir(snapshots).unwrap() {
        let file = entry.unwrap().path();
        if file.extension().is_none_or(|s| s != "golden") {
            continue;
        }
        let combo = file.file_stem().unwrap();
        let output = binary()
            .args(["--snapshot", "--combo"])
            .arg(combo)
            .env("PATH", "")
            .output()
            .unwrap();
        assert!(output.status.success(), "{}", output_text(&output));
        assert!(
            output.stdout == fs::read(&file).unwrap(),
            "render differs for {combo:?}"
        );
        cases += 1;
    }
    assert!(cases > 0);
}

#[test]
fn dry_run_and_invalid_input_never_require_credentials() {
    let dir = tempfile::tempdir().unwrap();
    let base = dir.path().join("projects");
    let call = |args: &[&str]| {
        binary()
            .args(args)
            .env_remove("GH_TOKEN")
            .env_remove("GITHUB_TOKEN")
            .env("PATH", "")
            .env("MAKEGHREPO_DIR", &base)
            .env("MAKEGHREPO_OWNER", "Example-Org")
            .output()
            .unwrap()
    };
    let plan = call(&["My Repo", "Py", "python", "rs", "-np", "--lib"]);
    assert!(plan.status.success(), "{}", output_text(&plan));
    for expected in [
        "my-repo",
        "python, rust",
        "private",
        "Example-Org",
        "Unverified",
    ] {
        assert!(output_text(&plan).contains(expected));
    }
    for args in [
        vec!["--dry-run", "--render", "preview"],
        vec!["demo", "unknown"],
        vec!["demo", "--lib"],
        vec!["demo", "--year", "2026"],
        vec!["demo", "--dry-run", "--combo", "rust"],
        vec!["demo", "--owner", "../no"],
    ] {
        let output = call(&args);
        assert!(!output.status.success());
        assert!(!output_text(&output).contains("set GH_TOKEN"));
    }
    assert!(output_text(&call(&["demo"])).contains("set GH_TOKEN"));
    assert!(!base.exists());
}

#[test]
fn repository_names_and_github_commands_coexist() {
    for name in ["pr", "branch", "github"] {
        let temp = tempfile::tempdir().unwrap();
        let output = binary()
            .args([name, "rust", "-n"])
            .env("MAKEGHREPO_DIR", temp.path())
            .env("PATH", "")
            .output()
            .unwrap();
        assert!(output.status.success(), "{}", output_text(&output));
        assert!(output_text(&output).contains(&format!("Project: {name}\n")));
    }
    for args in [
        vec!["pr", "open", "--help"],
        vec!["github", "pr", "open", "--help"],
        vec!["pr", "help", "open"],
        vec!["github", "help", "pr", "open"],
    ] {
        let output = binary().args(args).env("PATH", "").output().unwrap();
        assert!(output.status.success());
        assert!(output_text(&output).contains("--head"));
    }
}

#[test]
fn resume_plan_uses_the_actual_marker_and_checks_conflicts_offline() {
    let temp = tempfile::tempdir().unwrap();
    let git = temp.path().join("existing/.git");
    fs::create_dir_all(&git).unwrap();
    let marker = git.join("makeghrepo.json");
    let original = br#"{"schema":1,"owner":"acme","name":"existing","private":true,"languages":["python"],"lib":true,"license":"MIT","commit_message":"First pass","project":"number:7","pending_merge_policy":{"merge_methods":["rebase"]}}"#;
    fs::write(&marker, original).unwrap();
    let run = |extra: &[&str]| {
        binary()
            .args(["existing", "-n"])
            .args(extra)
            .env("MAKEGHREPO_DIR", temp.path())
            .env("PATH", "")
            .env_remove("MAKEGHREPO_OWNER")
            .output()
            .unwrap()
    };
    let plan = run(&[]);
    assert!(plan.status.success(), "{}", output_text(&plan));
    for expected in [
        "acme/existing",
        "private",
        "python",
        "number:7",
        "First pass",
        "rebase",
        "MIT",
    ] {
        assert!(output_text(&plan).contains(expected));
    }
    for flags in [
        vec!["--project", "none"],
        vec!["--required-approvals", "1"],
        vec!["--commit-message", "Change the past"],
    ] {
        assert!(!run(&flags).status.success());
    }
    assert_eq!(fs::read(marker).unwrap(), original);
}

#[test]
fn name_mode_rejects_accidental_bootstrap_options() {
    let temp = tempfile::tempdir().unwrap();
    for options in [
        vec!["--random-name", "--merge-methods", "rebase"],
        vec!["--random-name", "--owner", "acme"],
        vec!["--random-name", "my-repo"],
        vec!["--available", "my-repo"],
    ] {
        let output = binary()
            .args(options)
            .env_clear()
            .env("MAKEGHREPO_DIR", temp.path().join("absent"))
            .env("PATH", "")
            .output()
            .unwrap();
        assert!(!output.status.success());
        assert!(
            !output_text(&output).contains("set GH_TOKEN"),
            "{}",
            output_text(&output)
        );
    }
    assert!(!temp.path().join("absent").exists());
}
