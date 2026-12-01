//! Native GitHub repository bootstrapper. Offline commands never construct a client.
mod api;
mod bootstrap;
mod completion;
mod github;
mod gitops;
mod merge_policy;
mod name_command;
mod names;
mod projects;
mod pull;
mod registry;
mod render;
mod rulesets;
mod smoke;

use clap::{CommandFactory, FromArgMatches, Parser};
use registry::Lang;
use std::path::{Path, PathBuf};
use std::process::ExitCode;

fn version() -> &'static str {
    option_env!("MAKEGHREPO_VERSION").unwrap_or(env!("CARGO_PKG_VERSION"))
}

#[derive(Parser, Debug)]
#[command(name = "makeghrepo", version = version(),
    override_usage = "makeghrepo [OPTIONS] [NAME] [LANGUAGE]...\n       makeghrepo branch <COMMAND>\n       makeghrepo pr <COMMAND>",
    about = "Create a configured GitHub repository. Repeat the command to resume.")]
struct Cli {
    #[command(flatten)]
    completion: completion::Options,
    #[arg(value_name = "[NAME] [LANGUAGE]...")]
    words: Vec<String>,
    /// Print a random repository name and exit. Works offline.
    #[arg(long, conflicts_with_all = ["words", "private", "lib", "license", "dry_run", "render", "snapshot", "author", "description", "year"])]
    random_name: bool,
    /// Check that the random name is available locally and on GitHub.
    #[arg(long, requires = "random_name")]
    available: bool,
    /// Create a private repository (public by default).
    #[arg(long, short = 'p')]
    private: bool,
    /// Generate a Python library layout.
    #[arg(long)]
    lib: bool,
    /// Project license (default: none).
    #[arg(long, value_parser = ["none", "MIT"])]
    license: Option<String>,
    /// Plan bootstrap offline, without writing files or running commands.
    #[arg(short = 'n', long, conflicts_with_all = ["render", "snapshot"])]
    dry_run: bool,
    /// Render into an empty directory offline.
    #[arg(long, value_name = "DIR", conflicts_with = "snapshot")]
    render: Option<PathBuf>,
    /// Output an offline golden snapshot.
    #[arg(long)]
    snapshot: bool,
    /// Render a named golden fixture.
    #[arg(long, requires = "snapshot")]
    combo: Option<String>,
    /// GitHub login or organization (default: MAKEGHREPO_OWNER or the authenticated user).
    #[arg(long, value_name = "LOGIN")]
    owner: Option<String>,
    /// Select the GitHub Project to link (default: same title as the repository).
    #[arg(long, value_name = "auto|none|number:N|title:TITLE")]
    project: Option<projects::Selection>,
    /// Message for the initial Git commit (default: setup).
    #[arg(long, value_name = "TEXT", conflicts_with_all = ["render", "snapshot", "random_name"])]
    commit_message: Option<String>,
    #[command(flatten)]
    merge_policy: merge_policy::MergePolicy,
    #[command(flatten)]
    branch_policy: rulesets::BranchPolicy,
    /// Author name in an offline render.
    #[arg(long)]
    author: Option<String>,
    /// Description in an offline render.
    #[arg(long)]
    description: Option<String>,
    /// Year in an offline render.
    #[arg(long)]
    year: Option<String>,
}
fn current_year() -> String {
    // Days since the epoch -> civil year (Howard Hinnant's algorithm); no chrono needed.
    let secs = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map(|d| d.as_secs())
        .unwrap_or(0);
    let z = (secs / 86_400) as i64 + 719_468;
    let era = z.div_euclid(146_097);
    let doe = z.rem_euclid(146_097);
    let yoe = (doe - doe / 1460 + doe / 36_524 - doe / 146_096) / 365;
    let y = yoe + era * 400;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let m = if mp < 10 { mp + 3 } else { mp - 9 };
    (if m <= 2 { y + 1 } else { y }).to_string()
}

/// Split a tests/golden combo name into (languages, private, lib, MIT).
fn parse_combo(
    langs: &[registry::Lang],
    name: &str,
) -> Result<(Vec<String>, bool, bool, bool), String> {
    let (body, mit) = match name.strip_suffix("-mit") {
        Some(b) => (b, true),
        None => (name, false),
    };
    let (body, private) = match body.strip_suffix("-private") {
        Some(b) => (b, true),
        None => (body, false),
    };
    let (body, lib) = match body.strip_suffix("-lib") {
        Some(b) => (b, true),
        None => (body, false),
    };
    let languages = match body {
        "base" => Vec::new(),
        "all" => registry::ids(langs),
        _ => body
            .split('+')
            .map(|w| {
                registry::language(langs, w)
                    .map(str::to_string)
                    .ok_or(format!("unknown combo {name:?}"))
            })
            .collect::<Result<Vec<_>, _>>()?,
    };
    Ok((languages, private, lib, mit))
}

fn project_name(raw: &str, langs: &[registry::Lang], chosen: &[String]) -> Result<String, String> {
    let name = names::validate_name(&names::normalize_name(raw))?;
    if let Some(first) = chosen
        .iter()
        .find(|id| registry::get(langs, id).leading_letter)
        && !name.chars().next().is_some_and(|c| c.is_ascii_alphabetic())
    {
        return Err(format!(
            "{name:?} can't be a {first} package name: it must start with a letter. Pick another name"
        ));
    }
    Ok(name)
}

fn parse_words(langs: &[Lang], words: &[String]) -> Result<(Option<String>, Vec<String>), String> {
    let mut name = None;
    let mut chosen = Vec::new();
    for (i, word) in words.iter().enumerate() {
        match registry::language(langs, word) {
            Some(id) if !chosen.iter().any(|lang| lang == id) => chosen.push(id.to_owned()),
            Some(_) => {}
            None if i == 0 => name = Some(names::validate_name(&names::normalize_name(word))?),
            None => {
                return Err(format!(
                    "unknown language/tool word {word:?}; only the first word can name a repo"
                ));
            }
        }
    }
    Ok((name, chosen))
}

fn base_directory() -> Result<PathBuf, String> {
    let path = std::env::var_os("MAKEGHREPO_DIR")
        .map(PathBuf::from)
        .unwrap_or_else(|| PathBuf::from("~/code/GitHub"));
    let path = if let Ok(relative) = path.strip_prefix("~") {
        PathBuf::from(std::env::var_os("HOME").ok_or("set HOME or an absolute MAKEGHREPO_DIR")?)
            .join(relative)
    } else {
        path
    };
    std::path::absolute(path).map_err(|e| e.to_string())
}

fn preview(
    cli: &Cli,
    langs: &[Lang],
    name: Option<&str>,
    chosen: Vec<String>,
) -> Result<(), String> {
    let (languages, private, lib, mit) = if let Some(combo) = &cli.combo {
        parse_combo(langs, combo)?
    } else {
        (chosen, cli.private, cli.lib, false)
    };
    let name = project_name(name.unwrap_or("quiet-otter"), langs, &languages)?;
    let data = render::Data {
        package_name: names::package_name(&name),
        project_name: name,
        description: cli
            .description
            .clone()
            .unwrap_or_else(|| "a test project".into()),
        author_name: cli.author.clone().unwrap_or_else(|| "Test User".into()),
        github_owner: cli.owner.clone().unwrap_or_else(|| "someone".into()),
        github_org: false,
        branch_policy: cli.branch_policy.clone(),
        merge_methods: cli.merge_policy.allowed_methods(),
        year: cli.year.clone().unwrap_or_else(|| "2026".into()),
        private,
        py_lib: lib,
        project_license: cli
            .license
            .clone()
            .unwrap_or_else(|| if mit { "MIT" } else { "none" }.into()),
        languages,
    };
    if let Some(dest) = &cli.render {
        render::install(dest, true, |stage| render::render(stage, langs, &data))?;
        println!("rendered {}", dest.display());
    } else {
        let dir = tempfile::tempdir().map_err(|e| e.to_string())?;
        render::render(dir.path(), langs, &data)?;
        print!("{}", render::serialize(dir.path())?);
    }
    Ok(())
}

fn dry_run(
    mut cli: Cli,
    base: &Path,
    owner: Option<&str>,
    name: Option<&str>,
    mut chosen: Vec<String>,
    langs: &[Lang],
) -> Result<(), String> {
    let dest = base.join(name.unwrap_or("<random name>"));
    let exists = name.is_some() && dest.symlink_metadata().is_ok();
    println!("Dry run only. No files written, commands run, or network requests made.");
    println!("Project: {}", name.unwrap_or("random, chosen at creation"));
    println!("Destination: {}", dest.display());
    println!(
        "Destination already exists: {}",
        if exists { "yes" } else { "no" }
    );
    if let Some(requested) = name.filter(|_| exists) {
        let git_dir = dest.join(".git");
        if dest.symlink_metadata().is_ok_and(|m| m.is_dir())
            && git_dir.symlink_metadata().is_ok_and(|m| m.is_dir())
            && git_dir
                .join(gitops::MARKER)
                .try_exists()
                .map_err(|e| e.to_string())?
        {
            let marker = gitops::Marker::read(&dest)?;
            bootstrap::validate_recorded(&marker, &cli, langs, owner, requested)?;
            println!("Resume checkout: {}/{}", marker.owner, marker.name);
            if owner.is_none() {
                println!(
                    "The authenticated account must match the recorded owner, or use --owner {}.",
                    marker.owner
                );
            }
            chosen = marker.languages;
            cli.private = marker.private;
            cli.lib = marker.lib;
            cli.license = Some(marker.license);
            cli.commit_message = Some(marker.commit_message);
            cli.project = Some(marker.project);
            cli.branch_policy = marker.branch_policy.with_requested(&cli.branch_policy);
            if cli.merge_policy.is_empty() {
                cli.merge_policy = marker.pending_merge_policy.unwrap_or_default();
            }
        } else {
            println!(
                "This destination has no regular makeghrepo checkout. Live bootstrap requires a new destination or a recorded checkout."
            );
        }
    }
    println!("Owner requested: {}", owner.unwrap_or("authenticated user"));
    println!(
        "Visibility: {}",
        if cli.private { "private" } else { "public" }
    );
    println!(
        "Languages: {}",
        if chosen.is_empty() {
            "any language".into()
        } else {
            chosen.join(", ")
        }
    );
    println!(
        "License requested: {}",
        cli.license.as_deref().unwrap_or("none")
    );
    println!(
        "Python library layout: {}",
        if cli.lib { "yes" } else { "no" }
    );
    println!(
        "GitHub Project: {}",
        cli.project.clone().unwrap_or_default()
    );
    println!(
        "Initial commit: {}",
        cli.commit_message.as_deref().unwrap_or("setup")
    );
    println!("Merge policy: {}", cli.merge_policy);
    let policy = &cli.branch_policy;
    if cli.private {
        println!(
            "Branch protection: private bootstrap disables Actions and skips the public CI rulesets."
        );
    } else {
        println!(
            "Branch protection: protect main from deletion and force pushes; require a pull request and the ci check."
        );
        if policy.required_approvals == 0 && !policy.classic_branch_protection {
            println!(
                "On new personal repositories the owner can bypass the default PR gate. Organizations have no owner bypass."
            );
        }
        if policy.required_approvals > 0 {
            println!("Required approvals: {}", policy.required_approvals);
        }
        if policy.require_signed_commits {
            println!("Require signed commits on main after the initial push.");
        }
        if policy.classic_branch_protection {
            println!("Enable classic branch protection for main, including administrators.");
        }
        for pattern in &policy.restrict_branch_creation {
            println!("Restrict branch creation: {pattern}");
        }
    }
    println!(
        "Plan: resolve the owner and target, render or resume, run local checks, commit, create the repository, verify publication protection, push initial main and apply the selected settings."
    );
    if exists {
        println!("A published main skips the initial commit and push.");
    }
    println!("Unverified: GitHub identity, permissions, remote state and local tool availability.");
    Ok(())
}

fn run(cli: Cli, langs: &[Lang]) -> Result<ExitCode, String> {
    if cli.completion.run()? {
        return Ok(ExitCode::SUCCESS);
    }
    // A conflicting positional can suppress a clap "requires" relationship.
    // Validate mode switches before a mismatched invocation can reach bootstrap.
    if cli.available && !cli.random_name {
        return Err("--available requires --random-name".into());
    }
    if cli.combo.is_some() && !cli.snapshot {
        return Err("--combo requires --snapshot".into());
    }
    let (name, chosen) = parse_words(langs, &cli.words)?;
    if cli.lib && !chosen.iter().any(|s| s == "python") {
        return Err("--lib requires python in the language list".into());
    }
    if let Some(owner) = &cli.owner {
        names::validate_owner(owner)?;
    }
    cli.merge_policy.validate()?;
    cli.branch_policy.validate()?;
    if cli.commit_message.as_ref().is_some_and(|m| {
        m.trim().is_empty() || m.chars().any(|c| c.is_control() && c != '\n' && c != '\t')
    }) {
        return Err("provide a nonempty initial commit message with --commit-message".into());
    }
    let has_branch_policy = cli.branch_policy != rulesets::BranchPolicy::default();
    if has_branch_policy && cli.private {
        return Err("custom branch protection requires a public bootstrap; private bootstrap disables Actions and skips the CI gate".into());
    }
    let has_policy = has_branch_policy || !cli.merge_policy.is_empty() || cli.project.is_some();
    if has_policy && cli.random_name {
        return Err("Project, merge and branch options do not apply to --random-name".into());
    }
    if cli.project.is_some() && (cli.snapshot || cli.render.is_some()) {
        return Err("--project selects a GitHub board during bootstrap; use --dry-run to preview the selection".into());
    }
    if cli.snapshot || cli.render.is_some() {
        preview(&cli, langs, name.as_deref(), chosen)?;
        return Ok(ExitCode::SUCCESS);
    }
    if cli.author.is_some() || cli.description.is_some() || cli.year.is_some() {
        return Err("--author, --description and --year require --render or --snapshot".into());
    }
    let owner = cli.owner.clone().or_else(|| {
        std::env::var("MAKEGHREPO_OWNER")
            .ok()
            .filter(|s| !s.is_empty())
    });
    if cli.random_name {
        if !cli.available && cli.owner.is_some() {
            return Err("--owner with --random-name requires --available".into());
        }
        name_command::run(cli.available, owner.as_deref())?;
        return Ok(ExitCode::SUCCESS);
    }
    if let Some(owner) = &owner {
        names::validate_owner(owner)?;
    }
    let base = base_directory()?;
    if let Some(name) = &name {
        // A resume uses its recorded languages. New projects must meet the
        // selected package-name constraints before any authenticated request.
        if !base.join(name).exists() {
            project_name(name, langs, &chosen)?;
        }
    }
    if cli.dry_run {
        dry_run(cli, &base, owner.as_deref(), name.as_deref(), chosen, langs)?;
        Ok(ExitCode::SUCCESS)
    } else {
        bootstrap::run(&cli, langs, name, chosen, &base, owner.as_deref())
    }
}

#[derive(Parser)]
#[command(
    name = "makeghrepo",
    about = "Work with branches and pull requests on GitHub."
)]
struct GithubCli {
    #[command(subcommand)]
    command: pull::Commands,
}

fn dispatch() -> Result<ExitCode, String> {
    completion::dispatch();
    let args: Vec<_> = std::env::args_os().collect();
    let word = |i: usize| args.get(i).and_then(|w| w.to_str());
    // An action verb is never a valid language. Keep 'pr', 'branch' and
    // 'github' available as ordinary positional names (e.g. 'pr rust').
    let help = |w: Option<&str>| matches!(w, Some("help" | "-h" | "--help"));
    let groups = GithubCli::command();
    let namespace = word(1) == Some("github")
        && (word(2).is_some_and(|g| groups.find_subcommand(g).is_some()) || help(word(2)));
    let direct = word(1)
        .and_then(|g| groups.find_subcommand(g))
        .is_some_and(|g| help(word(2)) || word(2).is_some_and(|s| g.find_subcommand(s).is_some()));
    if direct || namespace {
        let start = if namespace { 2 } else { 1 };
        let command = GithubCli::parse_from(args[..1].iter().chain(&args[start..])).command;
        pull::execute(&command)?;
        return Ok(ExitCode::SUCCESS);
    }
    let langs = registry::load();
    let matches = Cli::command()
        .after_help(format!("Examples:\n  makeghrepo --random-name\n  makeghrepo my-app rust --dry-run\n  makeghrepo my-app python --project number:7\n  makeghrepo branch --help\n  makeghrepo pr --help\n\nLanguages: {}.\n\nLive operations use GH_TOKEN, GITHUB_TOKEN or your gh login on github.com. Bootstrap uses Git. Set MAKEGHREPO_DIR to change the destination (default ~/code/GitHub).", registry::ids(&langs).join(", ")))
        .get_matches_from(args);
    let cli = Cli::from_arg_matches(&matches).unwrap_or_else(|e| e.exit());
    run(cli, &langs)
}

fn main() -> ExitCode {
    dispatch().unwrap_or_else(|err| {
        eprintln!("makeghrepo: {err}");
        ExitCode::FAILURE
    })
}
