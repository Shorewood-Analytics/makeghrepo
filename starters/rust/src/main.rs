mod http;
mod mcp;

use std::env;
use std::path::PathBuf;

use application::{AppResult, NAME, initialize_database, status};
use serde_json::json;

fn data_dir() -> PathBuf {
    if let Some(directory) = env::var_os("APP_DATA") {
        return directory.into();
    }
    let base = env::var_os("XDG_DATA_HOME")
        .map(PathBuf::from)
        .or_else(|| env::home_dir().map(|home| home.join(".local/share")))
        .unwrap_or_else(|| PathBuf::from(".data"));
    base.join(NAME)
}

fn main() -> AppResult<()> {
    let usage = format!("Usage: {NAME} [status | db-init | mcp | serve]");
    let mut args = env::args().skip(1);
    let command = args.next();
    if args.next().is_some() {
        return Err(usage.into());
    }
    match command.as_deref().unwrap_or("status") {
        "status" => println!("{}", status()),
        "db-init" => {
            let path = initialize_database(&data_dir())?;
            println!("{}", json!({"database": path}));
        }
        "mcp" => mcp::run()?,
        "serve" => {
            let path = env::var_os("APP_SOCKET")
                .map(PathBuf::from)
                .unwrap_or_else(|| data_dir().join("app.sock"));
            http::serve(&path)?;
        }
        "-h" | "--help" => println!("{usage}"),
        _ => return Err(usage.into()),
    }
    Ok(())
}
