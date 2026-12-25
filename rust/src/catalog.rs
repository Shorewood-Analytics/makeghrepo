use anyhow::{Context, Result, ensure};
use base64::{Engine, engine::general_purpose::STANDARD};
use sha2::{Digest, Sha256};
use std::{
    collections::BTreeMap,
    fs,
    path::{Component, Path},
};

pub const FIXTURE: &str = "quiet-otter";
pub const BUNDLE: &str = ".makeghrepo-bundle.json";
pub type Files = BTreeMap<String, Vec<u8>>;

macro_rules! catalog {
    ($($id:literal),+) => {
        pub const PROFILES: &[&str] = &[$($id),+];
        pub fn bundle(profile: &str) -> Result<&'static [u8]> {
            match profile {
                $($id => Ok(include_bytes!(concat!(env!("OUT_DIR"), "/", $id, ".json"))),)+
                _ => anyhow::bail!("Unknown starter {profile}. Choose {}", PROFILES.join(", ")),
            }
        }
    };
}
catalog!("python", "swift", "ts", "rust", "c", "shell");

pub fn profile(word: &str) -> Option<&'static str> {
    match word {
        "py" => Some("python"),
        "rs" => Some("rust"),
        "sh" | "bash" | "posix" => Some("shell"),
        "typescript" | "web" => Some("ts"),
        _ => PROFILES.iter().copied().find(|id| *id == word),
    }
}

pub fn digest(bytes: &[u8]) -> String {
    format!("{:x}", Sha256::digest(bytes))
}

pub fn personalize(profile: &str, name: &str, data: &[u8]) -> Result<Files> {
    crate::names::validate_name(name).map_err(anyhow::Error::msg)?;
    let expected = bundle(profile)?;
    ensure!(
        data == expected,
        "Published starter differs from the build pin. Update the launcher before retrying."
    );
    let raw: BTreeMap<String, String> = serde_json::from_slice(data)?;
    let mut files = Files::new();
    for (key, value) in raw {
        let path = key.replace(FIXTURE, name);
        ensure!(
            Path::new(&path)
                .components()
                .all(|c| matches!(c, Component::Normal(s) if s != ".git")),
            "Unsafe starter path"
        );
        let bytes = if key == "web/app.wasm" {
            STANDARD.decode(value)?
        } else {
            value
                .replace(FIXTURE, name)
                .replace("QUIET-OTTER", &name.to_ascii_uppercase())
                .into_bytes()
        };
        ensure!(files.insert(path, bytes).is_none(), "File name collision");
    }
    let hashes: BTreeMap<_, _> = files
        .iter()
        .map(|(path, bytes)| (path, digest(bytes)))
        .collect();
    let provenance =
        serde_json::json!({"profile":profile,"name":name,"source":digest(data),"files":hashes});
    files.insert(
        ".makeghrepo.json".into(),
        serde_json::to_vec_pretty(&provenance)?,
    );
    Ok(files)
}

/// Build in a sibling directory and publish only the completed tree.
pub fn render(files: &Files, dest: &Path) -> Result<()> {
    ensure!(
        !dest.try_exists()?,
        "Destination already exists: {}",
        dest.display()
    );
    let parent = dest
        .parent()
        .filter(|p| !p.as_os_str().is_empty())
        .unwrap_or(Path::new("."));
    fs::create_dir_all(parent)?;
    let stage = tempfile::tempdir_in(parent)?;
    for (path, bytes) in files {
        ensure!(
            Path::new(path)
                .components()
                .all(|c| matches!(c,Component::Normal(s) if s != ".git")),
            "Unsafe file name"
        );
        let file = stage.path().join(path);
        fs::create_dir_all(file.parent().unwrap())?;
        fs::write(&file, bytes).with_context(|| file.display().to_string())?;
    }
    fs::rename(stage.path(), dest)?;
    Ok(())
}
