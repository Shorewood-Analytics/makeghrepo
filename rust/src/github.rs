//! GitHub repository configuration and the first-publication gates.
use serde_json::{Value, json};
use std::path::Path;

use crate::api::{Account, Client, Repository};
use crate::{gitops, projects::Projects, rulesets};

const LABELS: &[(&str, &str)] = &[("epic", "3E4B9E"), ("task", "C5DEF5")];

fn settings_body(private: bool, new: bool) -> Value {
    let mut body = json!({
        "has_wiki": false, "allow_auto_merge": true, "allow_update_branch": true,
        "delete_branch_on_merge": true, "squash_merge_commit_title": "PR_TITLE",
        "squash_merge_commit_message": "PR_BODY"
    });
    if new {
        for key in [
            "allow_merge_commit",
            "allow_rebase_merge",
            "allow_squash_merge",
        ] {
            body[key] = json!(true);
        }
    }
    if !private {
        body["security_and_analysis"] = json!({
            "secret_scanning": {"status": "enabled"},
            "secret_scanning_push_protection": {"status": "enabled"}
        });
    }
    body
}

fn labels(client: &Client, path: &str) -> Result<(), String> {
    for &(name, color) in LABELS {
        let label = format!("{path}/labels/{name}");
        let body = json!({"name": name, "color": color});
        match client.lookup(&label)? {
            Some(found)
                if found["color"]
                    .as_str()
                    .is_some_and(|c| color.eq_ignore_ascii_case(c)) => {}
            Some(_) => {
                client.api("PATCH", &label, Some(&body))?;
            }
            None => {
                client.api("POST", &format!("{path}/labels"), Some(&body))?;
            }
        }
    }
    Ok(())
}

pub struct Setup<'a> {
    pub client: &'a Client,
    pub owner: &'a Account,
    pub repo: &'a Repository,
    pub dest: &'a Path,
}

impl Setup<'_> {
    fn readback(&self) -> Result<Repository, String> {
        let actual = self
            .client
            .find_repo(self.owner, &self.repo.full_name)?
            .ok_or("repository is no longer visible")?;
        if actual.id != self.repo.id || actual.private != self.repo.private {
            return Err("repository identity or visibility changed during setup".into());
        }
        Ok(actual)
    }

    fn protect(&self, path: &str, body: &Value) -> Result<(), String> {
        let client = self.client;
        self.readback()?;
        client.api("PATCH", path, Some(body))?;
        if self.repo.private {
            let actions = format!("{path}/actions/permissions");
            client.api("PUT", &actions, Some(&json!({"enabled": false})))?;
            if client.api("GET", &actions, None)?["enabled"] != false {
                return Err("GitHub did not confirm Actions are disabled".into());
            }
        }
        let actual = self.readback()?;
        if !actual.private {
            let security = actual.security_and_analysis.unwrap_or_default();
            for key in ["secret_scanning", "secret_scanning_push_protection"] {
                if security[key]["status"] != "enabled" {
                    return Err(format!("GitHub did not confirm {key} is enabled"));
                }
            }
        }
        Ok(())
    }

    pub fn configure(
        &self,
        marker: &mut gitops::Marker,
        projects: Projects,
        new: bool,
        push: Option<&str>,
    ) -> usize {
        let client = self.client;
        let repo = &self.repo.full_name;
        let path = format!("repos/{repo}");
        let mut failures = 0;
        let mut report = |step: &str, result: Result<(), String>| match result {
            Ok(()) => {
                println!("  ✓ {step}");
                true
            }
            Err(e) => {
                eprintln!("  ✗ {step}: {e}");
                failures += 1;
                false
            }
        };
        let mut body = settings_body(self.repo.private, new);
        if new {
            body["description"] = json!(marker.name);
        }
        if !report(
            "repository settings and publication protection",
            self.protect(&path, &body),
        ) {
            eprintln!(
                "  Stopped before the push and remaining configuration; re-run to verify the target and its settings."
            );
            return failures;
        }
        let put = |suffix: &str, body: Option<&Value>| {
            client
                .api("PUT", &format!("{path}/{suffix}"), body)
                .map(|_| ())
        };
        // Keep the push/ruleset dependency on the calling thread. Independent
        // housekeeping can overlap it using the same HTTP connection pool.
        std::thread::scope(|scope| {
            let alerts = scope.spawn(|| {
                put("vulnerability-alerts", None)
                    .and_then(|()| put("automated-security-fixes", None))
            });
            let label_task = scope.spawn(|| labels(client, &path));
            let subscription = scope.spawn(|| {
                put(
                    "subscription",
                    Some(&json!({"subscribed":false, "ignored":true})),
                )
            });
            let ready = if let Some(commit) = push {
                let result =
                    gitops::push_main(self.dest, repo, client.token(), commit).and_then(|()| {
                        marker.main_published = true;
                        marker.save(self.dest)
                    });
                report("push main", result)
            } else {
                true
            };
            if ready && !self.repo.private {
                report(
                    "branch rulesets",
                    rulesets::configure(client, repo, self.repo.id),
                );
            }
            if !self.repo.private {
                report(
                    "private vulnerability reporting",
                    put("private-vulnerability-reporting", None),
                );
            }
            report(
                "Project board",
                projects.link(client, self.repo, marker, self.dest),
            );
            for (name, task) in [
                ("Dependabot alerts and security fixes", alerts),
                ("epic and task labels", label_task),
                ("mute notifications", subscription),
            ] {
                report(name, task.join().expect("configuration worker panicked"));
            }
        });
        failures
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn settings_follow_current_policy() {
        let policy: Value =
            serde_json::from_str(include_str!("../../tests/fixtures/github_defaults.json"))
                .unwrap();
        let mut expected = policy["settings"].clone();
        assert_eq!(settings_body(true, true), expected);
        expected["security_and_analysis"] = policy["public_security_and_analysis"].clone();
        assert_eq!(settings_body(false, true), expected);
        for field in [
            "allow_merge_commit",
            "allow_rebase_merge",
            "allow_squash_merge",
        ] {
            assert!(settings_body(false, false).get(field).is_none());
        }
    }
}
