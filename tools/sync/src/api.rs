use crate::{Cli, Result, now};
use chrono::DateTime;
use serde::{Deserialize, Serialize};
use serde_json::Value;
use std::{
    collections::{BTreeMap, BTreeSet},
    fs,
    path::Path,
    process::Command,
    sync::atomic::{AtomicU64, Ordering},
};
use tempfile::NamedTempFile;

#[derive(Deserialize, Serialize, Clone)]
struct Entry {
    number: u64,
    title: String,
    updated_at: String,
    pr: bool,
}
#[derive(Deserialize, Serialize)]
struct Page {
    etag: String,
    next: Option<String>,
    entries: Vec<Entry>,
}
type Cache = BTreeMap<String, Page>;

#[derive(Serialize)]
pub struct Item {
    pub number: u64,
    pub title: String,
    pub kind: &'static str,
    pub url: String,
    updated_at: String,
    pub labels: Vec<&'static str>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pull: Option<Pull>,
}
#[derive(Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
struct Pull {
    state: String,
    head_ref_oid: String,
    is_draft: bool,
    merge_state_status: String,
    review_decision: Option<String>,
    status_check_rollup: Option<Rollup>,
}
#[derive(Serialize, Deserialize)]
struct Rollup {
    state: String,
    contexts: Contexts,
}
#[derive(Serialize, Deserialize)]
struct Contexts {
    #[serde(rename = "pageInfo", skip_serializing)]
    page: PageInfo,
    nodes: Vec<Check>,
}
#[derive(Deserialize)]
#[serde(rename_all = "camelCase")]
struct PageInfo {
    has_next_page: bool,
    end_cursor: Option<String>,
}
#[derive(Deserialize, Serialize)]
struct Check {
    name: String,
    status: Option<String>,
    conclusion: Option<String>,
    state: Option<String>,
}

fn classify(entry: Entry, pull: Option<Pull>, repo: &str, days: u32, at: u64) -> Result<Item> {
    let mut labels = vec![];
    let updated = DateTime::parse_from_rfc3339(&entry.updated_at)
        .map_err(|_| "invalid timestamp")?
        .timestamp();
    let stale = at as i64 - updated >= i64::from(days) * 86400;
    if stale {
        labels.push("stale")
    }
    let kind = if let Some(p) = &pull {
        labels.push("unmerged");
        if p.is_draft {
            labels.push("draft")
        }
        let changes = p.review_decision.as_deref() == Some("CHANGES_REQUESTED");
        if changes {
            labels.push("changes requested")
        } else if p.review_decision.as_deref() == Some("REVIEW_REQUIRED") {
            labels.push("review required")
        }
        match p.merge_state_status.as_str() {
            "DIRTY" => labels.push("conflicts"),
            "BEHIND" => labels.push("behind"),
            "BLOCKED" => labels.push("blocked"),
            _ => {}
        }
        let checks = match p.status_check_rollup.as_ref().map(|r| r.state.as_str()) {
            Some("SUCCESS") => "passing",
            Some("FAILURE" | "ERROR") => "failing",
            Some("PENDING" | "EXPECTED") => "pending",
            None => "no checks",
            _ => "unknown checks",
        };
        labels.push(checks);
        let ready = !p.is_draft
            && p.merge_state_status == "CLEAN"
            && !changes
            && matches!(p.review_decision.as_deref(), None | Some("APPROVED"))
            && checks == "passing";
        labels.push(if ready {
            "ready candidate"
        } else if p.merge_state_status == "UNKNOWN" {
            "merge unknown"
        } else {
            "not confirmed ready"
        });
        if stale
            || changes
            || checks == "failing"
            || (!p.is_draft
                && (ready
                    || p.review_decision.as_deref() == Some("REVIEW_REQUIRED")
                    || matches!(
                        p.merge_state_status.as_str(),
                        "DIRTY" | "BEHIND" | "BLOCKED"
                    )))
        {
            labels.push("actionable")
        }
        "pull"
    } else {
        labels.push("actionable");
        "issues"
    };
    Ok(Item {
        number: entry.number,
        title: entry.title,
        updated_at: entry.updated_at,
        kind,
        labels,
        pull,
        url: format!("https://github.com/{repo}/{kind}/{}", entry.number),
    })
}

struct Response {
    status: u16,
    headers: BTreeMap<String, String>,
    body: String,
}
impl Response {
    fn parse(raw: &str) -> Result<Self> {
        let (head, body) = raw
            .split_once("\r\n\r\n")
            .or_else(|| raw.split_once("\n\n"))
            .ok_or("missing GitHub headers")?;
        let status = head
            .split_whitespace()
            .nth(1)
            .and_then(|s| s.parse().ok())
            .ok_or("missing HTTP status")?;
        let headers = head
            .lines()
            .filter_map(|line| line.split_once(':'))
            .map(|(k, v)| (k.to_ascii_lowercase(), v.trim().into()))
            .collect();
        Ok(Self {
            status,
            headers,
            body: body.into(),
        })
    }
    fn cooldown(&self, at: u64) -> u64 {
        let seconds = |key: &str| {
            self.headers
                .get(key)
                .and_then(|v| v.parse::<u64>().ok())
                .unwrap_or(0)
        };
        let mut until = 0;
        if self
            .headers
            .get("x-ratelimit-remaining")
            .is_some_and(|v| v == "0")
        {
            until = seconds("x-ratelimit-reset").max(at + 60);
        }
        if seconds("retry-after") > 0
            || matches!(self.status, 403 | 429)
            || self.body.contains("RATE_LIMITED") && self.body.contains("\"errors\"")
        {
            until = until.max(at + seconds("retry-after").max(60));
        }
        until
    }
}
fn request(args: &[&str], pause: &AtomicU64) -> Result<Response> {
    if pause.load(Ordering::Relaxed) > now() {
        return Err("GitHub cooldown active");
    }
    let out = Command::new("gh")
        .args(["api", "--hostname", "github.com", "--include"])
        .args(args)
        .env("GH_PROMPT_DISABLED", "1")
        .env("GH_PAGER", "cat")
        .env_remove("GH_DEBUG")
        .output()
        .map_err(|_| "install authenticated gh")?;
    let response =
        Response::parse(std::str::from_utf8(&out.stdout).map_err(|_| "invalid gh output")?)
            .map_err(|_| "gh failed, check authentication and connectivity")?;
    pause.fetch_max(response.cooldown(now()), Ordering::Relaxed);
    match response.status {
        304 => Ok(response),
        200 if out.status.success() => Ok(response),
        403 | 429 => Err("GitHub access denied or rate limited"),
        404 => Err("repository missing or inaccessible"),
        _ => Err("GitHub request failed or incomplete"),
    }
}

// Only follow GitHub issue links for this repository. Never accept an arbitrary host.
fn endpoint(url: &str, repo: &str) -> Result<()> {
    let path = url
        .strip_prefix("https://api.github.com/")
        .and_then(|s| s.split_once('?'))
        .map(|(p, _)| p)
        .ok_or("invalid next link")?;
    let numeric = path
        .strip_prefix("repositories/")
        .and_then(|s| s.strip_suffix("/issues"))
        .is_some_and(|s| s.parse::<u64>().is_ok());
    if numeric || path.eq_ignore_ascii_case(&format!("repos/{repo}/issues")) {
        Ok(())
    } else {
        Err("unexpected issue link")
    }
}

fn issues(repo: &str, cache: Option<&Path>, pause: &AtomicU64) -> Result<Vec<Entry>> {
    let file = cache.map(|dir| {
        dir.join(format!(
            "sync-{}-{}.json",
            repo.find('/').unwrap(),
            repo.replace('/', "-")
        ))
    });
    let mut old: Cache = file
        .as_ref()
        .filter(|p| !p.is_symlink())
        .and_then(|p| fs::read(p).ok())
        .and_then(|bytes| serde_json::from_slice(&bytes).ok())
        .unwrap_or_default();
    let mut fresh = Cache::new();
    let mut url = format!("https://api.github.com/repos/{repo}/issues?state=open&per_page=100");
    let mut entries = vec![];
    loop {
        if fresh.contains_key(&url) {
            return Err("pagination loop");
        }
        let prior = old.remove(&url);
        let mut args = vec![
            "--method",
            "GET",
            &url,
            "--jq",
            "[.[]|{number,title,updated_at,pr:has(\"pull_request\")}]",
        ];
        let header;
        if let Some(page) = &prior {
            if !page.etag.is_empty() && !page.etag.contains(['\n', '\r']) {
                header = format!("If-None-Match: {}", page.etag);
                args.extend(["-H", &header]);
            }
        }
        let response = request(&args, pause)?;
        let page = if response.status == 304 {
            prior.ok_or("304 without cache")?
        } else {
            let next = response
                .headers
                .get("link")
                .and_then(|links| links.split(',').find(|v| v.contains("rel=\"next\"")))
                .and_then(|v| v.split_once('<')?.1.split_once('>'))
                .map(|(url, _)| url.to_owned());
            Page {
                etag: response.headers.get("etag").cloned().unwrap_or_default(),
                next,
                entries: serde_json::from_str(&response.body).map_err(|_| "invalid issue list")?,
            }
        };
        entries.extend(page.entries.clone());
        let next = page.next.clone();
        fresh.insert(url, page);
        let Some(link) = next else { break };
        endpoint(&link, repo)?;
        // Link often uses a numeric repository ID. Reuse only its query so
        // even a stale cached link cannot change the allowlisted path.
        let (_, query) = link.split_once('?').ok_or("invalid issue query")?;
        url = format!("https://api.github.com/repos/{repo}/issues?{query}");
    }
    if let (Some(dir), Some(file)) = (cache, file) {
        let mut tmp = NamedTempFile::new_in(dir).map_err(|_| "cannot stage cache")?;
        serde_json::to_writer(&mut tmp, &fresh).map_err(|_| "cannot write cache")?;
        tmp.as_file().sync_all().map_err(|_| "cannot sync cache")?;
        tmp.persist(file).map_err(|_| "cannot replace cache")?;
    }
    Ok(entries)
}

fn pull(repo: &str, number: u64, pause: &AtomicU64) -> Result<Pull> {
    let (owner, name) = repo.split_once('/').unwrap();
    let mut cursors = BTreeSet::new();
    let mut cursor: Option<String> = None;
    let mut result: Option<Pull> = None;
    loop {
        let (o, n, id) = (
            format!("owner={owner}"),
            format!("name={name}"),
            format!("number={number}"),
        );
        let query = concat!("query=", include_str!("pr.graphql"));
        let mut args = vec!["graphql", "-f", query, "-f", &o, "-f", &n, "-F", &id];
        if let Some(c) = &cursor {
            args.extend(["-f", c.as_str()]);
        }
        let response = request(&args, pause)?;
        let mut value: Value =
            serde_json::from_str(&response.body).map_err(|_| "invalid GraphQL response")?;
        if !value["errors"].is_null() {
            return Err("partial GitHub results");
        }
        let remote = value
            .pointer_mut("/data/repository")
            .ok_or("missing repository")?;
        if !remote["nameWithOwner"]
            .as_str()
            .is_some_and(|s| s.eq_ignore_ascii_case(repo))
        {
            return Err("repository identity changed");
        }
        let page: Pull = serde_json::from_value(
            remote
                .get_mut("pullRequest")
                .ok_or("missing pull request")?
                .take(),
        )
        .map_err(|_| "missing PR details")?;
        if page.state != "OPEN" {
            return Err("PR changed during inventory, retry");
        }
        let info = page.status_check_rollup.as_ref().map(|r| &r.contexts.page);
        let more = info.is_some_and(|p| p.has_next_page);
        let next = info.and_then(|p| p.end_cursor.clone());
        if let Some(first) = &mut result {
            if first.head_ref_oid != page.head_ref_oid {
                return Err("PR head changed, retry");
            }
            let (Some(a), Some(b)) = (&mut first.status_check_rollup, page.status_check_rollup)
            else {
                return Err("checks changed, retry");
            };
            if a.state != b.state {
                return Err("check state changed, retry");
            }
            a.contexts.nodes.extend(b.contexts.nodes);
        } else {
            result = Some(page)
        }
        if !more {
            return result.ok_or("empty PR");
        }
        let token = next.ok_or("missing cursor")?;
        if !cursors.insert(token.clone()) {
            return Err("repeated cursor");
        }
        cursor = Some(format!("cursor={token}"));
    }
}

pub fn inventory(cli: &Cli, repo: &str, pause: &AtomicU64) -> Result<Vec<Item>> {
    let mut seen = BTreeSet::new();
    let mut items = vec![];
    for entry in issues(repo, cli.cache.as_deref(), pause)? {
        if !seen.insert(entry.number) {
            continue;
        }
        let pr = entry
            .pr
            .then(|| pull(repo, entry.number, pause))
            .transpose()?;
        items.push(classify(entry, pr, repo, cli.stale_days, now())?);
    }
    Ok(items)
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn rate_limit() {
        let r = Response::parse("HTTP/2 429 Failed\r\nRetry-After: 125\r\n\r\n{}").unwrap();
        assert_eq!(r.cooldown(100), 225);
        let r = Response::parse(
            "HTTP/2 200 OK\nX-RateLimit-Remaining: 0\nX-RateLimit-Reset: 567\n\n[]",
        )
        .unwrap();
        assert_eq!(r.cooldown(100), 567);
    }
    #[test]
    fn no_untrusted_links() {
        for link in [
            "https://example.com/repos/a/b/issues?p=2",
            "https://api.github.com/repos/c/d/issues?p=2",
            "https://api.github.com/user?x",
        ] {
            assert!(endpoint(link, "a/b").is_err());
        }
    }
    #[test]
    fn readiness() {
        for (state, draft, review, merge, expected) in [
            ("SUCCESS", false, None, "CLEAN", "ready candidate"),
            ("SUCCESS", true, None, "CLEAN", "draft"),
            (
                "SUCCESS",
                false,
                Some("CHANGES_REQUESTED"),
                "CLEAN",
                "changes requested",
            ),
            ("PENDING", false, None, "CLEAN", "pending"),
            ("ERROR", false, None, "CLEAN", "failing"),
            ("SUCCESS", false, None, "UNKNOWN", "merge unknown"),
        ] {
            let entry = Entry {
                number: 1,
                title: String::new(),
                updated_at: "1970-01-01T00:00:00Z".into(),
                pr: true,
            };
            let pr=serde_json::from_value(serde_json::json!({"state":"OPEN","headRefOid":"123","isDraft":draft,"mergeStateStatus":merge,"reviewDecision":review,"statusCheckRollup":{"state":state,"contexts":{"pageInfo":{"hasNextPage":false},"nodes":[]}}})).unwrap();
            let item = classify(entry, Some(pr), "a/b", 1, 86400).unwrap();
            assert!(item.labels.contains(&expected));
            assert!(item.labels.contains(&"stale"));
            assert_eq!(
                item.labels.contains(&"ready candidate"),
                expected == "ready candidate"
            );
        }
    }
}

#[cfg(test)]
#[test]
#[ignore = "requires authenticated gh and public GitHub access"]
fn public_read_only_smoke() {
    let repo = "shorewood-analytics/makeghrepo";
    let pause = AtomicU64::new(0);
    let dir = tempfile::tempdir().unwrap();
    let first = issues(repo, Some(dir.path()), &pause).unwrap();
    let second = issues(repo, Some(dir.path()), &pause).unwrap();
    eprintln!(
        "open entries on two reads: {}, {}",
        first.len(),
        second.len()
    );
    if let Some(pr) = second.iter().find(|entry| entry.pr) {
        let details = pull(repo, pr.number, &pause).unwrap();
        eprintln!(
            "PR #{} merge state {}",
            pr.number, details.merge_state_status
        );
    }
}
