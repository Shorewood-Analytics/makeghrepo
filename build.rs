//! Assemble the public catalog at compile time. No templating engine runs at launch.
use base64::{Engine, engine::general_purpose::STANDARD};
use std::{collections::BTreeMap, env, fs, path::Path};

fn collect(base: &Path, path: &Path, files: &mut BTreeMap<String, String>) {
    for entry in fs::read_dir(path).unwrap() {
        let entry = entry.unwrap();
        let path = entry.path();
        let name = entry.file_name();
        let name = name.to_str().unwrap();
        if matches!(
            name,
            ".data"
                | ".build"
                | ".swiftpm"
                | ".venv"
                | "dist"
                | "node_modules"
                | "target"
                | "__pycache__"
                | ".ruff_cache"
                | ".DS_Store"
        ) {
            continue;
        }
        assert!(
            !name.starts_with(".env") && !path.is_symlink(),
            "unexpected input {path:?}"
        );
        if path.is_dir() {
            collect(base, &path, files);
        } else {
            let key = path
                .strip_prefix(base)
                .unwrap()
                .to_str()
                .unwrap()
                .to_owned();
            let data = fs::read_to_string(&path).unwrap();
            assert!(files.insert(key, data).is_none(), "duplicate {path:?}");
        }
    }
}

fn main() {
    println!("cargo:rerun-if-changed=starters");
    let output = env::var_os("OUT_DIR").unwrap();
    let mut base = BTreeMap::new();
    let common = Path::new("starters/common");
    collect(common, common, &mut base);
    let wasm = wat::parse_str(&base["web/app.wat"]).unwrap();
    base.insert("web/app.wasm".into(), STANDARD.encode(wasm));
    for (profile, language, runner, guide) in [
        (
            "python",
            "python",
            "ubuntu-24.04",
            "Python uses uv for development, packaging and tool installation.",
        ),
        (
            "ts",
            "javascript-typescript",
            "ubuntu-24.04",
            "Use Node 24 or later for the TypeScript CLI.",
        ),
        (
            "swift",
            "swift",
            "macos-latest",
            "On macOS 13+ with Xcode 16.3+, run `just menubar` for the menu bar helper. Linux requires Swift 6.1+ and libsqlite3-dev.",
        ),
        (
            "rust",
            "rust",
            "ubuntu-24.04",
            "Use Cargo with the checked-in lockfile.",
        ),
        (
            "c",
            "c-cpp",
            "ubuntu-24.04",
            "Install a C compiler and SQLite development headers (3.38 or later).",
        ),
        (
            "shell",
            "c-cpp",
            "ubuntu-24.04",
            "Edit src/cli.sh for POSIX shell commands. The native helper needs a C compiler and SQLite development headers (3.38 or later).",
        ),
    ] {
        let mut files = base.clone();
        if profile == "shell" {
            let c = Path::new("starters/c");
            collect(c, c, &mut files);
        }
        let root = Path::new("starters").join(profile);
        collect(&root, &root, &mut files);
        for text in files.values_mut() {
            *text = text
                .replace("__PROFILE__", profile)
                .replace("__CODEQL_LANGUAGES__", &format!("actions, {language}"))
                .replace("__CI_RUNNER__", runner)
                .replace("__LANGUAGE_GUIDE__", guide);
        }
        let target = Path::new(&output).join(format!("{profile}.json"));
        fs::write(target, serde_json::to_vec(&files).unwrap()).unwrap();
    }
}
