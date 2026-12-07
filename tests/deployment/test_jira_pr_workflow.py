"""jira-pr.yml must start on every PR to staging (SCRUM-377 Jira status sync).

Since 6 Dec 2026 every run of this workflow ended in `startup_failure`:
"GitHub restricts `pull_request_target` on public repositories by default."
The PR part of the sync (In Review on open, Done on merge) silently stopped.
The `create` part kept working, so nobody noticed from the branch moves.

Text checks, not a YAML parser: PyYAML is not a project dependency.
"""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = (ROOT / ".github/workflows/jira-pr.yml").read_text()
# YAML lines only: the header comment may name the old trigger to explain the change.
CODE = "\n".join(line for line in WORKFLOW.splitlines() if not line.lstrip().startswith("#"))
TRIGGERS = CODE.split("\non:", 1)[1].split("\npermissions:", 1)[0]


def _job(name: str) -> str:
    return CODE.split(f"\n  {name}:\n", 1)[1].split("\n\n", 1)[0]


def test_does_not_use_the_trigger_github_blocks_on_public_repos():
    assert "pull_request_target" not in CODE


def test_runs_on_the_pr_events_the_sync_needs_for_staging():
    assert "\n  pull_request:\n" in TRIGGERS
    assert "    types: [opened, reopened, ready_for_review, closed]\n" in TRIGGERS
    assert "    branches: [staging]\n" in TRIGGERS


def test_still_runs_on_new_branches():
    assert "\n  create:" in TRIGGERS
    assert "github.event_name == 'create'" in _job("branch")


def test_pr_job_matches_the_new_event_and_still_skips_forks():
    job = _job("pr")

    assert "github.event_name == 'pull_request' &&" in job
    assert "github.event.pull_request.head.repo.full_name == github.repository" in job


def test_permissions_stay_read_only():
    permissions = CODE.split("\npermissions:\n", 1)[1].split("\n\n", 1)[0]

    assert permissions.splitlines() == ["  contents: read", "  pull-requests: read"]
