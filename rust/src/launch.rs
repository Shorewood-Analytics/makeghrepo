use crate::{
    catalog,
    github::{GitHub, field},
    names,
};
use anyhow::{Context, Result, bail, ensure};
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use std::{fs, path::Path};
use tempfile::NamedTempFile;

#[derive(Serialize, Deserialize)]
pub struct Launch {
    pub repo: String,
    pub profile: String,
    pub private: bool,
    pub project: Option<String>,
    pub digest: String,
    organization: bool,
    repository_id: Option<u64>,
    seed: Option<String>,
    commit: Option<String>,
}

pub fn validate_repo(repo: &str) -> Result<()> {
    let (owner, name) = repo.split_once('/').context("Expected OWNER/REPO")?;
    names::validate_owner(owner).map_err(anyhow::Error::msg)?;
    ensure!(
        !name.is_empty()
            && name.len() <= 100
            && !matches!(name, "." | "..")
            && name
                .bytes()
                .all(|b| b.is_ascii_alphanumeric() || b"._-".contains(&b)),
        "Invalid repository name"
    );
    Ok(())
}

pub fn owner(api: &GitHub, requested: Option<&str>) -> Result<(String, bool)> {
    let account = api.get("user")?;
    let login = field(&account, "login")?;
    let selected = names::validate_owner(requested.unwrap_or(login)).map_err(anyhow::Error::msg)?;
    let org = !login.eq_ignore_ascii_case(&selected);
    if org {
        let data = api.get(&format!("orgs/{selected}"))?;
        ensure!(
            field(&data, "login")?.eq_ignore_ascii_case(&selected),
            "Organization mismatch"
        );
    }
    Ok((selected, org))
}

pub fn available(api: &GitHub, owner: &str, base: &Path) -> Result<String> {
    names::unique_random_name(|candidate| {
        match base.join(candidate).symlink_metadata() {
            Ok(_) => return Ok(true),
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => {}
            Err(e) => return Err(e.to_string()),
        }
        if base.join(format!(".{candidate}.launch.json")).exists() {
            return Ok(true);
        }
        api.lookup(&format!("repos/{owner}/{candidate}"))
            .map(|r| r.is_some())
            .map_err(|e| e.to_string())
    })
    .map_err(anyhow::Error::msg)
}

impl Launch {
    pub fn new(
        repo: String,
        profile: String,
        private: bool,
        organization: bool,
        project: Option<String>,
    ) -> Result<Self> {
        validate_repo(&repo)?;
        let digest = catalog::digest(catalog::bundle(&profile)?);
        Ok(Self {
            repo,
            profile,
            private,
            organization,
            project,
            digest,
            repository_id: None,
            seed: None,
            commit: None,
        })
    }

    fn save(&self, path: &Path, initial: bool) -> Result<()> {
        let mut temp = NamedTempFile::new_in(path.parent().context("Missing launch directory")?)?;
        serde_json::to_writer_pretty(temp.as_file_mut(), self)?;
        temp.as_file().sync_all()?;
        if initial {
            temp.persist_noclobber(path)?;
        } else {
            temp.persist(path)?;
        }
        Ok(())
    }

    fn verify(&self, metadata: &Value) -> Result<u64> {
        let id = metadata["id"]
            .as_u64()
            .filter(|id| *id > 0)
            .context("Missing repository id")?;
        ensure!(
            field(metadata, "full_name")?.eq_ignore_ascii_case(&self.repo)
                && metadata["private"] == self.private
                && self.repository_id.is_none_or(|expected| id == expected),
            "Repository identity or visibility changed for {}",
            self.repo
        );
        Ok(id)
    }

    /// Resume only an identified target. A lost create response cannot establish ownership.
    pub fn run(
        &mut self,
        api: &GitHub,
        base: &Path,
        resume: bool,
        remote_only: bool,
    ) -> Result<()> {
        let (owner, name) = self.repo.split_once('/').context("Expected OWNER/REPO")?;
        let dest = base.join(name);
        let journal = base.join(format!(".{name}.launch.json"));
        let remote = format!("repos/{}", self.repo);
        ensure!(
            remote_only
                || dest
                    .symlink_metadata()
                    .is_err_and(|e| e.kind() == std::io::ErrorKind::NotFound),
            "Destination is occupied: {}",
            dest.display()
        );
        if resume {
            let saved: Self =
                serde_json::from_slice(&fs::read(&journal).context("Missing launch journal")?)?;
            ensure!(
                saved.repo == self.repo
                    && saved.organization == self.organization
                    && saved.profile == self.profile
                    && saved.private == self.private
                    && saved.project == self.project
                    && saved.digest == self.digest,
                "Retry using the original name, owner, profile, visibility and launcher version"
            );
            ensure!(
                saved.repository_id.is_some(),
                "Unconfirmed creation. Inspect https://github.com/{} before recovery",
                self.repo
            );
            self.repository_id = saved.repository_id;
            self.seed = saved.seed;
            self.commit = saved.commit;
        }
        // The journal was created only after checking this exact bundle against
        // the published catalog. The branch may advance before a retry.
        let bundle = if resume {
            catalog::bundle(&self.profile)?.to_vec()
        } else {
            api.fetch_starter(&self.profile)?
        };
        let files = catalog::personalize(&self.profile, name, &bundle)?;
        let metadata = if resume {
            api.get(&remote)?
        } else {
            ensure!(
                api.lookup(&remote)?.is_none(),
                "Repository {} already exists",
                self.repo
            );
            fs::create_dir_all(base)?;
            self.save(&journal, true)?;
            let endpoint = if self.organization {
                format!("orgs/{owner}/repos")
            } else {
                "user/repos".into()
            };
            let created = api
                .post(
                    &endpoint,
                    json!({"name":name,"private":self.private,"auto_init":true}),
                )
                .with_context(|| {
                    format!(
                        "Creation attempted. Inspect https://github.com/{}",
                        self.repo
                    )
                })?;
            self.repository_id = Some(self.verify(&created)?);
            self.save(&journal, false)?;
            created
        };
        self.verify(&metadata)?;
        let default = field(&metadata, "default_branch")?;
        if default != "main" {
            ensure!(
                self.seed.is_none()
                    && default
                        .bytes()
                        .all(|b| b.is_ascii_alphanumeric() || b"_-".contains(&b)),
                "Review the existing default branch before continuing"
            );
            api.post(
                &format!("{remote}/branches/{default}/rename"),
                json!({"new_name":"main"}),
            )?;
        }
        let head_path = format!("{remote}/git/ref/heads/main");
        let current = field(&api.get(&head_path)?["object"], "sha")?.to_owned();
        if self.seed.is_none() {
            let seed = api.get(&format!("{remote}/commits/{current}"))?;
            ensure!(
                seed["parents"].as_array().is_some_and(Vec::is_empty)
                    && seed["files"]
                        .as_array()
                        .is_some_and(|f| f.len() == 1 && f[0]["filename"] == "README.md"),
                "Unexpected initial history. Inspect {} before publishing",
                self.repo
            );
            self.seed = Some(current.clone());
            self.save(&journal, false)?;
        }
        if self.commit.as_ref() != Some(&current) {
            ensure!(
                self.seed.as_ref() == Some(&current),
                "Remote main advanced during bootstrap"
            );
            if self.commit.is_none() {
                let tree = api.upload_tree(&self.repo, &files)?;
                let commit = api.post(
                    &format!("{remote}/git/commits"),
                    json!({
                    "message":"Initialize project [skip ci]","tree":tree,"parents":[current]}),
                )?;
                ensure!(
                    commit["tree"]["sha"] == tree,
                    "Published commit tree mismatch"
                );
                self.commit = Some(field(&commit, "sha")?.to_owned());
                self.save(&journal, false)?;
            }
            self.verify(&api.get(&remote)?)?;
            api.request(
                "PATCH",
                &format!("{remote}/git/refs/heads/main"),
                Some(json!({"sha":self.commit,"force":false})),
            )?;
        }
        let expected = self.commit.as_deref().context("Missing bootstrap commit")?;
        ensure!(
            field(&api.get(&head_path)?["object"], "sha")? == expected,
            "Unexpected main after publication"
        );
        let actual = api.get(&remote)?;
        self.verify(&actual)?;
        ensure!(actual["default_branch"] == "main", "Default branch changed");
        api.protect(&self.repo)?;
        if let Some(project) = &self.project {
            api.link_project(&actual, project)?;
        }
        if remote_only {
            fs::remove_file(journal)?;
            return Ok(());
        }
        let url = format!("https://github.com/{}.git", self.repo);
        let stage = tempfile::tempdir_in(base)?;
        let clone = git2::Repository::clone(&url, stage.path()).with_context(|| {
            format!(
                "Created https://github.com/{}. Local checkout unavailable",
                self.repo
            )
        })?;
        if clone.head()?.target() != Some(git2::Oid::from_str(expected)?) {
            bail!("Remote main moved before checkout. Review {}", self.repo)
        }
        drop(clone);
        fs::rename(stage.path(), &dest)?;
        fs::remove_file(journal)?;
        Ok(())
    }
}
