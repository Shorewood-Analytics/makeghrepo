use std::fs;
use std::process::{Command, Output};

fn run(cmd: &mut Command) -> Output {
    let out = cmd.output().unwrap();
    assert!(
        out.status.success(),
        "{}",
        String::from_utf8_lossy(&out.stderr)
    );
    out
}

fn binary() -> Command {
    let mut cmd = Command::new(env!("CARGO_BIN_EXE_makeghrepo"));
    cmd.env_clear().env("PATH", "");
    cmd
}

#[test]
fn completion_uses_the_command_and_language_definitions_offline() {
    for (words, expected) in [
        (vec!["my-app", "typ"], "typescript"),
        (vec!["my-app", "py"], "python"),
        (vec!["--pro"], "--project"),
        (vec!["pr", "op"], "open"),
        (vec!["github", "pr", "open", "--hea"], "--head"),
        (vec!["branch", "create", "--from-c"], "--from-commit"),
    ] {
        let output = run(binary()
            .env("MAKEGHREPO_COMPLETE", "bash")
            .env("_CLAP_COMPLETE_INDEX", words.len().to_string())
            .args(["--", "makeghrepo"])
            .args(words));
        let text = String::from_utf8(output.stdout).unwrap();
        assert!(
            text.lines().any(|s| s == expected),
            "missing {expected:?} in {text:?}"
        );
    }
}

#[test]
fn temporary_shell_homes_receive_idempotent_completions() {
    let home = tempfile::tempdir().unwrap();
    let cmd = || {
        let mut cmd = binary();
        cmd.env("HOME", home.path())
            .env("XDG_CONFIG_HOME", home.path().join("config"))
            .env("ZDOTDIR", home.path().join("zsh-home"));
        cmd
    };
    for (shell, script, rc) in [
        ("bash", ".bash_completions/makeghrepo.sh", Some(".bashrc")),
        ("zsh", ".zfunc/_makeghrepo", Some("zsh-home/.zshrc")),
        ("fish", "config/fish/completions/makeghrepo.fish", None),
        (
            "pwsh",
            "config/powershell/makeghrepo-completion.ps1",
            Some("config/powershell/Microsoft.PowerShell_profile.ps1"),
        ),
    ] {
        let shown = run(cmd()
            .env("SHELL", format!("/bin/{shell}"))
            .arg("--show-completion"))
        .stdout;
        let file = home.path().join(script);
        assert!(!file.exists());
        assert!(String::from_utf8_lossy(&shown).contains("MAKEGHREPO_COMPLETE"));
        if let Some(rc) = rc {
            let profile = home.path().join(rc);
            fs::create_dir_all(profile.parent().unwrap()).unwrap();
            fs::write(profile, "# existing shell setup").unwrap();
        }
        run(cmd().args(["--install-completion", shell]));
        assert!(
            fs::read_to_string(&file)
                .unwrap()
                .contains("--show-completion")
        );
        let previous = rc.map(|rc| fs::read_to_string(home.path().join(rc)).unwrap());
        run(cmd().args(["--install-completion", shell]));
        if let (Some(rc), Some(previous)) = (rc, previous) {
            assert!(previous.starts_with("# existing shell setup\n"));
            assert_eq!(fs::read_to_string(home.path().join(rc)).unwrap(), previous);
        }
    }
    assert_eq!(
        run(cmd().args(["--show-completion", "powershell"])).stdout,
        run(cmd().args(["--show-completion=pwsh"])).stdout
    );
    let output = cmd()
        .args(["--install-completion", "fish", "my-app"])
        .output()
        .unwrap();
    assert!(!output.status.success());
}

#[test]
fn install_preserves_a_custom_completion_file() {
    let home = tempfile::tempdir().unwrap();
    let dir = home.path().join(".bash_completions");
    fs::create_dir(&dir).unwrap();
    let path = dir.join("makeghrepo.sh");
    fs::write(&path, "my completion code").unwrap();
    let output = binary()
        .env("HOME", home.path())
        .args(["--install-completion", "bash"])
        .output()
        .unwrap();
    assert!(!output.status.success());
    assert_eq!(fs::read_to_string(path).unwrap(), "my completion code");
    assert!(!home.path().join(".bashrc").exists());
}

#[test]
fn powershell_completes_literal_arguments_and_empty_words() {
    let shown = run(binary().args(["--show-completion", "pwsh"])).stdout;
    let shown = String::from_utf8(shown).unwrap();
    assert!(shown.contains("& makeghrepo -- @words"));
    assert!(!shown.contains("Invoke-Expression"));
    for (args, expected) in [
        (vec!["my-app", ":"], "python"),
        (vec!["pr", "open", ":--hea"], "--head"),
    ] {
        let output = run(binary()
            .env("MAKEGHREPO_COMPLETE", "pwsh")
            .args(["--", "makeghrepo"])
            .args(args));
        let text = String::from_utf8(output.stdout).unwrap();
        assert!(
            text.lines()
                .any(|line| line.split('\t').next() == Some(expected)),
            "{text}"
        );
    }
}
