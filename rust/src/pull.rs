//! Branch and pull request commands for existing GitHub repositories.
use std::collections::HashSet;
use std::str::FromStr;

use clap::{Args, Subcommand, ValueEnum};
use reqwest::Url;
use serde::Deserialize;
use serde_json::{Value, json};

use crate::{api::Client, names};

#[derive(Subcommand)]
pub enum Commands {
    /// Create a remote feature branch.
    #[command(subcommand)]
    Branch(BranchCommands),
    /// Work with pull requests in an existing repository.
    #[command(subcommand)]
    Pr(PrCommands),
}

#[derive(Subcommand)]
pub enum BranchCommands {
    /// Create a branch at the default branch, another branch, or an exact commit.
    Create {
        repo: Target,
        #[arg(value_parser = branch)]
        name: String,
        #[arg(long, value_name = "BRANCH", value_parser = branch, conflicts_with = "from_commit")]
        from: Option<String>,
        #[arg(long, value_name = "SHA", value_parser = commit_sha)]
        from_commit: Option<String>,
    },
}

#[derive(Args)]
pub struct Open {
    repo: Target,
    /// Existing head branch in this repository.
    #[arg(long, value_parser = branch)]
    head: String,
    /// Base branch (defaults to the repository default).
    #[arg(long, value_parser = branch)]
    base: Option<String>,
    #[arg(long, value_parser = title)]
    title: String,
    #[arg(long, default_value = "")]
    body: String,
    #[arg(long)]
    draft: bool,
}

#[derive(Clone, Copy, ValueEnum)]
pub enum State {
    Open,
    Closed,
    All,
}

#[derive(Subcommand)]
pub enum PrCommands {
    /// Open a pull request, or show the open pull request for these branches.
    Open(Open),
    /// List matching pull requests, newest first.
    List {
        repo: Target,
        #[arg(long, value_enum, default_value = "open")]
        state: State,
    },
    /// Mark an open draft pull request ready for review.
    Ready {
        repo: Target,
        #[arg(value_parser = clap::value_parser!(i32).range(1..))]
        number: i32,
    },
    /// Merge a ready pull request at its verified head commit.
    Merge {
        repo: Target,
        #[arg(value_parser = clap::value_parser!(i32).range(1..))]
        number: i32,
        /// GitHub merge method for this pull request.
        #[arg(long, value_parser = ["merge", "squash", "rebase"])]
        method: String,
    },
    /// Show the pull request and checks reported on its current head commit.
    Status {
        repo: Target,
        #[arg(value_parser = clap::value_parser!(i32).range(1..))]
        number: i32,
    },
}

#[derive(Clone, Debug)]
pub struct Target {
    owner: String,
    name: String,
}

impl FromStr for Target {
    type Err = String;

    fn from_str(input: &str) -> Result<Self, Self::Err> {
        let (owner, name) = input.split_once('/').ok_or("expected OWNER/REPO")?;
        names::validate_owner(owner)?;
        if name.is_empty()
            || name.len() > 100
            || matches!(name, "." | "..")
            || !name
                .bytes()
                .all(|c| c.is_ascii_alphanumeric() || b"._-".contains(&c))
        {
            return Err(format!(
                "invalid GitHub repository {input:?}, expected OWNER/REPO"
            ));
        }
        Ok(Self {
            owner: owner.into(),
            name: name.into(),
        })
    }
}

fn branch(name: &str) -> Result<String, String> {
    if name.is_empty()
        || matches!(name, "@" | "HEAD")
        || name.starts_with('-')
        || name.ends_with('.')
        || name.contains("..")
        || name.contains("@{")
        || name
            .chars()
            .any(|c| c.is_control() || " ~^:?*[\\".contains(c))
        || name
            .split('/')
            .any(|part| part.is_empty() || part.starts_with('.') || part.ends_with(".lock"))
    {
        return Err(format!("invalid branch name {name:?}"));
    }
    Ok(name.into())
}

fn commit_sha(value: &str) -> Result<String, String> {
    if value.len() == 40 && value.bytes().all(|c| c.is_ascii_hexdigit()) {
        Ok(value.to_ascii_lowercase())
    } else {
        Err("expected a full 40-digit Git commit SHA".into())
    }
}

fn title(value: &str) -> Result<String, String> {
    if value.trim().is_empty() {
        return Err("provide a nonempty pull request title".into());
    }
    Ok(value.into())
}

impl Target {
    fn slug(&self) -> String {
        format!("{}/{}", self.owner, self.name)
    }

    fn path(&self) -> String {
        format!("repos/{}", self.slug())
    }

    fn pr_url(&self, number: i32) -> String {
        format!("https://github.com/{}/pull/{number}", self.slug())
    }

    fn default_branch(&self, client: &Client) -> Result<String, String> {
        let meta = client.api("GET", &self.path(), None)?;
        if !text(&meta, "full_name")?.eq_ignore_ascii_case(&self.slug()) {
            return Err(format!("repository identity mismatch for {}", self.slug()));
        }
        branch(text(&meta, "default_branch")?)
    }
}

fn text<'a>(object: &'a Value, field: &str) -> Result<&'a str, String> {
    object[field]
        .as_str()
        .filter(|s| !s.is_empty())
        .ok_or_else(|| format!("GitHub response omitted {field}"))
}

fn clean(s: &str) -> String {
    s.chars().filter(|c| !c.is_control()).collect()
}

fn ref_path(repo: &Target, name: &str) -> String {
    let mut url = Url::parse("https://api.github.com/").expect("constant URL");
    url.path_segments_mut()
        .expect("HTTP URL")
        .extend(name.split('/'));
    format!("{}/git/ref/heads{}", repo.path(), url.path())
}

fn ref_sha(value: &Value, name: &str) -> Result<String, String> {
    if value["ref"] != format!("refs/heads/{name}") || value["object"]["type"] != "commit" {
        return Err(format!("GitHub returned a different ref for {name}"));
    }
    commit_sha(text(&value["object"], "sha")?)
}

fn create_branch(
    client: &Client,
    repo: &Target,
    name: &str,
    from: Option<&str>,
    commit: Option<&str>,
) -> Result<(), String> {
    let default = repo.default_branch(client)?;
    let sha = if let Some(commit) = commit {
        let value = client.api(
            "GET",
            &format!("{}/git/commits/{commit}", repo.path()),
            None,
        )?;
        if value["sha"] != commit {
            return Err(format!("GitHub returned a different commit for {commit}"));
        }
        commit.to_owned()
    } else {
        let source = from.unwrap_or(&default);
        let value = client.api("GET", &ref_path(repo, source), None)?;
        ref_sha(&value, source)?
    };
    let target_path = ref_path(repo, name);
    if let Some(found) = client.lookup(&target_path)? {
        let current = ref_sha(&found, name)?;
        if current != sha {
            return Err(format!(
                "branch {name} already exists at {current}, requested {sha}"
            ));
        }
        println!("Branch {name} already exists at {sha} in {}", repo.slug());
        return Ok(());
    }
    let value = client
        .api(
            "POST",
            &format!("{}/git/refs", repo.path()),
            Some(&json!({"ref": format!("refs/heads/{name}"), "sha": sha})),
        )
        .map_err(|e| {
            format!(
                "{e}. Repeat branch create to check {name} in {}.",
                repo.slug()
            )
        })?;
    if ref_sha(&value, name)? != sha {
        return Err(format!(
            "GitHub returned a different commit for branch {name}"
        ));
    }
    println!("Created branch {name} at {sha} in {}", repo.slug());
    Ok(())
}

#[derive(Deserialize)]
struct RepoInfo {
    full_name: String,
}

#[derive(Deserialize)]
struct Side {
    #[serde(rename = "ref")]
    name: String,
    sha: Option<String>,
    // A fork may have been deleted after the PR was opened.
    repo: Option<RepoInfo>,
}

#[derive(Deserialize)]
struct Pull {
    number: i32,
    node_id: String,
    title: String,
    state: String,
    draft: Option<bool>,
    merged: Option<bool>,
    merge_commit_sha: Option<String>,
    base: Side,
    head: Side,
}

impl Pull {
    fn read(value: Value, target: &Target) -> Result<Self, String> {
        let pr: Self =
            serde_json::from_value(value).map_err(|e| format!("invalid pull request: {e}"))?;
        if pr.number <= 0 || pr.node_id.is_empty() || !side_matches(&pr.base, target) {
            return Err("pull request identity mismatch".into());
        }
        Ok(pr)
    }

    fn get(client: &Client, repo: &Target, number: i32) -> Result<Self, String> {
        let value = client.api("GET", &format!("{}/pulls/{number}", repo.path()), None)?;
        let pr = Self::read(value, repo)?;
        if pr.number != number {
            return Err(format!(
                "GitHub returned a different pull request for {}",
                repo.pr_url(number)
            ));
        }
        Ok(pr)
    }

    fn merged_commit(&self) -> Result<Option<String>, String> {
        match (self.state.as_str(), self.merged) {
            ("closed", Some(true)) => commit_sha(
                self.merge_commit_sha
                    .as_deref()
                    .ok_or("missing merged commit SHA")?,
            )
            .map(Some),
            ("closed", Some(false)) => Err(format!(
                "pull request #{} was closed without merging",
                self.number
            )),
            ("open", Some(false)) => Ok(None),
            _ => Err("GitHub did not confirm the pull request's merge state".into()),
        }
    }

    fn summary(&self, repo: &Target) -> String {
        let state = if self.draft == Some(true) && self.state == "open" {
            "draft"
        } else {
            &self.state
        };
        format!(
            "#{} [{}] {} ({})",
            self.number,
            state,
            clean(&self.title),
            repo.pr_url(self.number)
        )
    }

    fn is_open_for(&self, repo: &Target, head: &str, base: &str) -> bool {
        self.state == "open"
            && self.base.name == base
            && self.head.name == head
            && side_matches(&self.head, repo)
    }
}

fn side_matches(side: &Side, target: &Target) -> bool {
    side.repo
        .as_ref()
        .is_some_and(|r| r.full_name.eq_ignore_ascii_case(&target.slug()))
}

fn pulls(client: &Client, repo: &Target, params: &[(&str, &str)]) -> Result<Vec<Pull>, String> {
    let mut url = Url::parse("https://api.github.com").expect("constant URL");
    url.query_pairs_mut().extend_pairs(params);
    let path = format!(
        "{}/pulls?{}",
        repo.path(),
        url.query().expect("query parameters")
    );
    let result = client.api("GET", &path, None)?;
    let Value::Array(values) = result else {
        return Err("invalid pull request list".into());
    };
    values.into_iter().map(|v| Pull::read(v, repo)).collect()
}

fn open(client: &Client, args: &Open) -> Result<(), String> {
    let repo = &args.repo;
    let default = repo.default_branch(client)?;
    let base = args.base.as_deref().unwrap_or(&default);
    if base == args.head {
        return Err("choose different head and base branches for the pull request".into());
    }
    let qualified = format!("{}:{}", repo.owner, args.head);
    let existing = pulls(
        client,
        repo,
        &[("state", "open"), ("head", &qualified), ("base", base)],
    )?;
    if let Some(pr) = existing
        .into_iter()
        .find(|p| p.is_open_for(repo, &args.head, base))
    {
        println!("Already open {}", pr.summary(repo));
        return Ok(());
    }
    let body = json!({"head": args.head, "base": base, "title": args.title, "body": args.body, "draft": args.draft});
    let value = client.api("POST", &format!("{}/pulls", repo.path()), Some(&body))
        .map_err(|e| format!("{e}. Repeat pr open to check for an existing pull request from {} into {base} in {}.", args.head, repo.slug()))?;
    let pr = Pull::read(value, repo)?;
    if !pr.is_open_for(repo, &args.head, base) || pr.draft.unwrap_or(false) != args.draft {
        return Err(
            "GitHub returned a pull request with unexpected branches or draft state".into(),
        );
    }
    println!("Opened {}", pr.summary(repo));
    Ok(())
}

fn list(client: &Client, repo: &Target, state: State) -> Result<(), String> {
    let state = match state {
        State::Open => "open",
        State::Closed => "closed",
        State::All => "all",
    };
    for page in 1.. {
        let items = pulls(
            client,
            repo,
            &[
                ("state", state),
                ("per_page", "100"),
                ("page", &page.to_string()),
            ],
        )?;
        if page == 1 && items.is_empty() {
            println!("No matching pull requests in {}", repo.slug());
        }
        for pr in &items {
            println!("{}", pr.summary(repo));
        }
        if items.len() < 100 {
            break;
        }
    }
    Ok(())
}

const READY: &str = "mutation ReadyForReview($id: ID!) {
  markPullRequestReadyForReview(input: {pullRequestId: $id}) { pullRequest { id isDraft } }
}";

fn ready(client: &Client, repo: &Target, number: i32) -> Result<(), String> {
    let pr = Pull::get(client, repo, number)?;
    if pr.state != "open" {
        return Err(format!(
            "expected open pull request #{} in {}",
            number,
            repo.slug()
        ));
    }
    if pr.draft.ok_or("GitHub omitted the current draft state")? {
        let result = client
            .graphql(READY, json!({"id": pr.node_id}))
            .map_err(|e| format!("{e}. Repeat pr ready to check {}.", repo.pr_url(number)))?;
        let marked = &result["markPullRequestReadyForReview"]["pullRequest"];
        if marked["id"] != pr.node_id || marked["isDraft"] != false {
            return Err("GitHub did not confirm the pull request is ready for review".into());
        }
    }
    println!("Ready for review {}", repo.pr_url(number));
    Ok(())
}

const MERGE_STATE: &str = "query MergeState($owner: String!, $name: String!, $number: Int!) {
  repository(owner: $owner, name: $name) {
    nameWithOwner
    pullRequest(number: $number) {
      id number state isDraft headRefOid baseRefName mergeable mergeStateStatus reviewDecision
      mergeQueue { id }
      commits(last: 1) { nodes { commit { oid statusCheckRollup { state } } } }
    }
  }
}";

fn check_merge_state(pr: &Pull, head: &str, state: &Value) -> Result<(), String> {
    let commit = &state["commits"]["nodes"][0]["commit"];
    if state["id"] != pr.node_id
        || state["baseRefName"] != pr.base.name
        || state["headRefOid"] != head
        || commit["oid"] != head
    {
        return Err(
            "pull request identity, base branch or head commit changed during merge preflight"
                .into(),
        );
    }
    if state["state"] != "OPEN" || state["isDraft"] != false {
        return Err("merge requires an open pull request that is ready for review".into());
    }
    if !state.get("mergeQueue").is_some_and(Value::is_null) {
        return Err("direct merge requires a base branch without a merge queue".into());
    }
    let mergeable = text(state, "mergeable")?;
    let condition = text(state, "mergeStateStatus")?;
    if mergeable != "MERGEABLE" || !matches!(condition, "CLEAN" | "HAS_HOOKS") {
        return Err(format!(
            "GitHub reports mergeability {mergeable}, merge state {condition}"
        ));
    }
    match state.get("reviewDecision") {
        Some(Value::Null) => {}
        Some(value) if value == "APPROVED" => {}
        Some(value) => return Err(format!("review decision is {value}")),
        None => return Err("missing review decision".into()),
    }
    match commit.get("statusCheckRollup") {
        Some(Value::Null) => Ok(()),
        Some(rollup) if rollup["state"] == "SUCCESS" => Ok(()),
        Some(rollup) => Err(format!("head commit checks are {}", text(rollup, "state")?)),
        None => Err("missing head commit check status".into()),
    }
}

fn merge(client: &Client, repo: &Target, number: i32, method: &str) -> Result<(), String> {
    let url = repo.pr_url(number);
    let pr = Pull::get(client, repo, number)?;
    if let Some(sha) = pr.merged_commit()? {
        println!("Already merged {url} at {sha}");
        return Ok(());
    }
    if pr.draft != Some(false) {
        return Err(format!("{url} must be ready for review before merging"));
    }
    let head = commit_sha(pr.head.sha.as_deref().ok_or("missing PR head commit")?)?;
    let data = client.graphql(
        MERGE_STATE,
        json!({"owner": repo.owner, "name": repo.name, "number": number}),
    )?;
    check_merge_state(&pr, &head, status_pull(repo, number, &data)?)?;
    let path = format!("{}/pulls/{number}/merge", repo.path());
    let reply = client
        .api(
            "PUT",
            &path,
            Some(&json!({"sha": head, "merge_method": method})),
        )
        .map_err(|e| format!("{e}. Check {url} before retrying."))?;
    if reply["merged"] != true {
        return Err(format!("GitHub did not confirm the merge of {url}"));
    }
    let sha = text(&reply, "sha").and_then(commit_sha).map_err(|e| {
        format!("GitHub reported {url} merged, but its reply did not identify a valid commit: {e}")
    })?;
    let readback_error =
        |e: String| format!("GitHub reported {url} merged at {sha}, but readback failed: {e}");
    let actual = Pull::get(client, repo, number).map_err(readback_error)?;
    let actual_commit = actual.merged_commit().map_err(readback_error)?;
    if actual.node_id != pr.node_id
        || actual.base.name != pr.base.name
        || actual.head.sha.as_deref() != Some(&head)
        || actual_commit.as_deref() != Some(&sha)
    {
        return Err(format!(
            "GitHub reported merge commit {sha}, but readback for {url} differs"
        ));
    }
    println!(
        "Merged {url} via {method} into {} at {sha}",
        clean(&pr.base.name)
    );
    Ok(())
}

const STATUS: &str = "query PullStatus($owner: String!, $name: String!, $number: Int!, $after: String) {
  repository(owner: $owner, name: $name) {
    nameWithOwner
    pullRequest(number: $number) {
      number title state isDraft headRefName baseRefName headRefOid reviewDecision
      commits(last: 1) { nodes { commit { oid statusCheckRollup {
        state contexts(first: 100, after: $after) {
          nodes { __typename ... on CheckRun { name status conclusion } ... on StatusContext { context state } }
          pageInfo { hasNextPage endCursor }
        }
      } } } }
    }
  }
}";

fn status_pull<'a>(repo: &Target, number: i32, data: &'a Value) -> Result<&'a Value, String> {
    let result = &data["repository"];
    let pr = &result["pullRequest"];
    if pr.is_null() {
        return Err(format!(
            "Pull request {} does not exist or is inaccessible",
            repo.pr_url(number)
        ));
    }
    if !text(result, "nameWithOwner")?.eq_ignore_ascii_case(&repo.slug()) || pr["number"] != number
    {
        return Err(format!(
            "could not confirm pull request {}",
            repo.pr_url(number)
        ));
    }
    Ok(pr)
}

fn status(client: &Client, repo: &Target, number: i32) -> Result<(), String> {
    let mut after = None;
    let mut seen = HashSet::new();
    let mut head = None;
    loop {
        let data = client
            .graphql(
                STATUS,
                json!({"owner": repo.owner, "name": repo.name, "number": number, "after": after}),
            )
            .map_err(|e| format!("{}: {e}", repo.pr_url(number)))?;
        let pr = status_pull(repo, number, &data)?;
        let sha = commit_sha(text(pr, "headRefOid")?)?;
        let commit = &pr["commits"]["nodes"][0]["commit"];
        if commit["oid"] != sha || head.as_ref().is_some_and(|old| old != &sha) {
            return Err("pull request head changed while reading checks, retry status".into());
        }
        let rollup = commit
            .get("statusCheckRollup")
            .ok_or("missing check rollup")?;
        if head.is_none() {
            let state = text(pr, "state")?;
            let draft = pr["isDraft"]
                .as_bool()
                .ok_or("missing pull request draft state")?;
            println!(
                "#{} [{}{}] {} ({})",
                number,
                state,
                if draft { " draft" } else { "" },
                clean(text(pr, "title")?),
                repo.pr_url(number)
            );
            println!(
                "{} -> {} at {sha}",
                clean(text(pr, "headRefName")?),
                clean(text(pr, "baseRefName")?)
            );
            if let Some(review) = pr["reviewDecision"].as_str() {
                println!("Review: {review}");
            }
            head = Some(sha);
            if rollup.is_null() {
                println!("No checks reported");
                return Ok(());
            }
            println!("Checks: {}", text(rollup, "state")?);
        }
        let contexts = &rollup["contexts"];
        for check in contexts["nodes"]
            .as_array()
            .ok_or("missing check contexts")?
        {
            let (name, state) = match text(check, "__typename")? {
                "CheckRun" => (
                    text(check, "name")?,
                    check["conclusion"]
                        .as_str()
                        .unwrap_or(text(check, "status")?),
                ),
                "StatusContext" => (text(check, "context")?, text(check, "state")?),
                kind => return Err(format!("unknown GitHub check type {kind}")),
            };
            println!("  {}  {}", clean(name), clean(state));
        }
        let page = &contexts["pageInfo"];
        if !page["hasNextPage"]
            .as_bool()
            .ok_or("missing checks page info")?
        {
            return Ok(());
        }
        let cursor = text(page, "endCursor")?.to_owned();
        if !seen.insert(cursor.clone()) {
            return Err("GitHub repeated the checks cursor".into());
        }
        after = Some(cursor);
    }
}

pub fn execute(commands: &Commands) -> Result<(), String> {
    if let Commands::Pr(PrCommands::Open(args)) = commands
        && args.base.as_ref() == Some(&args.head)
    {
        return Err("choose different head and base branches for the pull request".into());
    }
    let client = &Client::from_env()?;
    match commands {
        Commands::Branch(BranchCommands::Create {
            repo,
            name,
            from,
            from_commit,
        }) => create_branch(client, repo, name, from.as_deref(), from_commit.as_deref()),
        Commands::Pr(pr) => match pr {
            PrCommands::Open(args) => open(client, args),
            PrCommands::List { repo, state } => list(client, repo, *state),
            PrCommands::Ready { repo, number } => ready(client, repo, *number),
            PrCommands::Merge {
                repo,
                number,
                method,
            } => merge(client, repo, *number, method),
            PrCommands::Status { repo, number } => status(client, repo, *number),
        },
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn accepts_valid_existing_names_and_encodes_branch_references() {
        let repo: Target = "Octo-Org/.Dev_1".parse().unwrap();
        assert_eq!(
            ref_path(&repo, &branch("fix/100%#1").unwrap()),
            "repos/Octo-Org/.Dev_1/git/ref/heads/fix/100%25%231"
        );
        for bad in [
            "",
            "test//one",
            "a/../main",
            "x/.hidden",
            "release.lock",
            "foo@{1}",
            "foo?x",
        ] {
            assert!(branch(bad).is_err(), "{bad}");
        }
        for bad in [
            "octocat",
            "../repo",
            "owner/..",
            "owner/repo/extra",
            "owner/repo%2fextra",
        ] {
            assert!(bad.parse::<Target>().is_err(), "{bad}");
        }
    }

    #[test]
    fn reports_missing_or_inaccessible_pull_request_at_its_requested_url() {
        let repo: Target = "octo/repo".parse().unwrap();
        for response in [
            json!({"repository":null}),
            json!({"repository":{"nameWithOwner":"octo/repo","pullRequest":null}}),
        ] {
            let error = status_pull(&repo, 42, &response).unwrap_err();
            assert!(error.contains("https://github.com/octo/repo/pull/42"));
            assert!(error.contains("inaccessible"));
        }
    }

    #[test]
    fn requires_matching_identity_and_passing_head_before_manual_merge() {
        let repo: Target = "octo/repo".parse().unwrap();
        let sha = "1".repeat(40);
        let pr = Pull::read(json!({"number":1,"node_id":"PR1","title":"Change","state":"open","draft":false,"merged":false,
            "head":{"ref":"work","sha":sha,"repo":{"full_name":"contributor/fork"}},
            "base":{"ref":"main","repo":{"full_name":"octo/repo"}}}), &repo).unwrap();
        let state = json!({"id":"PR1","baseRefName":"main","headRefOid":sha,"state":"OPEN","isDraft":false,
            "mergeQueue":null, "reviewDecision":"APPROVED", "mergeable":"MERGEABLE","mergeStateStatus":"CLEAN",
            "commits":{"nodes":[{"commit":{"oid":sha,"statusCheckRollup":{"state":"SUCCESS"}}}]}});
        assert!(check_merge_state(&pr, &sha, &state).is_ok());
        for (field, value) in [
            ("mergeStateStatus", "UNKNOWN"),
            ("mergeStateStatus", "BLOCKED"),
            ("mergeStateStatus", "UNSTABLE"),
            ("mergeable", "CONFLICTING"),
            ("reviewDecision", "CHANGES_REQUESTED"),
            ("reviewDecision", "REVIEW_REQUIRED"),
            ("headRefOid", "another-head"),
            ("baseRefName", "another-base"),
            ("id", "another-pr"),
        ] {
            let mut changed = state.clone();
            changed[field] = json!(value);
            assert!(
                check_merge_state(&pr, &sha, &changed).is_err(),
                "{field}={value}"
            );
        }
        let mut changed = state;
        changed["commits"]["nodes"][0]["commit"]["statusCheckRollup"]["state"] = json!("PENDING");
        assert!(check_merge_state(&pr, &sha, &changed).is_err());
        changed["commits"]["nodes"][0]["commit"]["statusCheckRollup"] = Value::Null;
        changed["reviewDecision"] = Value::Null;
        assert!(check_merge_state(&pr, &sha, &changed).is_ok());
        changed["mergeQueue"] = json!({"id":"queue"});
        assert!(check_merge_state(&pr, &sha, &changed).is_err());
    }

    #[test]
    fn refuses_another_ref_and_another_repositorys_pr() {
        let sha = "a".repeat(40);
        let found = json!({"ref": "refs/heads/main-other", "object": {"type":"commit", "sha":sha}});
        assert!(ref_sha(&found, "main").is_err());
        let target: Target = "octo/repo".parse().unwrap();
        let pr = json!({"number":2,"title":"Changes","node_id":"P1","draft":true,"state":"open",
            "head":{"ref":"feature","repo":{"full_name":"octo/repo"}},"base":{"ref":"main","repo":{"full_name":"other/repo"}}});
        assert!(Pull::read(pr, &target).is_err());
    }
}
