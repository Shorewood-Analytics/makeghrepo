//! Only aggregate results cross the persistence boundary.
use super::Output;
use rusqlite::{Connection, TransactionBehavior, params};
use std::{
    error::Error, fs::OpenOptions, os::unix::fs::OpenOptionsExt, path::Path, time::Duration,
};

type Result<T> = std::result::Result<T, Box<dyn Error>>;

pub fn open(path: &Path) -> Result<Connection> {
    let mut db = Connection::open(path)?;
    db.busy_timeout(Duration::from_secs(5))?;
    let tx = db.transaction_with_behavior(TransactionBehavior::Immediate)?;
    match tx.query_row("PRAGMA user_version", [], |row| row.get::<_, u32>(0))? {
        0 => tx.execute_batch(include_str!("../migrations/001_results.sql"))?,
        1 => (),
        _ => return Err("unknown schema version".into()),
    }
    tx.commit()?;
    Ok(db)
}

pub fn record(path: &Path, output: &Output) -> Result<()> {
    open(path)?.execute(
        "INSERT INTO results (characters, words) VALUES (?1, ?2)",
        params![output.characters as i64, output.words as i64],
    )?;
    Ok(())
}

pub fn snapshot(source: &Path, target: &Path) -> Result<()> {
    if !source.is_file() {
        return Err("missing database".into());
    }
    let db = open(source)?;
    OpenOptions::new()
        .write(true)
        .create_new(true)
        .mode(0o600)
        .open(target)?;
    db.execute("VACUUM INTO ?1", [target.to_str().ok_or("invalid path")?])?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn migrate_twice_reopen_and_copy() {
        let dir = std::env::temp_dir().join(format!("test-{}", std::process::id()));
        std::fs::create_dir(&dir).unwrap();
        let source = dir.join("data.db");
        let backup = dir.join("snapshot.db");
        record(
            &source,
            &Output {
                characters: 5,
                words: 1,
            },
        )
        .unwrap();
        snapshot(&source, &backup).unwrap();
        assert!(snapshot(&source, &backup).is_err());
        let copy = open(&backup).unwrap();
        let total: i64 = copy
            .query_row("SELECT sum(characters) FROM results", [], |row| row.get(0))
            .unwrap();
        assert_eq!(total, 5);
        drop(copy);
        std::fs::remove_dir_all(dir).unwrap();
    }
}
