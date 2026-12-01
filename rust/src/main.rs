//! Native GitHub repository bootstrapper. Offline commands never construct a client.
mod api;
mod bootstrap;
mod github;
mod gitops;
mod names;
mod projects;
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
    override_usage = "makeghrepo [OPTIONS] [NAME] [LANGUAGE]...",
    about = "Create a configured GitHub repository. Repeat the command to resume.")]
struct Cli {
    #[arg(value_name = "[NAME] [LANGUAGE]...")]
    words: Vec<String>,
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

fn dry_run(cli: &Cli, base: &Path, owner: Option<&str>, name: Option<&str>, chosen: &[String]) {
    let dest = base.join(name.unwrap_or("<random name>"));
    println!("Dry run only. No files written, commands run, or network requests made.");
    println!("Project: {}", name.unwrap_or("random, chosen at creation"));
    println!("Destination: {}", dest.display());
    println!(
        "Destination already exists: {}",
        if name.is_some() && dest.exists() {
            "yes"
        } else {
            "no"
        }
    );
    println!("Owner requested: {}", owner.unwrap_or("authenticated user"));
    println!(
        "Visibility requested: {}",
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
        "Plan: resolve the GitHub owner, repository and Project; render or resume; run local checks and commit; create the repository, confirm publication protection, push initial main and configure settings."
    );
    println!(
        "Unverified: GitHub identity, permissions and remote state, local tool availability and resume metadata."
    );
}

fn run(cli: Cli, langs: &[Lang]) -> Result<ExitCode, String> {
    let (name, chosen) = parse_words(langs, &cli.words)?;
    if cli.lib && !chosen.iter().any(|s| s == "python") {
        return Err("--lib requires python in the language list".into());
    }
    if let Some(owner) = &cli.owner {
        names::validate_owner(owner)?;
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
        dry_run(&cli, &base, owner.as_deref(), name.as_deref(), &chosen);
        Ok(ExitCode::SUCCESS)
    } else {
        bootstrap::run(&cli, langs, name, chosen, &base, owner.as_deref())
    }
}

fn main() -> ExitCode {
    let langs = registry::load();
    let matches = Cli::command()
        .after_help(format!("Languages: {}.\n\nLive creation uses Git and GH_TOKEN or GITHUB_TOKEN. Set MAKEGHREPO_DIR to change the destination (default ~/code/GitHub).", registry::ids(&langs).join(", ")))
        .get_matches();
    let cli = Cli::from_arg_matches(&matches).unwrap_or_else(|e| e.exit());
    run(cli, &langs).unwrap_or_else(|err| {
        eprintln!("makeghrepo: {err}");
        ExitCode::FAILURE
    })
}
