"""Bootstrap a new uv project from a template and publish it to GitHub.

Use it as a library through ``plan()``, ``render()`` and ``create()``; see
``makeghrepo.api`` for details.
"""

from makeghrepo.api import (
    GitHubError,
    InvalidInput,
    LocalCheckError,
    MakeghrepoError,
    MissingTool,
    Plan,
    Result,
    TargetConflict,
    create,
    plan,
    render,
)

__all__ = [
    "GitHubError",
    "InvalidInput",
    "LocalCheckError",
    "MakeghrepoError",
    "MissingTool",
    "Plan",
    "Result",
    "TargetConflict",
    "create",
    "main",
    "plan",
    "render",
]


def main() -> None:
    from makeghrepo.cli import app

    app()
