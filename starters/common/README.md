# quiet-otter

This __PROFILE__ app starts with a blank view. Run `mise install` then `mise exec -- just`
to list tasks. Use `just run status`, `just db-init`, `just test`, `just build`
and `just install`. The CLI is also an MCP server. Configure your MCP client with
the absolute installed executable and the single argument `mcp`.

For an Apple Shortcut, use **Run Shell Script** with the absolute executable path
printed by `just shortcut`. Adjust it for custom tool installation directories.
Use `just alias-tool qo` to install a shorter command alongside the executable.
See `man ./docs/quiet-otter.1`.
__LANGUAGE_GUIDE__

## Interfaces

The native status function supplies CLI JSON, the API and the MCP tool.
Add a `"view": {"text": "…"}` field to that result to display your first
content in both GPUI and the web app. The initial view is empty.

- `just gui` opens the shared GPUI desktop host from the launcher installation.
- `just serve` serves the precompiled WebAssembly view and `/api/status` at
  `.data/app.sock`. Use `curl --unix-socket .data/app.sock http://app/api/status`.
- Edit `web/app.js` for the first view. To change the Wasm entry point edit
  `web/app.wat`, install WABT and run `just wasm`.
- `just compose` starts the service with a persistent SQLite volume.
  `just tailscale` adds a private Tailscale Serve endpoint over the shared
  socket. Supply TS_AUTHKEY through the launch environment on first enrollment.
  Enable HTTPS in the tailnet. Use `APP_WEB_URL` with the resulting HTTPS origin
  for desktop account links. The Compose project publishes no TCP ports.

## Optional account sign-in

In Supabase Auth enable Apple, Google and GitHub. Configure each provider's
callback to your Supabase /auth/v1/callback URL and allow your HTTPS app origin
as the return URL. Set only the project URL and publishable key in web/app.js
and rebuild the app. The Account panel uses PKCE and opens at /#account.
Sign-in establishes the browser session. The public status endpoint has no
user data. Verify session tokens server-side before adding protected routes.

Open a single PR at a time, drafts included. See [.github/WORKFLOWS.md](.github/WORKFLOWS.md).
