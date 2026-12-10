### Fixed
- `workcenter stock` does not judge a thin line on pcbparts.dev's daily list when JLCPCB's own count failed (a bad answer, a timeout, a rate limit): the line is not judged and names the failed count. A deep line still passes on the list, with 1 warning that says the live count failed.
- `workcenter stock --seen` is refused for a part whose site's own source answered: `--at jlcpcb --has yes` turned a line JLCPCB's live count read as short into a pass.
- An answer of pcbparts.dev whose `content` is an object or a number, or whose rows a reader cannot walk, is `bad answer`; it ended the command in a traceback with no record. An event stream of more or fewer than 1 answer to the call is `bad answer`; its second line was ignored.
- An error code inside JLCPCB's HTTP 200 other than 400 is `bad answer`, and the part's page is read in its place; it was `not found`, a short line kept 6 hours in the cache.
- The machine's cache keeps JLCPCB's answer under the C-number asked, so a row whose C-number is fixed is asked again; an entry with no answer, or stamped later than the clock, is asked again and no longer crashes every run.
- `workcenter stock --json` prints its notice of what goes to pcbparts.dev on stderr before the first request, and keeps it in the result's `notice`.
- The repository no longer ships the live JLCPCB counts read on 2026-12-10 in `tools/stockopen.py`, CONFIGURATION.md and DEVLOG.md; a test holds the figures out.
