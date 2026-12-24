# Pending: the feasibility gate (`spec/feasibility`)

Text for the shared documents. The integrator applies each part and deletes this file.
`tools/ci/changes.py check` refuses its name until then.

## WORKCENTER.md, the skills table, after `standards`

| `feasible` | A new product, before any design work, or `workcenter next` names `feasibility.json`: `workcenter feasible` says FEASIBLE, or INFEASIBLE with what is required, what is available, the shortfall as a factor and ranked relaxations with their costs. |

## WORKCENTER.md, beside "Not a gate: `workcenter standards`"

Not a gate: `workcenter feasible <spec> [--list] [--json]` reads `feasibility.json` (the file, or the
folder that holds it) and checks the product's power, runtime, voltages, temperatures, size and data
rates against `rules/feasibility/limits.json`, where each limit names its document and page. Exit 0
FEASIBLE, 1 INFEASIBLE, 2 when the spec cannot be judged. The same spec prints the same bytes. It runs
no engine and writes nothing. `workcenter next` stops at a spec that is INFEASIBLE or cannot be judged.
The `feasible` skill is the procedure.

## README.md

Commands: | `feasible` | Say whether a product can exist before any design work: its power, runtime, size, data rates and temperatures against limits that each name their document and page. INFEASIBLE comes with the shortfall and ranked relaxations. |

Tools: | `tools/feasible.py` | `workcenter feasible`: a spec against `rules/feasibility/limits.json`, and the relaxations of `rules/feasibility/relaxations.json`, each judged again before it is offered. Standard library only. |

The `.claude/skills/` row: add `feasible`. The `rules/` row: add "`rules/feasibility/`: the limits of USB
ports, connectors, cells, data rates and 2 topologies, each with its document and page, the
relaxations, and the spec's JSON Schema."

## ee-agent-kit/docs/CONFIGURATION.md

- The flags' table: | `--list` | feasible | off | Print the names the limit tables hold. |
- `--json` takes `feasible` too.
- The engine lock's table: | `feasible` | no | 0.44 s of CPU | tests/feasibility/pack-short |
- A section: "## `feasibility.json` (for `workcenter feasible`)", with "The keys: `rules/feasibility/README.md`; the
  JSON Schema: `rules/feasibility/spec.schema.json`."
- `tests/test_gates.py`, the list `tools` of the flags' test: add `"tools/feasible.py",  # and feasible`.

## ee-agent-kit/AGENTS.md

Invariant 14's list of standard-library modules: add `tools/feasible.py`.

## ee-agent-kit/STATUS.md

- Skills: 1 more (`feasible`).
- The reference library: 8 more entries, all held by SHA256: 1 standard, 1 application note, 6 datasheets.
  The rules' globs find 102 documents named in 48 files on this branch alone (`tests/test_references.py`
  holds that count): when branches merge, run `references rules` and write the sum.
- A row: | Feasibility | 🚧 | `workcenter feasible`, `tools/feasible.py`, `rules/feasibility/`, the skill `feasible`. 6 USB
  ports, 4 connectors, 2 lithium-ion cells, 4 data rates, 2 topologies. `tests/test_feasible.py`. Not held:
  a barrel jack, a screw terminal, a LiFePO4 cell (`rules/feasibility/README.md`, "What is not held"). |

## ee-agent-kit/MISTAKES.md, 1 entry (the next number)

## M<next> — 2026-12-24 — The feasibility gate's first code and tests went in by heredocs and replace scripts
What happened: `tools/feasible.py`, its tests, fixtures, tables and the hooks in `tools/workcenter`,
`tools/guide.py`, `tools/enginelock.py`, `tests/test_references.py` and the 2 lists under `verify/` were
written through `cat > ... <<'E'` and `python3 - <<'E'`, in a session with several repositories where the hook does
not load. P9 was read after that. Each replace script asserted its anchors; `git diff` and the whole of
`tools/feasible.py` were then read back, which found 2 faults the tests had not: a cap that could raise a
motor's stated cap, and a shortfall that bends standing before one that does not. Both got a test.
Cost: none found beyond the 2 faults, which never left the branch.
Root cause: AGENTS.md was read and PROCESSES.md was not opened before the first write.
Process: P9

## ee-agent-kit/PROCESSES.md

P34 (the form of a new product), a first step: "Write `feasibility.json` and run `workcenter feasible`
(the `feasible` skill) before a part is chosen. INFEASIBLE goes to the owner with its relaxations."
A new limit is a row in `rules/feasibility/limits.json` with a document of the index and its page; a paid
standard's number is left out.
