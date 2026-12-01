//! Local git operations, by shelling out to `git` (hooks and signing are honored).

use std::fs;
use std::io::Write;
use std::path::Path;
use std::process::Command;

use base64::Engine;
use regex::Regex;
use serde::{Deserialize, Serialize};
use serde_json::{Map, Value};
use tempfile::NamedTempFile;

pub const MARKER: &str = "makeghrepo.json"; // lives inside .git, so it is never committed or pushed

/// Same pattern as the `repo` job in the generated ci.yml.
pub const JUNK_PATTERN: &str =
    r"(?i)(^|/)(\.DS_Store|\.env(\..+)?|[^/]+\.(db|sqlite3?|duckdb|pem|key|p12|pfx))$";

pub fn git(path: &Path, args: &[&str]) -> Result<String, String> {
    let mut cmd = git_command(path);
    output(&mut cmd, args)
}

fn git_command(path: &Path) -> Command {
    let mut cmd = Command::new("git");
    // A CLI invoked by a hook or from a worktree can inherit paths pointing
    // at that caller's repository. -C alone does not override those variables.
    for key in [
        "GIT_DIR",
        "GIT_WORK_TREE",
        "GIT_COMMON_DIR",
        "GIT_INDEX_FILE",
        "GIT_OBJECT_DIRECTORY",
        "GIT_ALTERNATE_OBJECT_DIRECTORIES",
        "GIT_NAMESPACE",
    ] {
        cmd.env_remove(key);
    }
    cmd.arg("-C")
        .arg(path)
        .env_remove("GH_TOKEN")
        .env_remove("GITHUB_TOKEN");
    cmd
}

fn output(cmd: &mut Command, args: &[&str]) -> Result<String, String> {
    let out = cmd.args(args).output().map_err(|e| format!("git: {e}"))?;
    if out.status.success() {
        Ok(String::from_utf8_lossy(&out.stdout).into_owned())
    } else {
        let err = String::from_utf8_lossy(&out.stderr);
        let msg = if err.trim().is_empty() {
            String::from_utf8_lossy(&out.stdout)
        } else {
            err
        };
        Err(format!("git {}\n{}", args.join(" "), msg.trim()))
    }
}

/// The paths CI would reject: OS junk, databases, private keys and .env files.
pub fn junk_files(names: &[String]) -> Vec<String> {
    let re = Regex::new(JUNK_PATTERN).expect("valid pattern");
    names
        .iter()
        .filter(|n| re.is_match(n) && !n.ends_with(".env.example"))
        .cloned()
        .collect()
}

/// Schema 1 is shared with the Python CLI. Older markers have no publication IDs.
#[derive(Deserialize, Serialize)]
pub struct Marker {
    pub schema: u32,
    pub name: String,
    pub owner: String,
    pub private: bool,
    pub languages: Vec<String>,
    #[serde(default)]
    pub lib: bool,
    #[serde(default = "legacy_license")]
    pub license: String,
    #[serde(default)]
    pub created_by: String,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub repository_id: Option<u64>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub creation_nonce: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub bootstrap_commit: Option<String>,
    #[serde(default = "default_commit_message")]
    pub commit_message: String,
    #[serde(default)]
    pub main_published: bool,
    #[serde(default)]
    pub project_creation_pending: bool,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub project_id: Option<String>,
    #[serde(default)]
    pub project: crate::projects::Selection,
    #[serde(default)]
    pub branch_policy: crate::rulesets::BranchPolicy,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub pending_merge_policy: Option<crate::merge_policy::MergePolicy>,
    #[serde(flatten)]
    pub extra: Map<String, Value>,
}

fn legacy_license() -> String {
    "MIT".into()
}

fn default_commit_message() -> String {
    "setup".into()
}

impl Marker {
    pub fn save(&self, path: &Path) -> Result<(), String> {
        let git_dir = path.join(".git");
        let save = || -> std::io::Result<()> {
            let mut tmp = NamedTempFile::new_in(&git_dir)?;
            serde_json::to_writer_pretty(&mut tmp, self)?;
            tmp.write_all(b"\n")?;
            tmp.as_file().sync_all()?;
            tmp.persist(git_dir.join(MARKER))?;
            fs::File::open(git_dir)?.sync_all()
        };
        save().map_err(|e| format!("saving marker in {}: {e}", path.display()))
    }

    pub fn read(path: &Path) -> Result<Self, String> {
        let file = path.join(".git").join(MARKER);
        if !file.symlink_metadata().is_ok_and(|m| m.is_file()) {
            return Err(format!(
                "{} has no regular .git/{MARKER} resume marker",
                path.display()
            ));
        }
        let bytes = fs::read(&file).map_err(|e| format!("{}: {e}", file.display()))?;
        let marker: Self =
            serde_json::from_slice(&bytes).map_err(|e| format!("invalid resume marker: {e}"))?;
        if marker.schema != 1 || !matches!(marker.license.as_str(), "MIT" | "none") {
            return Err("invalid schema or license in resume marker".into());
        }
        marker.branch_policy.validate()?;
        if let Some(policy) = &marker.pending_merge_policy {
            policy.validate()?;
        }
        Ok(marker)
    }
}

pub fn lock(path: &Path) -> Result<fs::File, String> {
    let git_dir = path.join(".git");
    if !git_dir.symlink_metadata().is_ok_and(|m| m.is_dir()) {
        return Err(format!("{} is not a makeghrepo checkout", path.display()));
    }
    let dir = fs::File::open(git_dir).map_err(|e| e.to_string())?;
    dir.try_lock()
        .map_err(|e| format!("cannot lock {} for bootstrap: {e}", path.display()))?;
    Ok(dir)
}

/// (name, email) from the user's global git config, or empty strings.
pub fn author_from_git_config() -> (String, String) {
    let get = |key: &str| {
        Command::new("git")
            .args(["config", "--global", "--get", key])
            .output()
            .ok()
            .filter(|o| o.status.success())
            .map(|o| String::from_utf8_lossy(&o.stdout).trim().to_string())
            .unwrap_or_default()
    };
    (get("user.name"), get("user.email"))
}

pub fn init(path: &Path) -> Result<(), String> {
    git(path, &["init", "-q", "-b", "main"]).map(|_| ())
}

/// Set commit identity on this repo only, if none is set at any config level.
pub fn ensure_identity(path: &Path, name: &str, email: &str) -> Result<(), String> {
    for (key, value) in [("user.name", name), ("user.email", email)] {
        if git(path, &["config", "--get", key]).is_err() {
            git(path, &["config", key, value])?;
        }
    }
    Ok(())
}

pub fn has_commits(path: &Path) -> Result<bool, String> {
    let out = git_command(path)
        .args(["rev-parse", "--verify", "--quiet", "HEAD"])
        .output()
        .map_err(|e| format!("git rev-parse: {e}"))?;
    match out.status.code() {
        Some(0) => Ok(true),
        Some(1) => Ok(false),
        _ => Err("cannot read HEAD in the local checkout".into()),
    }
}

/// `git add --all && git commit -m <message>`, refusing anything CI would reject.
pub fn commit_all(path: &Path, message: &str) -> Result<(), String> {
    git(path, &["add", "--all"])?;
    let staged: Vec<String> = git(path, &["diff", "--cached", "--name-only", "-z"])?
        .split_terminator('\0')
        .map(str::to_string)
        .collect();
    let junk = junk_files(&staged);
    if !junk.is_empty() {
        return Err(format!(
            "refusing to commit junk or secrets: {}",
            junk.join(", ")
        ));
    }
    git(path, &["commit", "-q", "-m", message]).map(|_| ())
}

/// Never stage or push later edits on a retry. A legacy unpublished checkout
/// must still be on its single, clean initial main commit.
pub fn bootstrap_head(path: &Path, expected: Option<&str>) -> Result<String, String> {
    let head = git(path, &["rev-parse", "--verify", "refs/heads/main^{commit}"])?;
    let head = head.trim();
    if git(path, &["symbolic-ref", "HEAD"])?.trim() != "refs/heads/main"
        || git(path, &["rev-list", "--count", head])?.trim() != "1"
        || !git(path, &["status", "--porcelain", "-z"])?.is_empty()
        || expected.is_some_and(|sha| sha != head)
    {
        return Err("initial publication requires the original, clean setup commit on main; inspect the local checkout".into());
    }
    let paths = git(
        path,
        &["ls-tree", "--full-tree", "-r", "-z", "--name-only", head],
    )?;
    let junk = junk_files(
        &paths
            .split_terminator('\0')
            .map(str::to_owned)
            .collect::<Vec<_>>(),
    );
    if !junk.is_empty() {
        return Err(format!(
            "refusing to publish junk or secrets: {}",
            junk.join(", ")
        ));
    }
    Ok(head.into())
}

fn transport(path: &Path, repo: &str, token: &str, args: &[&str]) -> Result<String, String> {
    validate_origin(path, repo)?;
    let mut cmd = git_command(path);
    let basic = base64::engine::general_purpose::STANDARD.encode(format!("x-access-token:{token}"));
    // The scoped header exists only in this child process. Redirecting a
    // credentialed push could publish into a renamed or transferred repo.
    cmd.args([
        "-c",
        "http.followRedirects=false",
        "--config-env=http.https://github.com/.extraHeader=MAKEGHREPO_GIT_AUTH",
    ])
    .env(
        "MAKEGHREPO_GIT_AUTH",
        format!("Authorization: Basic {basic}"),
    )
    .env("GIT_TERMINAL_PROMPT", "0")
    .env("GIT_TRACE_REDACT", "1");
    output(&mut cmd, args).map_err(|e| e.replace(&basic, "[redacted]").replace(token, "[redacted]"))
}

pub fn remote_has_main(path: &Path, repo: &str, token: &str) -> Result<bool, String> {
    transport(
        path,
        repo,
        token,
        &["ls-remote", "--heads", "origin", "refs/heads/main"],
    )
    .map(|s| !s.trim().is_empty())
}

pub fn push_main(path: &Path, repo: &str, token: &str, commit: &str) -> Result<(), String> {
    bootstrap_head(path, Some(commit))?;
    let refspec = format!("{commit}:refs/heads/main");
    transport(
        path,
        repo,
        token,
        &[
            "push",
            "--no-follow-tags",
            "--recurse-submodules=no",
            "origin",
            &refspec,
        ],
    )?;
    git(path, &["branch", "--set-upstream-to=origin/main", "main"]).map(|_| ())
}

pub fn has_origin(path: &Path) -> Result<bool, String> {
    Ok(git(path, &["remote"])?.lines().any(|r| r == "origin"))
}

pub fn ensure_origin(path: &Path, repo: &str) -> Result<(), String> {
    if !has_origin(path)? {
        git(
            path,
            &[
                "remote",
                "add",
                "origin",
                &format!("https://github.com/{repo}.git"),
            ],
        )?;
    }
    validate_origin(path, repo)
}

/// Refuse a resume whose effective fetch or push URLs target another repo (#116).
/// A missing origin is normal after a failed create. Unexpected URLs are never
/// printed: they could contain embedded credentials.
pub fn validate_origin(path: &Path, full_name: &str) -> Result<(), String> {
    let lower = full_name.to_lowercase();
    let allowed: Vec<String> = [
        "https://github.com/",
        "git@github.com:",
        "ssh://git@github.com/",
        "ssh://git@github.com:22/",
        "ssh://git@ssh.github.com:443/",
    ]
    .iter()
    .flat_map(|prefix| [format!("{prefix}{lower}"), format!("{prefix}{lower}.git")])
    .collect();
    for options in [vec!["--all"], vec!["--push", "--all"]] {
        let mut args = vec!["remote", "get-url"];
        args.extend(options);
        args.push("origin");
        let urls: Vec<String> = git(path, &args)?
            .lines()
            .map(|u| u.trim_end_matches('/').to_lowercase())
            .collect();
        if urls.is_empty() || urls.iter().any(|u| !allowed.contains(u)) {
            return Err(format!(
                "origin does not match {full_name}; restore its GitHub fetch and push URLs before resuming"
            ));
        }
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn junk_matches_ci_pattern() {
        let names: Vec<String> = [
            ".env",
            "config/.env.local",
            ".env.example",
            "data.db",
            "x/.DS_Store",
            "key.pem",
            "src/main.rs",
            "notes.md",
            "SECRETS.KEY",
        ]
        .iter()
        .map(|s| s.to_string())
        .collect();
        assert_eq!(
            junk_files(&names),
            vec![
                ".env",
                "config/.env.local",
                "data.db",
                "x/.DS_Store",
                "key.pem",
                "SECRETS.KEY"
            ]
        );
    }
}

#[cfg(test)]
mod origin_tests {
    use super::*;
    use std::process::Command;

    fn repo_with_origin(url: &str) -> std::path::PathBuf {
        let dir = std::env::temp_dir().join(format!(
            "makeghrepo-origin-{}-{}",
            std::process::id(),
            std::time::SystemTime::now()
                .duration_since(std::time::UNIX_EPOCH)
                .map(|d| d.as_nanos())
                .unwrap_or(0)
        ));
        std::fs::create_dir_all(&dir).expect("temp dir");
        init(&dir).expect("git init");
        assert!(
            Command::new("git")
                .args(["-C"])
                .arg(&dir)
                .args(["remote", "add", "origin", url])
                .status()
                .expect("git")
                .success()
        );
        dir
    }

    #[test]
    fn accepts_matching_urls() {
        for url in [
            "https://github.com/me/sample.git",
            "https://github.com/me/sample",
            "git@github.com:me/sample.git",
            "ssh://git@github.com/me/sample.git",
            "ssh://git@ssh.github.com:443/me/sample.git",
            "https://github.com/ME/SAMPLE.git/",
        ] {
            let dir = repo_with_origin(url);
            assert!(validate_origin(&dir, "me/sample").is_ok(), "{url}");
            let _ = std::fs::remove_dir_all(&dir);
        }
    }

    #[test]
    fn refuses_other_repos_and_push_overrides() {
        let dir = repo_with_origin("https://github.com/other/public.git");
        assert!(validate_origin(&dir, "me/sample").is_err());
        let _ = std::fs::remove_dir_all(&dir);
        let dir = repo_with_origin("https://github.com/me/sample.git");
        assert!(
            Command::new("git")
                .args(["-C"])
                .arg(&dir)
                .args([
                    "config",
                    "--add",
                    "remote.origin.pushurl",
                    "git@github.com:other/public.git"
                ])
                .status()
                .expect("git")
                .success()
        );
        assert!(validate_origin(&dir, "me/sample").is_err());
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn missing_origin_is_repaired_and_verified() {
        let dir = tempfile::tempdir().unwrap();
        init(dir.path()).unwrap();
        ensure_origin(dir.path(), "me/sample").unwrap();
        validate_origin(dir.path(), "me/sample").unwrap();
    }
}
