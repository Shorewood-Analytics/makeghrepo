use serde_json::{Value, json};
use std::{
    env,
    io::{self, BufRead, Read},
    path::PathBuf,
};
use workflow_core::{Input, RESOURCE, run, storage};

mod http;
mod mcp;

fn db_path() -> Result<PathBuf, &'static str> {
    env::var_os("WORKFLOW_DB")
        .map(PathBuf::from)
        .ok_or("set WORKFLOW_DB to a private database path")
}

fn bounded_line(reader: &mut impl BufRead) -> Result<Option<String>, &'static str> {
    let mut line = String::new();
    let bytes = reader
        .take(16385)
        .read_line(&mut line)
        .map_err(|_| "invalid UTF-8")?;
    if bytes > 16384 {
        return Err("request too large");
    }
    Ok((bytes > 0).then_some(line))
}

fn main() {
    if let Err(reason) = command() {
        eprintln!("{reason}");
        std::process::exit(1);
    }
}

fn command() -> Result<(), &'static str> {
    let args = env::args().skip(1).collect::<Vec<_>>();
    let action = args.first().map(String::as_str).unwrap_or("--help");
    if args.len() > 1 && !matches!(action, "backup" | "restore") {
        return Err("unexpected argument");
    }
    match action {
        "--help" | "-h" => println!(
            "measure (JSON stdin) | tui | mcp | serve | catalog | migrate | count | backup PATH | restore PATH | --version"
        ),
        "--version" => println!("{}", env!("CARGO_PKG_VERSION")),
        "catalog" => println!("{RESOURCE}"),
        "measure" => {
            let mut bytes = Vec::new();
            io::stdin()
                .take(16385)
                .read_to_end(&mut bytes)
                .map_err(|_| "input failed")?;
            if bytes.len() > 16384 {
                return Err("request too large");
            }
            let input: Input =
                serde_json::from_slice(&bytes).map_err(|_| "expected JSON with a text field")?;
            println!("{}", json!(run(&input)?));
        }
        "tui" => {
            let mut reader = io::stdin().lock();
            eprintln!("Measure · enter one line per request · :q to exit");
            while let Some(line) = bounded_line(&mut reader)? {
                let text = line.trim_end_matches(['\r', '\n']).to_owned();
                if text == ":q" {
                    break;
                }
                match run(&Input { text }) {
                    Ok(out) => println!("{} characters · {} words", out.characters, out.words),
                    Err(err) => eprintln!("{err}"),
                }
            }
        }
        "mcp" => mcp::serve()?,
        "serve" => http::serve().map_err(|_| "check WORKFLOW_SOCKET and its private directory")?,
        "migrate" | "count" => {
            let db = storage::open(&db_path()?).map_err(|_| "database migration failed")?;
            let count: i64 = db
                .query_row("SELECT count(*) FROM results", [], |r| r.get(0))
                .map_err(|_| "database query failed")?;
            println!("{count}");
        }
        "backup" | "restore" if args.len() == 2 => {
            let db = db_path()?;
            let other = PathBuf::from(&args[1]);
            let (source, target) = if action == "backup" {
                (db, other)
            } else {
                (other, db)
            };
            storage::snapshot(&source, &target)
                .map_err(|_| "copy failed; use a new destination")?;
        }
        _ => return Err("unknown operation or missing argument; use --help"),
    }
    Ok(())
}
