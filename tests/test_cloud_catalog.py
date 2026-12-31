"""Import inert Git data in isolated fixtures. No GitHub traffic or daughter code."""

import json
import os
from pathlib import Path

import pytest
from cloud_github import descriptor

from makeghrepo.cloud import api, catalog, contract, subtrees
from makeghrepo.cloud.subtrees import git, integrate


@pytest.fixture
def histories(tmp_path, monkeypatch):
    # Some development images install a second minimal Git without contrib commands.
    if Path("/usr/lib/git-core/git-subtree").is_file():
        monkeypatch.setenv("PATH", "/usr/bin:" + os.environ["PATH"])
    catalog_root, source, remote = (tmp_path / name for name in ("collection", "source", "remote"))
    for path in (catalog_root, source, remote):
        path.mkdir()
        git(path, "init", "-b", "main")
    (catalog_root / "catalog.json").write_text('{"schema_version": 1,"resources": {}}')
    git(catalog_root, "add", ".")
    git(catalog_root, "commit", "-m", "Initial collection")
    (remote / "library/src").mkdir(parents=True)
    (remote / "library/resource.json").write_text(json.dumps(descriptor(8, "sample")))
    (remote / "library/src/lib.rs").write_text("// Inert public library data")
    (remote / "outside").write_text("Excluded by subtree splitting")

    def update(label):
        git(remote, "add", ".")
        git(remote, "commit", "-m", label)
        sha = git(remote, "rev-parse", "HEAD")
        git(source, "fetch", "--no-tags", "--no-recurse-submodules", str(remote), sha)
        git(source, "update-ref", "HEAD", sha)
        # The public workflow never checks out the source tree.
        assert not (source / "library").exists()
        return sha

    return catalog_root, remote, source, update


def test_subtree_add_pull_and_exact_idempotent_refresh(histories):
    root, remote, source, update = histories
    slug = "org/sample"

    def read():
        return json.loads((root / "catalog.json").read_text())

    first = update("Initial")
    assert integrate(root, source, slug, 8, first)
    before = git(root, "rev-parse", "HEAD")
    assert not integrate(root, source, slug, 8, first)
    assert git(root, "rev-parse", "HEAD") == before
    assert catalog.complete(read(), "org/s") == ["org/sample:measure"]
    original = read()["resources"]["8"]
    assert original["revision"] == first and original["split"] != first
    assert "git-subtree-split: " + original["split"] in git(root, "log", "--format=%B")
    assert git(root, "ls-files").splitlines() == [
        "catalog.json",
        "libraries/8/resource.json",
        "libraries/8/src/lib.rs",
    ]
    (remote / "library/src/lib.rs").write_text("// A change to the shared library")
    revision = update("Revised source")
    assert integrate(root, source, slug, 8, revision)
    changed = read()["resources"]["8"]
    assert changed["split"] != original["split"]
    assert changed["revision"] == revision
    assert (root / "libraries/8/src/lib.rs").read_text() == "// A change to the shared library"
    (remote / "outside").write_text("Still excluded")
    unrelated = update("Outside the library")
    assert integrate(root, source, slug, 8, unrelated)
    assert read()["resources"]["8"]["split"] == changed["split"]
    with pytest.raises(api.Blocked):
        integrate(root, source, slug, 8, first)
    (root / "libraries/8/src/lib.rs").write_text("// human edit")
    git(root, "commit", "-am", "Keep this work")
    with pytest.raises(api.Blocked, match="Local subtree edits"):
        integrate(root, source, slug, 8, unrelated)
    assert (root / "libraries/8/src/lib.rs").read_text() == "// human edit"


def test_squash_pull_does_not_publish_sensitive_commit_subjects(histories):
    root, remote, source, update = histories
    first = update("Initial")
    assert integrate(root, source, "org/sample", 8, first)
    before = git(root, "rev-parse", "HEAD")
    (remote / "library/src/lib.rs").write_text("// Safe new content")
    revision = update("Unrelated reference op://private-vault")
    with pytest.raises(api.Blocked, match="Sensitive commit metadata"):
        integrate(root, source, "org/sample", 8, revision)
    assert git(root, "rev-parse", "HEAD") == before
    assert "private-vault" not in git(root, "log", "--format=%B")


@pytest.mark.parametrize("bad", ["symlink", "private", "config", "descriptor", "executable"])
def test_reject_unsafe_subtree_without_modifying_the_collection(histories, bad):
    root, remote, source, update = histories
    library = remote / "library"
    if bad == "symlink":
        (library / "src/link.rs").symlink_to("../../outside")
    elif bad == "private":
        (library / "src/lib.rs").write_text("// op://an-unpublished-vault")
    elif bad == "config":
        (library / "runtime.json").write_text('{"private":"data"}')
    elif bad == "descriptor":
        (library / "resource.json").write_text(json.dumps({**descriptor(8, "sample"), "extra": 42}))
    else:
        (library / "src/lib.rs").chmod(0o755)
    revision = update("Unacceptable library")
    before = git(root, "rev-parse", "HEAD")
    with pytest.raises(api.Blocked):
        integrate(root, source, "org/sample", 8, revision)
    assert git(root, "rev-parse", "HEAD") == before
    assert not (root / "libraries").exists()


@pytest.mark.parametrize("fault", ["private", "stale", "other app", "failure", "missing"])
def test_verified_rejects_other_apps_visibility_or_revisions(monkeypatch, fault):
    revision = "2" * 40
    answers = iter(
        [
            {
                "visibility": "private" if fault == "private" else "public",
                "id": 8,
                "archived": False,
                "fork": False,
                "full_name": "org/sample",
            },
            {"object": {"sha": "3" * 40 if fault == "stale" else revision}},
            {
                "check_runs": []
                if fault == "missing"
                else [
                    {
                        "name": "ci",
                        "app": {"id": 1 if fault == "other app" else 15368},
                        "id": 2,
                        "conclusion": "failure" if fault == "failure" else "success",
                    }
                ]
            },
        ]
    )
    monkeypatch.setattr(api, "request", lambda path: next(answers))
    with pytest.raises(api.Blocked):
        subtrees.verified(8, revision)


@pytest.mark.parametrize(
    "invalid", [{"text": "a", "secret": "example"}, {"text": False}, {}, {"text": "•" * 1025}]
)
def test_contract_is_strict_in_both_directions(invalid):
    cap = descriptor(8, "sample")["capabilities"][0]
    with pytest.raises(api.Blocked):
        contract.check_object(invalid, cap["inputSchema"])
    with pytest.raises(api.Blocked):
        contract.check_object({"characters": True, "words": -1}, cap["outputSchema"])


@pytest.mark.parametrize("change", ["secret", "trigger", "description", "length", "metadata"])
def test_descriptor_cannot_smuggle_configuration_in_nested_fields(change):
    resource = descriptor(8, "sample")
    cap = resource["capabilities"][0]
    if change == "secret":
        cap["description"] = "op://private/reference"
    elif change == "trigger":
        cap["schedule"]["trigger"] = {"host": "example.invalid"}
    elif change == "description":
        cap["description"] = {"metadata": "private"}
    elif change == "length":
        cap["inputSchema"]["properties"]["text"]["maxLength"] = -1
    else:
        cap["inputSchema"]["properties"]["text"]["minimum"] = {"host": "example.invalid"}
    with pytest.raises(api.Blocked):
        contract.validate(resource, 8, "sample")


@pytest.mark.parametrize("change", [{"visibility": "private"}, {"id": 1}, {"full_name": "a/b"}])
def test_catalog_read_checks_public_identity_before_fetching_data(monkeypatch, change):
    def respond(path):
        assert path == "repos/" + catalog.DEFAULT
        return {
            "id": catalog.GENERATOR_ID,
            "full_name": catalog.DEFAULT,
            "visibility": "public",
            "default_branch": "main",
            **change,
        }

    monkeypatch.setattr(api, "request", respond)
    with pytest.raises(api.Blocked, match="public collection"):
        catalog.read(catalog.DEFAULT)
