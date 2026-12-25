"""The tags of the releases go on by themselves (tools/ci/tag_release.py, .github/workflows/tag.yml).

Ten releases, 0.2.0 to 0.2.9, stood in CHANGELOG.md on `main` with no tag and no GitHub Release: the
steps left the tag to a hand (M389). The script now finds the commit of main's first-parent line that
brought each version, asks GitHub whether the whole gate passed on it, tags it and publishes the
release. The histories here are real Git repositories; GitHub is a stand-in that answers from a table
and records each write. The workflow is held by its parsed structure and by its steps' own text run
in bash with a stand-in for python3.
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "tools" / "ci" / "tag_release.py"
FLOWS = ROOT / ".github" / "workflows"
LOG = "ee-agent-kit/CHANGELOG.md"


def load():
    spec = importlib.util.spec_from_file_location("tag_release", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# ---------------------------------------------------------------- the stand-ins


def git(repo: Path, *args: str) -> str:
    who = ["-c", "user.name=T", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false"]
    ran = subprocess.run(["git", *who, "-C", str(repo), *args], capture_output=True, text=True)
    assert ran.returncode == 0, ran.stderr
    return ran.stdout.strip()


def changelog(*versions: str) -> str:
    """The versions given oldest first, written newest first as CHANGELOG.md holds them."""
    parts = ["# Changelog\n\n## [Unreleased]\n"]
    parts += [f"## [{v}] - 2026-12-25\n### Added\n- The line of {v}.\n" for v in reversed(versions)]
    return "\n".join(parts)


def commit(repo: Path, message: str, *versions: str) -> str:
    path = repo / LOG
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(changelog(*versions), encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "--allow-empty", "-m", message)
    return git(repo, "rev-parse", "HEAD")


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    path = tmp_path / "repo"
    path.mkdir()
    git(path, "init", "-q", "-b", "main")
    commit(path, "start")
    return path


def job(name: str, conclusion: str | None, attempt: int = 1) -> dict:
    status = "completed" if conclusion else "in_progress"
    return {"name": name, "status": status, "conclusion": conclusion, "run_attempt": attempt}


GREEN = [job("full", "success"), job("verdict", "success")]
RED = [job("full", "success"), job("desktop macos-latest", "cancelled"), job("verdict", "failure")]


class Hub:
    """GitHub's answers: `runs` maps a commit to its runs of ci.yml, each (event, jobs), oldest first."""

    def __init__(self, module, runs=None, tags=None, releases=(), refuse=None):
        self.module, self.runs, self.tags = module, runs or {}, dict(tags or {})
        self.releases, self.refuse, self.posts, self.jobs = set(releases), refuse or {}, [], {}
        self.image_runs: list[dict] = []
        self.image_answer = "success"

    def get(self, path: str):
        if m := re.fullmatch(r"actions/workflows/ci\.yml/runs\?head_sha=(\w+)&per_page=100&page=1", path):
            out = []
            for n, (event, jobs) in enumerate(self.runs.get(m[1], []), 1):
                self.jobs[str(n)] = jobs
                out.append({"id": n, "event": event, "head_sha": m[1]})
            return {"workflow_runs": out[::-1]}
        if m := re.fullmatch(r"actions/runs/(\d+)/jobs\?filter=all&per_page=100&page=1", path):
            return {"jobs": self.jobs[m[1]]}
        if path == "git/matching-refs/tags/v":
            return [
                {"ref": f"refs/tags/{t}", "object": {"type": "commit", "sha": s}}
                for t, s in self.tags.items()
            ]
        if m := re.fullmatch(r"releases/tags/(.+)", path):
            return {"tag_name": m[1]} if m[1] in self.releases else None
        if m := re.fullmatch(r"actions/workflows/image\.yml/runs\?event=workflow_dispatch&branch=(.+)", path):
            return {"workflow_runs": [r for r in self.image_runs if r["head_branch"] == m[1]]}
        raise AssertionError(f"no stand-in answer for {path}")

    def post(self, path: str, body: dict):
        self.posts.append((path, body))
        if path in self.refuse:
            raise self.module.Refused(*self.refuse[path])
        if path == "git/refs":
            self.tags[body["ref"].removeprefix("refs/tags/")] = body["sha"]
        elif path == "releases":
            self.releases.add(body["tag_name"])
        elif path == "actions/workflows/image.yml/dispatches":
            state = {"status": "completed", "conclusion": self.image_answer}
            run = {"id": 100 + len(self.image_runs), "head_branch": body["ref"], **state}
            self.image_runs.append(run)
        else:
            raise AssertionError(f"no stand-in for a write to {path}")


def run(module, repo: Path, hub: Hub, dry_run: bool = False):
    lines: list[str] = []
    made, code = module.release(repo, "main", hub, dry_run, lines.append)
    return made, code, lines


def refs(hub: Hub) -> list[tuple[str, str]]:
    return [(b["ref"], b["sha"]) for p, b in hub.posts if p == "git/refs"]


# ---------------------------------------------------------------- which commit carries a version


def test_1_version_on_1_commit_is_tagged_there_and_its_release_holds_its_changelog_section(repo: Path):
    module = load()
    sha = commit(repo, "release", "0.1.0")
    commit(repo, "later work", "0.1.0")
    hub = Hub(module, {sha: [("push", GREEN)]})
    made, code, lines = run(module, repo, hub)
    assert code == 0 and made == [("v0.1.0", sha)]
    assert refs(hub) == [("refs/tags/v0.1.0", sha)]
    assert hub.posts[1] == (
        "releases",
        {
            "tag_name": "v0.1.0",
            "name": "v0.1.0",
            "body": "### Added\n- The line of 0.1.0.",
            "make_latest": "true",
        },
    )
    assert len(lines) == 1 and lines[0].startswith(f"v0.1.0: tagged on {sha[:7]}")


def test_3_versions_that_share_a_merge_commit_each_get_a_tag_on_it_oldest_first(repo: Path):
    """0.10.0 is after 0.9.1: the order is the numbers', not the letters'."""
    module = load()
    git(repo, "checkout", "-q", "-b", "train")
    side = [commit(repo, "a", "0.9.0"), commit(repo, "b", "0.9.0", "0.9.1")]
    side.append(commit(repo, "c", "0.9.0", "0.9.1", "0.10.0"))
    git(repo, "checkout", "-q", "main")
    git(repo, "merge", "-q", "--no-ff", "-m", "the train", "train")
    merge = git(repo, "rev-parse", "HEAD")
    assert merge not in side
    # The side commits are green too: the tag still goes on the merge commit of main's own line.
    hub = Hub(module, {s: [("push", GREEN)] for s in [merge, *side]})
    made, code, lines = run(module, repo, hub)
    assert code == 0 and made == [("v0.9.0", merge), ("v0.9.1", merge), ("v0.10.0", merge)]
    assert [p for p, _ in hub.posts] == ["git/refs", "releases"] * 3
    bodies = [b["body"].rsplit(" ", 1)[1] for p, b in hub.posts if p == "releases"]
    assert bodies == ["0.9.0.", "0.9.1.", "0.10.0."]
    assert len(lines) == 3


def test_a_heading_that_stands_only_on_a_side_branch_is_not_a_release(repo: Path):
    """A version folded on a branch and taken back before the merge never reached main."""
    module = load()
    git(repo, "checkout", "-q", "-b", "side")
    side = commit(repo, "fold", "0.3.0")
    commit(repo, "unfold")
    (repo / "x").write_text("x", encoding="utf-8")
    git(repo, "add", "x")
    git(repo, "commit", "-q", "-m", "x")
    git(repo, "checkout", "-q", "main")
    git(repo, "merge", "-q", "--no-ff", "-m", "merge", "side")
    hub = Hub(module, {side: [("push", GREEN)]})
    assert run(module, repo, hub) == ([], 0, [])
    assert hub.posts == []


def test_a_version_taken_back_on_main_is_not_tagged(repo: Path):
    module = load()
    sha = commit(repo, "release", "0.1.0")
    commit(repo, "take it back")
    hub = Hub(module, {sha: [("push", GREEN)]})
    assert run(module, repo, hub) == ([], 0, [])


# ---------------------------------------------------------------- the gate


def test_a_red_verdict_is_not_tagged_until_a_later_run_by_hand_is_green(repo: Path):
    module = load()
    sha = commit(repo, "release", "0.1.0")
    hub = Hub(module, {sha: [("push", RED)]})
    made, code, lines = run(module, repo, hub)
    assert (made, code, hub.posts) == ([], 0, [])
    assert lines == [f"v0.1.0: not tagged: {sha[:7]}: verdict not success (failure, run 1)"]
    hub.runs[sha].append(("workflow_dispatch", GREEN))
    assert run(module, repo, hub)[0] == [("v0.1.0", sha)]


def test_a_success_counts_whichever_run_or_attempt_gave_it(repo: Path):
    """A rerun of the failed jobs alone makes an attempt that may not list `full` again; a rerun that
    is still going, or a later red run, takes nothing from an attempt that passed."""
    module = load()
    sha = "a" * 40
    rerun = [*RED, job("desktop macos-latest", "success", 2), job("verdict", "success", 2)]
    going = [*GREEN, job("full", None, 2)]
    for runs in ([("push", rerun)], [("push", going)], [("push", GREEN), ("workflow_dispatch", RED)]):
        assert module.gate(Hub(module, {sha: runs}), sha)[0], runs


@pytest.mark.parametrize(
    ("runs", "why"),
    [
        ([], "no run"),
        # A pull request's run tests a merge commit of its own, and a fork's names this commit freely.
        ([("pull_request", GREEN)], "no run"),
        (
            [("push", [job("full", "skipped"), job("verdict", "success")])],
            "full not success (skipped, run 1)",
        ),
        ([("push", [job("full", None)])], "full not success (in_progress, run 1)"),
        ([("push", [job("full", "success")])], "verdict not success (absent, run 1)"),
        # full passed in attempt 1 and failed in attempt 2: attempt 2's verdict cannot borrow it.
        (
            [("push", [*RED, job("full", "failure", 2), job("verdict", "success", 2)])],
            "full not success (failure, run 1)",
        ),
        ([("push", [job("full / x", "success"), job("my verdict", "success")])], "full not success (absent"),
    ],
)
def test_a_commit_the_whole_gate_did_not_pass_names_its_reason(runs: list, why: str):
    module = load()
    ok, reason = module.gate(Hub(module, {"b" * 40: runs}), "b" * 40)
    assert not ok and why in reason


# ---------------------------------------------------------------- what is there already


def test_an_existing_tag_is_left_alone_wherever_it_points(repo: Path):
    module = load()
    sha = commit(repo, "release", "0.1.0")
    hub = Hub(module, {sha: [("push", GREEN)]}, tags={"v0.1.0": "f" * 40})
    made, code, lines = run(module, repo, hub)
    assert (made, code, hub.posts) == ([], 0, [])
    assert lines == ["v0.1.0: already tagged on fffffff"]
    assert hub.tags == {"v0.1.0": "f" * 40}


def test_a_tag_whose_release_is_missing_gets_its_release_on_the_next_run(repo: Path):
    module = load()
    sha = commit(repo, "release", "0.1.0")
    hub = Hub(module, {sha: [("push", GREEN)]}, refuse={"releases": (502, "Bad Gateway")})
    made, code, lines = run(module, repo, hub)
    assert (made, code) == ([], 1) and "release not published: 502 Bad Gateway" in lines[0]
    hub.refuse, hub.posts = {}, []
    made, code, lines = run(module, repo, hub)
    assert (made, code) == ([("v0.1.0", sha)], 0)
    assert [p for p, _ in hub.posts] == ["releases"]
    assert lines == [f"v0.1.0: already tagged on {sha[:7]}; release published"]
    hub.posts = []
    assert run(module, repo, hub)[0] == [] and hub.posts == []


def test_a_refused_tag_is_said_makes_the_run_red_and_does_not_stop_the_next_version(repo: Path):
    module = load()
    first = commit(repo, "release", "0.1.0")
    second = commit(repo, "release", "0.1.0", "0.2.0")
    green = [("push", GREEN)]
    hub = Hub(module, {first: green, second: green}, refuse={"git/refs": (403, "Resource not accessible")})
    made, code, lines = run(module, repo, hub)
    assert (made, code) == ([], 1)
    assert [line.split(":")[0] for line in lines] == ["v0.1.0", "v0.2.0"]
    assert all("not tagged: GitHub refused the tag: 403 Resource not accessible" in line for line in lines)
    assert [p for p, _ in hub.posts] == ["git/refs", "git/refs"]


def test_an_older_version_tagged_late_does_not_become_the_latest_release(repo: Path):
    module = load()
    first = commit(repo, "release", "0.1.0")
    second = commit(repo, "release", "0.1.0", "0.2.0")
    hub = Hub(module, {first: [("push", GREEN)]}, tags={"v0.2.0": second}, releases=["v0.2.0"])
    run(module, repo, hub)
    assert [b["make_latest"] for p, b in hub.posts if p == "releases"] == ["false"]


def test_dry_run_says_what_it_would_do_and_writes_nothing(repo: Path):
    module = load()
    first = commit(repo, "release", "0.1.0")
    second = commit(repo, "release", "0.1.0", "0.2.0")
    third = commit(repo, "release", "0.1.0", "0.2.0", "0.3.0")
    hub = Hub(module, {second: [("push", GREEN)], third: [("push", RED)]}, tags={"v0.1.0": first})
    made, code, lines = run(module, repo, hub, dry_run=True)
    assert (made, code, hub.posts) == ([], 0, [])
    assert [line.split(" (")[0] for line in lines] == [
        f"v0.1.0: already tagged on {first[:7]}; would publish its release",
        f"v0.2.0: would tag {second[:7]} and publish its release",
        f"v0.3.0: not tagged: {third[:7]}: verdict not success",
    ]


def test_a_section_longer_than_github_takes_is_cut_and_says_where_the_rest_is():
    module = load()
    text = changelog("0.1.0").replace("The line", "x" * 130000)
    body = module.section(text, "0.1.0")
    assert len(body) <= 125000 and body.endswith("the rest is in ee-agent-kit/CHANGELOG.md at this tag.")


# ---------------------------------------------------------------- the image of each tag


def test_the_images_are_asked_for_1_commit_at_a_time(repo: Path):
    """2 builds of 1 toolchain write the same per-machine tags, so 2 commits never build at once."""
    module = load()
    hub, lines = Hub(module), []
    pairs = [("v0.1.0", "a" * 40), ("v0.2.0", "b" * 40), ("v0.2.1", "b" * 40)]
    waits = []
    assert module.images(pairs, hub, lines.append, lambda s: waits.append(len(hub.posts))) == 0
    assert [b["ref"] for _, b in hub.posts] == ["v0.1.0", "v0.2.0", "v0.2.1"]
    assert waits[0] == 1, "the second commit's builds wait for the first's"
    assert len(lines) == 3 and all("success" in line for line in lines)


def test_a_failed_image_makes_the_job_red_and_the_next_is_still_asked_for():
    module = load()
    hub, lines = Hub(module), []
    hub.image_answer = "failure"
    pairs = [("v0.1.0", "a" * 40), ("v0.2.0", "b" * 40)]
    assert module.images(pairs, hub, lines.append, lambda s: None) == 1
    assert len(hub.posts) == 2 and "failure" in lines[0]


# ---------------------------------------------------------------- the workflow


def flow(name: str = "tag.yml") -> dict:
    return yaml.safe_load((FLOWS / name).read_text(encoding="utf-8"))


def test_the_workflow_follows_every_run_of_ci_on_main_and_takes_a_run_by_hand():
    on = flow()[True]
    assert set(on) == {"workflow_run", "workflow_dispatch"}
    assert on["workflow_run"] == {
        "workflows": [flow("ci.yml")["name"]],
        "types": ["completed"],
        "branches": ["main"],
    }
    assert on["workflow_dispatch"] is None, "the backfill needs no input"


def test_only_the_tag_job_writes_contents_and_only_the_image_job_starts_workflows():
    f = flow()
    assert f["permissions"] == {"contents": "read"}
    assert f["jobs"]["tag"]["permissions"] == {"contents": "write", "actions": "read"}
    assert f["jobs"]["image"]["permissions"] == {"contents": "read", "actions": "write"}
    assert set(f["jobs"]) == {"tag", "image"}
    for job_ in f["jobs"].values():
        assert job_["timeout-minutes"] and "refs/heads/main" in job_["if"]


def test_1_run_at_a_time_and_none_is_cut_short():
    assert flow()["concurrency"] == {"group": "tag-releases", "cancel-in-progress": False}


def test_the_jobs_read_main_with_its_whole_history_and_keep_no_credentials():
    for job_ in flow()["jobs"].values():
        (checkout,) = [s for s in job_["steps"] if "uses" in s]
        assert checkout["uses"].startswith("actions/checkout@")
        assert checkout["with"]["ref"] == "main" and checkout["with"]["persist-credentials"] is False
    (checkout,) = [s for s in flow()["jobs"]["tag"]["steps"] if "uses" in s]
    assert checkout["with"]["fetch-depth"] == 0


def test_no_step_prints_the_token_or_puts_an_expression_in_its_shell():
    """The token reaches the script in its environment alone; the event's fields reach no shell."""
    text = (FLOWS / "tag.yml").read_text(encoding="utf-8")
    steps = [s for job_ in flow()["jobs"].values() for s in job_["steps"] if "run" in s]
    assert steps
    for step in steps:
        assert "${{" not in step["run"] and "TOKEN" not in step["run"] and "set -x" not in step["run"]
        assert step["env"]["GITHUB_TOKEN"] == "${{ github.token }}"
    assert "secrets." not in text and "github.event.workflow_run" not in text


def test_the_steps_run_the_script_and_a_failure_of_it_fails_the_step(tmp_path: Path):
    """Each step's own text in bash, with a python3 that writes its arguments down and ends with CODE."""
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    (bin_ / "python3").write_text('#!/bin/sh\necho "$@" >> "$CALLS"\necho a line\nexit "$CODE"\n')
    (bin_ / "python3").chmod(0o755)
    calls = tmp_path / "calls"
    steps = {n: [s for s in j["steps"] if "run" in s] for n, j in flow()["jobs"].items()}
    for (step,) in steps.values():
        for code in ("0", "1"):
            env = {
                **os.environ,
                "PATH": f"{bin_}:{os.environ['PATH']}",
                "CALLS": str(calls),
                "CODE": code,
                "TAGS": f"v0.1.0={'a' * 40} v0.2.0={'b' * 40}",
                "GITHUB_STEP_SUMMARY": str(tmp_path / "summary"),
            }
            # GitHub's `shell: bash` line.
            line = ["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", step["run"]]
            ran = subprocess.run(line, env=env, capture_output=True, text=True)
            assert step["shell"] == "bash"
            assert ran.returncode == int(code), ran.stderr
    seen = calls.read_text(encoding="utf-8").splitlines()
    assert seen[0] == "tools/ci/tag_release.py tag --ref HEAD --github-output"
    assert seen[2] == f"tools/ci/tag_release.py images v0.1.0={'a' * 40} v0.2.0={'b' * 40}"
    assert "a line" in (tmp_path / "summary").read_text(encoding="utf-8")


def test_the_image_job_runs_for_the_tags_the_tag_job_made_also_when_1_version_was_refused():
    f = flow()
    job_ = f["jobs"]["image"]
    assert job_["needs"] == "tag" and "!cancelled()" in job_["if"] and "needs.tag.outputs.tags" in job_["if"]
    (step,) = [s for s in f["jobs"]["tag"]["steps"] if "run" in s]
    assert f["jobs"]["tag"]["outputs"]["tags"] == "${{ steps." + step["id"] + ".outputs.tags }}"
    assert "workflow_dispatch" in flow("image.yml")[True]


def test_the_command_line_writes_the_tags_for_the_image_job(repo: Path, tmp_path: Path, monkeypatch, capsys):
    module = load()
    sha = commit(repo, "release", "0.1.0")
    hub = Hub(module, {sha: [("push", GREEN)]})
    monkeypatch.setattr(module, "Api", lambda *a: hub)
    out = tmp_path / "output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    monkeypatch.setenv("GITHUB_REPOSITORY", "o/r")
    assert module.main(["tag", "--repo", str(repo), "--ref", "main", "--github-output"]) == 0
    assert out.read_text(encoding="utf-8") == f"tags=v0.1.0={sha}\n"
    assert capsys.readouterr().out.startswith("v0.1.0: tagged on")


def test_a_refusal_never_carries_the_token(monkeypatch):
    """What GitHub answered is shown; what was sent is not."""
    module = load()
    import io
    import urllib.error

    def refuse(request, timeout):
        assert timeout and request.get_header("Authorization") == "Bearer s3cret"
        body = io.BytesIO(json.dumps({"message": "Resource not accessible by integration"}).encode())
        raise urllib.error.HTTPError(request.full_url, 403, "Forbidden", {}, body)

    monkeypatch.setattr(module.urllib.request, "urlopen", refuse)
    with pytest.raises(module.Refused) as caught:
        module.Api("o/r", "s3cret").post("git/refs", {})
    assert str(caught.value) == "403 Resource not accessible by integration"
