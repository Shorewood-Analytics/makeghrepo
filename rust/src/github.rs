//! Direct GitHub REST and GraphQL operations. The caller owns the HTTP transport.
use anyhow::{Context, Result, bail, ensure};
use base64::{Engine, engine::general_purpose::STANDARD};
use reqwest::{Method, StatusCode, blocking::Client};
use serde_json::{Value, json};
use std::{io::Read, time::Duration};

use crate::catalog::{self, Files};

pub struct GitHub {
    base: String,
    client: Client,
}

pub fn field<'a>(object: &'a Value, key: &str) -> Result<&'a str> {
    object[key]
        .as_str()
        .filter(|v| !v.is_empty())
        .with_context(|| format!("Expected GitHub field {key}"))
}

fn validate_endpoint(base: &str) -> Result<()> {
    let url = reqwest::Url::parse(base).context("Invalid host operation endpoint")?;
    ensure!(
        (url.scheme() == "https"
            || (url.scheme() == "http" && url.host_str() == Some("127.0.0.1")))
            && url.host_str().is_some()
            && url.username().is_empty()
            && url.password().is_none()
            && url.query().is_none()
            && url.fragment().is_none(),
        "Expected a non-secret HTTPS or loopback operation endpoint"
    );
    Ok(())
}

impl GitHub {
    pub fn new() -> Result<Self> {
        let base =
            std::env::var("MAKEGHREPO_API_URL").unwrap_or_else(|_| "https://api.github.com".into());
        // The endpoint is a non-secret host-provided operation interface.
        // Do not discover, read or manage credentials here.
        validate_endpoint(&base)?;
        let client = Client::builder()
            .connect_timeout(Duration::from_secs(10))
            .timeout(Duration::from_secs(45))
            .redirect(reqwest::redirect::Policy::none())
            .build()?;
        Self::with_client(&base, client)
    }

    pub fn with_client(base: &str, client: Client) -> Result<Self> {
        validate_endpoint(base)?;
        Ok(Self {
            base: base.trim_end_matches('/').to_string(),
            client,
        })
    }

    fn send(
        &self,
        method: &str,
        path: &str,
        body: Option<Value>,
        optional: bool,
    ) -> Result<Option<Value>> {
        let url = format!("{}/{path}", self.base);
        let mut request = self
            .client
            .request(Method::from_bytes(method.as_bytes())?, url)
            .header(
                "User-Agent",
                concat!("makeghrepo/", env!("CARGO_PKG_VERSION")),
            )
            .header("Accept", "application/vnd.github+json")
            .header("X-GitHub-Api-Version", "2022-11-28");
        if let Some(value) = body {
            request = request.json(&value);
        }
        let response = request.send()?;
        let status = response.status();
        if optional && status == StatusCode::NOT_FOUND {
            return Ok(None);
        }
        ensure!(status.is_success(), "{method} /{path}: {status}");
        if status == StatusCode::NO_CONTENT {
            return Ok(Some(Value::Null));
        }
        let value: Value = serde_json::from_reader(response.take(16 * 1024 * 1024))?;
        ensure!(
            value.get("errors").is_none(),
            "{method} /{path}: GitHub reported errors"
        );
        Ok(Some(value))
    }

    pub fn request(&self, method: &str, path: &str, body: Option<Value>) -> Result<Value> {
        self.send(method, path, body, false)?
            .context("Missing GitHub response")
    }

    pub fn get(&self, path: &str) -> Result<Value> {
        self.request("GET", path, None)
    }
    pub fn lookup(&self, path: &str) -> Result<Option<Value>> {
        self.send("GET", path, None, true)
    }
    pub fn post(&self, path: &str, body: Value) -> Result<Value> {
        self.request("POST", path, Some(body))
    }

    pub fn fetch_starter(&self, profile: &str) -> Result<Vec<u8>> {
        let expected = catalog::bundle(profile)?;
        let item = self.get(&format!(
            "repos/Shorewood-Analytics/makeghrepo/contents/{}?ref=scaffolds%2F{profile}",
            catalog::BUNDLE
        ))?;
        ensure!(
            field(&item, "encoding")? == "base64",
            "Invalid catalog response"
        );
        let bytes = STANDARD.decode(field(&item, "content")?.replace(['\n', '\r'], ""))?;
        ensure!(
            bytes == expected,
            "Starter revision mismatch for {profile}. Install a launcher matching the verified catalog."
        );
        Ok(bytes)
    }

    pub fn upload_tree(&self, repo: &str, files: &Files) -> Result<String> {
        // Inline text into a single tree request. Only binary resources need a blob request.
        let mut entries = Vec::new();
        for (path, data) in files {
            let mut entry = json!({"path":path,"type":"blob","mode":"100644"});
            if let Ok(text) = std::str::from_utf8(data)
                && !text.contains('\0')
            {
                entry["content"] = json!(text);
            } else {
                let blob = self.post(
                    &format!("repos/{repo}/git/blobs"),
                    json!({"content":STANDARD.encode(data),"encoding":"base64"}),
                )?;
                entry["sha"] = json!(field(&blob, "sha")?);
            }
            entries.push(entry);
        }
        let result = self.post(&format!("repos/{repo}/git/trees"), json!({"tree":entries}))?;
        Ok(field(&result, "sha")?.into())
    }

    pub fn protect(&self, repo: &str) -> Result<()> {
        let path = format!("repos/{repo}/rulesets");
        let rules = self.get(&format!("{path}?per_page=100"))?;
        let current = rules.as_array().context("Expected ruleset list")?;
        ensure!(
            current.len() < 100,
            "Review the existing rulesets before applying policy"
        );
        for body in policies() {
            if let Some(existing) = current.iter().find(|item| item["name"] == body["name"]) {
                let id = existing["id"].as_u64().context("Missing ruleset ID")?;
                let saved = self.get(&format!("{path}/{id}"))?;
                ensure!(
                    saved["enforcement"] == "active"
                        && saved["target"] == "branch"
                        && saved["conditions"] == body["conditions"]
                        && saved["bypass_actors"].as_array().is_some_and(Vec::is_empty)
                        && body["rules"]
                            .as_array()
                            .unwrap()
                            .iter()
                            .all(
                                |required| saved["rules"].as_array().is_some_and(|items| items
                                    .iter()
                                    .any(|r| contains_rule(r, required)))
                            ),
                    "Review customized ruleset {id} on {repo}"
                );
            } else {
                let created = self.post(&path, body.clone())?;
                ensure!(
                    created["enforcement"] == "active" && created["name"] == body["name"],
                    "GitHub did not confirm ruleset activation"
                );
            }
        }
        Ok(())
    }

    pub fn link_project(&self, repo: &Value, title: &str) -> Result<()> {
        let owner = field(&repo["owner"], "node_id")?;
        let id = field(repo, "node_id")?;
        let result=self.post("graphql",json!({
            "query":"query($id: ID!, $q: String!){node(id:$id){... on ProjectV2Owner {projectsV2(first:100,query:$q){nodes{id title} pageInfo{hasNextPage}}}}}",
            "variables":{"id":owner,"q":title}
        }))?;
        let projects = &result["data"]["node"]["projectsV2"];
        ensure!(
            projects["pageInfo"]["hasNextPage"] == false,
            "Incomplete GitHub Projects results"
        );
        let matches: Vec<_> = projects["nodes"]
            .as_array()
            .context("Missing Projects list")?
            .iter()
            .filter(|p| p["title"] == title)
            .collect();
        let project = match matches.as_slice() {
            [one] => field(one, "id")?.to_owned(),
            [] => {
                let created=self.post("graphql",json!({
                    "query":"mutation($owner:ID!, $title:String!){createProjectV2(input:{ownerId:$owner,title:$title}){projectV2{id}}}",
                    "variables":{"owner":owner,"title":title}
                }))?;
                field(&created["data"]["createProjectV2"]["projectV2"], "id")?.to_owned()
            }
            _ => bail!("Ambiguous GitHub Project title: {title}"),
        };
        let link=self.post("graphql",json!({
            "query":"mutation($project:ID!, $repository:ID!){linkProjectV2ToRepository(input:{projectId:$project,repositoryId:$repository}){repository{id}}}",
            "variables":{"project":project,"repository":id}
        }))?;
        ensure!(
            link["data"]["linkProjectV2ToRepository"]["repository"]["id"] == id,
            "GitHub did not confirm Project link"
        );
        Ok(())
    }
}

fn contains_rule(actual: &Value, required: &Value) -> bool {
    match required {
        Value::Object(map) => map.iter().all(|(key, v)| contains_rule(&actual[key], v)),
        _ => actual == required,
    }
}

pub fn policies() -> [Value; 2] {
    [
        json!({"name":"Protect every branch","target":"branch","enforcement":"active","bypass_actors":[],
            "conditions":{"ref_name":{"include":["~ALL"],"exclude":[]}},
            "rules":[{"type":"deletion"},{"type":"non_fast_forward"}]}),
        json!({"name":"Review main","target":"branch","enforcement":"active","bypass_actors":[],
            "conditions":{"ref_name":{"include":["~DEFAULT_BRANCH"],"exclude":[]}},
            "rules":[{"type":"pull_request","parameters":{"required_approving_review_count":0,"dismiss_stale_reviews_on_push":true,
            "require_code_owner_review":false,"require_last_push_approval":false,"required_review_thread_resolution":true}},
            {"type":"required_status_checks","parameters":{"strict_required_status_checks_policy":true,
            "required_status_checks":[{"context":"ci","integration_id":15368}]}}]}),
    ]
}

#[cfg(test)]
mod endpoint_tests {
    use super::validate_endpoint;

    #[test]
    fn endpoint_cannot_include_userinfo_or_other_secret_fields() {
        for endpoint in ["https://example.invalid", "http://127.0.0.1:1234"] {
            assert!(validate_endpoint(endpoint).is_ok());
        }
        for endpoint in [
            "https://fixture:inert@example.invalid",
            "https://example.invalid/?fixture=inert",
            "https://example.invalid/#inert",
            "http://example.invalid",
        ] {
            assert!(validate_endpoint(endpoint).is_err());
        }
    }
}
