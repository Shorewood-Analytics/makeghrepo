export APP_INSTALL_PREFIX := env("APP_INSTALL_PREFIX", home_directory() / ".local")

# Run the CLI, passing each argument unchanged.
run *args:
    @cargo run --quiet --locked -- "$@"

test:
    cargo test --locked

build:
    cargo build --release --locked

install: build
    mkdir -p "$APP_INSTALL_PREFIX/bin"
    install -m 755 "${CARGO_TARGET_DIR:-target}/release/quiet-otter" "$APP_INSTALL_PREFIX/bin/quiet-otter"
