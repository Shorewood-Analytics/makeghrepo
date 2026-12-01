"""Bootstrap a new uv project from a template and publish it to GitHub."""


from makeghrepo.api import InvalidInput, Plan, plan, render

__all__ = ["InvalidInput", "Plan", "main", "plan", "render"]


def main() -> None:
    from makeghrepo.cli import app

    app()
