### Fixed
- The SIM gate no longer crashes when a connector's source pin alone feeds an IC whose facts give its pins: the IC's supply counts its facts' current, a linear regulator's its stated loads too, and a test runs every command on every fixture and example and fails on any traceback (M386).
- A connector is held only by facts that name its parts row's exact number, or by a pattern that keeps the maker's ordering code its facts give with the page (M387); its rating comes only from a PDF or kept page that a sources.csv row names with its SHA256, or from Via's references index (M388).
- Facts of every kind name every pin of the part's symbol, or list it `nc` with its page; facts that leave one out are refused (M389).
- The NTC and SWD blocks' boards pass `gates --strict` (M390).
