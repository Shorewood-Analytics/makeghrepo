//! Offline shell completion using the same command definitions and language registry as bootstrap.
use std::env;
use std::ffi::OsString;
use std::fs::{self, OpenOptions};
use std::io::{self, Read, Write};
use std::path::{Path, PathBuf};

use clap::builder::PossibleValuesParser;
use clap::{Args, CommandFactory, ValueEnum};
use clap_complete::CompleteEnv;
use clap_complete::env::{Bash, EnvCompleter, Fish, Powershell, Shells, Zsh};

use crate::{Cli, GithubCli, registry};

const VAR: &str = "MAKEGHREPO_COMPLETE";

// Pass in-progress PowerShell words as literal arguments. Evaluating the line to
// reconstruct argv would run expressions before the user presses Enter.
struct PowerShellCompletion;
impl EnvCompleter for PowerShellCompletion {
    fn name(&self) -> &'static str {
        Powershell.name()
    }
    fn is(&self, name: &str) -> bool {
        Powershell.is(name)
    }

    fn write_registration(
        &self,
        _: &str,
        _: &str,
        _: &str,
        _: &str,
        out: &mut dyn Write,
    ) -> io::Result<()> {
        out.write_all(br#"Register-ArgumentCompleter -Native -CommandName makeghrepo -ScriptBlock {
    param($wordToComplete, $commandAst, $cursorPosition)
    $words = @('makeghrepo')
    foreach ($element in ($commandAst.CommandElements | Select-Object -Skip 1)) {
        if ($element.Extent.EndOffset -gt $cursorPosition -or
            ($element.Extent.EndOffset -eq $cursorPosition -and $wordToComplete)) { break }
        if ($element -is [System.Management.Automation.Language.StringConstantExpressionAst]) {
            $words += $element.Value
        } else {
            $words += $element.Extent.Text
        }
    }
    $words += ':' + $wordToComplete
    $previous = $env:MAKEGHREPO_COMPLETE
    try {
        $env:MAKEGHREPO_COMPLETE = 'powershell'
        $candidates = & makeghrepo -- @words
    } finally {
        $env:MAKEGHREPO_COMPLETE = $previous
    }
    foreach ($candidate in $candidates) {
        $value, $help = $candidate -split "`t", 2
        if (!$help) { $help = $value }
        [System.Management.Automation.CompletionResult]::new($value, $value, 'ParameterValue', $help)
    }
}
"#)
    }

    fn write_complete(
        &self,
        cmd: &mut clap::Command,
        mut args: Vec<OsString>,
        cwd: Option<&Path>,
        out: &mut dyn Write,
    ) -> io::Result<()> {
        // The legacy PowerShell native argument marshaller drops empty strings.
        // Remove the prefix our registration added to the cursor word.
        let word = args
            .last_mut()
            .ok_or_else(|| io::Error::other("missing completion word"))?;
        *word = word
            .to_str()
            .and_then(|s| s.strip_prefix(':'))
            .ok_or_else(|| io::Error::other("invalid completion word"))?
            .into();
        Powershell.write_complete(cmd, args, cwd, out)
    }
}

fn shells() -> Shells<'static> {
    Shells(&[&Bash, &Fish, &Zsh, &PowerShellCompletion])
}

fn command() -> clap::Command {
    let words = registry::load()
        .into_iter()
        .flat_map(|lang| std::iter::once(lang.id).chain(lang.aliases));
    let github = GithubCli::command().name("github");
    // Only the completion model restricts 'words' to known suggestions. The real
    // parser accepts arbitrary repository names in the first position.
    Cli::command()
        .mut_arg("words", |arg| {
            arg.value_parser(PossibleValuesParser::new(words))
        })
        .disable_help_subcommand(true)
        .subcommands(github.get_subcommands().cloned())
        .subcommand(github)
}

/// Called before bootstrap argument parsing so TAB cannot start a live operation.
pub fn dispatch() {
    CompleteEnv::with_factory(command)
        .var(VAR)
        .shells(shells())
        .complete();
}

#[derive(ValueEnum, Debug, Clone, Copy, PartialEq, Eq)]
enum Shell {
    Auto,
    Bash,
    Zsh,
    Fish,
    #[value(name = "powershell", alias = "pwsh")]
    Powershell,
}

impl Shell {
    fn resolve(self) -> Result<Self, String> {
        if self != Self::Auto {
            return Ok(self);
        }
        let shell = env::var_os("SHELL").unwrap_or_default();
        Path::new(&shell)
            .file_stem()
            .and_then(|s| s.to_str())
            .and_then(|s| Self::from_str(s, true).ok())
            .filter(|s| *s != Self::Auto)
            .ok_or_else(|| {
                "specify a completion shell (bash, zsh, fish, or pwsh) or set SHELL".into()
            })
    }

    fn script(self) -> Result<Vec<u8>, String> {
        let mut buf = Vec::new();
        let value = self.to_possible_value().expect("shell");
        let shells = shells();
        let shell = shells
            .completer(value.get_name())
            .ok_or("unsupported completion shell")?;
        shell
            .write_registration(VAR, "makeghrepo", "makeghrepo", "makeghrepo", &mut buf)
            .map_err(|e| e.to_string())?;
        Ok(buf)
    }
}

#[derive(Args, Debug)]
pub struct Options {
    /// Print shell completion code. Defaults to the shell named by SHELL.
    #[arg(long, exclusive = true, value_enum, value_name = "SHELL", num_args = 0..=1, default_missing_value = "auto")]
    show_completion: Option<Shell>,
    /// Install user shell completion. Omit SHELL for automatic detection.
    #[arg(long, exclusive = true, value_enum, value_name = "SHELL", num_args = 0..=1, default_missing_value = "auto")]
    install_completion: Option<Shell>,
}

fn config_dir(home: &Path) -> PathBuf {
    env::var_os("XDG_CONFIG_HOME")
        .map(PathBuf::from)
        .filter(|path| path.is_absolute())
        .unwrap_or_else(|| home.join(".config"))
}

// Preserve the rest of a shell profile byte-for-byte, including non-UTF-8 comments.
// Lock around both the existence check and append so concurrent installs are idempotent.
fn activate(profile: &Path, line: &str) -> io::Result<()> {
    fs::create_dir_all(profile.parent().unwrap())?;
    let mut file = OpenOptions::new()
        .create(true)
        .read(true)
        .append(true)
        .open(profile)?;
    file.lock()?;
    let mut current = Vec::new();
    file.read_to_end(&mut current)?;
    if current
        .split(|&byte| byte == b'\n')
        .any(|s| s.strip_suffix(b"\r").unwrap_or(s) == line.as_bytes())
    {
        return Ok(());
    }
    if !current.is_empty() && !current.ends_with(b"\n") {
        writeln!(file)?;
    }
    writeln!(file, "{line}")
}

fn install(shell: Shell, home: &Path) -> Result<PathBuf, String> {
    let config = config_dir(home);
    let (path, profile) = match shell {
        Shell::Bash => (
            home.join(".bash_completions/makeghrepo.sh"),
            Some((
                home.join(".bashrc"),
                r#"source "$HOME/.bash_completions/makeghrepo.sh""#,
            )),
        ),
        Shell::Zsh => (
            home.join(".zfunc/_makeghrepo"),
            Some((
                env::var_os("ZDOTDIR")
                    .filter(|v| !v.is_empty())
                    .map(PathBuf::from)
                    .unwrap_or_else(|| home.to_owned())
                    .join(".zshrc"),
                r#"(( $+functions[compdef] )) || { autoload -Uz compinit && compinit; }; source "$HOME/.zfunc/_makeghrepo""#,
            )),
        ),
        Shell::Fish => (config.join("fish/completions/makeghrepo.fish"), None),
        Shell::Powershell => (
            config.join("powershell/makeghrepo-completion.ps1"),
            Some((
                config.join("powershell/Microsoft.PowerShell_profile.ps1"),
                ". (Join-Path $PSScriptRoot 'makeghrepo-completion.ps1')",
            )),
        ),
        Shell::Auto => return Err("specify a shell to install".into()),
    };
    // Generate the registration afresh on shell startup so upgrades to the
    // completion protocol do not leave stale registrations in user profiles.
    let loader = match shell {
        Shell::Bash => "source <(makeghrepo --show-completion bash)\n",
        Shell::Zsh => "source <(makeghrepo --show-completion zsh)\n",
        Shell::Fish => "makeghrepo --show-completion fish | source\n",
        Shell::Powershell => {
            "makeghrepo --show-completion powershell | Out-String | Invoke-Expression\n"
        }
        Shell::Auto => unreachable!(),
    };
    let write = || -> io::Result<()> {
        let parent = path.parent().unwrap();
        fs::create_dir_all(parent)?;
        let mut tmp = tempfile::NamedTempFile::new_in(parent)?;
        tmp.write_all(loader.as_bytes())?;
        match tmp.persist_noclobber(&path) {
            Ok(_) => Ok(()),
            Err(err) if err.error.kind() == io::ErrorKind::AlreadyExists => {
                if fs::symlink_metadata(&path)?.is_file() && fs::read(&path)? == loader.as_bytes() {
                    Ok(())
                } else {
                    Err(io::Error::new(
                        io::ErrorKind::AlreadyExists,
                        "a different completion file already exists. Review it before replacing it",
                    ))
                }
            }
            Err(err) => Err(err.error),
        }
    };
    write().map_err(|e| format!("writing {}: {e}", path.display()))?;
    if let Some((profile, line)) = profile {
        activate(&profile, line).map_err(|e| {
            format!(
                "activating {} in {}: {e}",
                path.display(),
                profile.display()
            )
        })?;
    }
    Ok(path)
}

impl Options {
    pub fn run(&self) -> Result<bool, String> {
        let Some(shell) = self.show_completion.or(self.install_completion) else {
            return Ok(false);
        };
        let shell = shell.resolve()?;
        if self.show_completion.is_some() {
            let script = shell.script()?;
            io::stdout()
                .lock()
                .write_all(&script)
                .map_err(|e| e.to_string())?;
        } else {
            let home = env::var_os("HOME")
                .filter(|v| !v.is_empty())
                .ok_or("set HOME to install shell completion")?;
            let path = install(shell, Path::new(&home))?;
            println!(
                "Installed {}. Open a new shell to use completion.",
                path.display()
            );
        }
        Ok(true)
    }
}
