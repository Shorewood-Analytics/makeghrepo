"""Exercise the aggregate step against the Actions jobs API response shape."""

import json
import runpy
import subprocess
from pathlib import Path

import pytest
import yaml

JOBS = yaml.safe_load((Path(__file__).parents[1] / ".github/workflows/ci.yml").read_text())["jobs"]
GATE = JOBS["ci"]


def test_gate_covers_all_jobs_without_write_access():
    assert GATE["if"] == "always()"
    assert set(GATE["needs"]) == set(JOBS) - {"ci"}
    assert GATE["permissions"] == {"actions": "read"}
    assert all("uses" not in step for step in GATE["steps"])
    assert "needs.*.result" in GATE["steps"][0]["run"]


@pytest.fixture
def verify(tmp_path, monkeypatch):
    step = GATE["steps"][-1]
    assert step["shell"] == "python"
    assert step["env"] == {"GH_TOKEN": "${{ github.token }}"}
    script = tmp_path / "gate.py"
    script.write_text(step["run"])
    monkeypatch.setenv("GITHUB_REPOSITORY", "example/repo")
    monkeypatch.setenv("GITHUB_RUN_ID", "42")
    monkeypatch.setenv("GITHUB_RUN_ATTEMPT", "2")

    def run(*pages):
        responses = iter(enumerate(pages, 1))

        def request(args):
            n, page = next(responses)
            url = f"repos/example/repo/actions/runs/42/attempts/2/jobs?per_page=100&page={n}"
            assert args == ["gh", "api", url]
            return json.dumps(page)

        monkeypatch.setattr(subprocess, "check_output", request)
        runpy.run_path(str(script))

    return run


CI = dict(id=1, run_attempt=2, name="ci", status="in_progress", conclusion=None)
DIST = dict(
    id=2,
    run_attempt=2,
    name="distribution / distribution (aarch64-apple-darwin)",
    status="completed",
    conclusion="success",
)


def test_green_matrix_with_running_aggregate(verify):
    verify({"total_count": 2, "jobs": [CI, DIST]})


@pytest.mark.parametrize("result", ["cancelled", "failure", "skipped", "neutral", None])
def test_nonpassing_matrix_child_on_later_page_blocks_release(verify, result):
    sibling = dict(DIST, id=3, name="distribution / distribution (x86_64-unknown-linux-gnu)")
    with pytest.raises(SystemExit, match="job 2 did not pass"):
        verify(
            {"total_count": 3, "jobs": [CI, sibling]},
            {"total_count": 3, "jobs": [dict(DIST, conclusion=result)]},
        )


@pytest.mark.parametrize(
    "jobs", [[], [CI], [DIST], [CI, DIST, DIST], [CI, dict(DIST, run_attempt=1)]]
)
def test_unverifiable_inventory_fails_closed(verify, jobs):
    with pytest.raises(SystemExit):
        verify({"total_count": len(jobs), "jobs": jobs})


def test_truncated_inventory_fails_closed(verify):
    with pytest.raises(SystemExit, match="Incomplete CI job inventory"):
        verify({"total_count": 3, "jobs": [CI, DIST]}, {"total_count": 3, "jobs": []})
