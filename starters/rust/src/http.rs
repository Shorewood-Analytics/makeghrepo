use std::fs;
use std::os::unix::fs::{DirBuilderExt, PermissionsExt};
use std::path::Path;
use std::sync::atomic::{AtomicBool, Ordering};
use std::time::Duration;

use application::{AppResult, status};
use tiny_http::{Header, Method, Response, Server};

fn asset(path: &str) -> Option<(&'static str, &'static [u8])> {
    match path {
        "/" | "/app" | "/index.html" | "/web/index.html" => Some((
            "text/html; charset=utf-8",
            include_bytes!("../web/index.html"),
        )),
        "/app.js" | "/web/app.js" => Some((
            "text/javascript; charset=utf-8",
            include_bytes!("../web/app.js"),
        )),
        "/style.css" | "/web/style.css" => Some((
            "text/css; charset=utf-8",
            include_bytes!("../web/style.css"),
        )),
        "/app.wasm" | "/web/app.wasm" => {
            Some(("application/wasm", include_bytes!("../web/app.wasm")))
        }
        "/openapi.json" => Some(("application/json", include_bytes!("../openapi.json"))),
        _ => None,
    }
}

pub fn serve(path: &Path) -> AppResult<()> {
    if let Some(parent) = path.parent() {
        fs::DirBuilder::new()
            .recursive(true)
            .mode(0o700)
            .create(parent)?;
    }
    // Drop the listener on this thread so it removes its socket before main exits.
    static STOP: AtomicBool = AtomicBool::new(false);
    ctrlc::set_handler(|| STOP.store(true, Ordering::Relaxed))?;
    let server = Server::http_unix(path)?;
    fs::set_permissions(path, fs::Permissions::from_mode(0o600))?;

    while !STOP.load(Ordering::Relaxed) {
        let Some(request) = server.recv_timeout(Duration::from_millis(200))? else {
            continue;
        };
        let path = request.url().split('?').next().unwrap_or_default();
        let (code, mime, body) = if request.method() != &Method::Get {
            (405, "text/plain", b"Method Not Allowed".to_vec())
        } else if path == "/api/status" {
            (200, "application/json", serde_json::to_vec(&status())?)
        } else if let Some((mime, bytes)) = asset(path) {
            (200, mime, bytes.to_vec())
        } else {
            (404, "text/plain", b"Not Found".to_vec())
        };
        let response = Response::from_data(body)
            .with_status_code(code)
            .with_header(Header::from_bytes("Content-Type", mime).expect("static MIME type"));
        if let Err(error) = request.respond(response) {
            eprintln!("response failed: {error}");
        }
    }
    Ok(())
}
