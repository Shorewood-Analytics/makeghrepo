//! Adopt the deployment files and propose safe updates against their last recorded bytes.
use anyhow::{Context, Result, ensure};
use git2::Repository;
use serde_json::{Value, json};
use std::io::Write;
use std::{fs, path::Path};
use tempfile::NamedTempFile;

use crate::catalog;

const MARKER: &str = ".makeghrepo.json";

fn managed(path: &str) -> bool {
    path.starts_with(".github/")
        || path.starts_with("tailscale/")
        || matches!(
            path,
            "Justfile"
                | "language.just"
                | "mise.toml"
                | "compose.yaml"
                | "Dockerfile"
                | ".dockerignore"
        )
}

fn existing(root: &Path, path: &str) -> Result<Option<Vec<u8>>> {
    let mut current = root.to_path_buf();
    for part in Path::new(path).components() {
        current.push(part);
        match current.symlink_metadata() {
            Ok(meta) => ensure!(
                !meta.is_symlink(),
                "Review symbolic link {}",
                current.display()
            ),
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => return Ok(None),
            Err(e) => return Err(e.into()),
        }
    }
    Ok(Some(fs::read(current)?))
}

pub fn run(root: &Path, adopt: Option<&str>, apply: bool) -> Result<()> {
    let root = root.canonicalize()?;
    let old = existing(&root, MARKER)?;
    let mut state: Value = if let Some(lang) = adopt {
        ensure!(old.is_none(), "Already managed. Use sync.");
        let profile = catalog::profile(lang).context("Unknown profile")?;
        let name = root
            .file_name()
            .and_then(|s| s.to_str())
            .context("Expected project directory")?;
        json!({"name":crate::names::normalize_name(name),"profile":profile,"adopted":true,"files":{}})
    } else {
        serde_json::from_slice(
            old.as_deref()
                .context("Missing .makeghrepo.json. Use adopt DIR PROFILE first.")?,
        )?
    };
    let profile = state["profile"].as_str().context("Missing profile")?;
    let name = state["name"].as_str().context("Missing name")?;
    let raw = catalog::bundle(profile)?;
    let files = catalog::personalize(profile, name, raw)?;
    let mut changes = Vec::new();
    let mut skipped = Vec::new();
    for (path, bytes) in files.into_iter().filter(|(k, _)| managed(k)) {
        if state["adopted"] == true && path.starts_with(".github/") {
            continue;
        }
        let found = existing(&root, &path)?;
        let expected = state["files"][&path].as_str();
        let diff = found.as_deref() != Some(bytes.as_slice());
        if diff {
            let owned = match &found {
                Some(actual) => expected == Some(catalog::digest(actual).as_str()),
                None => expected.is_none(),
            };
            if !owned {
                skipped.push(path);
                continue;
            }
        }
        state["files"][&path] = json!(catalog::digest(&bytes));
        if diff {
            changes.push((path, bytes, found));
        }
    }
    state["source"] = json!(catalog::digest(raw));
    let next = serde_json::to_vec_pretty(&state)?;
    if old.as_deref() != Some(&next) {
        changes.push((MARKER.to_string(), next, old));
    }
    let paths: Vec<_> = changes.iter().map(|(path, _, _)| path).collect();
    println!(
        "{}",
        serde_json::to_string_pretty(&json!({"changes":paths,"preserved_local_edits":skipped}))?
    );
    if !apply || changes.is_empty() {
        return Ok(());
    }
    let repo = Repository::open(&root)?;
    ensure!(
        repo.workdir()
            .context("Expected a working tree")?
            .canonicalize()?
            == root
            && repo.state() == git2::RepositoryState::Clean
            && repo.statuses(None)?.is_empty(),
        "Apply updates to a clean checkout"
    );
    let head = repo.head()?;
    let branch = head.shorthand().context("Expected named branch")?;
    ensure!(
        head.is_branch()
            && !matches!(branch, "main" | "master")
            && !repo.find_remote("origin").ok().is_some_and(|_| {
                repo.find_reference("refs/remotes/origin/HEAD")
                    .ok()
                    .and_then(|r| r.symbolic_target().ok().flatten().map(str::to_owned))
                    == Some(format!("refs/remotes/origin/{branch}"))
            }),
        "Use a review branch for scaffold changes"
    );
    for (path, bytes, original) in changes {
        let file = root.join(&path);
        fs::create_dir_all(file.parent().unwrap())?;
        let mut temp = NamedTempFile::new_in(file.parent().unwrap())?;
        temp.write_all(&bytes)?;
        ensure!(
            existing(&root, &path)? == original,
            "Concurrent edit to {path}"
        );
        if original.is_some() {
            temp.persist(file)?;
        } else {
            temp.persist_noclobber(file)?;
        }
    }
    Ok(())
}
