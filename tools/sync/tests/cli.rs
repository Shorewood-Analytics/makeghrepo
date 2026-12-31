#![cfg(unix)]
use serde_json::Value;
use std::{
    fs,
    os::unix::fs::{PermissionsExt, symlink},
    path::Path,
    process::Command,
};
use tempfile::tempdir;

fn script(root: &Path, name: &str, body: &str) {
    let file = root.join(name);
    fs::write(&file, format!("#!/bin/sh\nset -eu\n{body}")).unwrap();
    fs::set_permissions(file, fs::Permissions::from_mode(0o700)).unwrap();
}
fn run(root: &Path, args: &[&str], success: bool) -> Value {
    let out = Command::new(env!("CARGO_BIN_EXE_makeghrepo-sync"))
        .current_dir(root)
        .env("HOME", root)
        .env("FIXTURE", root)
        .env(
            "PATH",
            format!("{}:{}", root.display(), std::env::var("PATH").unwrap()),
        )
        .args(["--repo", "Test/One", "--json"])
        .args(args)
        .output()
        .unwrap();
    assert_eq!(out.status.success(), success, "{:?}", out);
    serde_json::from_slice(&out.stdout).unwrap()
}
#[test]
fn paged_inventory_and_revalidation() {
    let dir = tempdir().unwrap();
    let root = dir.path();
    fs::create_dir(root.join("cache")).unwrap();
    script(
        root,
        "gh",
        r#"
case "$*" in
  *graphql*)
    case "$*" in
      *cursor=more*) next=false ;;
      *) next=true ;;
    esac
    printf 'HTTP/2 200 OK\n\n'
    echo '{"data":{"repository":{"nameWithOwner":"Test/One","pullRequest":{"state":"OPEN","headRefOid":"abc","isDraft":true,"mergeStateStatus":"DRAFT","reviewDecision":"CHANGES_REQUESTED","statusCheckRollup":{"state":"FAILURE","contexts":{"pageInfo":{"hasNextPage":'"$next"',"endCursor":"more"},"nodes":[{"name":"ci","status":"COMPLETED","conclusion":"FAILURE"}]}}}}}}' ;;
  *"If-None-Match: cached"*)
    echo hit >> hits
    printf 'HTTP/2 304 Not Modified\n\n'
    exit 1 ;;
  *page=2*)
    printf 'HTTP/2 200 OK\nETag: cached\n\n'
    echo '[{"number":2,"title":"PR","pr":true,"updated_at":"2020-01-01T00:00:00Z"}]' ;;
  *"GET https://api.github.com/repos/test/one/issues"*)
    printf 'HTTP/2 200 OK\nETag: cached\nLink: <https://api.github.com/repositories/42/issues?page=2>; rel="next"\n\n'
    echo '[{"number":1,"title":"issue","pr":false,"updated_at":"2020-01-01T00:00:00Z"}]' ;;
  *) exit 2 ;;
esac
"#,
    );
    let args = ["--cache", "cache", "--repo", "test/one"];
    let report = run(root, &args, true);
    let items = &report["remote"];
    assert_eq!(items[0]["kind"], "issues");
    assert_eq!(
        items[1]["pull"]["statusCheckRollup"]["contexts"]["nodes"]
            .as_array()
            .unwrap()
            .len(),
        2
    );
    assert!(
        items[1]["labels"]
            .as_array()
            .unwrap()
            .contains(&Value::from("changes requested"))
    );
    assert_eq!(&run(root, &args, true)["remote"], items);
    assert_eq!(fs::read_to_string(root.join("hits")).unwrap(), "hit\nhit\n");
    assert_eq!(fs::read_dir(root.join("cache")).unwrap().count(), 1);
}
#[test]
fn api_failure_blocks_clone_and_hides_diagnostics() {
    let d = tempdir().unwrap();
    script(
        d.path(),
        "gh",
        "echo fake-secret >&2; printf 'HTTP/2 403 Forbidden\\nRetry-After: 60\\n\\n{}'; exit 1",
    );
    let report = run(d.path(), &["--target", ".", "--apply"], false);
    assert!(report["remote_error"].is_string());
    assert!(!report.to_string().contains("fake-secret"));
    assert!(!d.path().join("test").exists());
}
#[test]
fn no_effect_plan_and_symlink_refusal() {
    let d = tempdir().unwrap();
    let root = d.path();
    script(root, "gh", "touch called; exit 1");
    let flags = ["--dry-run", "--target", "."];
    assert_eq!(run(root, &flags, true)["checkout"], "would clone");
    assert!(!root.join("test").exists() && !root.join("called").exists());
    symlink(root, root.join("test")).unwrap();
    assert_eq!(run(root, &flags, false)["local_error"], "refusing symlink");
}

fn git(root: &Path, args: &[&str]) -> String {
    let out = Command::new("git")
        .current_dir(root)
        .env("HOME", root)
        .args([
            "-c",
            "user.name=fixture",
            "-c",
            "user.email=test@example.invalid",
            "-c",
            "commit.gpgsign=false",
        ])
        .args(args)
        .output()
        .unwrap();
    assert!(out.status.success(), "{:?}", out);
    String::from_utf8(out.stdout).unwrap()
}
#[test]
fn clone_fetch_dirty_and_wrong_origin() {
    let d = tempdir().unwrap();
    let root = d.path();
    let upstream = root.join("upstream");
    git(root, &["init", "-b", "main", "upstream"]);
    git(&upstream, &["commit", "--allow-empty", "-m", "first"]);
    script(root, "gh", "printf 'HTTP/2 200 OK\\n\\n[]'");
    // Redirect transport only to the disposable fixture. Forbid networking.
    script(
        root,
        "git",
        r#"
export GIT_ALLOW_PROTOCOL=file
PATH=${PATH#*:}
case " $* " in
  *" clone "*|*" fetch "*) exec git -c "url.file://$FIXTURE/upstream.insteadOf=https://github.com/test/one.git" "$@" ;;
  *) exec git "$@" ;;
esac
"#,
    );
    let args = ["--target", ".", "--apply"];
    let path = root.join("test/one");
    assert_eq!(
        run(root, &["--target", "."], true)["checkout"],
        "would clone"
    );
    assert!(!path.exists());
    assert_eq!(run(root, &args, true)["checkout"], "cloned");
    let first = git(&path, &["rev-parse", "HEAD"]);
    git(&upstream, &["commit", "--allow-empty", "-m", "second"]);
    let second = git(&upstream, &["rev-parse", "HEAD"]);
    let work = path.join("mine");
    fs::write(&work, "important").unwrap();
    assert_eq!(run(root, &args, true)["checkout"], "dirty, skipped");
    assert_eq!(fs::read_to_string(&work).unwrap(), "important");
    assert_eq!(git(&path, &["rev-parse", "origin/main"]), first);
    git(&path, &["add", "mine"]);
    assert_eq!(run(root, &args, true)["checkout"], "dirty, skipped");
    git(&path, &["commit", "-m", "local"]);
    let local = git(&path, &["rev-parse", "HEAD"]);
    for _ in 0..2 {
        assert_eq!(run(root, &args, true)["checkout"], "fetched remote refs");
        assert_eq!(git(&path, &["rev-parse", "origin/main"]), second);
        assert_eq!(git(&path, &["rev-parse", "HEAD"]), local);
    }
    git(
        &path,
        &[
            "remote",
            "set-url",
            "origin",
            "https://github.com/other/repo.git",
        ],
    );
    assert!(run(root, &args, false)["local_error"].is_string());
}
