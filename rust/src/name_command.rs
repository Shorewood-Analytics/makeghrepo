//! Standalone name generation and bootstrap's shared collision checks.

use crate::api::{Account, Client};
use crate::names;
use std::{fs, io::ErrorKind, path::Path};

fn local_name_taken(path: &Path) -> Result<bool, String> {
    match fs::symlink_metadata(path) {
        Ok(_) => Ok(true),
        Err(error) if error.kind() == ErrorKind::NotFound => Ok(false),
        Err(error) => Err(format!("inspect {}: {error}", path.display())),
    }
}

pub fn available_name(client: &Client, owner: &Account, base: &Path) -> Result<String, String> {
    names::unique_random_name(|candidate| {
        if local_name_taken(&base.join(candidate))? {
            return Ok(true);
        }
        Ok(client
            .find_repo(owner, &format!("{}/{candidate}", owner.login))?
            .is_some())
    })
}

pub fn run(available: bool, requested_owner: Option<&str>) -> Result<(), String> {
    let name = if available {
        if let Some(owner) = requested_owner {
            names::validate_owner(owner)?;
        }
        let base = crate::base_directory()?;
        let client = Client::from_env()?;
        let (_, owner) = client.account(requested_owner)?;
        available_name(&client, &owner, &base)?
    } else {
        names::unique_random_name(|_| Ok(false))?
    };
    println!("{name}");
    Ok(())
}

#[cfg(all(test, unix))]
mod tests {
    use super::*;
    use std::os::unix::fs::symlink;

    #[test]
    fn dangling_symlinks_count_as_occupied_names() {
        let dir = tempfile::tempdir().unwrap();
        let missing = dir.path().join("missing");
        let existing = dir.path().join("quiet-otter");
        symlink(&missing, &existing).unwrap();
        assert!(local_name_taken(&existing).unwrap());
        assert!(!local_name_taken(&missing).unwrap());
    }
}
