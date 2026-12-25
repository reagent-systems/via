### Added
- `.github/workflows/tag.yml` tags each release by itself: once CI's `full` and `verdict` passed on the commit of `main` that brought a version, the version gets its tag, its GitHub Release with its section of the changelog, and its image. `gh workflow run tag.yml` does it for every version that has no tag yet; `tools/ci/tag_release.py tag --dry-run` says what it would do.
