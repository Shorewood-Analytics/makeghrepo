//! Optional additions to the default branch rulesets and GitHub's classic protection.
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};

use super::{GITHUB_ACTIONS_APP_ID, REQUIRED_CHECK};
use crate::api::Client;

#[derive(clap::Args, Clone, Debug, Default, Deserialize, Serialize, PartialEq, Eq)]
#[serde(default, deny_unknown_fields)]
pub struct BranchPolicy {
    /// Restrict branch creation for everyone. Repeat a branch glob (e.g. 'release/*') or use '~ALL'.
    #[arg(long, value_name = "BRANCH-GLOB")]
    pub restrict_branch_creation: Vec<String>,
    /// Minimum approving reviews before merging a pull request into main.
    #[arg(long, default_value_t = 0, value_parser = clap::value_parser!(u8).range(0..=6))]
    pub required_approvals: u8,
    /// Require signed commits on the default branch.
    #[arg(long)]
    pub require_signed_commits: bool,
    /// Also enforce classic main protection, including required PRs and CI for administrators.
    #[arg(long)]
    pub classic_branch_protection: bool,
}

impl BranchPolicy {
    pub fn with_requested(&self, requested: &Self) -> Self {
        let mut patterns = self.restrict_branch_creation.clone();
        for pattern in &requested.restrict_branch_creation {
            if !patterns.contains(pattern) {
                patterns.push(pattern.clone());
            }
        }
        Self {
            restrict_branch_creation: patterns,
            required_approvals: self.required_approvals.max(requested.required_approvals),
            require_signed_commits: self.require_signed_commits || requested.require_signed_commits,
            classic_branch_protection: self.classic_branch_protection
                || requested.classic_branch_protection,
        }
    }

    pub fn validate(&self) -> Result<(), String> {
        if self.required_approvals > 6 {
            return Err("--required-approvals must be between 0 and 6".into());
        }
        for pattern in &self.restrict_branch_creation {
            if matches!(pattern.as_str(), "~ALL" | "~DEFAULT_BRANCH") {
                continue;
            }
            let glob = pattern.strip_prefix("refs/heads/").unwrap_or(pattern);
            if glob.is_empty()
                || glob.starts_with("refs/")
                || glob.starts_with('-')
                || glob.ends_with('.')
                || glob.contains("..")
                || glob.contains("@{")
                || glob.chars().any(|c| c.is_control() || " ~:\\".contains(c))
                || glob
                    .split('/')
                    .any(|c| c.is_empty() || c.starts_with('.') || c.ends_with(".lock"))
            {
                return Err(format!(
                    "invalid branch creation pattern {pattern:?}; use a branch name or glob such as 'release/*' or 'teams/**/*'"
                ));
            }
        }
        Ok(())
    }

    pub(super) fn creation_refs(&self) -> Vec<String> {
        let mut refs: Vec<_> = self
            .restrict_branch_creation
            .iter()
            .map(|p| {
                if p.starts_with('~') || p.starts_with("refs/heads/") {
                    p.clone()
                } else {
                    format!("refs/heads/{p}")
                }
            })
            .collect();
        refs.sort();
        refs.dedup();
        refs
    }
}

fn classic_body(approvals: u8) -> Value {
    json!({
        "required_status_checks": {
            "strict": true,
            "contexts": [],
            "checks": [{"context": REQUIRED_CHECK, "app_id": GITHUB_ACTIONS_APP_ID}]
        },
        "enforce_admins": true,
        "required_pull_request_reviews": {
            "dismiss_stale_reviews": true,
            "required_approving_review_count": approvals
        },
        "restrictions": null,
        "required_conversation_resolution": true,
        "allow_force_pushes": false,
        "allow_deletions": false
    })
}

fn check_classic(actual: &Value, approvals: u8) -> Result<(), String> {
    let reviews = &actual["required_pull_request_reviews"];
    let checks = &actual["required_status_checks"];
    let bypass = &reviews["bypass_pull_request_allowances"];
    let has_bypass = !bypass.is_null()
        && ["users", "teams", "apps"]
            .iter()
            .any(|key| !bypass[*key].as_array().is_some_and(Vec::is_empty));
    let ci = checks["checks"].as_array().is_some_and(|checks| {
        checks
            .iter()
            .any(|c| c["context"] == REQUIRED_CHECK && c["app_id"] == GITHUB_ACTIONS_APP_ID)
    });
    for (ok, setting) in [
        (
            actual["enforce_admins"]["enabled"] == true,
            "administrator enforcement",
        ),
        (
            actual["allow_force_pushes"]["enabled"] == false,
            "blocked force pushes",
        ),
        (
            actual["allow_deletions"]["enabled"] == false,
            "blocked deletions",
        ),
        (
            actual["required_conversation_resolution"]["enabled"] == true,
            "conversation resolution",
        ),
        (
            checks["strict"] == true && ci,
            "up-to-date GitHub Actions ci",
        ),
        (
            reviews["dismiss_stale_reviews"] == true,
            "dismissal of stale reviews",
        ),
        (
            reviews["required_approving_review_count"]
                .as_u64()
                .is_some_and(|n| n >= u64::from(approvals)),
            "minimum approving reviews",
        ),
        (!has_bypass, "empty pull request bypass allowances"),
    ] {
        if !ok {
            return Err(format!(
                "classic main protection could not confirm {setting}; inspect the branch protection settings"
            ));
        }
    }
    Ok(())
}

fn ensure_classic(
    approvals: u8,
    mut read: impl FnMut() -> Result<Option<Value>, String>,
    mut write: impl FnMut(&str, &str, &Value) -> Result<(), String>,
) -> Result<(), String> {
    // PUT replaces the whole protection, including restrictions and allowances.
    // Never reconstruct an existing policy from a possibly partial GET response.
    if let Some(existing) = read()? {
        check_classic(&existing, 0)?;
        if existing["required_pull_request_reviews"]["required_approving_review_count"]
            .as_u64()
            .unwrap()
            >= u64::from(approvals)
        {
            return Ok(());
        }
        // PATCH the single review setting; preserve reviewer restrictions,
        // additional status checks and any organization-specific settings.
        write(
            "PATCH",
            "/required_pull_request_reviews",
            &json!({"required_approving_review_count": approvals}),
        )?;
    } else {
        write("PUT", "", &classic_body(approvals))?;
    }
    let actual = read()?.ok_or("classic main protection missing after update")?;
    check_classic(&actual, approvals)
}

pub(super) fn configure_classic(client: &Client, repo: &str, approvals: u8) -> Result<(), String> {
    let path = format!("repos/{repo}/branches/main/protection");
    ensure_classic(
        approvals,
        || client.lookup(&path),
        |method, suffix, body| {
            client
                .api(method, &format!("{path}{suffix}"), Some(body))
                .map(|_| ())
        },
    )
}

#[cfg(test)]
mod tests {
    use super::*;

    fn actual() -> Value {
        json!({
            "enforce_admins": {"enabled": true}, "allow_force_pushes":{"enabled":false},
            "allow_deletions":{"enabled":false}, "required_conversation_resolution":{"enabled":true},
            "required_status_checks": {"strict":true,"checks":[{"context":"ci","app_id":15368},{"context":"security","app_id":1}]},
            "required_pull_request_reviews":{"dismiss_stale_reviews":true,"required_approving_review_count":3,"require_code_owner_reviews":true},
            "restrictions":{"teams":[{"slug":"trusted"}]}
        })
    }

    #[test]
    fn branch_patterns_are_validated_and_normalized() {
        let mut policy = BranchPolicy {
            restrict_branch_creation: vec![
                "refs/heads/release/*".into(),
                "release/*".into(),
                "team/**/*".into(),
            ],
            ..BranchPolicy::default()
        };
        policy.validate().unwrap();
        assert_eq!(
            policy.creation_refs(),
            ["refs/heads/release/*", "refs/heads/team/**/*"]
        );
        for bad in [
            "",
            "refs/tags/v*",
            "test/.private",
            "a..b",
            "hot.fix.lock/b",
            "a//b",
            "a\nb",
            "../*",
        ] {
            policy.restrict_branch_creation = vec![bad.into()];
            assert!(policy.validate().is_err(), "{bad:?}");
        }
    }

    #[test]
    fn accepts_github_special_conditions_and_wildcard_classes() {
        let p = BranchPolicy {
            restrict_branch_creation: vec![
                "~ALL".into(),
                "~DEFAULT_BRANCH".into(),
                "français/v[0-9]?".into(),
            ],
            ..BranchPolicy::default()
        };
        p.validate().unwrap();
        assert_eq!(
            p.creation_refs(),
            ["refs/heads/français/v[0-9]?", "~ALL", "~DEFAULT_BRANCH"]
        );
    }

    #[test]
    fn creates_classic_protection_and_confirms_github_readback() {
        let mut reads = [None, Some(actual())].into_iter();
        let mut writes = Vec::new();
        ensure_classic(
            2,
            || Ok(reads.next().unwrap()),
            |method, suffix, body| {
                assert_eq!((method, suffix), ("PUT", ""));
                writes.push(body.clone());
                Ok(())
            },
        )
        .unwrap();
        assert_eq!(writes.len(), 1);
        assert_eq!(
            writes[0]["required_pull_request_reviews"]["required_approving_review_count"],
            2
        );
        assert_eq!(writes[0]["enforce_admins"], true);
        assert_eq!(
            writes[0]["required_status_checks"]["checks"],
            json!([{"context":"ci","app_id":15368}])
        );
        assert!(
            ensure_classic(2, || Ok(None), |_, _, _| Ok(()))
                .unwrap_err()
                .contains("missing")
        );
    }

    #[test]
    fn increases_only_classic_review_count_on_resume() {
        let mut old = actual();
        old["required_pull_request_reviews"]["required_approving_review_count"] = json!(1);
        let mut reads = [Some(old), Some(actual())].into_iter();
        let mut calls = 0;
        ensure_classic(
            3,
            || Ok(reads.next().unwrap()),
            |method, suffix, body| {
                calls += 1;
                assert_eq!(
                    (method, suffix),
                    ("PATCH", "/required_pull_request_reviews")
                );
                assert_eq!(body, &json!({"required_approving_review_count":3}));
                Ok(())
            },
        )
        .unwrap();
        assert_eq!(calls, 1);
    }

    #[test]
    fn existing_classic_protections_are_preserved() {
        ensure_classic(
            2,
            || Ok(Some(actual())),
            |_, _, _| panic!("replaced a stronger policy"),
        )
        .unwrap();
        for changed in ["checks", "bypass", "force", "resolution"] {
            let mut weak = actual();
            match changed {
                "checks" => weak["required_status_checks"]["checks"][0]["app_id"] = json!(77),

                "bypass" => {
                    weak["required_pull_request_reviews"]["bypass_pull_request_allowances"] =
                        json!({"users":[{"login":"me"}],"teams":[],"apps":[]})
                }
                "force" => weak["allow_force_pushes"]["enabled"] = json!(true),
                _ => weak["required_conversation_resolution"]["enabled"] = json!(false),
            }
            assert!(
                ensure_classic(
                    2,
                    || Ok(Some(weak.clone())),
                    |_, _, _| panic!("overwrote custom policy")
                )
                .is_err()
            );
        }
        assert!(
            ensure_classic(
                0,
                || Err("403 forbidden".into()),
                |_, _, _| panic!("failed read is not absence")
            )
            .is_err()
        );
    }
}
