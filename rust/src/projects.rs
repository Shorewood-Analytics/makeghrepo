//! Resolve Projects V2 with GraphQL node IDs. A lost create response must
//! never turn a second run into a second board.
use std::collections::HashSet;
use std::path::Path;

use serde::Deserialize;
use serde_json::json;

use crate::api::{Account, Client, Repository};
use crate::gitops::Marker;

const PROJECTS: &str = "query Projects($login: String!, $after: String) {
  owner: OWNER_KIND(login: $login) {
    id login projectsV2(first: 100, after: $after) {
      nodes { id title number }
      pageInfo { endCursor hasNextPage }
    }
  }
}";
const CREATE: &str = "mutation CreateBoard($owner: ID!, $title: String!) {
  createProjectV2(input: {ownerId: $owner, title: $title}) {
    projectV2 { id title number }
  }
}";
const REPOSITORIES: &str = "query LinkedRepositories($project: ID!, $after: String) {
  node(id: $project) {
    ... on ProjectV2 { id repositories(first: 100, after: $after) {
      nodes { id } pageInfo { endCursor hasNextPage }
    } }
  }
}";
const LINK: &str = "mutation LinkBoard($project: ID!, $repository: ID!) {
  linkProjectV2ToRepository(input: {projectId: $project, repositoryId: $repository}) {
    repository { id }
  }
}";

#[derive(Deserialize)]
struct Board {
    id: String,
    number: u64,
    title: String,
}

#[derive(Deserialize)]
#[serde(rename_all = "camelCase")]
struct Page<T> {
    nodes: Vec<T>,
    page_info: PageInfo,
}

#[derive(Deserialize)]
#[serde(rename_all = "camelCase")]
struct PageInfo {
    has_next_page: bool,
    end_cursor: Option<String>,
}

impl PageInfo {
    fn next(self, seen: &mut HashSet<String>) -> Result<Option<String>, String> {
        if !self.has_next_page {
            return Ok(None);
        }
        let cursor = self
            .end_cursor
            .filter(|s| !s.is_empty())
            .ok_or("missing Projects cursor")?;
        if !seen.insert(cursor.clone()) {
            return Err("repeated Projects cursor".into());
        }
        Ok(Some(cursor))
    }
}

fn already_linked(client: &Client, project: &str, repo: &Repository) -> Result<bool, String> {
    #[derive(Deserialize)]
    struct Node {
        id: String,
    }
    let mut cursor: Option<String> = None;
    let mut seen = HashSet::new();
    loop {
        let data = client.graphql(REPOSITORIES, json!({"project": project, "after": cursor}))?;
        if data["node"]["id"] != project {
            return Err("linked repository lookup did not confirm the selected Project".into());
        }
        let page: Page<Node> = serde_json::from_value(data["node"]["repositories"].clone())
            .map_err(|e| format!("invalid Project repository page: {e}"))?;
        if page.nodes.iter().any(|n| n.id == repo.node_id) {
            return Ok(true);
        }
        cursor = page.page_info.next(&mut seen)?;
        if cursor.is_none() {
            return Ok(false);
        }
    }
}

pub struct Projects {
    owner_id: String,
    existing: Option<Board>,
}

impl Projects {
    pub fn find(client: &Client, owner: &Account, title: &str) -> Result<Self, String> {
        let kind = if owner.is_org() {
            "organization"
        } else {
            "user"
        };
        let query = PROJECTS.replace("OWNER_KIND", kind);
        let mut cursor: Option<String> = None;
        let mut seen = HashSet::new();
        let mut existing = None;
        loop {
            let result = client.graphql(&query, json!({"login": owner.login, "after": cursor}))?;
            let account = &result["owner"];
            if account["login"] != owner.login {
                return Err("Project owner lookup did not confirm the requested login".into());
            }
            let owner_id = account["id"]
                .as_str()
                .filter(|s| !s.is_empty())
                .ok_or("missing Project owner ID")?;
            let page: Page<Board> = serde_json::from_value(account["projectsV2"].clone())
                .map_err(|e| format!("invalid Projects listing: {e}"))?;
            for board in page.nodes.into_iter().filter(|b| b.title == title) {
                if existing.replace(board).is_some() {
                    return Err(format!(
                        "multiple Projects named {title:?}; reconcile them before retrying"
                    ));
                }
            }
            cursor = page.page_info.next(&mut seen)?;
            if cursor.is_none() {
                return Ok(Self {
                    owner_id: owner_id.into(),
                    existing,
                });
            }
        }
    }

    pub fn link(
        self,
        client: &Client,
        repo: &Repository,
        marker: &mut Marker,
        dest: &Path,
    ) -> Result<(), String> {
        let was_existing = self.existing.is_some();
        let board = match self.existing {
            Some(board) => board,
            None if marker.project_creation_pending || marker.project_id.is_some() => {
                return Err("a previous Project creation or lookup is unresolved; inspect the owner's Projects before retrying".into());
            }
            None => {
                marker.project_creation_pending = true;
                marker.save(dest)?;
                let data = client.graphql(
                    CREATE,
                    json!({"owner": self.owner_id, "title": marker.name}),
                )?;
                serde_json::from_value(data["createProjectV2"]["projectV2"].clone())
                    .map_err(|e| format!("invalid Project creation response: {e}"))?
            }
        };
        if board.title != marker.name
            || board.id.is_empty()
            || board.number == 0
            || marker.project_id.as_ref().is_some_and(|id| id != &board.id)
        {
            return Err(
                "Project identity differs from the requested or previously linked Project".into(),
            );
        }
        marker.project_creation_pending = false;
        marker.project_id = Some(board.id.clone());
        marker.save(dest)?;
        let space = if repo.owner.is_org() { "orgs" } else { "users" };
        let url = format!(
            "https://github.com/{space}/{}/projects/{}",
            repo.owner.login, board.number
        );
        println!("Project: {url}");
        if was_existing && already_linked(client, &board.id, repo)? {
            return Ok(());
        }
        let data = client.graphql(
            LINK,
            json!({"project": board.id, "repository": repo.node_id}),
        )?;
        if data["linkProjectV2ToRepository"]["repository"]["id"] != repo.node_id {
            return Err(format!(
                "GitHub did not confirm the repository link for {url}"
            ));
        }
        Ok(())
    }
}
