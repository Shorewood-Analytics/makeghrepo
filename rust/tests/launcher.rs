use makeghrepo::{catalog, github::policies};
use std::process::Command;

#[test]
fn management_commands_with_missing_operands_are_offline_errors() {
    for command in ["adopt", "sync", "status", "triage", "pull"] {
        let result = Command::new(env!("CARGO_BIN_EXE_makeghrepo"))
            .env("MAKEGHREPO_API_URL", "invalid endpoint")
            .arg(command)
            .output()
            .unwrap();
        assert!(!result.status.success());
        assert!(String::from_utf8_lossy(&result.stderr).contains("Expected"));
    }
}

#[test]
fn adoption_preserves_the_existing_project_and_updates_only_owned_files() {
    let work = tempfile::tempdir().unwrap();
    let root = work.path().join("existing");
    let repo = git2::Repository::init(&root).unwrap();
    repo.set_head("refs/heads/review").unwrap();
    std::fs::write(root.join("Justfile"), "mine:\n    echo existing\n").unwrap();
    let signature = git2::Signature::now("Test", "test@example.invalid").unwrap();
    let mut index = repo.index().unwrap();
    index.add_path(std::path::Path::new("Justfile")).unwrap();
    index.write().unwrap();
    let tree = repo.find_tree(index.write_tree().unwrap()).unwrap();
    repo.commit(Some("HEAD"), &signature, &signature, "Start", &tree, &[])
        .unwrap();
    makeghrepo::update::run(&root, Some("python"), false).unwrap();
    assert!(!root.join(".makeghrepo.json").exists());
    makeghrepo::update::run(&root, Some("python"), true).unwrap();
    assert_eq!(
        std::fs::read_to_string(root.join("Justfile")).unwrap(),
        "mine:\n    echo existing\n"
    );
    assert!(!root.join(".github").exists());
    assert!(!root.join("src").exists());
    let output = Command::new(env!("CARGO_BIN_EXE_makeghrepo"))
        .arg("sync")
        .arg(&root)
        .output()
        .unwrap();
    assert!(output.status.success());
    let json: serde_json::Value = serde_json::from_slice(&output.stdout).unwrap();
    assert_eq!(json["changes"], serde_json::json!([]));
    assert_eq!(
        json["preserved_local_edits"],
        serde_json::json!(["Justfile"])
    );
}

#[test]
fn every_profile_is_independent_and_the_launch_path_needs_no_subprocesses() {
    let parent = tempfile::tempdir().unwrap();
    for profile in catalog::PROFILES {
        let destination = parent.path().join(profile);
        let result = Command::new(env!("CARGO_BIN_EXE_makeghrepo"))
            .env("PATH", "")
            .args(["new-tool", profile, "--render"])
            .arg(&destination)
            .output()
            .unwrap();
        assert!(
            result.status.success(),
            "{profile}: {}",
            String::from_utf8_lossy(&result.stderr)
        );
        for path in [
            "Justfile",
            "language.just",
            "mise.toml",
            "openapi.json",
            "web/app.wasm",
            "compose.yaml",
            ".makeghrepo.json",
            ".github/workflows/ci.yml",
            "docs/new-tool.1",
            "web/index.html",
        ] {
            assert!(destination.join(path).is_file(), "{profile} missing {path}");
        }
        assert_eq!(destination.join("Cargo.toml").is_file(), *profile == "rust");
        assert_eq!(
            destination.join("Package.swift").is_file(),
            *profile == "swift"
        );
        let bytes = std::fs::read(destination.join("web/app.wasm")).unwrap();
        assert!(bytes.starts_with(b"\0asm"));
        assert!(!destination.join(".git").exists());
        assert!(!destination.join(".data").exists());
        let raw = catalog::bundle(profile).unwrap();
        assert!(catalog::personalize(profile, "hello", b"{}").is_err());
        assert!(catalog::personalize(profile, "../bad", raw).is_err());
        assert!(catalog::render(&Default::default(), &destination).is_err());
    }
}

#[test]
fn protection_includes_feature_branches_and_no_bypasses() {
    let [all, main] = policies();
    assert_eq!(all["conditions"]["ref_name"]["include"][0], "~ALL");
    assert_eq!(
        main["conditions"]["ref_name"]["include"][0],
        "~DEFAULT_BRANCH"
    );
    for rule in [all, main] {
        assert_eq!(rule["enforcement"], "active");
        assert_eq!(rule["bypass_actors"], serde_json::json!([]));
    }
}
