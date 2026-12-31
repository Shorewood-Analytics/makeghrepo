use crate::Result;
use std::{fs, path::Path, process::Command};

fn git(dir: &Path, args: &[&str]) -> Result<String> {
    let mut command = Command::new("git");
    // Never inherit a caller's alternate working tree, index or object store.
    for (key, _) in std::env::vars_os() {
        if key.to_string_lossy().starts_with("GIT_") {
            command.env_remove(key);
        }
    }
    let out = command
        .current_dir(dir)
        .env("GIT_TERMINAL_PROMPT", "0")
        .env("GIT_OPTIONAL_LOCKS", "0")
        .args([
            "-c",
            "core.hooksPath=/dev/null",
            "-c",
            "core.fsmonitor=false",
            "-c",
            "http.followRedirects=false",
            "-c",
            "protocol.allow=never",
            "-c",
            "protocol.https.allow=always",
        ])
        .args(args)
        .output()
        .map_err(|_| "cannot start git")?;
    if !out.status.success() {
        return Err("git failed, inspect target before retrying");
    }
    Ok(String::from_utf8_lossy(&out.stdout).trim_end().into())
}

pub fn sync(path: &Path, repo: &str, apply: bool) -> Result<&'static str> {
    let url = format!("https://github.com/{repo}.git");
    let parent = path.parent().ok_or("invalid target")?;
    if parent.is_symlink() || path.is_symlink() || path.join(".git").is_symlink() {
        return Err("refusing symlink");
    }
    if !path.try_exists().map_err(|_| "inaccessible target")? {
        if parent.exists() && !parent.is_dir() {
            return Err("owner path occupied");
        }
        if !apply {
            return Ok("would clone");
        }
        if !parent.exists()
            && fs::create_dir(parent).is_err()
            && (!parent.is_dir() || parent.is_symlink())
        {
            return Err("cannot create owner directory");
        }
        fs::create_dir(path).map_err(|_| "cannot reserve clone directory")?;
        git(path, &["clone", "--no-recurse-submodules", "--", &url, "."])?;
        return Ok("cloned");
    }
    if !path.join(".git").is_dir() || git(path, &["rev-parse", "--is-inside-work-tree"])? != "true"
    {
        return Err("expected standalone checkout");
    }
    let origin = git(path, &["remote", "get-url", "--all", "origin"])?;
    if !origin.eq_ignore_ascii_case(&url)
        && !origin.eq_ignore_ascii_case(url.strip_suffix(".git").unwrap())
    {
        return Err("unexpected origin, expected HTTPS GitHub URL");
    }
    if !git(
        path,
        &[
            "status",
            "--porcelain",
            "--untracked-files=all",
            "--ignore-submodules=none",
        ],
    )?
    .is_empty()
    {
        return Ok("dirty, skipped");
    }
    if !apply {
        return Ok("would fetch");
    }
    // Ignore configured destination refspecs, prevent pruning and leave FETCH_HEAD alone.
    git(
        path,
        &[
            "fetch",
            "--no-tags",
            "--no-prune",
            "--no-write-fetch-head",
            "--no-recurse-submodules",
            "--refmap=",
            &url,
            "refs/heads/*:refs/remotes/origin/*",
        ],
    )?;
    Ok("fetched remote refs")
}
