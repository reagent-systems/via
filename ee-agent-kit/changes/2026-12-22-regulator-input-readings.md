### Fixed
- The load-step question counted a current stated on a regulator's input net as a load on its output; a regulator whose facts show it is on the input alone is no longer asked for it.
- `workcenter ratings` reads a feedback divider that ends on a high-side buck's own floating source pin (LNK3205); it was left not judged.
