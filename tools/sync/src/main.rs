mod api;
mod checkout;

use clap::Parser;
use serde::Serialize;
use std::{
    collections::BTreeSet,
    path::PathBuf,
    process::ExitCode,
    sync::atomic::{AtomicU64, Ordering},
    thread,
    time::{Duration, SystemTime, UNIX_EPOCH},
};

type Result<T> = std::result::Result<T, &'static str>;

#[derive(Parser)]
#[command(
    version,
    about = "Triage open GitHub work. A target adds a local plan. Only --apply clones or fetches."
)]
struct Cli {
    /// Exact allowlist. Repeat for multiple repositories. No wildcards.
    #[arg(long,required=true,value_parser=repository,value_name="OWNER/NAME")]
    repo: Vec<String>,
    /// Existing trusted root for OWNER/NAME directories.
    #[arg(long)]
    target: Option<PathBuf>,
    /// Apply the local plan once. Never pull, push or change existing worktrees.
    #[arg(long,requires="target",conflicts_with_all=["watch","dry_run"])]
    apply: bool,
    /// Offline plan only, without GitHub requests or cache writes.
    #[arg(long,conflicts_with_all=["watch","cache"])]
    dry_run: bool,
    /// Dedicated existing private directory for conditional issue requests.
    #[arg(long)]
    cache: Option<PathBuf>,
    /// Repeat status reads until interrupted, at least 30 seconds apart.
    #[arg(long,value_name="SECONDS",value_parser=clap::value_parser!(u64).range(30..=86400))]
    watch: Option<u64>,
    #[arg(long,default_value_t=30,value_parser=clap::value_parser!(u32).range(1..))]
    stale_days: u32,
    /// Maximum concurrent repositories.
    #[arg(long,default_value_t=2,value_parser=clap::value_parser!(u8).range(1..=8))]
    jobs: u8,
    /// Emit one JSON object per repository per cycle.
    #[arg(long)]
    json: bool,
}

fn repository(s: &str) -> Result<String> {
    let (owner, name) = s.split_once('/').ok_or("expected OWNER/NAME")?;
    if owner.len() > 39
        || name.len() > 100
        || owner.ends_with('-')
        || owner.contains("--")
        || !owner
            .bytes()
            .all(|c| c.is_ascii_alphanumeric() || c == b'-')
        || [owner, name].iter().any(|p| {
            p.is_empty()
                || p.starts_with('-')
                || p.ends_with('.')
                || p.eq_ignore_ascii_case(".git")
                || !p
                    .bytes()
                    .all(|c| c.is_ascii_alphanumeric() || b"._-".contains(&c))
        })
    {
        return Err("invalid GitHub repository");
    }
    Ok(s.to_ascii_lowercase())
}

fn now() -> u64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap_or_default()
        .as_secs()
}

#[derive(Serialize)]
struct Report {
    repo: String,
    observed_at: u64,
    remote: Option<Vec<api::Item>>,
    remote_error: Option<&'static str>,
    checkout: &'static str,
    path: Option<PathBuf>,
    local_error: Option<&'static str>,
}
fn inspect(cli: &Cli, repo: &str, pause: &AtomicU64) -> Report {
    let path = cli.target.as_ref().map(|root| root.join(repo));
    let remote = if cli.dry_run {
        Ok(None)
    } else {
        api::inventory(cli, repo, pause).map(Some)
    };
    let local = match &path {
        None => Ok("not requested"),
        Some(_) if remote.is_err() && cli.apply => Ok("skipped after API error"),
        Some(p) => checkout::sync(p, repo, cli.apply),
    };
    Report {
        repo: repo.into(),
        observed_at: now(),
        remote_error: remote.as_ref().err().copied(),
        remote: remote.ok().flatten(),
        checkout: local.unwrap_or("inspect target"),
        path,
        local_error: local.err(),
    }
}
impl Report {
    fn print(&self, json: bool) {
        if json {
            println!("{}", serde_json::to_string(self).unwrap());
            return;
        }
        println!(
            "{}  local {} {:?} {} ",
            self.repo,
            self.checkout,
            self.path.as_deref().unwrap_or(std::path::Path::new("")),
            self.local_error.unwrap_or("")
        );
        if let Some(items) = &self.remote {
            println!("  GitHub · {} open", items.len());
            for item in items {
                println!(
                    "  {} #{} {:?} [{}] {}",
                    item.kind,
                    item.number,
                    item.title,
                    item.labels.join(", "),
                    item.url
                );
            }
        } else {
            println!("  GitHub · {}", self.remote_error.unwrap_or("offline"))
        }
    }
}

fn delay(interval: u64, failures: u32, rate_wait: u64) -> u64 {
    (interval * (1 << failures.min(6)))
        .min(interval.max(3600))
        .max(rate_wait)
}
fn main() -> ExitCode {
    let cli = Cli::parse();
    for dir in [&cli.target, &cli.cache].into_iter().flatten() {
        if !dir.is_dir() || dir.is_symlink() || dir.to_str().is_none() {
            eprintln!("Use an existing trusted directory without a symlink at its root");
            return ExitCode::FAILURE;
        }
    }
    let repos: Vec<_> = cli
        .repo
        .iter()
        .collect::<BTreeSet<_>>()
        .into_iter()
        .collect();
    let pause = AtomicU64::new(0);
    let mut failures = 0;
    loop {
        let mut failed = false;
        for batch in repos.chunks(cli.jobs.into()) {
            thread::scope(|s| {
                let workers: Vec<_> = batch
                    .iter()
                    .map(|repo| s.spawn(|| inspect(&cli, repo, &pause)))
                    .collect();
                for worker in workers {
                    let report = worker.join().expect("worker");
                    failed |= report.remote_error.is_some() || report.local_error.is_some();
                    report.print(cli.json);
                }
            });
        }
        let wait = pause.load(Ordering::Relaxed).saturating_sub(now());
        if wait > 0 {
            eprintln!("GitHub cooldown: {wait}s")
        }
        let Some(interval) = cli.watch else {
            return ExitCode::from(failed as u8);
        };
        failures = if failed { failures + 1 } else { 0 };
        thread::sleep(Duration::from_secs(delay(interval, failures, wait)));
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn allowlist() {
        assert_eq!(repository("Acme/Thing").unwrap(), "acme/thing");
        for invalid in [
            "owner",
            "a/*",
            "../a",
            "x/..",
            "x/.git",
            "a/b/c",
            "--a/b",
            "a/b?",
            "x/",
            "x/foo\\bar",
        ] {
            assert!(repository(invalid).is_err());
        }
    }
    #[test]
    fn unsafe_combinations() {
        for flags in [
            "--apply",
            "--target . --apply --watch 60",
            "--apply --target . --dry-run",
            "--jobs 9",
            "--watch 0",
        ] {
            assert!(
                Cli::try_parse_from(
                    ["sync", "--repo", "a/b"]
                        .into_iter()
                        .chain(flags.split_whitespace())
                )
                .is_err()
            )
        }
    }
    #[test]
    fn polling() {
        assert_eq!(delay(60, 0, 0), 60);
        assert_eq!(delay(60, 2, 0), 240);
        assert_eq!(delay(60, 20, 0), 3600);
        assert_eq!(delay(60, 1, 4000), 4000);
    }
}
