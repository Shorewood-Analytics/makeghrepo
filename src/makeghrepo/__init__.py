"""Launch a reusable workflow library through the authenticated GitHub API."""


def main() -> None:
    from makeghrepo.cli import app

    app()
