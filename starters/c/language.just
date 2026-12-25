export APP_INSTALL_PREFIX := env("APP_INSTALL_PREFIX", home_directory() / ".local")

run *args: build
    ./dist/quiet-otter "$@"

test: build
    sh tests/smoke.sh

build:
    sh src/build.sh dist "$PWD"

install:
    mkdir -p "$APP_INSTALL_PREFIX/share/quiet-otter/web"
    install -m 644 web/index.html web/app.js web/style.css web/app.wasm "$APP_INSTALL_PREFIX/share/quiet-otter/web/"
    install -m 644 openapi.json "$APP_INSTALL_PREFIX/share/quiet-otter/"
    sh src/build.sh "$APP_INSTALL_PREFIX/bin" "$APP_INSTALL_PREFIX/share/quiet-otter"
