# quiet-otter

Use the existing __PROFILE__ entry point. Start with one operation and a test.
Keep domain logic separate from the CLI, HTTP and MCP adapters. Keep stdout
reserved for the protocol when running MCP. Update openapi.json with API changes.
Use just test and just build before opening a PR. Keep local databases, signing
credentials and provider secrets outside Git. Make SQLite migrations incremental
and preserve user records. One branch and one open PR (including drafts) at a time.
