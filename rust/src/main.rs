use anyhow::{Context, Result, ensure};
use clap::Parser;
use makeghrepo::{
    catalog::{self, FIXTURE},
    github::GitHub,
    inventory,
    launch::{self, Launch},
    names,
};
use std::path::PathBuf;

#[derive(Parser)]
#[command(
    version,
    about = "Launch a blank application or manage an existing project",
    after_help = "Examples:
  makeghrepo                         Random name and Rust starter
  makeghrepo swift                   Random name and Swift starter
  makeghrepo my-tool python          Python utility installed through uv
  makeghrepo preview ts --render DIR Offline TypeScript preview
  makeghrepo status OWNER/REPO       Inventory branches, PRs and checks
  makeghrepo triage OWNER/REPO       Preview issues (add --apply to create)
  makeghrepo adopt DIR swift         Preview adoption (add --apply to write)
  makeghrepo pull DIR                Preview a fast-forward (add --apply to fetch)
  makeghrepo sync DIR                Preview managed updates on a review branch"
)]
struct Args {
    #[arg(value_name="NAME|PROFILE|COMMAND",num_args=0..=3)]
    words: Vec<String>,
    /// Output a name without creating a project.
    #[arg(long, conflicts_with_all=["render","dry_run","resume","words","private","project"])]
    random_name: bool,
    /// Check name availability in the local directory and GitHub.
    #[arg(long, requires = "random_name")]
    available: bool,
    /// Optional personal or organization account.
    #[arg(long)]
    owner: Option<String>,
    #[arg(short = 'p', long)]
    private: bool,
    /// Link a GitHub Project by exact title or create it when missing.
    #[arg(long)]
    project: Option<String>,
    /// Offline preview. No local or remote effects.
    #[arg(short='n',long,conflicts_with_all=["render","resume","apply"])]
    dry_run: bool,
    /// Export the embedded template into a new folder, without contacting GitHub.
    #[arg(long, value_name = "DIR", conflicts_with = "resume")]
    render: Option<PathBuf>,
    /// Resume a partial launch with the same name and options.
    #[arg(long)]
    resume: bool,
    /// Publish using the GitHub API and skip the local clone.
    #[arg(long, conflicts_with_all=["render","random_name"])]
    remote_only: bool,
    /// Apply the requested pull, sync, adoption or triage.
    #[arg(long)]
    apply: bool,
    /// Show the profiles shipped with this build.
    #[arg(long, exclusive = true)]
    templates: bool,
    #[arg(long, hide = true, num_args = 2, exclusive = true)]
    export: Vec<String>,
}

fn base_dir() -> Result<PathBuf> {
    if let Some(dir) = std::env::var_os("MAKEGHREPO_DIR") {
        return Ok(PathBuf::from(dir));
    }
    Ok(PathBuf::from(std::env::var_os("HOME").context("Set MAKEGHREPO_DIR")?).join("code/GitHub"))
}

fn main() -> Result<()> {
    let args = Args::parse();
    if args.templates {
        println!("{}", catalog::PROFILES.join("\n"));
        return Ok(());
    }
    if let [profile, path] = args.export.as_slice() {
        let raw = catalog::bundle(profile)?;
        let mut files = catalog::personalize(profile, FIXTURE, raw)?;
        files.insert(catalog::BUNDLE.into(), raw.into());
        return catalog::render(&files, &PathBuf::from(path));
    }
    if let Some(owner) = &args.owner {
        names::validate_owner(owner).map_err(anyhow::Error::msg)?;
    }
    if args.random_name {
        let name = if args.available {
            let api = GitHub::new()?;
            let (owner, _) = launch::owner(&api, args.owner.as_deref())?;
            launch::available(&api, &owner, &base_dir()?)?
        } else {
            names::unique_random_name(|_| Ok(false)).map_err(anyhow::Error::msg)?
        };
        println!("{name}");
        return Ok(());
    }

    let words = args.words.as_slice();
    let explicit_new = words.first().is_some_and(|word| word == "new");
    let words = if explicit_new { &words[1..] } else { words };
    if !explicit_new && let [command] = words {
        match command.as_str() {
            "adopt" => anyhow::bail!("Expected adopt DIR PROFILE"),
            "sync" | "pull" => anyhow::bail!("Expected {command} DIR"),
            "status" | "triage" => anyhow::bail!("Expected {command} OWNER/REPO"),
            _ => {}
        }
    }
    if !explicit_new
        && let [command, target, options @ ..] = words
        && matches!(
            command.as_str(),
            "status" | "triage" | "adopt" | "sync" | "pull"
        )
    {
        ensure!(
            args.render.is_none()
                && !args.resume
                && !args.remote_only
                && !args.private
                && args.project.is_none()
                && !args.dry_run
                && args.owner.is_none(),
            "Use the command without creation flags"
        );
        if command == "pull" {
            ensure!(options.is_empty(), "Use pull DIR [--apply]");
            return makeghrepo::pull::run(&PathBuf::from(target), args.apply);
        }
        if command == "adopt" || command == "sync" {
            ensure!(
                options.len() == usize::from(command == "adopt"),
                "Use adopt DIR PROFILE or sync DIR"
            );
            return makeghrepo::update::run(
                &PathBuf::from(target),
                options.first().map(String::as_str),
                args.apply,
            );
        }
        ensure!(
            options.is_empty() && (!args.apply || command == "triage"),
            "Use status OWNER/REPO or triage OWNER/REPO [--apply]"
        );
        launch::validate_repo(target)?;
        let report = inventory::run(&GitHub::new()?, target, args.apply, command == "triage")?;
        println!("{}", serde_json::to_string_pretty(&report)?);
        return Ok(());
    }
    ensure!(!args.apply, "--apply requires triage, adopt, pull or sync");
    let (raw_name, profile) = match words {
        [] => (None, "rust"),
        [word] => match catalog::profile(word) {
            Some(p) => (None, p),
            None => (Some(word), "rust"),
        },
        [name, p] => (
            Some(name),
            catalog::profile(p).context("Unknown starter. Try --templates")?,
        ),
        _ => anyhow::bail!("Use [NAME] [PROFILE]"),
    };
    let name = raw_name
        .map(|n| names::validate_name(&names::normalize_name(n)).map_err(anyhow::Error::msg))
        .transpose()?;
    ensure!(
        !args.resume || name.is_some(),
        "Resume with the recorded name and profile"
    );
    let requested = args
        .owner
        .or_else(|| std::env::var("MAKEGHREPO_OWNER").ok());
    if let Some(owner) = &requested {
        names::validate_owner(owner).map_err(anyhow::Error::msg)?;
    }
    if let Some(dest) = args.render {
        let files = catalog::personalize(
            profile,
            name.as_deref().unwrap_or(FIXTURE),
            catalog::bundle(profile)?,
        )?;
        catalog::render(&files, &dest)?;
        println!("{}", dest.display());
        return Ok(());
    }
    if args.dry_run {
        println!(
            "{}",
            serde_json::to_string_pretty(&serde_json::json!({
                "name":name.as_deref().unwrap_or("<random>"),"owner":requested,
                "starter":format!("scaffolds/{profile}"),"digest":catalog::digest(catalog::bundle(profile)?),
                "base_directory":base_dir()?,"private":args.private,"project":args.project,"branch":"main",
                "protection":"all branches","local_checks":false,"bootstrap_ci":false
            }))?
        );
        return Ok(());
    }
    let base = base_dir()?;
    let api = GitHub::new()?;
    let (owner, org) = launch::owner(&api, requested.as_deref())?;
    let name = match name {
        Some(n) => n,
        None => launch::available(&api, &owner, &base)?,
    };
    let repo = format!("{owner}/{name}");
    eprintln!("Launching {repo} from scaffolds/{profile}");
    let mut plan = Launch::new(
        repo.clone(),
        profile.into(),
        args.private,
        org,
        args.project,
    )?;
    plan.run(&api, &base, args.resume, args.remote_only).with_context(|| {
        format!("Launch incomplete for {repo}. Check the target and retry the same options with {name} {profile} --resume if a journal exists.")
    })?;
    println!("https://github.com/{repo}");
    if !args.remote_only {
        println!("{}", base.join(name).display());
    }
    Ok(())
}
