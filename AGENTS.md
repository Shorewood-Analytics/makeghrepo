# Working on makeghrepo

- Submit changes through pull requests. Never push directly or force-push to `main`.
- Keep commits and PR descriptions free of generated-by banners and AI co-author trailers. Do not rewrite existing history to remove them.
- Keep changes focused. Use the shared registry/templates.
- GitHub access is entirely outside this tool. Never implement or invoke login, token acquisition, token reads, credential discovery, refresh, rotation, scope changes, credential-helper setup, or configuration repair. Use only the host's already-provisioned operation interface and abort on failures; no fallback. Do not inspect the user's credentials even for testing. Use synthetic fixtures only.
- Run heavy compilation and generated-project checks in GitHub Actions, not on the Raspberry Pi development host. Regenerate golden snapshots; never hand-edit them.
- Read `docs/roadmap.md` before extending the platform. Preserve its numbered requirements and distinguish implemented, unmerged, unverified and future work.
- Stable Python lives in `src/makeghrepo` and the isolated experimental distribution in `beta`. Do not expose beta entrypoints from the stable distribution or replace an installed stable uv tool.
- Language/module descriptions live in `src/makeghrepo/langs/*.toml`; shared Copier/Jinja templates live in `src/makeghrepo/templates/project`. Golden snapshots pin rendered file names, bytes and executable bits. The beta execution planner is separate; that does not establish orchestration parity.
- The native builder uses `rust/src` and the prebuilt GPUI host in `desktop`. Keep the public launch path free of subprocesses and local project checks. Edit shared starter files in `starters/common` and language-specific code in `starters/<profile>`. Verify with `just native-test` and the hosted starter matrix. Keep the Python generator's `langs/rust.toml` and Rust templates.
- Every beta operation must pass the shared planner before effects. Read `docs/recovery.md`; report exact targets and uncertain effects without claiming that an error proves nothing was published.
- Use the existing PRs as integration inputs, with owned checkpoint branches and normal protected-branch review. Never grant owner bypass, enable real auto-merges, release or delete real daughters as part of development tests.
