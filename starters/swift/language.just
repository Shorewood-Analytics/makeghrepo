export APP_INSTALL_PREFIX := env("APP_INSTALL_PREFIX", home_directory() / ".local")

# Run the CLI, passing each argument unchanged.
run *args:
    @swift run --quiet --force-resolved-versions quiet-otter "$@"

test:
    swift test --force-resolved-versions

build:
    swift build --force-resolved-versions -c release

install: build
    mkdir -p "$APP_INSTALL_PREFIX/bin" "$APP_INSTALL_PREFIX/share/quiet-otter/web"
    install -m 644 web/index.html web/app.js web/style.css web/app.wasm "$APP_INSTALL_PREFIX/share/quiet-otter/web/"
    install -m 644 openapi.json "$APP_INSTALL_PREFIX/share/quiet-otter/"
    install -m 755 .build/release/quiet-otter "$APP_INSTALL_PREFIX/bin/quiet-otter"
    if [ -x .build/release/quiet-otter-menubar ]; then install -m 755 .build/release/quiet-otter-menubar "$APP_INSTALL_PREFIX/bin/quiet-otter-menubar"; fi

# Open the macOS menu bar utility.
[macos]
menubar:
    swift run --quiet --force-resolved-versions quiet-otter-menubar
