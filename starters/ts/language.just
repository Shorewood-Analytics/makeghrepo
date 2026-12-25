# Node 24 runs the TypeScript sources directly.
run *args:
    node src/main.ts "$@"

_dependencies:
    npm ci --ignore-scripts --no-fund --no-audit

test: _dependencies
    npm run check
    npm test

build: _dependencies
    npm run build

install: build
    npm install --global --prefix "${npm_config_prefix:-$HOME/.local}" --ignore-scripts "./$(npm pack --silent --ignore-scripts)"
