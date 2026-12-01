//! Repository merge methods and the default text GitHub offers when merging a PR.
use clap::{Args, ValueEnum};
use serde::{Deserialize, Serialize};
use serde_json::{Map, Value, json};

#[derive(Clone, Copy, Debug, Eq, PartialEq, ValueEnum, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
enum Method {
    Merge,
    Squash,
    Rebase,
}

const METHODS: [(Method, &str, &str); 3] = [
    (Method::Merge, "merge", "allow_merge_commit"),
    (Method::Squash, "squash", "allow_squash_merge"),
    (Method::Rebase, "rebase", "allow_rebase_merge"),
];

#[derive(Clone, Copy, Debug, Eq, PartialEq, ValueEnum, Serialize, Deserialize)]
#[serde(rename_all = "SCREAMING_SNAKE_CASE")]
enum MergeTitle {
    PrTitle,
    MergeMessage,
}

#[derive(Clone, Copy, Debug, Eq, PartialEq, ValueEnum, Serialize, Deserialize)]
#[serde(rename_all = "SCREAMING_SNAKE_CASE")]
enum MergeMessage {
    PrBody,
    PrTitle,
    Blank,
}

#[derive(Clone, Copy, Debug, Eq, PartialEq, ValueEnum, Serialize, Deserialize)]
#[serde(rename_all = "SCREAMING_SNAKE_CASE")]
enum SquashTitle {
    PrTitle,
    CommitOrPrTitle,
}

#[derive(Clone, Copy, Debug, Eq, PartialEq, ValueEnum, Serialize, Deserialize)]
#[serde(rename_all = "SCREAMING_SNAKE_CASE")]
enum SquashMessage {
    PrBody,
    CommitMessages,
    Blank,
}

#[derive(Clone, Debug, Default, Eq, PartialEq, Args, Serialize, Deserialize)]
#[serde(default, deny_unknown_fields)]
pub struct MergePolicy {
    /// Allowed pull request merge methods, comma-separated. New repositories enable all three.
    #[arg(long, value_enum, value_delimiter = ',', value_name = "METHODS")]
    #[serde(skip_serializing_if = "Option::is_none")]
    merge_methods: Option<Vec<Method>>,
    /// Default title for a merge commit.
    #[arg(long, value_enum)]
    #[serde(skip_serializing_if = "Option::is_none")]
    merge_commit_title: Option<MergeTitle>,
    /// Default message for a merge commit.
    #[arg(long, value_enum)]
    #[serde(skip_serializing_if = "Option::is_none")]
    merge_commit_message: Option<MergeMessage>,
    /// Default title for a squash merge commit.
    #[arg(long, value_enum)]
    #[serde(skip_serializing_if = "Option::is_none")]
    squash_commit_title: Option<SquashTitle>,
    /// Default message for a squash merge commit.
    #[arg(long, value_enum)]
    #[serde(skip_serializing_if = "Option::is_none")]
    squash_commit_message: Option<SquashMessage>,
}

impl MergePolicy {
    pub fn is_empty(&self) -> bool {
        self == &Self::default()
    }

    pub fn validate(&self) -> Result<(), String> {
        let Some(methods) = &self.merge_methods else {
            return Ok(());
        };
        if methods.is_empty()
            || methods
                .iter()
                .enumerate()
                .any(|(i, m)| methods[..i].contains(m))
        {
            return Err("--merge-methods needs one or more distinct methods".into());
        }
        if !methods.contains(&Method::Merge)
            && (self.merge_commit_title.is_some() || self.merge_commit_message.is_some())
        {
            return Err("merge commit defaults require merge in --merge-methods".into());
        }
        if !methods.contains(&Method::Squash)
            && (self.squash_commit_title.is_some() || self.squash_commit_message.is_some())
        {
            return Err("squash commit defaults require squash in --merge-methods".into());
        }
        Ok(())
    }

    pub fn allowed_methods(&self) -> Option<Vec<&'static str>> {
        self.merge_methods.as_ref().map(|methods| {
            METHODS
                .iter()
                .filter(|(method, _, _)| methods.contains(method))
                .map(|(_, name, _)| *name)
                .collect()
        })
    }

    pub fn settings(
        &self,
        new: bool,
        current: &Map<String, Value>,
    ) -> Result<Map<String, Value>, String> {
        self.validate()?;
        let mut settings = Map::new();
        if new || self.merge_methods.is_some() {
            for (method, _, key) in METHODS {
                let allowed = self
                    .merge_methods
                    .as_ref()
                    .is_none_or(|m| m.contains(&method));
                settings.insert(key.into(), json!(allowed));
            }
        }

        let new_squash = new && settings["allow_squash_merge"] == true;
        let squash_title = self
            .squash_commit_title
            .or(new_squash.then_some(SquashTitle::PrTitle));
        let squash_message = self
            .squash_commit_message
            .or(new_squash.then_some(SquashMessage::PrBody));
        for (title_key, message_key, title, message, default_title) in [
            (
                "merge_commit_title",
                "merge_commit_message",
                self.merge_commit_title.map(|t| json!(t)),
                self.merge_commit_message.map(|m| json!(m)),
                json!(MergeTitle::MergeMessage),
            ),
            (
                "squash_merge_commit_title",
                "squash_merge_commit_message",
                squash_title.map(|t| json!(t)),
                squash_message.map(|m| json!(m)),
                json!(SquashTitle::PrTitle),
            ),
        ] {
            // The update-repository endpoint requires a title alongside a message.
            // Carry forward a customized title if only the message is changing.
            let mut title = title;
            if let Some(message) = message {
                if title.is_none() {
                    let saved = current.get(title_key).filter(|v| v.is_string()).cloned();
                    title = Some(saved.or_else(|| new.then_some(default_title)).ok_or_else(|| {
                        format!("GitHub did not return {title_key}; specify the corresponding title option")
                    })?);
                }
                settings.insert(message_key.into(), message);
            }
            if let Some(title) = title {
                settings.insert(title_key.into(), title);
            }
        }
        Ok(settings)
    }
}

impl std::fmt::Display for MergePolicy {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        if self.is_empty() {
            return f.write_str("defaults on creation, retain current merge settings on resume");
        }
        let mut requested = Vec::new();
        if let Some(methods) = self.allowed_methods() {
            requested.push(format!("methods={}", methods.join(",")));
        }
        for (label, value) in [
            (
                "merge-commit-title",
                self.merge_commit_title.and_then(|v| v.to_possible_value()),
            ),
            (
                "merge-commit-message",
                self.merge_commit_message
                    .and_then(|v| v.to_possible_value()),
            ),
            (
                "squash-commit-title",
                self.squash_commit_title.and_then(|v| v.to_possible_value()),
            ),
            (
                "squash-commit-message",
                self.squash_commit_message
                    .and_then(|v| v.to_possible_value()),
            ),
        ] {
            if let Some(value) = value {
                requested.push(format!("{label}={}", value.get_name()));
            }
        }
        f.write_str(&requested.join(" "))
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use clap::Parser;

    #[derive(Parser)]
    struct Options {
        #[command(flatten)]
        policy: MergePolicy,
    }

    fn parse(args: &[&str]) -> MergePolicy {
        Options::try_parse_from(std::iter::once("test").chain(args.iter().copied()))
            .unwrap()
            .policy
    }

    #[test]
    fn maps_cli_policies_to_github_fields_and_survives_marker_roundtrip() {
        let policy = parse(&[
            "--merge-methods",
            "merge,squash",
            "--merge-commit-title",
            "merge-message",
            "--merge-commit-message",
            "pr-title",
            "--squash-commit-title",
            "commit-or-pr-title",
            "--squash-commit-message",
            "commit-messages",
        ]);
        let expected = json!({
            "allow_merge_commit": true, "allow_squash_merge": true, "allow_rebase_merge": false,
            "merge_commit_title": "MERGE_MESSAGE", "merge_commit_message": "PR_TITLE",
            "squash_merge_commit_title": "COMMIT_OR_PR_TITLE", "squash_merge_commit_message": "COMMIT_MESSAGES"
        });
        assert_eq!(policy.allowed_methods().unwrap(), ["merge", "squash"]);
        assert_eq!(
            serde_json::from_value::<MergePolicy>(json!(policy)).unwrap(),
            policy
        );
        for new in [true, false] {
            assert_eq!(json!(policy.settings(new, &Map::new()).unwrap()), expected);
        }
    }

    #[test]
    fn single_method_and_resume_preserve_unrequested_defaults() {
        let rebase = parse(&["--merge-methods", "rebase"]);
        let expected = json!({
            "allow_merge_commit": false, "allow_squash_merge": false, "allow_rebase_merge": true,
        });
        assert_eq!(json!(rebase.settings(true, &Map::new()).unwrap()), expected);
        assert!(
            MergePolicy::default()
                .settings(false, &Map::new())
                .unwrap()
                .is_empty()
        );
    }

    #[test]
    fn message_only_preserves_current_title_and_rejects_missing_resume_metadata() {
        let policy = parse(&[
            "--squash-commit-message",
            "blank",
            "--merge-commit-message",
            "pr-body",
        ]);
        let current = json!({"merge_commit_title":"PR_TITLE","squash_merge_commit_title":"COMMIT_OR_PR_TITLE"});
        assert_eq!(
            json!(
                policy
                    .settings(false, current.as_object().unwrap())
                    .unwrap()
            ),
            json!({
                "squash_merge_commit_message":"BLANK", "squash_merge_commit_title":"COMMIT_OR_PR_TITLE",
                "merge_commit_message":"PR_BODY", "merge_commit_title":"PR_TITLE",
            })
        );
        assert!(policy.settings(false, &Map::new()).is_err());
        let new = policy.settings(true, &Map::new()).unwrap();
        assert_eq!(new["merge_commit_title"], "MERGE_MESSAGE");
        assert_eq!(new["squash_merge_commit_title"], "PR_TITLE");
    }

    #[test]
    fn rejects_duplicate_methods_unknown_values_and_conflicting_commit_options() {
        for args in [
            vec!["--merge-methods", "squash,squash"],
            vec![
                "--merge-methods",
                "squash",
                "--merge-commit-message",
                "pr-title",
            ],
            vec![
                "--merge-methods",
                "rebase",
                "--squash-commit-title",
                "pr-title",
            ],
        ] {
            assert!(parse(&args).validate().is_err());
        }
        assert!(Options::try_parse_from(["test", "--merge-methods", ""]).is_err());
        assert!(
            Options::try_parse_from(["test", "--merge-commit-message", "commit-messages"]).is_err()
        );
    }
}
