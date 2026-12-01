//! GitHub repository configuration and the first-publication gates.
use serde_json::{Map, Value, json};
use std::path::Path;

use crate::api::{Account, Client, Repository};
use crate::{gitops, merge_policy::MergePolicy, projects::Projects, rulesets};

const LABELS: &[(&str, &str)] = &[("epic", "3E4B9E"), ("task", "C5DEF5")];

fn settings_body(private: bool, merge_settings: &Map<String, Value>) -> Value {
    let mut body = json!({
        "has_wiki": false, "allow_auto_merge": true, "allow_update_branch": true,
        "delete_branch_on_merge": true
    });
    body.as_object_mut().unwrap().extend(merge_settings.clone());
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

    fn apply_settings(
        &self,
        path: &str,
        new: bool,
        name: &str,
        policy: &MergePolicy,
        current: &Repository,
    ) -> Result<Map<String, Value>, String> {
        let merge_settings = policy.settings(new, &current.settings)?;
        let mut body = settings_body(current.private, &merge_settings);
        if new {
            body["description"] = json!(name);
        }
        self.client.api("PATCH", path, Some(&body))?;
        Ok(merge_settings)
    }

    fn confirm_settings(
        actual: &Repository,
        merge_settings: &Map<String, Value>,
    ) -> Result<(), String> {
        for (field, expected) in merge_settings {
            if actual.settings.get(field) != Some(expected) {
                return Err(format!("GitHub did not confirm {field} = {expected}"));
            }
        }
        if !actual.private {
            let security = actual.security_and_analysis.as_ref();
            for key in ["secret_scanning", "secret_scanning_push_protection"] {
                if !security.is_some_and(|s| s[key]["status"] == "enabled") {
                    return Err(format!("GitHub did not confirm {key} is enabled"));
                }
            }
        }
        Ok(())
    }

    fn disable_actions(&self, path: &str) -> Result<(), String> {
        let path = format!("{path}/actions/permissions");
        self.client
            .api("PUT", &path, Some(&json!({"enabled": false})))?;
        if self.client.api("GET", &path, None)?["enabled"] != false {
            return Err("GitHub did not confirm Actions are disabled".into());
        }
        Ok(())
    }

    pub fn configure(
        &self,
        marker: &mut gitops::Marker,
        projects: Projects,
        new: bool,
        push: Option<&str>,
        merge_policy: &MergePolicy,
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
        let merge_methods = merge_policy.allowed_methods();
        if push.is_none()
            && !self.repo.private
            && let Some(methods) = &merge_methods
            && !report(
                "merge method compatibility with managed main rulesets",
                rulesets::preflight_merge_methods(
                    client,
                    repo,
                    self.repo.id,
                    &marker.branch_policy,
                    methods,
                ),
            )
        {
            return failures;
        }
        let current = match self.readback() {
            Ok(repo) => repo,
            Err(err) => {
                report("verify repository before settings", Err(err));
                return failures;
            }
        };
        let settings = self.apply_settings(&path, new, &marker.name, merge_policy, &current);
        // Even an unsuccessful PATCH may have taken effect. Reconfirm the
        // target before running independent steps or repairing published main.
        let actual = match self.readback() {
            Ok(repo) => repo,
            Err(err) => {
                if let Err(settings_err) = settings {
                    report("repository settings", Err(settings_err));
                }
                report("verify repository after settings", Err(err));
                return failures;
            }
        };
        let settings_ready = report(
            "repository settings and publication protection",
            settings.and_then(|expected| Self::confirm_settings(&actual, &expected)),
        );
        let actions_ready =
            !actual.private || report("disable Actions", self.disable_actions(&path));
        if actual.private
            && let Err(err) = self.readback()
        {
            report("verify repository after Actions configuration", Err(err));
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
            let ready = if push.is_some() && !(settings_ready && actions_ready) {
                report(
                    "push main",
                    Err("publication settings are unconfirmed; retry to publish".into()),
                )
            } else if let Some(commit) = push {
                let result =
                    gitops::push_main(self.dest, repo, client.token(), commit).and_then(|()| {
                        marker.main_published = true;
                        marker.save(self.dest)
                    });
                report("push main", result)
            } else {
                true
            };
            let policies_ready = if ready && !self.repo.private {
                report(
                    "branch protection and rulesets",
                    rulesets::configure(
                        client,
                        repo,
                        self.repo.id,
                        &marker.branch_policy,
                        if settings_ready {
                            merge_methods.as_deref()
                        } else {
                            None
                        },
                    ),
                )
            } else {
                ready
            };
            if settings_ready && policies_ready && marker.pending_merge_policy.take().is_some() {
                report("record confirmed merge settings", marker.save(self.dest));
            }
            if !self.repo.private {
                report(
                    "private vulnerability reporting",
                    put("private-vulnerability-reporting", None),
                );
            }
            if !projects.is_skipped() {
                report(
                    "Project board",
                    projects.link(client, self.repo, marker, self.dest),
                );
            }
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
        let merge = MergePolicy::default();
        let new = merge.settings(true, &Map::new()).unwrap();
        let resume = merge.settings(false, &Map::new()).unwrap();
        assert_eq!(settings_body(true, &new), expected);
        expected["security_and_analysis"] = policy["public_security_and_analysis"].clone();
        assert_eq!(settings_body(false, &new), expected);
        for field in [
            "allow_merge_commit",
            "allow_rebase_merge",
            "allow_squash_merge",
            "merge_commit_title",
            "merge_commit_message",
            "squash_merge_commit_title",
            "squash_merge_commit_message",
        ] {
            assert!(settings_body(false, &resume).get(field).is_none());
        }
    }
}
