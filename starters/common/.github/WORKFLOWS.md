# Project automation

The first personalized commit uses `[skip ci]`. Later pull requests, merge groups
and pushes to `main` run `just test` and `just build` under mise. Require the
`ci` check in branch protection. CodeQL runs independently where enabled.

On a green `main` push, CI tags the tested commit and publishes GitHub release
notes. The first tag is `v0.1.0`. Each new commit increments the highest stable
patch. A failed publish can be retried from the same Actions run. Its tag stays
bound to that commit. Protect release tags from edits and deletion.

The oldest open pull request wins, including drafts and bot PRs. GitHub Actions
closes later PRs after they open and reconciles hourly to catch missed events.
Branches are retained. Reopen a closed PR once the older PR has merged or closed.
GitHub permits concurrent changes between the final status check and closure.
Check the workflow log for PR numbers and commit IDs after a race or API error.
