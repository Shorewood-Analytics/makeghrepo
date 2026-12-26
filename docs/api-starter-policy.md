# Agent gate and shared operations

GitHub creates the starter. The host triggers it using existing GitHub access; no credential inspection, local scaffolding or build.

## Agent gate

Proposed new public organization repositories only; not applied. Replace the non-runnable `HUMAN_USER_ID` marker with the verified numeric ID. Never use an organization/admin/agent-wide bypass. Before applying, verify inherited rules, squash support, independent agent identity and check context/source. POST each object to `/repos/{owner}/{repo}/rulesets`:

```json
{ "name": "main-history", "target": "branch", "enforcement": "active", "bypass_actors": [], "conditions": { "ref_name": { "include": [ "~DEFAULT_BRANCH" ], "exclude": [] } }, "rules": [ { "type": "deletion" }, { "type": "non_fast_forward" } ] }
```

```json
{ "name": "agent-gate", "target": "branch", "enforcement": "active", "bypass_actors": [ { "actor_id": "HUMAN_USER_ID", "actor_type": "User", "bypass_mode": "always" } ], "conditions": { "ref_name": { "include": [ "~DEFAULT_BRANCH" ], "exclude": [] } }, "rules": [ { "type": "pull_request", "parameters": { "allowed_merge_methods": [ "squash" ], "dismiss_stale_reviews_on_push": true, "require_code_owner_review": false, "require_last_push_approval": false, "required_approving_review_count": 0, "required_review_thread_resolution": false } }, { "type": "required_status_checks", "parameters": { "required_status_checks": [ { "context": "ci", "integration_id": 15368 } ], "strict_required_status_checks_policy": false } }, { "type": "merge_queue", "parameters": { "check_response_timeout_minutes": 30, "grouping_strategy": "ALLGREEN", "max_entries_to_build": 1, "max_entries_to_merge": 1, "merge_method": "SQUASH", "min_entries_to_merge": 1, "min_entries_to_merge_wait_minutes": 5 } } ] }
```

CI: `pull_request` on main and `merge_group: checks_requested`; no push trigger. Human direct pushes to main neither wait nor launch CI. Human PRs can launch CI. Shared credentials defeat separation; inherited rules can still block human pushes.

The `ci` check must have a trusted source; a writable workflow alone is not trustworthy. Possible enhancement: file-scoped required reviewer team for workflow/policy alterations, or separately controlled checks. Do not activate before qualification. Verify separate human direct push, agent direct-push denial, failed queue check denial, successful queue merge, and no human push workflow. Release automation must not require CI on every main commit.

## One operation, all interfaces

A pre-agreed contract defines operation IDs, input/output types, descriptions and execution mode before the developer starts. A trusted generator/macro produces typed signatures, implementation slots, registry, argument checks and adapter bindings. The developer/agent fills only the body of the assigned slot, never its signature, registration or endpoint. For a recipe-backed slot, the generated library dispatcher loads the trusted Justfile at invocation.

Next code generation step (not yet implemented):

| Interface | Generated from registry |
|---|---|
| CLI | `app ping`, help and validated arguments |
| REST | `POST /operations/ping`, validated body |
| GUI | Ping button and argument controls |
| MCP | `ping` tool, input schema, shared dispatch |

The approved contract drives all bindings at compile time. Generic transport registration consumes generated descriptors, not manually written endpoints. Editing a recipe body changes all calls without rebuilding; editing a compiled Rust body needs a rebuild. Adding/changing a contract requires regeneration/rebuild, outside an implementation-only assignment. Runtime registration requires a separately validated manifest, not an arbitrary recipe.

Contribute: fill the generated implementation body only. Contract and generated plumbing are controlled separately. The current macro/Justfile example demonstrates dispatch, not complete code generation. Preserve one implementation. Never pass unchecked caller data into a shell or use caller-selected Justfiles. A network adapter must authorize requests and bound time/output. Equivalent execution assumes the same trusted file revision and arguments.

## References

- [Rules REST API](https://docs.github.com/en/rest/repos/rules#create-a-repository-ruleset)
- [Merge queue](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/configuring-pull-request-merges/managing-a-merge-queue)
- [Ruleset options](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/available-rules-for-rulesets)
- [Rust macros](https://doc.rust-lang.org/rust-by-example/macros.html)
- [Clap](https://docs.rs/clap/latest/clap/builder/struct.Command.html), [Axum](https://docs.rs/axum/latest/axum/routing/method_routing/fn.post.html), [MCP Rust SDK](https://docs.rs/rmcp/latest/rmcp/attr.tool_router.html)
