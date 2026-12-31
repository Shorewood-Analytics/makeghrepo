use axum::{
    Json, Router,
    extract::DefaultBodyLimit,
    http::{StatusCode, header},
    response::Html,
    routing::{get, post},
};
use std::{env, fs, io, os::unix::fs::PermissionsExt, path::PathBuf};
use tokio::net::UnixListener;
use workflow_core::{Input, Output, RESOURCE, run};

async fn measure(Json(input): Json<Input>) -> Result<Json<Output>, StatusCode> {
    tokio::task::spawn_blocking(move || run(&input))
        .await
        .map_err(|_| StatusCode::INTERNAL_SERVER_ERROR)?
        .map(Json)
        .map_err(|_| StatusCode::UNPROCESSABLE_ENTITY)
}

#[tokio::main]
pub async fn serve() -> io::Result<()> {
    let path = PathBuf::from(env::var_os("WORKFLOW_SOCKET").ok_or(io::ErrorKind::InvalidInput)?);
    let parent = path.parent().ok_or(io::ErrorKind::InvalidInput)?;
    let meta = fs::symlink_metadata(parent)?;
    if !path.is_absolute() || !meta.is_dir() || meta.permissions().mode() & 0o077 != 0 {
        return Err(io::ErrorKind::PermissionDenied.into());
    }
    // Never unlink an existing listener. A stale socket requires explicit inspection.
    let listener = UnixListener::bind(&path)?;
    fs::set_permissions(&path, fs::Permissions::from_mode(0o600))?;
    let router = Router::new()
        .route("/v1/measure", post(measure))
        .route(
            "/v1/resource",
            get(async || ([(header::CONTENT_TYPE, "application/json")], RESOURCE)),
        )
        .route("/", get(async || Html(include_str!("../web/index.html"))))
        .route(
            "/app.js",
            get(async || {
                (
                    [(header::CONTENT_TYPE, "text/javascript")],
                    include_str!("../web/app.js"),
                )
            }),
        )
        .route(
            "/runtime-v0.1.0.js",
            get(async || {
                (
                    [(header::CONTENT_TYPE, "text/javascript")],
                    include_str!("../web/runtime-v0.1.0.js"),
                )
            }),
        )
        .route(
            "/style.css",
            get(async || {
                (
                    [(header::CONTENT_TYPE, "text/css")],
                    include_str!("../web/style.css"),
                )
            }),
        )
        .layer(DefaultBodyLimit::max(16384));
    let result = axum::serve(listener, router)
        .with_graceful_shutdown(async {
            let mut term =
                tokio::signal::unix::signal(tokio::signal::unix::SignalKind::terminate())
                    .expect("SIGTERM handler");
            tokio::select! { _ = term.recv() => {}, _ = tokio::signal::ctrl_c() => {} }
        })
        .await;
    fs::remove_file(path)?;
    result
}
