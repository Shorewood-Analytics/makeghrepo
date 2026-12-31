"""One versioned collection with data-only descriptors. Never evaluate a catalog command."""

from __future__ import annotations

import json
import re

from makeghrepo import names

from . import api, contract
from .api import number, require, sha

DEFAULT = "Shorewood-Analytics/makeghrepo"
GENERATOR_ID = 1386536822
BRANCH = "catalog-v1"


def validate_slug(slug: str) -> str:
    owner, _, name = slug.partition("/")
    names.validate_owner(owner)
    names.validate_name(name)
    return slug


def generator() -> str:
    info = api.request(f"repositories/{GENERATOR_ID}")
    require(
        number(info["id"]) == GENERATOR_ID
        and info["visibility"] == "public"
        and info["default_branch"] == "main"
        and info["permissions"].get("push"),
        "Need access to dispatch the public template workflow on makeghrepo/main",
    )
    return validate_slug(info["full_name"])


def _public_collection(slug: str) -> dict:
    info = api.request(f"repos/{validate_slug(slug)}")
    require(
        info["full_name"].lower() == slug.lower()
        and info["visibility"] == "public"
        and info["default_branch"] == "main"
        and (slug.lower() != DEFAULT.lower() or info["id"] == GENERATOR_ID),
        "Expected the named public collection with default branch main",
    )
    return info


def collection(slug: str) -> dict:
    info = _public_collection(slug)
    require(info["permissions"].get("push"), "Need workflow dispatch permission on the collection")
    workflow = api.request(f"repos/{slug}/actions/workflows/catalog.yml")
    require(workflow["state"] == "active", "The collection workflow is disabled")
    return info


def read(slug: str) -> dict:
    _public_collection(slug)
    catalog = api.content(slug, "catalog.json", BRANCH)
    require(
        set(catalog) == {"schema_version", "resources"}
        and catalog["schema_version"] == 1
        and isinstance(catalog["resources"], dict),
        "Unsupported collection schema",
    )
    for key, entry in catalog["resources"].items():
        require(key == str(number(entry["repository_id"])), "Inconsistent resource identity")
        validate_slug(entry["repository"])
        sha(entry["revision"])
        sha(entry["split"])
        require(entry["path"] == f"libraries/{key}", "Unexpected library prefix")
        contract.validate(entry, int(key), entry["repository"].split("/")[1], indexed=True)
    return catalog


def register(slug, source, revision, state, log):
    require(source["private"] is False, "Private libraries cannot enter a public catalog")
    repo_id = number(source["id"])
    head = state.get("catalog_head") or sha(
        api.request(f"repos/{slug}/git/ref/heads/main")["object"]["sha"]
    )
    state.save(catalog_head=head)
    api.dispatch(
        slug,
        "catalog.yml",
        head,
        {
            "repository_id": str(repo_id),
            "revision": sha(revision),
            "request": state["nonce"],
        },
        log,
        previous=state.get("catalog_run"),
        remember=lambda rid: state.save(catalog_run=rid),
    )
    entry = read(slug)["resources"].get(str(repo_id))
    require(
        entry and entry["revision"] == revision and entry["repository"] == source["full_name"],
        "Could not verify the registered resource at the requested revision",
    )
    log(f"Catalog  https://github.com/{slug}/blob/{BRANCH}/catalog.json")


def complete(data: dict, prefix: str) -> list[str]:
    return sorted(
        key
        for entry in data["resources"].values()
        for item in entry["capabilities"]
        if (key := f"{entry['repository']}:{item['name']}").startswith(prefix)
    )


def binding(data: dict, slug: str) -> dict:
    """Join a public catalog ID to private evidence only for an authenticated caller."""
    evidence = "Could not verify the private mapping. Check companion access and IDs."
    source = api.request(f"repos/{validate_slug(slug)}")
    source_id = number(source["id"])
    entry = data["resources"].get(str(source_id))
    require(
        entry and entry["repository"] == source["full_name"] == slug and not source["private"],
        evidence,
    )
    companion = f"{slug}-private"
    private = api.request(f"repos/{companion}")
    require(
        private["private"] is True
        and private["full_name"] == companion
        and private["owner"]["id"] == source["owner"]["id"]
        and not private["fork"]
        and api.request(f"repos/{companion}/actions/permissions")["enabled"] is False,
        evidence,
    )
    commit = sha(api.request(f"repos/{companion}/git/ref/heads/main")["object"]["sha"])
    mapping = api.content(companion, ".makeghrepo/binding.json", commit)
    require(
        mapping
        == {"schema_version": 1, "repository_id": number(private["id"]), "source_id": source_id},
        evidence,
    )
    return {**mapping, "repository": companion, "revision": commit}


def invoke(data: dict, selection: str, payload: dict, log) -> dict:
    """Invoke only the fixed public dispatch protocol, never an arbitrary endpoint or command."""
    require(selection in complete(data, selection), "Unknown catalog capability")
    slug, operation = selection.split(":")
    entries = [row for row in data["resources"].values() if row["repository"] == slug]
    require(len(entries) == 1, "Ambiguous resource name")
    entry = entries[0]
    info = api.request(f"repos/{validate_slug(slug)}")
    require(
        info["id"] == entry["repository_id"]
        and info["private"] is False
        and info["full_name"] == slug,
        "Repository identity or visibility changed",
    )
    revision = sha(entry["revision"])
    require(
        api.request(f"repos/{slug}/git/ref/heads/main")["object"]["sha"] == revision,
        "The library changed. Refresh the catalog after verified checks.",
    )
    require(re.fullmatch("[a-z][a-z0-9_]{0,39}", operation), "Invalid capability name")
    capability = next(c for c in entry["capabilities"] if c["name"] == operation)
    contract.check_object(payload, capability["inputSchema"])
    encoded = json.dumps(payload, ensure_ascii=False)
    require(
        len(encoded.encode()) <= 8192 and not contract.SENSITIVE.search(encoded),
        "Only small, non-sensitive public JSON objects can be dispatched",
    )
    run = api.dispatch(
        slug,
        "invoke.yml",
        revision,
        {
            "operation": operation,
            "payload": encoded,
            "revision": revision,
        },
        log,
    )
    result = api.artifact(slug, run, "result", "result.json")
    contract.check_object(result, capability["outputSchema"])
    require(not contract.SENSITIVE.search(json.dumps(result)), "Sensitive response blocked")
    return result


def refresh(slug: str, source: str, log):
    from .state import receipt

    collection(slug)
    info = api.request(f"repos/{validate_slug(source)}")
    require(
        info["private"] is False and info["full_name"].lower() == source.lower(),
        "Refresh requires a verified public source",
    )
    revision = sha(api.request(f"repos/{source}/git/ref/heads/main")["object"]["sha"])
    with receipt(
        f"refresh+{slug}+{info['id']}+{revision}", {"collection": slug, "source": source}
    ) as state:
        register(slug, info, revision, state, log)
