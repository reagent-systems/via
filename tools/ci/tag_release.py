#!/usr/bin/env python3
"""tag_release — puts each release's tag on main and publishes its GitHub Release.

A version is on main from the first commit of main's first-parent line whose CHANGELOG.md holds its
heading `## [X.Y.Z] - DATE`. That commit gets the tag vX.Y.Z once the whole gate passed on it: some
attempt of some run of ci.yml on it, by a push or by hand, whose jobs `full` and `verdict` both ended in
success. Versions that reached main in 1 merge share its commit; each gets a tag of its own, oldest
first. A tag that is there is never moved or deleted. A version whose heading main no longer holds is
not tagged.

A push made with a workflow's token starts no other workflow, so release.yml does not run for these
tags: the release is published here, with the version's section of CHANGELOG.md as its text. A tag of
the right commit with no release (a run that stopped between the 2) gets its release on the next run.

    tag_release.py tag [--repo R] [--ref REF] [--github O/N] [--dry-run] [--github-output]
    tag_release.py images [--github O/N] vX.Y.Z=SHA ...

`tag` prints 1 line per version. Exit 0, or 1 when GitHub refused a write. `images` starts image.yml on
each tag and waits: exit 1 when an image was not made. The token is read from GITHUB_TOKEN. Standard
library only: the job runs it with the runner's python3 and no venv.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

CHANGELOG = "ee-agent-kit/CHANGELOG.md"
HEADING = re.compile(r"^## \[(\d+\.\d+\.\d+)\] - \d{4}-\d{2}-\d{2}\s*$", re.M)
# GitHub refuses a release whose text is longer.
MAX_BODY = 125000
# A pull request's run tests a merge commit of its own, not the commit it names.
EVENTS = ("push", "workflow_dispatch")
POLL_S, IMAGE_LIMIT_S = 30, 75 * 60


class Refused(Exception):
    """GitHub's answer to a request it did not carry out."""

    def __init__(self, code: int, message: str):
        super().__init__(f"{code} {message}")
        self.code, self.message = code, message


class Api:
    """GitHub's REST API for 1 repository. The tests put a stand-in with the same 2 methods here."""

    def __init__(self, repository: str, token: str):
        self.base = f"https://api.github.com/repos/{repository}/"
        self.token = token

    def _ask(self, method: str, path: str, body: dict | None):
        request = urllib.request.Request(
            self.base + path,
            method=method,
            data=None if body is None else json.dumps(body).encode(),
            headers={"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"},
        )
        if self.token:
            request.add_header("Authorization", f"Bearer {self.token}")
        try:
            with urllib.request.urlopen(request, timeout=60) as answer:
                text = answer.read()
        except urllib.error.HTTPError as exc:
            try:
                answer = json.loads(exc.read())
                message = " ".join(
                    [answer["message"], *(e.get("code", "") for e in answer.get("errors", []))]
                )
            except (ValueError, KeyError, TypeError, AttributeError):
                message = str(exc.reason)
            raise Refused(exc.code, message.strip()) from None
        except OSError as exc:
            raise Refused(0, f"no answer from GitHub: {exc}") from None
        return json.loads(text) if text else None

    def get(self, path: str):
        """The answer, or None when there is no such thing."""
        try:
            return self._ask("GET", path, None)
        except Refused as exc:
            if exc.code == 404:
                return None
            raise

    def post(self, path: str, body: dict):
        return self._ask("POST", path, body)


def pages(api, path: str, key: str) -> list[dict]:
    """Every item of a listing of 100 a page."""
    items: list[dict] = []
    page = 1
    while True:
        some = (api.get(f"{path}&per_page=100&page={page}") or {}).get(key, [])
        items += some
        if len(some) < 100:
            return items
        page += 1


# ---------------------------------------------------------------- the history


def git(repo: Path, *args: str) -> str:
    ran = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, encoding="utf-8")
    if ran.returncode:
        raise RuntimeError(f"git {args[0]}: {ran.stderr.strip()}")
    return ran.stdout


def number(version: str) -> tuple[int, ...]:
    return tuple(int(n) for n in version.split("."))


def carriers(repo: Path, ref: str) -> dict[str, str]:
    """Each version of the CHANGELOG at `ref`, oldest first, with the commit that brought it to main."""
    first: dict[str, str] = {}
    held: list[str] = []
    for sha in git(repo, "rev-list", "--first-parent", "--reverse", ref, "--", CHANGELOG).split():
        if not git(repo, "ls-tree", sha, "--", CHANGELOG):
            held = []
            continue
        held = HEADING.findall(git(repo, "show", f"{sha}:{CHANGELOG}"))
        for version in held:
            first.setdefault(version, sha)
    return {version: first[version] for version in sorted(set(held), key=number)}


def section(changelog: str, version: str) -> str:
    """The text under the version's heading, cut to what GitHub takes."""
    found = next(m for m in HEADING.finditer(changelog) if m[1] == version)
    text = re.split(r"^## \[", changelog[found.end() :], maxsplit=1, flags=re.M)[0].strip()
    if len(text) <= MAX_BODY:
        return text
    note = f"\n\nCut here: the rest is in {CHANGELOG} at this tag."
    return text[: MAX_BODY - len(note)].rsplit("\n", 1)[0] + note


# ---------------------------------------------------------------- the gate


def fault(jobs: list[dict], run: int) -> str:
    """The first of the 2 jobs that did not end in success in 1 attempt of a run; empty when both did."""
    state = {job["name"]: job["conclusion"] or job["status"] for job in jobs}
    for name in ("full", "verdict"):
        if state.get(name) != "success":
            return f"{name} not success ({state.get(name, 'absent')}, run {run})"
    return ""


def gate(api, sha: str) -> tuple[bool, str]:
    """Whether the whole gate passed on the commit, with the run that shows it or the newest run's reason."""
    runs = pages(api, f"actions/workflows/ci.yml/runs?head_sha={sha}", "workflow_runs")
    runs = [run for run in runs if run["event"] in EVENTS and run["head_sha"] == sha]
    why = "no run of ci.yml on it"
    for run in sorted(runs, key=lambda run: run["id"]):
        attempts: dict[int, list[dict]] = {}
        for job in pages(api, f"actions/runs/{run['id']}/jobs?filter=all", "jobs"):
            attempts.setdefault(job["run_attempt"], []).append(job)
        held: list[dict] = []
        for attempt in sorted(attempts):
            # A rerun of the failed jobs keeps the passed `full` of the attempt before it.
            held = [j for j in held if j["name"] == "full"] + attempts[attempt]
            why = fault(held, run["id"])
            if not why:
                return True, f"full and verdict success in run {run['id']}"
        if not attempts:
            why = f"no job yet (run {run['id']})"
    return False, why


# ---------------------------------------------------------------- the tags and the releases


def publish(api, version: str, text: str, tags) -> None:
    newest = max(number(version), *(number(t[1:]) for t in tags if re.fullmatch(r"v\d+\.\d+\.\d+", t)))
    latest = "true" if number(version) == newest else "false"
    tag = f"v{version}"
    api.post(
        "releases", {"tag_name": tag, "name": tag, "body": section(text, version), "make_latest": latest}
    )


def release(repo: Path, ref: str, api, dry_run: bool, say) -> tuple[list[tuple[str, str]], int]:
    """Tag and publish what the gate passed; the (tag, commit) pairs published, and the exit code."""
    tags = {
        row["ref"].removeprefix("refs/tags/"): row["object"] for row in api.get("git/matching-refs/tags/v")
    }
    gates: dict[str, tuple[bool, str]] = {}
    made: list[tuple[str, str]] = []
    code = 0
    for version, sha in carriers(repo, ref).items():
        tag, short = f"v{version}", sha[:7]
        if tag in tags:
            line = f"{tag}: already tagged on {tags[tag]['sha'][:7]}"
            # A tag of another commit, or 1 with a message of its own, is a person's.
            if tags[tag]["sha"] != sha or api.get(f"releases/tags/{tag}") is not None:
                say(line)
                continue
            if dry_run:
                say(f"{line}; would publish its release")
                continue
        else:
            if sha not in gates:
                gates[sha] = gate(api, sha)
            passed, why = gates[sha]
            if not passed:
                say(f"{tag}: not tagged: {short}: {why}")
                continue
            if dry_run:
                say(f"{tag}: would tag {short} and publish its release ({why})")
                continue
            try:
                api.post("git/refs", {"ref": f"refs/tags/{tag}", "sha": sha})
            except Refused as exc:
                say(f"{tag}: not tagged: GitHub refused the tag: {exc}")
                code = 1
                continue
            tags[tag] = {"type": "commit", "sha": sha}
            line = f"{tag}: tagged on {short} ({why})"
        try:
            publish(api, version, git(repo, "show", f"{sha}:{CHANGELOG}"), tags)
        except Refused as exc:
            say(f"{line}; release not published: {exc}")
            code = 1
            continue
        made.append((tag, sha))
        say(f"{line}; release published")
    return made, code


# ---------------------------------------------------------------- the images


def images(pairs: list[tuple[str, str]], api, say, sleep=time.sleep) -> int:
    """Start image.yml on each tag, 1 commit's tags at a time: 2 builds of 1 toolchain write the same
    per-machine tags, so builds of 2 commits side by side could mix their code. The newest comes last."""
    code = 0
    for sha in dict.fromkeys(sha for _, sha in pairs):
        before: dict[str, int] = {}
        for tag in [t for t, s in pairs if s == sha]:
            path = f"actions/workflows/image.yml/runs?event=workflow_dispatch&branch={tag}"
            try:
                seen = max((r["id"] for r in api.get(path)["workflow_runs"]), default=0)
                api.post("actions/workflows/image.yml/dispatches", {"ref": tag})
            except Refused as exc:
                say(f"{tag}: image not started: {exc}")
                code = 1
                continue
            before[tag] = seen
        waited = 0
        while before and waited < IMAGE_LIMIT_S:
            sleep(POLL_S)
            waited += POLL_S
            for tag in list(before):
                path = f"actions/workflows/image.yml/runs?event=workflow_dispatch&branch={tag}"
                try:
                    runs = [r for r in api.get(path)["workflow_runs"] if r["id"] > before[tag]]
                except Refused as exc:
                    print(f"{tag}: asked again in {POLL_S} s: {exc}", file=sys.stderr)
                    continue
                if runs and runs[0]["status"] == "completed":
                    say(f"{tag}: image: {runs[0]['conclusion']} (run {runs[0]['id']})")
                    code |= runs[0]["conclusion"] != "success"
                    del before[tag]
        for tag in before:
            say(f"{tag}: image: no end after {IMAGE_LIMIT_S // 60} minutes")
            code = 1
    return int(code)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="command", required=True)
    one = sub.add_parser("tag", help="tag each version the gate passed and publish its release")
    one.add_argument("--repo", type=Path, default=Path(__file__).resolve().parents[2])
    one.add_argument("--ref", default="origin/main", help="main, with its whole history")
    one.add_argument("--dry-run", action="store_true", help="say what it would do and write nothing")
    one.add_argument("--github-output", action="store_true", help="append tags=<tag>=<sha> ... for images")
    two = sub.add_parser("images", help="start image.yml on each tag and wait for it")
    two.add_argument("pairs", nargs="+", metavar="vX.Y.Z=SHA")
    for each in (one, two):
        each.add_argument("--github", default=os.environ.get("GITHUB_REPOSITORY"), metavar="OWNER/NAME")
    args = ap.parse_args(argv)
    if not args.github:
        ap.error("name the repository: --github OWNER/NAME, or GITHUB_REPOSITORY")
    api = Api(args.github, os.environ.get("GITHUB_TOKEN", ""))

    def say(line: str) -> None:
        print(line, flush=True)

    try:
        if args.command == "images":
            return images([tuple(pair.split("=", 1)) for pair in args.pairs], api, say)
        made, code = release(args.repo, args.ref, api, args.dry_run, say)
    except (Refused, RuntimeError) as exc:
        print(f"tag_release.py: {exc}", file=sys.stderr)
        return 1
    if args.github_output:
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as out:
            out.write(f"tags={' '.join(f'{tag}={sha}' for tag, sha in made)}\n")
    return code


if __name__ == "__main__":
    sys.exit(main())
