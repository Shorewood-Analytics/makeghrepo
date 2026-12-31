# Trusted infrastructure configuration

No Actions are permitted here. Keep this repository private and use a dedicated
administrator. Restrict writers, review changes and verify release digests manually.
Never commit an API key, App key, personal input or database. The binding maps
immutable repository IDs. The parent catalog indexes only the public source ID.
The companion ignores newly created files by default. Review both the ignore
rules and staged content before introducing another tracked file. A tracked
policy or reference file must never contain a secret value.

1. Use only an existing zero-cost tailnet and service. Leave the policy disabled
   when unsure. Configure HTTPS, a tagged Service host, service definition for
   tcp:443 and narrow access grants in the existing tailnet. Do not enable Funnel.
2. Pin the approved public release tag, exact revision, asset name and SHA-256 in
   policy.json. Set the existing service identity, OIDC audience and client ID.
   Restrict the trust policy to the public repository ID, main, reviewed workflow,
   environment and audience. Grant read-only service discovery. Disable debug logs.
3. A dedicated GitHub App must be installed on this companion alone with repository
   contents read and issues write. Use `sh ops/register.sh` interactively only
   after reviewing the protected public workflow and branch policy. Use the
   environment secret UI for multiline PEM data if preferred. No secrets belong
   in Actions variables. Revoke unused App keys.
4. Run the protected public orchestration workflow manually. The administrator
   who created the library must first review the exact workflow revision and
   approve access to the public environment. It reads only the
   mapping and allowlisted policy, checks the immutable public release and existing
   service, and can request deployment in a private issue. It cannot deploy a new
   host or approve service access. Verify the release again on the authorized host.
   Use a reviewed copy of the Compose installer with `WORKFLOW_SHA256` set to the
   approved image digest from `policy.json`. Use a private directory owned by UID 65532 and
   `WORKFLOW_SOCKET` ending in `service.sock`. Inspect `python3 ops/serve.py`
   before explicitly running with `--apply` as a host administrator. Unix socket
   Serve needs a patched Tailscale client and host privileges. Preserve existing
   mappings and use targeted service drain or removal during maintenance.

Store file references outside Git with owner-only permissions. Existing 1Password
users can supply an `op://` reference to their own secret injector. The baseline
never reads referenced secret values or requires a subscription. Keep sensitive
execution and schedules on existing approved infrastructure, outside public logs.
On a private-only library, skip public orchestration and registration.

For an API key use `python3 ops/reference.py --register file` and enter only the
absolute path to an existing mode-0400 or mode-0600 file outside this checkout.
Existing 1Password users may select `--register op` for a vault reference.
Review the change to `ops/references.json` before committing. Run
`python3 ops/reference.py` to check the configured reference without reading a
secret value. This validates the reference format only for 1Password. The public
control workflow cannot read this file.
