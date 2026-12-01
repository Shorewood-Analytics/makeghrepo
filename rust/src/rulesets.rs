//! Reconcile managed branch rulesets while retaining additional existing restrictions.
#[path = "branch_policy.rs"]
mod branch_policy;
use crate::api::Client;
pub use branch_policy::BranchPolicy;
use serde_json::{Map, Value, json};

pub const RULESET_NAME: &str = "protect-main";
pub const REVIEW_RULESET_NAME: &str = "require-pr-and-ci";
const CREATION_RULESET_NAME: &str = "restrict-branch-creation";
pub const REQUIRED_CHECK: &str = "ci";
pub const GITHUB_ACTIONS_APP_ID: u64 = 15368;
/// History protections apply to everyone, including the owner.
pub fn ruleset_body() -> Value {
    json!({
        "name": RULESET_NAME,
        "target": "branch",
        "enforcement": "active",
        "bypass_actors": [],
        "conditions": {"ref_name": {"include": ["~DEFAULT_BRANCH"], "exclude": []}},
        "rules": [
            {"type": "deletion"},
            {"type": "non_fast_forward"},
        ],
    })
}

/// Personal and organization accounts use the same policy as the stable CLI.
pub fn review_ruleset_body(owner_id: Option<u64>) -> Value {
    let mut body = ruleset_body();
    body["name"] = json!(REVIEW_RULESET_NAME);
    if let Some(id) = owner_id {
        body["bypass_actors"] =
            json!([{"actor_type": "User", "actor_id": id, "bypass_mode": "always"}]);
    }
    body["rules"] = json!([
            {"type": "pull_request", "parameters": {
                "required_approving_review_count": 0,
                "dismiss_stale_reviews_on_push": true,
                "require_code_owner_review": false,
                "require_last_push_approval": false,
                "required_review_thread_resolution": true,
                "allowed_merge_methods": ["merge", "squash", "rebase"],
            }},
            {"type": "required_status_checks", "parameters": {
                // Retain the strict live gate on configure reruns (#126).
                "strict_required_status_checks_policy": true,
                "do_not_enforce_on_create": false,
                "required_status_checks": [
                    {"context": REQUIRED_CHECK, "integration_id": GITHUB_ACTIONS_APP_ID}
                ],
            }},
    ]);
    body
}

pub fn configure(
    client: &Client,
    repo: &str,
    id: u64,
    policy: &BranchPolicy,
    merge_methods: Option<&[&str]>,
) -> Result<(), String> {
    configure_ruleset_with(
        repo,
        id,
        policy,
        merge_methods,
        true,
        |method, path, body| client.api(method, path, body),
    )?;
    if policy.classic_branch_protection {
        branch_policy::configure_classic(client, repo, policy.required_approvals)?;
    }
    Ok(())
}

/// Reject a merge-method edit that would make the managed gate impossible to satisfy.
pub fn preflight_merge_methods(
    client: &Client,
    repo: &str,
    id: u64,
    policy: &BranchPolicy,
    methods: &[&str],
) -> Result<(), String> {
    configure_ruleset_with(
        repo,
        id,
        policy,
        Some(methods),
        false,
        |method, path, body| client.api(method, path, body),
    )?;
    let mut available = methods.to_vec();
    for page in 1.. {
        let rules = client.api(
            "GET",
            &format!("repos/{repo}/rules/branches/main?per_page=100&page={page}"),
            None,
        )?;
        let rules = rules.as_array().ok_or("invalid effective branch rules")?;
        restrict_merge_methods(&mut available, rules)?;
        if rules.len() < 100 {
            break;
        }
    }
    if available == ["merge"]
        && client
            .lookup(&format!("repos/{repo}/branches/main/protection"))?
            .is_some_and(|v| v["required_linear_history"]["enabled"] == true)
    {
        return Err(
            "classic linear history conflicts with the merge methods allowed by the main rulesets"
                .into(),
        );
    }
    Ok(())
}

fn creation_ruleset(refs: Vec<String>) -> Value {
    json!({
        "name": CREATION_RULESET_NAME,
        "target": "branch",
        "enforcement": "active",
        "bypass_actors": [],
        "conditions": {"ref_name": {"include": refs, "exclude": []}},
        "rules": [{"type": "creation"}],
    })
}

// GitHub may reorder checks, rules and ref patterns or add response metadata.
// Require every requested field and exactly the requested members of each array.
fn confirms(actual: &Value, expected: &Value) -> bool {
    match (actual, expected) {
        (Value::Object(a), Value::Object(e)) => e
            .iter()
            .all(|(k, v)| a.get(k).is_some_and(|value| confirms(value, v))),
        (Value::Array(a), Value::Array(e)) => {
            a.len() == e.len() && e.iter().all(|v| a.iter().any(|value| confirms(value, v)))
        }
        _ => actual == expected,
    }
}

fn merge_creation_scope(body: &mut Value, saved: &Value) -> Result<(), String> {
    let scope = &saved["conditions"]["ref_name"];
    let includes = scope["include"]
        .as_array()
        .ok_or("invalid branch creation scope")?;
    let refs = body["conditions"]["ref_name"]["include"]
        .as_array_mut()
        .unwrap();
    // Widen only this CLI's dedicated, bypass-free creation rule. Reject
    // exclusions or additional rules whose meaning would change with its scope.
    if includes.is_empty()
        || !includes.iter().all(|v| {
            v.as_str().is_some_and(|s| {
                matches!(s, "~ALL" | "~DEFAULT_BRANCH") || s.starts_with("refs/heads/")
            })
        })
        || saved["conditions"] != json!({"ref_name":{"include":includes, "exclude":[]}})
        || !saved["rules"]
            .as_array()
            .is_some_and(|r| r.iter().all(|v| v["type"] == "creation"))
    {
        return Err(format!(
            "customized {CREATION_RULESET_NAME} rules or scope; inspect the repository rulesets"
        ));
    }
    for pattern in includes {
        if !refs.contains(pattern) {
            refs.push(pattern.clone());
        }
    }
    refs.sort_by(|a, b| a.as_str().cmp(&b.as_str()));
    Ok(())
}

fn reconcile_gate(
    default: &Value,
    saved: Option<&Value>,
    policy: &BranchPolicy,
) -> Result<Value, String> {
    let mut rule = saved.unwrap_or(default).clone();
    let params = rule["parameters"]
        .as_object_mut()
        .ok_or("invalid saved rule parameters")?;
    for (name, value) in default["parameters"].as_object().unwrap() {
        params.entry(name.clone()).or_insert_with(|| value.clone());
    }
    if default["type"] == "pull_request" {
        let approvals = params["required_approving_review_count"]
            .as_u64()
            .ok_or("invalid saved approval count")?;
        params.insert(
            "required_approving_review_count".into(),
            json!(approvals.max(u64::from(policy.required_approvals))),
        );
        params.insert("required_review_thread_resolution".into(), json!(true));
        params.insert("dismiss_stale_reviews_on_push".into(), json!(true));
    } else {
        params.insert("strict_required_status_checks_policy".into(), json!(true));
        params.insert("do_not_enforce_on_create".into(), json!(false));
        let checks = params["required_status_checks"]
            .as_array_mut()
            .ok_or("invalid required status checks")?;
        if !checks.iter().any(|check| {
            check["context"] == REQUIRED_CHECK && check["integration_id"] == GITHUB_ACTIONS_APP_ID
        }) {
            if let Some(ci) = checks
                .iter_mut()
                .find(|check| check["context"] == REQUIRED_CHECK)
            {
                if ci["integration_id"].as_u64().is_some_and(|id| id != 0) {
                    return Err("existing required ci check belongs to a different app; inspect its integration ID".into());
                }
                ci["integration_id"] = json!(GITHUB_ACTIONS_APP_ID);
            } else {
                checks.push(
                    json!({"context":REQUIRED_CHECK, "integration_id":GITHUB_ACTIONS_APP_ID}),
                );
            }
        }
    }
    Ok(rule)
}

fn restrict_merge_methods(available: &mut Vec<&str>, rules: &[Value]) -> Result<(), String> {
    for rule in rules {
        match rule["type"].as_str().ok_or("invalid effective rule type")? {
            "required_linear_history" => available.retain(|method| *method != "merge"),
            "pull_request" => {
                if let Some(allowed) = rule["parameters"].get("allowed_merge_methods") {
                    let list = allowed.as_array().ok_or("invalid allowed merge methods")?;
                    available.retain(|method| list.iter().any(|v| v == *method));
                }
            }
            "merge_queue" => {
                let queued = rule["parameters"]["merge_method"]
                    .as_str()
                    .ok_or("invalid merge queue method")?;
                available.retain(|method| method.eq_ignore_ascii_case(queued));
            }
            _ => {}
        }
    }
    if available.is_empty() {
        return Err("no merge method satisfies both the repository settings and the main rulesets; inspect the allowed merge methods, merge queue and linear history".into());
    }
    Ok(())
}

fn check_merge_methods(
    metadata: &Value,
    methods: Option<&[&str]>,
    reviews: &Value,
    history: &[Value],
) -> Result<(), String> {
    let mut available = [
        ("merge", "allow_merge_commit"),
        ("squash", "allow_squash_merge"),
        ("rebase", "allow_rebase_merge"),
    ]
    .into_iter()
    .filter(|(m, field)| methods.map_or(metadata[*field] != false, |list| list.contains(m)))
    .map(|(m, _)| m)
    .collect();
    restrict_merge_methods(&mut available, history)?;
    restrict_merge_methods(&mut available, std::slice::from_ref(reviews))
}

fn configure_ruleset_with(
    repo: &str,
    expected_id: u64,
    policy: &BranchPolicy,
    merge_methods: Option<&[&str]>,
    apply: bool,
    mut api: impl FnMut(&str, &str, Option<&Value>) -> Result<Value, String>,
) -> Result<(), String> {
    policy.validate()?;
    // Resolve the repository owner, never the caller or commit author identity.
    let metadata = api("GET", &format!("repos/{repo}"), None)?;
    if metadata["id"].as_u64() != Some(expected_id) || metadata["default_branch"] != "main" {
        return Err(
            "could not confirm the recorded repository and main as its default branch".into(),
        );
    }
    let owner = &metadata["owner"];
    if !owner["login"].as_str().is_some_and(|login| {
        repo.split_once('/')
            .is_some_and(|(expected, _)| expected.eq_ignore_ascii_case(login))
    }) {
        return Err("repository metadata does not match the requested owner".into());
    }
    let owner_id = match owner["type"].as_str() {
        Some("Organization") => None,
        Some("User") => Some(
            owner["id"]
                .as_u64()
                .filter(|&id| id > 0)
                .ok_or("missing verified owner ID")?,
        ),
        _ => return Err("unsupported repository owner type".into()),
    };
    let owner_gate = review_ruleset_body(owner_id);
    let mut bodies = vec![ruleset_body(), owner_gate.clone()];
    if policy.required_approvals > 0 || policy.classic_branch_protection {
        bodies[1]["bypass_actors"] = json!([]);
    }
    if !policy.restrict_branch_creation.is_empty() {
        bodies.push(creation_ruleset(policy.creation_refs()));
    }
    let mut existing = Vec::new();
    for page in 1.. {
        let batch = api(
            "GET",
            &format!("repos/{repo}/rulesets?includes_parents=false&per_page=100&page={page}"),
            None,
        )?;
        let batch = batch.as_array().ok_or("invalid ruleset listing")?;
        existing.extend(batch.iter().cloned());
        if batch.len() < 100 {
            break;
        }
    }
    let mut ids = vec![None; bodies.len()];
    let mut saved_rules = vec![Map::new(); bodies.len()];
    let mut saved_bodies = vec![Value::Null; bodies.len()];
    // Validate both full bodies before writing. Refuse customized scopes or
    // conflicting gate policies instead of silently widening the owner bypass.
    for (index, body) in bodies.iter_mut().enumerate() {
        let name = body["name"].as_str().unwrap().to_string();
        let matches: Vec<_> = existing.iter().filter(|r| r["name"] == name).collect();
        if matches.len() > 1 {
            return Err(format!(
                "duplicate ruleset {name:?}; reconcile it manually before configuring"
            ));
        }
        if let Some(found) = matches.first() {
            let id = found["id"]
                .as_u64()
                .filter(|&id| id > 0)
                .ok_or("invalid ruleset ID")?;
            ids[index] = Some(id);
            let saved = api("GET", &format!("repos/{repo}/rulesets/{id}"), None)?;
            if saved["name"] != name {
                return Err(format!(
                    "ruleset {id} changed name; inspect the repository rulesets"
                ));
            }
            if index == 2 {
                merge_creation_scope(body, &saved)?;
            }
            // An existing empty bypass is a deliberate stronger policy.
            if index == 1 && saved["bypass_actors"] == json!([]) {
                body["bypass_actors"] = json!([]);
            }
            if ["target", "enforcement"]
                .iter()
                .any(|k| saved[*k] != body[*k])
                || (index != 2 && saved["conditions"] != body["conditions"])
                || (saved["bypass_actors"] != body["bypass_actors"]
                    && !(index == 1 && saved["bypass_actors"] == owner_gate["bypass_actors"]))
            {
                return Err(format!(
                    "customized ruleset {name:?}; review its scope/bypasses manually"
                ));
            }
            saved_bodies[index] = saved.clone();
            for rule in saved["rules"].as_array().ok_or("invalid ruleset rules")? {
                let kind = rule["type"].as_str().ok_or("invalid rule type")?;
                if saved_rules[index]
                    .insert(kind.into(), rule.clone())
                    .is_some()
                {
                    return Err(format!("duplicate rule in {name:?}; reconcile it manually"));
                }
            }
        }
    }
    let mut saved_rules = saved_rules.into_iter();
    let legacy = saved_rules.next().unwrap();
    let gates = saved_rules.next().unwrap();
    let gate_types = ["pull_request", "required_status_checks"];
    if gates.keys().any(|k| !gate_types.contains(&k.as_str())) {
        return Err(format!(
            "customized rules in {REVIEW_RULESET_NAME:?}; cannot grant owner bypass"
        ));
    }
    for default in bodies[1]["rules"].as_array_mut().unwrap() {
        let kind = default["type"].as_str().unwrap();
        let replacement = reconcile_gate(
            default,
            gates.get(kind).or_else(|| legacy.get(kind)),
            policy,
        )?;
        if let (Some(old), Some(new)) = (legacy.get(kind), gates.get(kind))
            && old != new
            && !confirms(new, &reconcile_gate(default, Some(old), policy)?)
        {
            return Err(format!(
                "conflicting {kind} rules; reconcile them manually before configuring"
            ));
        }
        *default = replacement;
    }
    let history = bodies[0]["rules"].as_array_mut().unwrap();
    for (kind, rule) in legacy {
        if !gate_types.contains(&kind.as_str()) {
            if let Some(existing) = history.iter_mut().find(|r| r["type"] == kind) {
                *existing = rule;
            } else {
                history.push(rule);
            }
        }
    }
    if policy.require_signed_commits && !history.iter().any(|r| r["type"] == "required_signatures")
    {
        history.push(json!({"type":"required_signatures"}));
    }
    check_merge_methods(
        &metadata,
        merge_methods,
        &bodies[1]["rules"][0],
        bodies[0]["rules"].as_array().unwrap(),
    )?;
    if !apply {
        return Ok(());
    }
    // The replacement gate must succeed before removing the legacy gate.
    // A failed migration therefore leaves an existing repo's PR/CI gate intact.
    for index in [1, 0, 2].into_iter().take(bodies.len()) {
        let body = &bodies[index];
        if confirms(&saved_bodies[index], body) {
            continue;
        }
        let response = match ids[index] {
            Some(id) => api("PUT", &format!("repos/{repo}/rulesets/{id}"), Some(body))?,
            None => api("POST", &format!("repos/{repo}/rulesets"), Some(body))?,
        };
        let id = response["id"]
            .as_u64()
            .filter(|&id| id > 0)
            .ok_or("ruleset write returned no ID; inspect repository rulesets before retrying")?;
        if ids[index].is_some_and(|expected| id != expected)
            || !confirms(
                &api("GET", &format!("repos/{repo}/rulesets/{id}"), None)?,
                body,
            )
        {
            return Err(format!(
                "could not confirm ruleset {} after writing; inspect https://github.com/{repo}/settings/rules",
                body["name"]
            ));
        }
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    fn defaults() -> Value {
        // Shared with tests/test_github.py: both implementations must obey it.
        serde_json::from_str(include_str!("../../tests/fixtures/github_defaults.json"))
            .expect("valid policy fixture")
    }

    #[test]
    fn ruleset_matches_shared_policy() {
        assert_eq!(ruleset_body(), defaults()["ruleset"]);
        assert_eq!(review_ruleset_body(Some(123)), defaults()["review_ruleset"]);
    }

    struct RulesetApi {
        state: std::collections::BTreeMap<u64, Value>,
        calls: Vec<(String, String, Option<Value>)>,
        owner: Value,
        fail_write: usize,
    }

    impl RulesetApi {
        fn new(state: impl IntoIterator<Item = (u64, Value)>) -> Self {
            Self {
                state: state.into_iter().collect(),
                calls: Vec::new(),
                owner: json!({"login": "me", "id": 123, "type": "User"}),
                fail_write: 0,
            }
        }

        fn writes(&self) -> Vec<&(String, String, Option<Value>)> {
            self.calls.iter().filter(|c| c.0 != "GET").collect()
        }

        fn configure(&mut self) -> Result<(), String> {
            self.configure_with(&BranchPolicy::default(), None)
        }

        fn configure_with(
            &mut self,
            policy: &BranchPolicy,
            methods: Option<&[&str]>,
        ) -> Result<(), String> {
            configure_ruleset_with("me/r", 13, policy, methods, true, |method, path, body| {
                self.calls.push((method.into(), path.into(), body.cloned()));
                if method == "GET" {
                    if path == "repos/me/r" {
                        return Ok(json!({"owner": self.owner, "id":13, "default_branch":"main"}));
                    }
                    if path.contains('?') {
                        let page: usize = path.rsplit("page=").next().unwrap().parse().unwrap();
                        return Ok(json!(
                            self.state
                                .iter()
                                .skip((page - 1) * 100)
                                .take(100)
                                .map(|(id, v)| json!({"id": id, "name": v["name"]}))
                                .collect::<Vec<_>>()
                        ));
                    }
                    let id = path.rsplit('/').next().unwrap().parse::<u64>().unwrap();
                    return Ok(self.state[&id].clone());
                }
                if self.fail_write > 0 && self.writes().len() == self.fail_write {
                    return Err("write rejected".into());
                }
                let id = if method == "PUT" {
                    path.rsplit('/').next().unwrap().parse().unwrap()
                } else {
                    self.state.keys().last().copied().unwrap_or(0) + 1
                };
                self.state.insert(id, body.unwrap().clone());
                Ok(json!({"id": id}))
            })
        }
    }

    fn legacy_policy() -> Value {
        let policy = defaults();
        let mut legacy = policy["ruleset"].clone();
        legacy["rules"].as_array_mut().unwrap().extend(
            policy["review_ruleset"]["rules"]
                .as_array()
                .unwrap()
                .iter()
                .cloned(),
        );
        legacy
    }

    #[test]
    fn owner_only_bypass_survives_reruns() {
        let policy = defaults();
        for mode in ["new", "legacy", "split", "partial"] {
            let mut api = RulesetApi::new([(7, json!({"name": "another-rule"}))]);
            if mode != "new" {
                api.state.insert(
                    42,
                    if mode == "split" {
                        policy["ruleset"].clone()
                    } else {
                        legacy_policy()
                    },
                );
            }
            if ["split", "partial"].contains(&mode) {
                api.state.insert(43, policy["review_ruleset"].clone());
            }
            api.configure().unwrap();
            let writes = api.writes();
            if mode == "new" || mode == "legacy" {
                assert_eq!(writes.len(), 2);
                assert_eq!(writes[0].2, Some(policy["review_ruleset"].clone()));
                assert_eq!(writes[1].2, Some(policy["ruleset"].clone()));
            }
            assert_eq!(api.state.len(), 3);
            assert_eq!(api.state[&7], json!({"name": "another-rule"}));
            assert!(api.state.values().any(|v| v == &policy["review_ruleset"]));
            assert!(api.state.values().any(|v| v == &policy["ruleset"]));
            api.calls.clear();
            api.configure().unwrap();
            assert!(api.writes().is_empty());
        }
    }

    #[test]
    fn migration_retains_extra_checks_and_unrelated_rules() {
        let mut legacy = legacy_policy();
        legacy["rules"][2]["parameters"]["require_extra_approval_for_unattributed_changes"] =
            json!(true);
        legacy["rules"][3]["parameters"]["required_status_checks"]
            .as_array_mut()
            .unwrap()
            .push(json!({"context": "security"}));
        legacy["rules"]
            .as_array_mut()
            .unwrap()
            .push(json!({"type": "required_signatures"}));
        let mut api = RulesetApi::new([(42, legacy.clone())]);
        api.configure().unwrap();
        assert_eq!(
            api.state[&43]["rules"],
            json!([legacy["rules"][2], legacy["rules"][3]])
        );
        assert_eq!(
            api.state[&42]["rules"],
            json!([legacy["rules"][0], legacy["rules"][1], legacy["rules"][4]])
        );
        assert_eq!(api.state[&42]["bypass_actors"], json!([]));
        let expected = api.state.clone();
        api.configure().unwrap();
        assert_eq!(api.state, expected);
    }

    #[test]
    fn failed_migration_retains_legacy_gate() {
        for failure in [1, 2] {
            let legacy = legacy_policy();
            let mut api = RulesetApi::new([(42, legacy.clone())]);
            api.fail_write = failure;
            assert_eq!(api.configure().unwrap_err(), "write rejected");
            assert_eq!(api.state[&42], legacy);
            assert_eq!(api.writes().len(), failure);
        }
    }

    #[test]
    fn unverified_owner_never_grants_bypass() {
        for owner in [
            json!({"type": "Bot", "login": "me", "id": 123}),
            json!({"type": "User", "login": "someone-else", "id": 123}),
            json!({"type": "User", "login": "me"}),
            json!({"type": "User", "login": "me", "id": true}),
            json!({"type": "User", "login": "me", "id": 0}),
        ] {
            let mut api = RulesetApi::new([]);
            api.owner = owner;
            assert!(api.configure().is_err());
            assert!(api.writes().is_empty());
        }
    }

    #[test]
    fn ambiguous_policy_refused_before_writes() {
        for customization in [
            "scope",
            "enforcement",
            "bypass",
            "hidden_bypass",
            "duplicate",
            "conflict",
            "extra_gate",
        ] {
            let mut legacy = legacy_policy();
            let mut review = defaults()["review_ruleset"].clone();
            match customization {
                "scope" => legacy["conditions"]["ref_name"]["include"]
                    .as_array_mut()
                    .unwrap()
                    .push(json!("refs/heads/release/*")),
                "enforcement" => legacy["enforcement"] = json!("disabled"),
                "bypass" => {
                    legacy["bypass_actors"] =
                        json!([{"actor_type": "RepositoryRole", "actor_id": 5}])
                }
                "hidden_bypass" => {
                    legacy.as_object_mut().unwrap().remove("bypass_actors");
                }
                "conflict" => {
                    review["rules"][0]["parameters"]["required_approving_review_count"] = json!(2)
                }
                "extra_gate" => review["rules"]
                    .as_array_mut()
                    .unwrap()
                    .push(json!({"type": "required_signatures"})),
                _ => {}
            }
            let mut api = RulesetApi::new([(42, legacy.clone()), (43, review)]);
            if customization == "duplicate" {
                api.state.insert(44, legacy);
            }
            assert!(api.configure().is_err(), "{customization}");
            assert!(api.writes().is_empty(), "{customization}");
        }
    }

    #[test]
    fn custom_policy_is_enforced_read_back_and_extended_without_duplicates() {
        let mut policy = BranchPolicy {
            required_approvals: 2,
            require_signed_commits: true,
            restrict_branch_creation: vec!["release/*".into()],
            ..BranchPolicy::default()
        };
        let mut api = RulesetApi::new([]);
        api.configure_with(&policy, None).unwrap();
        let gate = &api.state[&1];
        assert_eq!(gate["bypass_actors"], json!([]));
        assert_eq!(
            gate["rules"][0]["parameters"]["required_approving_review_count"],
            2
        );
        assert!(
            api.state[&2]["rules"]
                .as_array()
                .unwrap()
                .contains(&json!({"type":"required_signatures"}))
        );
        assert_eq!(
            api.state[&3],
            creation_ruleset(vec!["refs/heads/release/*".into()])
        );
        // Preserve previously installed protection even when the invocation only
        // requests a new pattern or a lower review count.
        policy.restrict_branch_creation = vec!["hotfix/*".into()];
        policy.required_approvals = 1;
        policy.require_signed_commits = false;
        let saved_gate = api.state[&1].clone();
        let saved_history = api.state[&2].clone();
        api.calls.clear();
        api.configure_with(&policy, None).unwrap();
        assert_eq!(api.writes().len(), 1);
        assert_eq!(api.state[&1], saved_gate);
        assert_eq!(api.state[&2], saved_history);
        assert_eq!(
            api.state[&3],
            creation_ruleset(vec![
                "refs/heads/hotfix/*".into(),
                "refs/heads/release/*".into()
            ])
        );
        api.calls.clear();
        api.configure_with(&policy, None).unwrap();
        assert!(api.writes().is_empty());
    }

    #[test]
    fn honors_existing_empty_personal_bypass() {
        let gate = review_ruleset_body(None);
        let mut api = RulesetApi::new([(1, gate.clone())]);
        api.configure().unwrap();
        assert_eq!(api.state[&1], gate);
    }

    #[test]
    fn classic_mode_closes_the_personal_ruleset_bypass_even_before_classic_is_installed() {
        let mut api = RulesetApi::new([(1, review_ruleset_body(Some(123)))]);
        let policy = BranchPolicy {
            classic_branch_protection: true,
            ..BranchPolicy::default()
        };
        api.configure_with(&policy, None).unwrap();
        assert_eq!(api.state[&1]["bypass_actors"], json!([]));
    }

    #[test]
    fn strengthened_split_gate_survives_retry_after_partial_migration() {
        let legacy = legacy_policy();
        let mut api = RulesetApi::new([(42, legacy.clone())]);
        let policy = BranchPolicy {
            required_approvals: 3,
            ..BranchPolicy::default()
        };
        api.fail_write = 2;
        assert!(api.configure_with(&policy, None).is_err());
        assert_eq!(api.state[&42], legacy);
        api.fail_write = 0;
        api.configure_with(&policy, None).unwrap();
        assert_eq!(api.state[&42], ruleset_body());
        assert_eq!(
            api.state[&43]["rules"][0]["parameters"]["required_approving_review_count"],
            3
        );
    }

    #[test]
    fn refuses_conflicting_merge_methods_and_custom_creation_scope_before_writes() {
        let mut linear = ruleset_body();
        linear["rules"]
            .as_array_mut()
            .unwrap()
            .push(json!({"type":"required_linear_history"}));
        let mut api = RulesetApi::new([(2, linear)]);
        assert!(
            api.configure_with(&BranchPolicy::default(), Some(&["merge"]))
                .is_err()
        );
        assert!(api.writes().is_empty());
        let policy = BranchPolicy {
            restrict_branch_creation: vec!["hotfix/*".into()],
            ..BranchPolicy::default()
        };
        let mut creation = creation_ruleset(vec!["refs/heads/release/*".into()]);
        creation["conditions"]["ref_name"]["exclude"] = json!(["refs/heads/release/test"]);
        api.state.insert(3, creation);
        assert!(api.configure_with(&policy, Some(&["squash"])).is_err());
        assert!(api.writes().is_empty());
    }

    #[test]
    fn evaluates_repository_and_inherited_merge_rules_together() {
        let mut available = vec!["merge", "squash", "rebase"];
        let rules = json!([
            {"type":"required_linear_history"},
            {"type":"pull_request", "parameters":{"allowed_merge_methods":["merge","squash"]}},
        ]);
        restrict_merge_methods(&mut available, rules.as_array().unwrap()).unwrap();
        assert_eq!(available, ["squash"]);
        let queue = json!({"type":"merge_queue","parameters":{"merge_method":"REBASE"}});
        assert!(restrict_merge_methods(&mut available, &[queue]).is_err());
    }

    #[test]
    fn ruleset_listing_is_paginated() {
        let mut api = RulesetApi::new((0..100).map(|i| (i, json!({"name": format!("other-{i}")}))));
        api.state.insert(142, legacy_policy());
        api.configure().unwrap();
        assert!(api.calls.iter().any(|c| c.1.ends_with("page=2")));
        assert_eq!(api.calls.last().unwrap().1, "repos/me/r/rulesets/142");
    }
}
