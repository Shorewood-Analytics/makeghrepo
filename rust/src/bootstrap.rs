//! Create and resume a daughter through its schema-1 marker. The directory lock
//! covers the complete operation, including binding a remote ID and Project.
use std::fs::{self, File};
use std::path::Path;
use std::process::ExitCode;

use crate::api::{Account, Client, Repository};
use crate::gitops::{self, Marker};
use crate::projects::Projects;
use crate::{
    Cli, current_year, github::Setup, name_command, names, registry::Lang, render, smoke, version,
};

fn nonce() -> Result<String, String> {
    let mut bytes = [0; 16];
    getrandom::fill(&mut bytes).map_err(|err| format!("creation ID: {err}"))?;
    Ok(bytes.iter().map(|b| format!("{b:02x}")).collect())
}

fn creation_description(name: &str, nonce: &str) -> String {
    format!("{name} [makeghrepo:{nonce}]")
}

fn initialize(
    dest: &Path,
    cli: &Cli,
    langs: &[Lang],
    owner: &Account,
    user: &str,
    name: &str,
    chosen: Vec<String>,
) -> Result<(Marker, File), String> {
    let (git_name, _) = gitops::author_from_git_config();
    let author = if git_name.is_empty() {
        user.to_owned()
    } else {
        git_name
    };
    let marker = Marker {
        schema: 1,
        owner: owner.login.clone(),
        name: name.into(),
        private: cli.private,
        languages: chosen,
        lib: cli.lib,
        license: cli.license.clone().unwrap_or_else(|| "none".into()),
        created_by: format!("makeghrepo {} (Rust)", version()),
        repository_id: None,
        creation_nonce: Some(nonce()?),
        bootstrap_commit: None,
        commit_message: cli.commit_message.clone().unwrap_or_else(|| "setup".into()),
        main_published: false,
        project_creation_pending: false,
        project_id: None,
        project: cli.project.clone().unwrap_or_default(),
        branch_policy: cli.branch_policy.clone(),
        pending_merge_policy: (!cli.merge_policy.is_empty()).then(|| cli.merge_policy.clone()),
        extra: Default::default(),
    };
    render::install(dest, false, |stage| {
        render::render(
            stage,
            langs,
            &render::Data {
                project_name: name.into(),
                package_name: names::package_name(name),
                github_owner: owner.login.clone(),
                github_org: owner.is_org(),
                description: name.into(),
                author_name: author.clone(),
                year: current_year(),
                private: marker.private,
                branch_policy: marker.branch_policy.clone(),
                merge_methods: cli.merge_policy.allowed_methods(),
                py_lib: marker.lib,
                project_license: marker.license.clone(),
                languages: marker.languages.clone(),
            },
        )?;
        gitops::init(stage)?;
        gitops::ensure_identity(stage, &author, &format!("{user}@users.noreply.github.com"))?;
        marker.save(stage)?;
        Ok((marker, gitops::lock(stage)?))
    })
}

pub fn validate_recorded(
    marker: &Marker,
    cli: &Cli,
    langs: &[Lang],
    requested_owner: Option<&str>,
    name: &str,
) -> Result<(), String> {
    if marker.name != name || requested_owner.is_some_and(|o| !marker.owner.eq_ignore_ascii_case(o))
    {
        return Err(format!(
            "recorded owner/name {}/{} does not match the requested target",
            marker.owner, marker.name
        ));
    }
    if cli.private && !marker.private {
        return Err("project was created public; re-run without --private".into());
    }
    if cli.license.as_ref().is_some_and(|l| *l != marker.license) {
        return Err(format!(
            "project was created with license {}; re-run without --license",
            marker.license
        ));
    }
    if cli.project.as_ref().is_some_and(|p| p != &marker.project) {
        return Err(format!(
            "checkout uses --project {}; repeat that selection or omit --project",
            marker.project
        ));
    }
    if marker.private && cli.branch_policy != Default::default() {
        return Err("custom branch protection requires a public bootstrap".into());
    }
    if cli
        .commit_message
        .as_ref()
        .is_some_and(|m| m != &marker.commit_message)
    {
        return Err("checkout already has a recorded initial commit message; omit --commit-message to resume".into());
    }
    if marker
        .languages
        .iter()
        .any(|l| !langs.iter().any(|known| &known.id == l))
    {
        return Err("unknown recorded language; review the resume marker".into());
    }
    Ok(())
}

fn resume(
    dest: &Path,
    cli: &Cli,
    langs: &[Lang],
    owner: &Account,
    name: &str,
    chosen: &[String],
) -> Result<(Marker, File), String> {
    let lock = gitops::lock(dest)?;
    let marker = Marker::read(dest)?;
    validate_recorded(&marker, cli, langs, Some(&owner.login), name)?;
    if !chosen.is_empty() && chosen != marker.languages {
        println!("Using recorded languages: {}", marker.languages.join(", "));
    }
    if gitops::has_origin(dest)? {
        gitops::validate_origin(dest, &format!("{}/{name}", owner.login))?;
    }
    Ok((marker, lock))
}

fn check_remote(dest: &Path, marker: &Marker, remote: Option<&Repository>) -> Result<(), String> {
    if let Some(id) = marker.repository_id {
        if remote.is_none_or(|r| r.id != id) {
            return Err(format!(
                "the recorded repository ID {id} is missing or different; inspect this target before resuming"
            ));
        }
    } else if let Some(repo) = remote {
        if let Some(nonce) = &marker.creation_nonce {
            if repo.description.as_deref() != Some(&creation_description(&marker.name, nonce)) {
                return Err("a different repository now occupies the requested name".into());
            }
        } else if !gitops::has_origin(dest)? {
            return Err("legacy marker has no remote ID or origin; inspect the repository and restore its matching origin before resuming".into());
        }
    }
    if let Some(repo) = remote
        && marker.private
        && !repo.private
    {
        return Err(
            "project was created private but the GitHub repository is public; refusing publication"
                .into(),
        );
    }
    Ok(())
}

fn check_and_commit(dest: &Path, marker: &mut Marker, langs: &[Lang]) -> Result<String, String> {
    let existing = gitops::has_commits(dest)?;
    if existing {
        gitops::bootstrap_head(dest, marker.bootstrap_commit.as_deref())?;
    }
    smoke::smoke_test(dest, langs, &marker.languages, &|line| println!("{line}"))?;
    if !existing {
        gitops::commit_all(dest, &marker.commit_message)?;
    }
    let head = gitops::bootstrap_head(dest, marker.bootstrap_commit.as_deref())?;
    marker.bootstrap_commit = Some(head.clone());
    marker.save(dest)?;
    Ok(head)
}

pub fn run(
    cli: &Cli,
    langs: &[Lang],
    name: Option<String>,
    chosen: Vec<String>,
    base: &Path,
    requested_owner: Option<&str>,
) -> Result<ExitCode, String> {
    let client = Client::from_env()?;
    let (user, owner) = client.account(requested_owner)?;
    let name = match name {
        Some(name) => name,
        None => name_command::available_name(&client, &owner, base)?,
    };
    let full_name = format!("{}/{name}", owner.login);
    let dest = base.join(&name);
    let apply = || -> Result<ExitCode, String> {
        let resuming = match fs::symlink_metadata(&dest) {
            Ok(m) if m.is_dir() => true,
            Ok(_) => return Err("destination is not a regular directory".into()),
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => false,
            Err(e) => return Err(e.to_string()),
        };
        let remote = client.find_repo(&owner, &full_name)?;
        if !resuming && remote.is_some() {
            return Err("repository already exists on GitHub".into());
        }
        let existing = if resuming {
            println!("Resuming {}", dest.display());
            let (marker, lock) = resume(&dest, cli, langs, &owner, &name, &chosen)?;
            check_remote(&dest, &marker, remote.as_ref())?;
            Some((marker, lock))
        } else {
            None
        };
        let recorded = existing.as_ref().map(|(marker, _)| marker);
        let selection = cli.project.clone().unwrap_or_default();
        let projects = Projects::find(
            &client,
            &owner,
            &name,
            recorded.map_or(&selection, |m| &m.project),
            recorded.and_then(|m| m.project_id.as_deref()),
            recorded.is_some_and(|m| m.project_creation_pending),
        )?;
        let (mut marker, _lock) = if let Some(existing) = existing {
            existing
        } else {
            println!("Creating {}", dest.display());
            initialize(&dest, cli, langs, &owner, &user, &name, chosen)?
        };
        if remote.as_ref().is_some_and(|r| r.private)
            && marker.branch_policy.with_requested(&cli.branch_policy) != Default::default()
        {
            return Err("the remote is private; its disabled Actions cannot satisfy the requested CI branch protection".into());
        }
        projects.bind(&mut marker, &dest)?;
        marker.branch_policy = marker.branch_policy.with_requested(&cli.branch_policy);
        if !cli.merge_policy.is_empty() {
            marker.pending_merge_policy = Some(cli.merge_policy.clone());
        }
        marker.save(&dest)?;
        let policy = marker.pending_merge_policy.clone().unwrap_or_default();
        gitops::ensure_origin(&dest, &full_name)?;
        let published = remote.is_some()
            && gitops::remote_has_main(&dest, &full_name, client.token())
                .map_err(|e| format!("Could not check remote main; refusing to push: {e}"))?;
        if marker.main_published && !published {
            return Err(
                "previously published main is missing; inspect the repository before restoring it"
                    .into(),
            );
        }
        let commit = if published {
            marker.main_published = true;
            None
        } else {
            Some(check_and_commit(&dest, &mut marker, langs)
                .map_err(|e| format!("local bootstrap checks: {e}\nThis attempt stopped before GitHub creation or push."))?)
        };
        let creating = remote.is_none();
        let repo = match remote {
            Some(repo) => repo,
            None => {
                if marker.creation_nonce.is_none() {
                    marker.creation_nonce = Some(nonce()?);
                    marker.save(&dest)?;
                }
                let description =
                    creation_description(&name, marker.creation_nonce.as_deref().unwrap());
                client.create_repo(&owner, &name, marker.private, &description)
                    .map_err(|e| format!("{e}\nRepository creation was attempted and may have completed. Re-run to reconcile the target."))?
            }
        };
        if creating && repo.private != marker.private {
            return Err("created repository has unexpected GitHub visibility".into());
        }
        if marker.private && !repo.private {
            return Err("GitHub did not confirm private visibility".into());
        }
        let new = creating
            || marker.creation_nonce.as_ref().is_some_and(|n| {
                repo.description.as_deref() == Some(&creation_description(&name, n))
            });
        marker.repository_id = Some(repo.id);
        marker.save(&dest)?;
        let setup = Setup {
            client: &client,
            owner: &owner,
            repo: &repo,
            dest: &dest,
        };
        let failures = setup.configure(&mut marker, projects, new, commit.as_deref(), &policy);
        println!(
            "https://github.com/{full_name}\nLocal checkout: {}",
            dest.display()
        );
        if failures == 0 {
            Ok(ExitCode::SUCCESS)
        } else {
            eprintln!(
                "{failures} configuration step(s) failed. The checkout and remote are retained. Inspect the reported effects and repeat the command to retry."
            );
            Ok(ExitCode::from(2))
        }
    };
    apply().map_err(|e| {
        format!(
            "{e}\nTarget: https://github.com/{full_name}\nLocal path: {}",
            dest.display()
        )
    })
}
