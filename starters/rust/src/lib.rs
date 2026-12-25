//! Add application actions here. The CLI, HTTP and MCP adapters share this library.

use std::error::Error;
use std::fs;
use std::os::unix::fs::DirBuilderExt;
use std::path::{Path, PathBuf};

use rusqlite::{Connection, TransactionBehavior};
use serde_json::{Value, json};

pub const NAME: &str = "quiet-otter";
pub type AppResult<T> = Result<T, Box<dyn Error + Send + Sync>>;

pub fn status() -> Value {
    json!({"name": NAME, "ready": true})
}

pub fn initialize_database(directory: &Path) -> AppResult<PathBuf> {
    fs::DirBuilder::new()
        .recursive(true)
        .mode(0o700)
        .create(directory)?;
    let path = directory.join("app.db");
    let mut db = Connection::open(&path)?;
    migrate(&mut db)?;
    Ok(path)
}

fn migrate(db: &mut Connection) -> AppResult<()> {
    let tx = db.transaction_with_behavior(TransactionBehavior::Immediate)?;
    let version: i64 = tx.pragma_query_value(None, "user_version", |row| row.get(0))?;
    match version {
        0 => {
            // Add schema migrations here, before advancing the version.
            tx.pragma_update(None, "user_version", 1)?;
        }
        1 => {}
        _ => return Err("this database needs a newer version of the app".into()),
    }
    tx.commit()?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn status_reports_the_application_name() {
        assert_eq!(status(), json!({"name": "quiet-otter", "ready": true}));
    }

    #[test]
    fn migrations_are_repeatable_and_refuse_newer_databases() -> AppResult<()> {
        let mut db = Connection::open_in_memory()?;
        migrate(&mut db)?;
        migrate(&mut db)?;
        let version: i64 = db.pragma_query_value(None, "user_version", |row| row.get(0))?;
        assert_eq!(version, 1);
        db.pragma_update(None, "user_version", 2)?;
        assert!(migrate(&mut db).is_err());
        Ok(())
    }
}
