### Fixed
- The check workflow of made.via.computer sends a large board's result: the result goes to the `report` job in a file, not in an environment variable, which Linux holds to 128 KiB. Each run from 2026-11-28 failed on Basalt with `Argument list too long`.
- An example whose run made no Gerbers is asked for again after a day, not by every run, so the examples after it get their turn; and a Gerber zip over the site's 4,000,000 bytes is named in the run's log with its size.
- A test that copies a fixture board leaves out KiCad's lock files, which another shard makes and removes there during the copy.
- CI's `fast` job has 30 minutes, not 20: it took 19.5 minutes in run 51940186882 and was cut at 98% of its tests in run 52859627228.
