### Changed
- `workcenter gates --strict` is `RED (claims not held)` for a project whose `README.md` says something no check of the run stands behind; without `--strict` it is 1 warning. A project with a README and no `claims.json` starts with `workcenter claims <project> --init`. A project with no README is not asked.
- `workcenter new` writes a `README.md` with the status paragraph, and an empty `claims.json`.
- `workcenter next` names the first claim that is not held.
