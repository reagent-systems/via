### Changed
- A site change keeps `make scope`'s answer `site` when it also carries its bookkeeping: its change file under `ee-agent-kit/changes/`, and `ee-agent-kit/STATUS.md`, `ROADMAP.md` or `DEVLOG.md`. `make verify-www` now runs the kit checks and the tests that read those files too; bookkeeping alone stays `fast`.
