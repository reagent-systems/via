### Changed
- A project names a rating pack of Via by its name. A path and a pack file of the project's own are refused, which `ratings.json` and `sim/thermal.json` took before. Both files name the same pack, or the SIM gate fails. A ratings record made under another pack is not held. No pack's junction limit stands above the maker's own maximum.
