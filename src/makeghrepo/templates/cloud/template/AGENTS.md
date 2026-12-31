# Working agreement

Work on an isolated `agent/` branch. Preserve human changes and keep the library,
schema, version and adapters consistent. Use a dedicated identity listed by numeric
ID in the reviewed policy. Never impersonate the president, request a bypass, push
to main, force-push or register a runner. Never use private GitHub Actions.

Do not open a draft. Open only a review-ready PR, watch the required checks on the
exact head and run `just finish NUMBER` where authorized. Verify the merge before
finishing. If checks, mixed authorship, a queue, a missing permission or a required
review blocks it, report the URL and concrete blocker. Do not close, overwrite or
merge someone else's work. In private repositories require explicit human review
and externally verified evidence, with no claim of GitHub enforcement.

The text limits in `.makeghrepo/policy.json` include links, refs and metadata.
Never commit raw input, secrets, customer data, runtime state or private settings.
Use opt-in hooks and only explicitly staged checkpoints on your own agent branch.
