//! Resolve Projects V2 with GraphQL node IDs. A lost create response must
//! never turn a second run into a second board.
use std::collections::HashSet;
use std::fmt;
use std::path::Path;
use std::str::FromStr;

use serde::{Deserialize, Serialize};
use serde_json::{Value, json};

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
const PROJECT_BY_NUMBER: &str = "query ProjectByNumber($login: String!, $number: Int!) {
  owner: OWNER_KIND(login: $login) {
    id login projectV2(number: $number) { id title number }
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

/// The same representation is used in command lines, plans and resume markers.
#[derive(Clone, Debug, Default, Eq, PartialEq, Deserialize, Serialize)]
#[serde(try_from = "String", into = "String")]
pub enum Selection {
    #[default]
    Auto,
    Skip,
    Number(i32),
    Title(String),
}

impl FromStr for Selection {
    type Err = String;

    fn from_str(raw: &str) -> Result<Self, Self::Err> {
        match raw {
            "auto" => Ok(Self::Auto),
            "none" => Ok(Self::Skip),
            _ => {
                if let Some(raw_number) = raw.strip_prefix("number:") {
                    return raw_number
                        .parse::<i32>()
                        .ok()
                        .filter(|&n| n > 0 && raw_number.bytes().all(|c| c.is_ascii_digit()))
                        .map(Self::Number)
                        .ok_or_else(|| {
                            "provide a positive GitHub Project number (1–2147483647)".into()
                        });
                }
                if let Some(title) = raw.strip_prefix("title:") {
                    if title.trim().is_empty() || title.chars().any(char::is_control) {
                        return Err("provide a nonempty, single-line GitHub Project title".into());
                    }
                    return Ok(Self::Title(title.into()));
                }
                Err("choose auto, none, number:N or title:TITLE for --project".into())
            }
        }
    }
}

impl fmt::Display for Selection {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::Auto => f.write_str("auto"),
            Self::Skip => f.write_str("none"),
            Self::Number(n) => write!(f, "number:{n}"),
            Self::Title(title) => write!(f, "title:{title}"),
        }
    }
}

impl TryFrom<String> for Selection {
    type Error = String;

    fn try_from(value: String) -> Result<Self, Self::Error> {
        value.parse()
    }
}

impl From<Selection> for String {
    fn from(selection: Selection) -> Self {
        selection.to_string()
    }
}

#[derive(Deserialize)]
struct Board {
    id: String,
    number: i32,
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

enum Target {
    Skip,
    Existing(Board),
    Create { owner_id: String, title: String },
}

pub struct Projects(Target);

fn project_owner_id<'a>(account: &'a Value, owner: &Account) -> Result<&'a str, String> {
    if !account["login"]
        .as_str()
        .is_some_and(|login| login.eq_ignore_ascii_case(&owner.login))
    {
        return Err(format!(
            "Project lookup did not confirm owner {}",
            owner.login
        ));
    }
    account["id"]
        .as_str()
        .filter(|id| !id.is_empty())
        .ok_or_else(|| "missing Project owner ID".into())
}

impl Board {
    fn validate(&self, recorded_id: Option<&str>) -> Result<(), String> {
        if self.id.is_empty() || self.number <= 0 {
            return Err("GitHub returned an invalid Project identity".into());
        }
        if recorded_id.is_some_and(|id| id != self.id) {
            return Err("Project identity differs from the previously selected Project".into());
        }
        Ok(())
    }
}

fn collect_matches(
    existing: &mut Option<Board>,
    nodes: Vec<Board>,
    title: &str,
    recorded_id: Option<&str>,
    owner: &str,
) -> Result<(), String> {
    for board in nodes {
        // The recorded ID survives a rename and disambiguates a new board reusing the title.
        if recorded_id.map_or(board.title == title, |id| board.id == id) {
            board.validate(recorded_id)?;
            if existing
                .as_ref()
                .is_some_and(|previous| previous.id != board.id)
            {
                return Err(format!(
                    "multiple Projects named {title:?} under {owner}; inspect the matching boards"
                ));
            }
            *existing = Some(board);
        }
    }
    Ok(())
}

impl Projects {
    pub fn find(
        client: &Client,
        owner: &Account,
        repo_name: &str,
        selection: &Selection,
        recorded_id: Option<&str>,
        creation_pending: bool,
    ) -> Result<Self, String> {
        let kind = if owner.is_org() {
            "organization"
        } else {
            "user"
        };
        let title = match selection {
            Selection::Skip if recorded_id.is_some() || creation_pending => {
                return Err("a skipped Project has a recorded identity or pending creation; inspect the resume marker".into());
            }
            Selection::Skip => return Ok(Self(Target::Skip)),
            Selection::Number(number) => {
                return Self::by_number(client, owner, kind, *number, recorded_id);
            }
            Selection::Title(title) => title.as_str(),
            Selection::Auto => repo_name,
        };
        let query = PROJECTS.replace("OWNER_KIND", kind);
        let mut cursor: Option<String> = None;
        let mut seen = HashSet::new();
        let mut existing: Option<Board> = None;
        let mut first_owner_id = None;
        loop {
            let result = client.graphql(&query, json!({"login": owner.login, "after": cursor}))?;
            let account = &result["owner"];
            let owner_id = project_owner_id(account, owner)?;
            if first_owner_id.get_or_insert_with(|| owner_id.to_string()) != owner_id {
                return Err("Project owner changed while listing Projects".into());
            }
            let page: Page<Board> = serde_json::from_value(account["projectsV2"].clone())
                .map_err(|e| format!("invalid Projects listing: {e}"))?;
            collect_matches(&mut existing, page.nodes, title, recorded_id, &owner.login)?;
            cursor = page.page_info.next(&mut seen)?;
            if cursor.is_none() {
                if let Some(board) = existing {
                    return Ok(Self(Target::Existing(board)));
                }
                if let Some(id) = recorded_id {
                    return Err(format!(
                        "previously selected Project {id} is missing under {}",
                        owner.login
                    ));
                }
                if creation_pending {
                    return Err(format!(
                        "a previous Project creation is unresolved; inspect Projects under {} before retrying",
                        owner.login
                    ));
                }
                if matches!(selection, Selection::Title(_)) {
                    return Err(format!("no Project named {title:?} under {}", owner.login));
                }
                return Ok(Self(Target::Create {
                    owner_id: owner_id.into(),
                    title: title.into(),
                }));
            }
        }
    }

    fn by_number(
        client: &Client,
        owner: &Account,
        kind: &str,
        number: i32,
        recorded_id: Option<&str>,
    ) -> Result<Self, String> {
        let result = client.graphql(
            &PROJECT_BY_NUMBER.replace("OWNER_KIND", kind),
            json!({"login": owner.login, "number": number}),
        )?;
        let account = &result["owner"];
        project_owner_id(account, owner)?;
        let value = account
            .get("projectV2")
            .ok_or("missing Project lookup result")?;
        if value.is_null() {
            return Err(format!(
                "Project #{number} was not found under {}",
                owner.login
            ));
        }
        let board: Board = serde_json::from_value(value.clone())
            .map_err(|e| format!("invalid Project lookup result: {e}"))?;
        board.validate(recorded_id)?;
        if board.number != number {
            return Err(format!(
                "GitHub did not confirm Project #{number} under {}",
                owner.login
            ));
        }
        Ok(Self(Target::Existing(board)))
    }

    pub fn is_skipped(&self) -> bool {
        matches!(self.0, Target::Skip)
    }

    /// Pin an existing target before running independent bootstrap steps.
    pub fn bind(&self, marker: &mut Marker, dest: &Path) -> Result<(), String> {
        if let Target::Existing(board) = &self.0 {
            Self::record_board(board, marker, dest)?;
        }
        Ok(())
    }

    fn record_board(board: &Board, marker: &mut Marker, dest: &Path) -> Result<(), String> {
        board.validate(marker.project_id.as_deref())?;
        if marker.project_id.is_none() || marker.project_creation_pending {
            marker.project_id = Some(board.id.clone());
            marker.project_creation_pending = false;
            marker.save(dest)?;
        }
        Ok(())
    }

    pub fn link(
        self,
        client: &Client,
        repo: &Repository,
        marker: &mut Marker,
        dest: &Path,
    ) -> Result<(), String> {
        let board = match self.0 {
            Target::Skip => return Ok(()),
            Target::Existing(board) => board,
            Target::Create { owner_id, title } => {
                if marker.project_creation_pending || marker.project_id.is_some() {
                    return Err("a previous Project creation or lookup is unresolved; inspect the owner's Projects before retrying".into());
                }
                marker.project_creation_pending = true;
                marker.save(dest)?;
                let data = client.graphql(CREATE, json!({"owner": owner_id, "title": title}))?;
                let board: Board =
                    serde_json::from_value(data["createProjectV2"]["projectV2"].clone())
                        .map_err(|e| format!("invalid Project creation response: {e}"))?;
                if board.title != title {
                    return Err("GitHub did not confirm the requested Project title".into());
                }
                board
            }
        };
        Self::record_board(&board, marker, dest)?;
        let space = if repo.owner.is_org() { "orgs" } else { "users" };
        let url = format!(
            "https://github.com/{space}/{}/projects/{}",
            repo.owner.login, board.number
        );
        println!("Project: {url}");
        if already_linked(client, &board.id, repo)? {
            return Ok(());
        }
        let data = client.graphql(
            LINK,
            json!({"project": board.id, "repository": repo.node_id}),
        )?;
        if data["linkProjectV2ToRepository"]["repository"]["id"] != repo.node_id
            || !already_linked(client, &board.id, repo)?
        {
            return Err(format!(
                "GitHub did not confirm the repository link for {url}"
            ));
        }
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn selection_round_trips_through_the_cli_and_marker() {
        for text in [
            "auto",
            "none",
            "number:22",
            "title:Cross-team: 2027",
            "title:none",
        ] {
            let selection = text.parse::<Selection>().unwrap();
            assert_eq!(selection.to_string(), text);
            assert_eq!(serde_json::to_value(&selection).unwrap(), json!(text));
            assert_eq!(
                serde_json::from_value::<Selection>(json!(text)).unwrap(),
                selection
            );
        }
        for invalid in [
            "",
            "roadmap",
            "number:0",
            "number:-1",
            "number:+3",
            "number:2147483648",
            "title:  ",
            "title:a\nb",
        ] {
            assert!(invalid.parse::<Selection>().is_err(), "{invalid:?}");
            assert!(
                serde_json::from_value::<Selection>(json!(invalid)).is_err(),
                "{invalid:?}"
            );
        }
    }

    fn board(id: &str, title: &str) -> Board {
        Board {
            id: id.into(),
            title: title.into(),
            number: 1,
        }
    }

    #[test]
    fn exact_title_is_unambiguous_across_pages() {
        let mut target = None;
        collect_matches(
            &mut target,
            vec![board("other", "ROADMAP")],
            "Roadmap",
            None,
            "org",
        )
        .unwrap();
        assert!(target.is_none());
        collect_matches(
            &mut target,
            vec![board("first", "Roadmap")],
            "Roadmap",
            None,
            "org",
        )
        .unwrap();
        assert!(
            collect_matches(
                &mut target,
                vec![board("second", "Roadmap")],
                "Roadmap",
                None,
                "org"
            )
            .is_err()
        );
    }

    #[test]
    fn resume_keeps_the_original_board_after_rename() {
        let mut target = None;
        collect_matches(
            &mut target,
            vec![board("new", "Roadmap"), board("recorded", "New title")],
            "Roadmap",
            Some("recorded"),
            "org",
        )
        .unwrap();
        assert_eq!(target.unwrap().id, "recorded");
    }

    #[test]
    fn pagination_requires_a_new_cursor_for_each_additional_page() {
        let mut seen = HashSet::new();
        let cursor = |end| PageInfo {
            has_next_page: true,
            end_cursor: end,
        };
        assert!(cursor(None).next(&mut seen).is_err());
        assert!(cursor(Some("".into())).next(&mut seen).is_err());
        let next = Some("next".into());
        assert_eq!(cursor(next.clone()).next(&mut seen).unwrap(), next);
        assert!(cursor(next).next(&mut seen).is_err());
    }
}
