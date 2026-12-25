# Pending: what the shared documents need for the decision log

For the integrator. Put each part in its document, then delete this file. README.md holds its 2 rows
already; its count of commands (`The 43 commands`) is main's plus 1.

`tests/test_docs.py::test_every_command_is_in_the_readme_and_in_the_contract` is red until the
WORKCENTER.md part is in.

## WORKCENTER.md

Tools table, after the timing log:

| Decision log | this repo | `tools/decisions.py`: every `workcenter design` run whose board is kept writes `<project>/build/decisions.json` (with `--out DIR`, `DIR/build/`): 1 entry for each decision, with its reason, its source and what was not taken. `workcenter decisions <project>` lists it. It judges nothing and sends nothing. |

New section, "The decision log", after the section of `workcenter design`:

> `build/decisions.json` holds `schema` (1), `runs` (for `design`: the design file, the board's file and
> its SHA256, the schematic's SHA256), `no_source` (a count) and `decisions`, a list. Of an entry:
>
> | Field | What it is |
> |---|---|
> | `id` | The stage and what the decision is about: `placement/C3`, `track-width/%2B5V`, `block-value/U1/D`. Names are percent-encoded. It holds when the value changes: link to it |
> | `stage` | `part pick`, `block value`, `placement`, `routing order`, `track width`, `layer change` or `rule override` |
> | `command` | `design` or `stock`: each command replaces its own entries |
> | `what`, `reason` | 1 line each |
> | `source` | `{"kind", "text"}`; `kind` is `document`, `rule`, `design` (a line of the design file) or `command` (a flag); `null` where nothing states why |
> | `alternatives` | What was not taken, each with why; empty where the code knows none |
> | `refs`, `nets` | The parts and the nets it is about, nets with no leading `/` |
> | `widths_mm` | Of a track width: the widths it covers |
>
> A track of the board finds its entry by its net and width, a via by its net, a part by its reference. The
> file holds no time and no path of the machine, so 1 input writes 1 file. A route whose board was not kept
> writes none: the log of the board that stays is left. `source: null` is where Via guessed. It is no
> failure: `workcenter design` prints the count and its exit code does not change.
>
> `workcenter decisions <project>` prints the entries (`--part`, `--net`, `--stage`, `--id`, `--no-source`;
> `--json`), the counts per stage, and whether every part and track of the board has an entry. Exit 2: no
> log. Exit 1: a file that is no decision log.

Project output row: add `decisions.json`.

## ee-agent-kit/docs/CONFIGURATION.md

| `--part REF`, `--net NET`, `--stage STAGE`, `--id ID` | decisions | all | Only the entries about this part, this net (with or without KiCad's leading `/`), this stage (`track width` or `track-width`), or the 1 of this id. |
| `--no-source` | decisions | off | Only the entries no document, rule or line of the design file explains. |
| `--out DIR` | decisions | `<project>/build` | The output folder that holds `decisions.json`. |

## .claude/skills/board-design/SKILL.md

After the step that runs `workcenter design`:

> Run `workcenter decisions <project> --no-source`. Each entry is a choice nothing explains: a block's own
> offset from its IC, Via's default track width on a net that carries current. For each on a power part
> or a power net, open the datasheet's layout section, then state the choice in the design file: a
> `placer.Rules` rule, or a net class with a width.

## ee-agent-kit/ROUTING.md

"Why is this part, value, place or width what it is": `workcenter decisions <project> --part REF`.

## ee-agent-kit/PROCESSES.md

P4, where a block or a rule of the generator is added:

> A new choice in a block, the placer or the generator leaves its note at the point it is made: a sum with
> its source in square brackets, `decisions.pick(refs, where, missed)` for a part taken from a stock.

## ee-agent-kit/STATUS.md

`tests/test_decisions.py`: 21 tests, 1 of them with KiCad and FreeRouting (`engine`). Tests in all: main's
count plus 21.

## Left for later

- The per-board verification report does not show the log yet: it can read `build/decisions.json` by the
  fields above.
- `autoroute --apply` on a hand-drawn board writes no log: it has no design file.
- The order in which a router takes the nets is its own and is not reported: 1 entry with no source says so.
