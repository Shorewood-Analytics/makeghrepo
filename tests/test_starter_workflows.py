"""Run the daughter workflows' inline scripts against in-memory GitHub fixtures."""

import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

WORKFLOWS = Path(__file__).parents[1] / "starters/common/.github/workflows"


def workflow(name):
    return yaml.safe_load((WORKFLOWS / f"{name}.yml").read_text())


def exercise(job, fixture):
    node = shutil.which("node")
    if not node:
        pytest.skip("The synthetic Actions client uses Node")
    [step] = job["steps"]
    assert step["uses"].startswith("actions/github-script@")
    script = step["with"]["script"]
    assert "${{" not in script
    harness = """
        const assert = require('node:assert/strict');
        const core = { info() {} };
        const context = {
          repo: { owner: 'example', repo: 'utility' },
          sha: 'a'.repeat(40),
          payload: { repository: { default_branch: 'main' } }
        };
        async function run(github) {
          // RUN_WORKFLOW
        }
        async function test() {
          // RUN_FIXTURE
        }
        test().catch(error => { console.error(error); process.exitCode = 1; });
    """
    harness = harness.replace("// RUN_WORKFLOW", script).replace("// RUN_FIXTURE", fixture)
    subprocess.run([node, "-e", harness], check=True, timeout=30)


def test_release_only_on_tested_main_push():
    ci = workflow("ci")
    assert ci[True] == {"push": {"branches": ["main"]}, "pull_request": None, "merge_group": None}
    assert ci["permissions"] == {"contents": "read"}
    check, gate, release = (ci["jobs"][name] for name in ("check", "ci", "release"))
    assert check["runs-on"] == "__CI_RUNNER__"
    assert check["steps"][0]["with"]["persist-credentials"] is False
    assert [step["run"] for step in check["steps"][-2:]] == [
        "mise exec -- just test",
        "mise exec -- just build",
    ]
    for job in (check, gate, workflow("codeql")["jobs"]["analyze"]):
        assert "Initialize project [skip ci]" in job["if"]
        assert "!github.event.created" in job["if"]
    assert gate["needs"] == "check"
    assert gate["if"].startswith("always()")
    assert gate["steps"][0]["run"] == 'test "${{ needs.check.result }}" = success'
    assert release["needs"] == "ci"
    assert release["if"] == (
        "github.event_name == 'push' && github.ref == 'refs/heads/main' && "
        "needs.ci.result == 'success'"
    )
    assert release["permissions"] == {"contents": "write"}
    assert release["concurrency"]["queue"] == "max"
    assert release["concurrency"]["cancel-in-progress"] is False


def test_release_patch_order_and_interrupted_publication():
    exercise(
        workflow("ci")["jobs"]["release"],
        """
        const tags = [];
        const releases = new Map();
        let lost = true;
        let moved = false;
        const git = {
          async createRef({ ref, sha }) {
            assert.equal(sha, context.sha);
            const name = ref.slice('refs/tags/'.length);
            assert.equal(tags.some(tag => tag.name === name), false);
            tags.push({ name, commit: { sha } });
          },
          async getRef({ ref }) {
            const tag = tags.find(tag => ref === 'tags/' + tag.name);
            return { data: { object: { type: 'commit', sha: moved ? 'old' : tag.commit.sha } } };
          }
        };
        const repos = {
          async getReleaseByTag({ tag }) {
            if (!releases.has(tag)) throw { status: 404 };
            return { data: releases.get(tag) };
          },
          async createRelease(release) {
            assert.equal(release.target_commitish, context.sha);
            assert.equal(releases.has(release.tag_name), false);
            releases.set(release.tag_name, release);
            if (lost) throw new Error('lost response');
          }
        };
        const api = { rest: { repos, git }, paginate: async () => tags };
        await assert.rejects(run(api), /lost response/);
        lost = false;
        await run(api);
        assert.deepEqual([...releases.keys()], ['v0.1.0']);
        for (const name of ['v1.9.99', 'v1.10.9', 'v9.0.1-beta', 'other']) {
          tags.push({ name, commit: { sha: 'old' } });
        }
        context.sha = 'b'.repeat(40);
        await run(api);
        assert.deepEqual([...releases.keys()], ['v0.1.0', 'v1.10.10']);
        releases.delete('v1.10.10');
        moved = true;
        await assert.rejects(run(api), /Tag target changed/);
        assert.equal(releases.size, 1);
        moved = false;
        await run(api);
        assert.equal(tags.length, 6);
        assert.equal(releases.size, 2);
        """,
    )


def test_guard_counts_drafts_and_rechecks_the_live_heads():
    guard = workflow("one-open-pr")
    assert "schedule" in guard[True]
    assert {"opened", "reopened", "ready_for_review"} <= set(
        guard[True]["pull_request_target"]["types"]
    )
    assert guard["permissions"] == {"pull-requests": "write", "contents": "read"}
    assert guard["concurrency"]["queue"] == "max"
    exercise(
        guard["jobs"]["reconcile"],
        """
        const pr = number => ({
          number, state: 'open', draft: number === 1, created_at: '2026-01-01T00:00:00Z',
          head: { sha: 'b'.repeat(40) }
        });
        const all = Array.from({length: 101}, (_, i) => pr(i + 1));
        let branch = context.sha;
        let race = false;
        const pulls = {
          list() {},
          async get({ pull_number }) {
            const data = all[pull_number - 1];
            if (race && pull_number === 2) return { data: { ...data, head: {sha: 'new'} } };
            return { data };
          },
          async update({ pull_number, state }) {
            assert.equal(state, 'closed');
            assert.notEqual(pull_number, 1);
            all[pull_number - 1].state = state;
          }
        };
        const api = {
          rest: { pulls, git: { getRef: async () => ({ data: { object: {sha: branch} } }) } },
          async paginate(fn, options) {
            assert.equal(fn, pulls.list);
            assert.equal(options.state, 'open');
            return structuredClone(all.filter(p => p.state === 'open')).reverse();
          }
        };
        race = true;
        await assert.rejects(run(api), /PR #2 changed/);
        race = false;
        branch = 'new';
        await assert.rejects(run(api), /Default branch advanced/);
        assert.equal(all.filter(p => p.state === 'open').length, 101);
        branch = context.sha;
        await run(api);
        await run(api);
        assert.deepEqual(all.filter(p => p.state === 'open'), [pr(1)]);
        """,
    )
