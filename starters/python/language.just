# Run the app with positional arguments.
run *args:
    uv run --locked quiet-otter "$@"

test:
    uv run --locked ruff check src tests
    uv run --locked python -m unittest discover -s tests

build:
    uv lock --check
    uv build

install:
    uv tool install .
