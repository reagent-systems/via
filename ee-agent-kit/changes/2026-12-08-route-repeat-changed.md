### Changed
- FreeRouting 1.9.0 runs with every choice its settings file would make named on its command line (`-mt 1` unless `--threads` names more, `-us greedy`, `-is prioritized`) and with a settings folder of the route's own, not `/tmp/freerouting.json`: 1 board routes to 1 session, byte for byte.
