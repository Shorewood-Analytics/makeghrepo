//! Preview the cached upstream or fetch and fast-forward one clean checkout.
use std::path::Path;

use anyhow::{Context, Result, ensure};
use git2::{AutotagOption, Delta, FetchOptions, Oid, Repository, RepositoryState, StatusOptions};
use serde_json::json;

#[derive(PartialEq)]
struct Branch {
    local: String,
    head: Oid,
    remote: String,
    tracking: String,
    cached: Oid,
}

fn inspect(repo: &Repository) -> Result<Branch> {
    ensure!(
        !repo.is_worktree() && repo.worktrees()?.is_empty(),
        "Pull requires a single worktree"
    );
    ensure!(
        repo.state() == RepositoryState::Clean && !repo.path().join("index.lock").try_exists()?,
        "A Git operation is in progress"
    );
    let mut status = StatusOptions::new();
    status
        .include_untracked(true)
        .recurse_untracked_dirs(true)
        .include_ignored(false);
    ensure!(
        repo.statuses(Some(&mut status))?.is_empty(),
        "Pull requires a clean checkout"
    );
    let head = repo.head().context("Expected a committed branch")?;
    let local = head.name().context("Invalid local branch")?;
    let name = local.strip_prefix("refs/heads/").context("Detached HEAD")?;
    let remote = repo
        .branch_upstream_remote(local)
        .context("Missing upstream remote")?;
    let remote = remote.as_str().context("Invalid remote name")?;
    let tracking = format!("refs/remotes/{remote}/{name}");
    ensure!(
        remote != "."
            && repo.branch_upstream_merge(local)?.as_str()? == local
            && repo.branch_upstream_name(local)?.as_str()? == tracking,
        "Expected a same-name remote upstream"
    );
    let cached = repo
        .find_reference(&tracking)
        .context("Missing cached upstream")?
        .target()
        .context("Expected a direct tracking ref")?;
    Ok(Branch {
        local: local.to_owned(),
        head: head.target().context("Missing branch tip")?,
        remote: remote.to_owned(),
        tracking,
        cached,
    })
}

pub fn run(root: &Path, apply: bool) -> Result<()> {
    let root = root.canonicalize()?;
    let repo = Repository::open(&root)?;
    ensure!(
        repo.workdir()
            .context("Expected a working tree")?
            .canonicalize()?
            == root,
        "Select the repository root"
    );
    let branch = inspect(&repo)?;
    let mut remote = repo.find_remote(&branch.remote)?;
    let target = if apply {
        // Download objects first. A missing or deleted remote branch must never
        // allow a checkout of a stale tracking ref or update unrelated refs.
        let mut options = FetchOptions::new();
        options.download_tags(AutotagOption::None);
        remote
            .download(&[&branch.local], Some(&mut options))
            .context("Fetch failed")?;
        let oid = remote
            .list()?
            .iter()
            .find(|r| r.name() == branch.local)
            .context("Branch missing from remote")?
            .oid();
        remote.disconnect()?;
        oid
    } else {
        branch.cached
    };
    let changed = target != branch.head;
    if changed {
        ensure!(
            repo.graph_descendant_of(target, branch.head)?,
            "Local branch is ahead or has diverged. Fast-forward unavailable"
        );
        let old = repo.find_commit(branch.head)?.tree()?;
        let incoming = repo.find_commit(target)?.tree()?;
        // Ignored files are absent from ordinary status. Check the complete
        // incoming change set before touching a single worktree path.
        for delta in repo
            .diff_tree_to_tree(Some(&old), Some(&incoming), None)?
            .deltas()
        {
            if delta.status() == Delta::Added {
                let path = delta.new_file().path().context("Invalid incoming path")?;
                match root.join(path).symlink_metadata() {
                    Ok(_) => {
                        anyhow::bail!("Incoming path overlaps local files: {}", path.display())
                    }
                    Err(e) if e.kind() == std::io::ErrorKind::NotFound => {}
                    Err(e) => return Err(e.into()),
                }
            }
        }
    }
    if apply {
        let mut tx = repo.transaction()?;
        tx.lock_ref("HEAD")?;
        tx.lock_ref(&branch.local)?;
        tx.lock_ref(&branch.tracking)?;
        ensure!(
            inspect(&repo)? == branch
                && repo.find_remote(&branch.remote)?.url_bytes() == remote.url_bytes(),
            "Checkout or upstream changed during fetch"
        );
        if target != branch.cached {
            tx.set_target(&branch.tracking, target, None, "mgr pull: fetch")?;
        }
        if changed {
            tx.set_target(&branch.local, target, None, "mgr pull: fast-forward")?;
            let object = repo.find_commit(target)?;
            let mut checkout = git2::build::CheckoutBuilder::new();
            checkout.safe().overwrite_ignored(false);
            repo.checkout_tree(object.as_object(), Some(&mut checkout))?;
        }
        tx.commit()
            .context("Could not finalize pull. Inspect the checkout and refs")?;
    }
    println!(
        "{}",
        json!({
            "branch": branch.local, "upstream": branch.tracking,
            "from": branch.head.to_string(), "to": target.to_string(),
            "applied": apply && changed,
            "source": if apply { "fetched" } else { "cached" },
            "action": if changed { "fast-forward" } else { "up-to-date" }
        })
    );
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::fs;

    fn commit(repo: &Repository, path: &str, text: &str) -> Result<Oid> {
        fs::write(repo.workdir().unwrap().join(path), text)?;
        let mut index = repo.index()?;
        index.add_path(Path::new(path))?;
        index.write()?;
        let tree = repo.find_tree(index.write_tree()?)?;
        let sig = git2::Signature::now("Fixture", "test@example.invalid")?;
        let parent = repo
            .head()
            .ok()
            .map(|head| head.peel_to_commit())
            .transpose()?;
        Ok(repo.commit(
            Some("HEAD"),
            &sig,
            &sig,
            "edit",
            &tree,
            &parent.iter().collect::<Vec<_>>(),
        )?)
    }

    fn setup() -> Result<(tempfile::TempDir, Repository, Repository)> {
        let dir = tempfile::tempdir()?;
        let origin = dir.path().join("origin");
        let upstream = Repository::init_opts(
            &origin,
            git2::RepositoryInitOptions::new().initial_head("main")?,
        )?;
        commit(&upstream, ".gitignore", "local.db\n")?;
        let clone = Repository::clone(origin.to_str().unwrap(), dir.path().join("clone"))?;
        Ok((dir, upstream, clone))
    }

    #[test]
    fn preview_uses_cache_and_apply_fast_forwards() -> Result<()> {
        let (_dir, upstream, clone) = setup()?;
        let root = clone.workdir().unwrap();
        let old = clone.refname_to_id("HEAD")?;
        let new = commit(&upstream, "sample", "incoming")?;
        run(root, false)?;
        assert_eq!(clone.refname_to_id("refs/remotes/origin/main")?, old);
        assert!(!root.join("sample").exists());
        run(root, true)?;
        assert_eq!(clone.refname_to_id("HEAD")?, new);
        assert_eq!(clone.refname_to_id("refs/remotes/origin/main")?, new);
        assert_eq!(fs::read_to_string(root.join("sample"))?, "incoming");
        run(root, true)?;
        Ok(())
    }

    #[test]
    fn protects_ignored_files_dirty_work_and_divergence() -> Result<()> {
        let (_dir, upstream, clone) = setup()?;
        let root = clone.workdir().unwrap();
        let old = clone.refname_to_id("HEAD")?;
        commit(&upstream, "sample", "incoming")?;
        commit(&upstream, "local.db", "incoming")?;
        fs::write(root.join("local.db"), "private")?;
        assert!(run(root, true).is_err());
        assert_eq!(fs::read_to_string(root.join("local.db"))?, "private");
        assert!(!root.join("sample").exists());
        assert_eq!(clone.refname_to_id("HEAD")?, old);
        fs::remove_file(root.join("local.db"))?;
        fs::write(root.join("draft"), "work")?;
        assert!(run(root, true).is_err());
        let local = commit(&clone, "draft", "work")?;
        assert!(run(root, true).is_err());
        assert_eq!(clone.refname_to_id("HEAD")?, local);
        Ok(())
    }

    #[test]
    fn missing_remote_never_applies_cached_work() -> Result<()> {
        let (dir, upstream, clone) = setup()?;
        let root = clone.workdir().unwrap();
        let old = clone.refname_to_id("HEAD")?;
        commit(&upstream, "sample", "incoming")?;
        clone.find_remote("origin")?.fetch(&["main"], None, None)?;
        upstream.find_reference("refs/heads/main")?.delete()?;
        assert!(run(root, true).is_err());
        drop(upstream);
        fs::rename(dir.path().join("origin"), dir.path().join("offline"))?;
        run(root, false)?;
        assert!(run(root, true).is_err());
        assert_eq!(clone.refname_to_id("HEAD")?, old);
        assert!(!root.join("sample").exists());
        Ok(())
    }

    #[test]
    fn refuses_busy_mismatched_or_linked_checkouts() -> Result<()> {
        let (dir, _upstream, clone) = setup()?;
        let root = clone.workdir().unwrap();
        let merge = clone.path().join("MERGE_HEAD");
        fs::write(&merge, clone.refname_to_id("HEAD")?.to_string())?;
        assert!(run(root, true).is_err());
        fs::remove_file(merge)?;
        let mut config = clone.config()?;
        config.set_str("branch.main.merge", "refs/heads/other")?;
        assert!(run(root, true).is_err());
        config.set_str("branch.main.merge", "refs/heads/main")?;
        let linked = dir.path().join("linked");
        clone.worktree("linked", &linked, None)?;
        assert!(run(root, true).is_err());
        assert!(run(&linked, false).is_err());
        Ok(())
    }
}
