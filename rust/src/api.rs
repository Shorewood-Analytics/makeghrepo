//! Authenticated requests to GitHub.com. Only a repository/label lookup can map
//! an HTTP 404 to absence. Transport, decoding and GraphQL errors stay errors.
use std::env;
use std::io::Read;
use std::time::Duration;

use reqwest::blocking::{Client as HttpClient, Response};
use reqwest::header::{ACCEPT, AUTHORIZATION, HeaderMap, HeaderValue};
use reqwest::{Method, StatusCode, redirect};
use serde::Deserialize;
use serde_json::{Value, json};

use crate::names;

pub struct Client {
    http: HttpClient,
    token: String,
}

#[derive(Deserialize)]
pub struct Account {
    pub login: String,
    #[serde(rename = "type")]
    kind: String,
}

impl Account {
    pub fn is_org(&self) -> bool {
        self.kind == "Organization"
    }
}

#[derive(Deserialize)]
pub struct Repository {
    pub id: u64,
    pub node_id: String,
    pub full_name: String,
    pub private: bool,
    pub owner: Account,
    pub description: Option<String>,
    pub security_and_analysis: Option<Value>,
}

impl Client {
    pub fn from_env() -> Result<Self, String> {
        let token = ["GH_TOKEN", "GITHUB_TOKEN"]
            .into_iter()
            .filter_map(|key| env::var(key).ok())
            .find(|s| !s.trim().is_empty())
            .ok_or("set GH_TOKEN or GITHUB_TOKEN to create or resume a GitHub repository")?;
        let mut auth = HeaderValue::from_str(&format!("Bearer {token}"))
            .map_err(|_| "invalid GitHub token")?;
        auth.set_sensitive(true);
        let mut headers = HeaderMap::new();
        headers.insert(AUTHORIZATION, auth);
        headers.insert(
            ACCEPT,
            HeaderValue::from_static("application/vnd.github+json"),
        );
        headers.insert(
            "x-github-api-version",
            HeaderValue::from_static("2022-11-28"),
        );
        let http = HttpClient::builder()
            .user_agent(concat!("makeghrepo/", env!("CARGO_PKG_VERSION")))
            .default_headers(headers)
            .https_only(true)
            .redirect(redirect::Policy::none())
            .retry(reqwest::retry::never())
            .connect_timeout(Duration::from_secs(10))
            .timeout(Duration::from_secs(30))
            .build()
            .map_err(|e| format!("initialize GitHub client: {e}"))?;
        Ok(Self { http, token })
    }

    pub fn token(&self) -> &str {
        &self.token
    }

    fn send(&self, method: &str, path: &str, body: Option<&Value>) -> Result<Response, String> {
        let mut req = self.http.request(
            Method::from_bytes(method.as_bytes()).expect("HTTP method"),
            format!("https://api.github.com/{path}"),
        );
        if let Some(body) = body {
            req = req.json(body);
        }
        req.send().map_err(|e| format!("{method} /{path}: {e}"))
    }

    fn decode(&self, method: &str, path: &str, response: Response) -> Result<Value, String> {
        let status = response.status();
        let mut bytes = Vec::new();
        const LIMIT: u64 = 8 * 1024 * 1024;
        response
            .take(LIMIT + 1)
            .read_to_end(&mut bytes)
            .map_err(|e| format!("{method} /{path} ({status}): {e}"))?;
        if bytes.len() as u64 > LIMIT {
            return Err(format!("{method} /{path} ({status}): response too large"));
        }
        if !status.is_success() {
            let message = serde_json::from_slice::<Value>(&bytes)
                .ok()
                .and_then(|v| v["message"].as_str().map(str::to_owned))
                .unwrap_or_default()
                .replace(&self.token, "[redacted]");
            return Err(format!(
                "{method} /{path}: {status} {}",
                message
                    .chars()
                    .filter(|c| !c.is_control())
                    .take(300)
                    .collect::<String>()
            ));
        }
        if bytes.is_empty() {
            return Ok(Value::Null);
        }
        serde_json::from_slice(&bytes).map_err(|e| format!("{method} /{path}: invalid JSON: {e}"))
    }

    pub fn api(&self, method: &str, path: &str, body: Option<&Value>) -> Result<Value, String> {
        self.decode(method, path, self.send(method, path, body)?)
    }

    pub fn lookup(&self, path: &str) -> Result<Option<Value>, String> {
        let response = self.send("GET", path, None)?;
        if response.status() == StatusCode::NOT_FOUND {
            return Ok(None);
        }
        self.decode("GET", path, response).map(Some)
    }

    pub fn account(&self, requested: Option<&str>) -> Result<(String, Account), String> {
        let user: Account = serde_json::from_value(self.api("GET", "user", None)?)
            .map_err(|e| format!("invalid authenticated user: {e}"))?;
        let login = names::validate_owner(&user.login)?;
        if user.kind != "User" {
            return Err("expected an authenticated GitHub user".into());
        }
        if let Some(owner) = requested.filter(|o| !o.eq_ignore_ascii_case(&login)) {
            names::validate_owner(owner)?;
            let org: Account =
                serde_json::from_value(self.api("GET", &format!("users/{owner}"), None)?)
                    .map_err(|e| format!("invalid GitHub owner: {e}"))?;
            if !org.is_org() || !org.login.eq_ignore_ascii_case(owner) {
                return Err(format!(
                    "--owner {owner} must be your own account or an organization"
                ));
            }
            Ok((login, org))
        } else {
            Ok((login, user))
        }
    }

    fn repository(
        &self,
        value: Value,
        owner: &Account,
        full_name: &str,
    ) -> Result<Repository, String> {
        let repo: Repository = serde_json::from_value(value)
            .map_err(|e| format!("invalid metadata for {full_name}: {e}"))?;
        if repo.id == 0
            || repo.node_id.is_empty()
            || !repo.full_name.eq_ignore_ascii_case(full_name)
            || repo.owner.kind != owner.kind
            || !repo.owner.login.eq_ignore_ascii_case(&owner.login)
        {
            return Err(format!("repository identity mismatch for {full_name}"));
        }
        Ok(repo)
    }

    pub fn find_repo(
        &self,
        owner: &Account,
        full_name: &str,
    ) -> Result<Option<Repository>, String> {
        self.lookup(&format!("repos/{full_name}"))?
            .map(|v| self.repository(v, owner, full_name))
            .transpose()
    }

    pub fn create_repo(
        &self,
        owner: &Account,
        name: &str,
        private: bool,
        description: &str,
    ) -> Result<Repository, String> {
        let path = if owner.is_org() {
            format!("orgs/{}/repos", owner.login)
        } else {
            "user/repos".into()
        };
        let full_name = format!("{}/{name}", owner.login);
        let value = self.api(
            "POST",
            &path,
            Some(&json!({
                "name": name, "description": description, "private": private, "auto_init": false
            })),
        )?;
        self.repository(value, owner, &full_name)
    }

    pub fn graphql(&self, query: &str, variables: Value) -> Result<Value, String> {
        let response = self.api(
            "POST",
            "graphql",
            Some(&json!({"query": query, "variables": variables})),
        )?;
        if !response["errors"].is_null() {
            let message = response["errors"][0]["message"]
                .as_str()
                .unwrap_or("invalid response")
                .replace(&self.token, "[redacted]");
            return Err(format!(
                "GitHub GraphQL: {}",
                message
                    .chars()
                    .filter(|c| !c.is_control())
                    .take(300)
                    .collect::<String>()
            ));
        }
        response
            .get("data")
            .filter(|data| data.is_object())
            .cloned()
            .ok_or_else(|| "GitHub GraphQL: missing data".into())
    }
}
