//! Repository inventory and explicit issue creation for one requested repository.
use std::collections::BTreeMap;

use anyhow::{Context, Result, ensure};
use serde_json::{Value, json};

use crate::github::GitHub;

type Request<'a> = dyn Fn(&str, &str, Option<Value>) -> Result<Value> + 'a;

pub fn run(api: &GitHub, repo: &str, apply: bool, triage: bool) -> Result<Value> {
    inventory(repo, apply, triage, &|method, path, body| {
        api.request(method, path, body)
    })
}

fn pages(request: &Request, path: &str, field: Option<&str>) -> Result<Vec<Value>> {
    let separator = if path.contains('?') { '&' } else { '?' };
    let mut items = Vec::new();
    for page in 1..=1000 {
        let url = format!("{path}{separator}per_page=100&page={page}");
        let response = request("GET", &url, None)?;
        let rows = field.map_or(&response, |key| &response[key]);
        let rows = rows.as_array().context("Expected a GitHub result list")?;
        items.extend(rows.iter().cloned());
        if rows.len() < 100 {
            if let Some(total) = response.get("total_count").and_then(Value::as_u64) {
                ensure!(items.len() as u64 >= total, "Incomplete result for {path}");
            }
            return Ok(items);
        }
    }
    anyhow::bail!("Pagination limit reached for {path}")
}

fn latest_runs(runs: Vec<Value>, branch: &str, sha: &str) -> Result<Vec<Value>> {
    let mut latest = BTreeMap::new();
    for run in runs {
        if run["head_branch"] != branch || run["head_sha"] != sha || run["event"] != "push" {
            continue;
        }
        let workflow = run["workflow_id"].as_u64().context("Missing workflow ID")?;
        let id = run["id"].as_u64().context("Missing workflow run ID")?;
        if latest.get(&workflow).is_some_and(|(old, _)| *old >= id) {
            continue;
        }
        latest.insert(
            workflow,
            (
                id,
                json!({
                    "workflow_id": workflow, "id": id, "name": run["name"],
                    "sha": sha, "status": run["status"], "conclusion": run["conclusion"],
                    "url": run["html_url"]
                }),
            ),
        );
    }
    Ok(latest.into_values().map(|(_, run)| run).collect())
}

fn inventory(repo: &str, apply: bool, triage: bool, request: &Request) -> Result<Value> {
    ensure!(!apply || triage, "Issue creation requires triage");
    let base = format!("repos/{repo}");
    let meta = request("GET", &base, None)?;
    let repo_id = meta["id"].as_u64().context("Missing repository ID")?;
    let default = meta["default_branch"]
        .as_str()
        .context("Missing default branch")?;
    let pulls: Vec<_> = pages(request, &format!("{base}/pulls?state=open"), None)?
        .iter()
        .map(|pr| {
            json!({
                "number": pr["number"], "title": pr["title"], "draft": pr["draft"],
                "url": pr["html_url"], "head": pr["head"]["ref"], "sha": pr["head"]["sha"],
                "head_repo": pr["head"]["repo"]["full_name"], "base": pr["base"]["ref"]
            })
        })
        .collect();
    let branches: Vec<_> = pages(request, &format!("{base}/branches"), None)?
        .iter()
        .map(|b| json!({"name": b["name"], "sha": b["commit"]["sha"], "protected": b["protected"]}))
        .collect();
    let tip = branches
        .iter()
        .find(|b| b["name"] == default)
        .and_then(|b| b["sha"].as_str());
    let mut errors = BTreeMap::new();
    let mut ci = Vec::new();
    if let Some(sha) = tip {
        ensure!(
            sha.len() == 40 && sha.bytes().all(|c| c.is_ascii_hexdigit()),
            "Invalid branch SHA"
        );
        let path = format!("{base}/actions/runs?event=push&head_sha={sha}");
        match pages(request, &path, Some("workflow_runs")) {
            Ok(runs) => ci = latest_runs(runs, default, sha)?,
            Err(error) => {
                errors.insert("ci", error.to_string());
            }
        }
    }
    let mut alerts = Vec::new();
    let path = format!("{base}/code-scanning/alerts?state=open&tool_name=CodeQL");
    match pages(request, &path, None) {
        Ok(rows) => {
            for alert in rows {
                if alert["state"] == "open" && alert["tool"]["name"] == "CodeQL" {
                    alerts.push(json!({
                        "number": alert["number"].as_u64().context("Missing alert number")?,
                        "rule": alert["rule"]["id"], "url": alert["html_url"]
                    }));
                }
            }
        }
        Err(error) => {
            errors.insert("codeql", error.to_string());
        }
    }
    let mut result = json!({
        "repository": repo, "repository_id": repo_id, "default_branch": default,
        "pull_requests": pulls, "branches": branches, "ci": ci, "codeql": alerts, "errors": errors
    });
    if triage {
        result["issues"] = reconcile(request, repo, repo_id, &ci, &alerts, apply)?;
    }
    Ok(result)
}

fn reconcile(
    request: &Request,
    repo: &str,
    repo_id: u64,
    ci: &[Value],
    alerts: &[Value],
    apply: bool,
) -> Result<Value> {
    let mut findings = BTreeMap::new();
    for run in ci {
        if matches!(
            run["conclusion"].as_str(),
            Some("failure" | "timed_out" | "startup_failure")
        ) {
            let workflow = &run["workflow_id"];
            let sha = run["sha"].as_str().context("Missing workflow SHA")?;
            findings.insert(
                format!("ci:{workflow}:{sha}"),
                (
                    format!("CI failure in workflow {workflow} at {}", &sha[..8]),
                    format!("https://github.com/{repo}/actions/runs/{}", run["id"]),
                ),
            );
        }
    }
    for alert in alerts {
        // Keep potentially sensitive findings on the access-controlled alert page.
        let number = &alert["number"];
        findings.insert(
            format!("codeql:{number}"),
            (
                format!("Review CodeQL alert #{number}"),
                format!("https://github.com/{repo}/security/code-scanning/{number}"),
            ),
        );
    }
    if findings.is_empty() {
        return Ok(json!([]));
    }
    let path = format!("repos/{repo}/issues");
    // Include closed issues so a manual resolution survives the next scan.
    let existing = pages(request, &format!("{path}?state=all"), None)?;
    let mut results = Vec::new();
    for (key, (title, url)) in findings {
        let marker = format!("<!-- makeghrepo:{repo_id}:{key} -->");
        let mut item = json!({"title": title, "source": url, "action": "planned"});
        if let Some(issue) = existing.iter().find(|issue| {
            issue.get("pull_request").is_none()
                && issue["body"]
                    .as_str()
                    .is_some_and(|body| body.contains(&marker))
        }) {
            item["action"] = json!("existing");
            item["url"] = issue["html_url"].clone();
        } else if apply {
            let live = request("GET", &format!("repos/{repo}"), None)?;
            ensure!(live["id"] == repo_id, "Repository identity changed");
            let body = json!({"title": title, "body": format!("{marker}\n\n{url}")});
            let created = request("POST", &path, Some(body)).with_context(|| {
                format!("Unconfirmed issue creation for {repo} {key}. Re-run triage to reconcile.")
            })?;
            item["action"] = json!("created");
            item["url"] = json!(
                created["html_url"]
                    .as_str()
                    .context("Missing created issue URL. Re-run triage to reconcile.")?
            );
        }
        results.push(item);
    }
    Ok(Value::Array(results))
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::cell::{Cell, RefCell};

    #[test]
    fn discloses_unavailable_scans_and_stops_on_a_changed_repository() {
        let reads = Cell::new(0);
        let request = |method: &str, path: &str, _: Option<Value>| -> Result<Value> {
            assert_eq!(method, "GET");
            match path.split('?').next().unwrap() {
                "repos/acme/example" => {
                    reads.set(reads.get() + 1);
                    Ok(json!({"id": reads.get(), "default_branch": "main"}))
                }
                "repos/acme/example/pulls" | "repos/acme/example/issues" => Ok(json!([])),
                "repos/acme/example/branches" => {
                    Ok(json!([{"name":"main", "commit":{"sha":"a".repeat(40)}}]))
                }
                "repos/acme/example/actions/runs" => anyhow::bail!("Actions unavailable"),
                "repos/acme/example/code-scanning/alerts" => Ok(json!([
                    {"number": 7, "state": "open", "tool": {"name": "CodeQL"}}
                ])),
                _ => panic!("Unexpected endpoint {path}"),
            }
        };
        let plan = inventory("acme/example", false, true, &request).unwrap();
        assert_eq!(plan["errors"]["ci"], "Actions unavailable");
        assert_eq!(plan["issues"][0]["action"], "planned");
        let err = inventory("acme/example", true, true, &request).unwrap_err();
        assert_eq!(err.to_string(), "Repository identity changed");
    }

    #[test]
    fn paginates_drafts_and_reconciles_lost_issue_responses() {
        let issues = RefCell::new(Vec::new());
        let sha = "a".repeat(40);
        let request = |method: &str, path: &str, body: Option<Value>| -> Result<Value> {
            let (resource, query) = path.split_once('?').unwrap_or((path, ""));
            match (method, resource) {
                ("GET", "repos/acme/example") => Ok(json!({"id": 99, "default_branch": "trunk"})),
                ("GET", "repos/acme/example/branches") => {
                    Ok(json!([{"name":"trunk","commit":{"sha":sha}}]))
                }
                ("GET", "repos/acme/example/pulls") if query.ends_with("page=1") => {
                    Ok(json!(vec![json!({"draft": false}); 100]))
                }
                ("GET", "repos/acme/example/pulls") => Ok(json!([{"number": 101, "draft": true}])),
                ("GET", "repos/acme/example/actions/runs") => Ok(json!({"workflow_runs":[
                    {"id":1,"workflow_id":1,"head_branch":"trunk","event":"push","head_sha":sha,"conclusion":"failure"},
                    {"id":2,"workflow_id":1,"head_branch":"trunk","event":"push","head_sha":sha,"conclusion":"success"},
                    {"id":3,"workflow_id":2,"head_branch":"trunk","event":"push","head_sha":sha,"conclusion":"failure"},
                    {"id":4,"workflow_id":3,"head_branch":"feature","event":"push","head_sha":sha,"conclusion":"failure"}
                ]})),
                ("GET", "repos/acme/example/code-scanning/alerts") => Ok(json!([
                    {"number": 17, "state":"open", "tool":{"name":"CodeQL"}, "rule":{"id":"private details"}}
                ])),
                ("GET", "repos/acme/example/issues") => Ok(json!(*issues.borrow())),
                ("POST", "repos/acme/example/issues") => {
                    let mut issue = body.unwrap();
                    assert!(!issue.to_string().contains("private details"));
                    issue["html_url"] = json!("https://example.invalid/issue");
                    issues.borrow_mut().push(issue.clone());
                    if issues.borrow().len() == 1 {
                        anyhow::bail!("lost response");
                    }
                    Ok(issue)
                }
                _ => panic!("Unexpected {method} {path}"),
            }
        };
        let run = |apply, triage| inventory("acme/example", apply, triage, &request);
        assert!(run(true, false).is_err());
        let status = run(false, false).unwrap();
        assert_eq!(status["pull_requests"][100]["draft"], true);
        assert_eq!(status["ci"].as_array().unwrap().len(), 2);
        let plan = run(false, true).unwrap();
        assert_eq!(plan["issues"].as_array().unwrap().len(), 2);
        assert!(issues.borrow().is_empty());
        assert!(run(true, true).is_err());
        let result = run(true, true).unwrap();
        assert_eq!(result["issues"][0]["action"], "existing");
        assert_eq!(result["issues"][1]["action"], "created");
        run(true, true).unwrap();
        assert_eq!(issues.borrow().len(), 2);
    }
}
