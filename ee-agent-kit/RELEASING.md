# RELEASING.md — cutting a release

The weekly cycle (WEEKLY.md step 7) ends here. Weekly update = **minor**
by default; **major** if breaking; out-of-band fixes = patch.
(Pre-1.0: breaking → minor, everything else → patch.)

1. A release is cut only from a commit the gate passed: CI's `verdict`
   is green on that exact commit of `main`
   (`gh run list --workflow ci.yml --commit <sha>`), or, where there is
   no CI, `make verify` printed `VERIFY GREEN` on it. Steps 2 to 4 make a
   new commit: it goes through a pull request and waits for its own
   `verdict`. The tag goes on it only when a `full` job passed on it
   (step 4), never on a `fast` verdict alone.
2. The fold: `python3 tools/ci/changes.py fold X.Y.Z YYYY-MM-DD`. It
   writes `## [X.Y.Z] - YYYY-MM-DD` into CHANGELOG.md with the lines
   under its `## [Unreleased]` and the lines of every change file in
   `ee-agent-kit/changes/`, under their headings; it leaves an empty
   `## [Unreleased]` and deletes the files it folded. It refuses a
   version that is already there. Read `git diff` before the commit.
3. Bump the version where the stack keeps it (manifest/plist/gradle/…).
4. Commit `chore: release vX.Y.Z` on a branch; push it on `make check`;
   merge its pull request when `verdict` is green on its head (AGENTS.md).
   Several release commits may ride 1 pull request: each version gets its
   own tag, on the merge commit of `main` that carried them.
   Nobody pushes a tag. `tag.yml` (CI.md) puts `vX.Y.Z` on the first
   commit of main's own line whose CHANGELOG.md holds the version's
   heading, once a run of `ci.yml` on that exact commit, by a push or by
   hand, passed its `full` job and its `verdict`. A release commit that
   changes only documents is `fast` to `make scope`, and its push to
   `main` runs no `full` job: ask for a run by hand, which is always
   `full`, before `main` moves: `gh workflow run ci.yml --ref main`. The
   end of that run starts `tag.yml`.
5. `tag.yml` publishes the GitHub Release of each new tag, oldest first,
   with the version's section of CHANGELOG.md as its text, then starts
   `image.yml` on the tag. Read its run: 1 line per version says tagged,
   already tagged, or not tagged and why. A red `verdict` (a macOS leg
   with no runner) leaves the version untagged until a later run on that
   commit is green: rerun its failed jobs.
   By hand, for every version that has no tag yet:
   `gh workflow run tag.yml`. To see what it would do, and write nothing:
   `python3 tools/ci/tag_release.py tag --github <owner>/<name> --dry-run`
   (`GITHUB_TOKEN` set, `origin/main` fetched).
   The step is done when `git ls-remote --tags origin` shows `vX.Y.Z`.
6. Verify the published artifact actually installs/runs. A release
   isn't done until it's been exercised.
7. STATUS.md "Last release" gets the new tag; ROADMAP.md Shipped table
   gets the release column filled.
