# Pending documents: bus-addresses

For the integrator. Move each part to the file its heading names, then delete this file:
`tools/ci/changes.py check` (in `make kit`) refuses its name. The changelog line is
`2026-12-24-bus-addresses.md`, beside this file.

## .claude/skills/board-gates/SKILL.md, and its copy in ee-agent-kit/skills

A new section, after "Common violations":

> ## 2 parts on 1 bus
>
> The ERC gate also reads the schematic's netlist (`tools/busaddr.py`) and holds 3 rules. Each line says
> which parts, which pins, which nets, the datasheet with its page, and the fix.
>
> | The line starts | It means | Do |
> |---|---|---|
> | `bus address: U1 and U2 ... both answer at 0x20` | 2 I2C parts have 1 address as their address pins are wired. | Wire 1 address pin to the level the line names, or put 1 part on another bus or behind an I2C switch. |
> | `bus address: ... a reserved address` | The strapping gives an address UM10204 reserves (0x00 to 0x07, 0x78 to 0x7F). | Strap another address. If the reserved use never comes on this bus, state the address in `buses.json`. |
> | `bus select: ... share the chip select` or `... is held low` | 2 SPI parts drive 1 data line at once. | Give each part its own select line from the controller. |
> | `bus driver: ... is driven by 2 supplies` | 2 regulators' outputs are joined, past their inductors too. | Part the outputs, or name both in `buses.json` under `joined` with the maker's page that allows it. |
> | `bus driver: ... is driven by 2 outputs` | 2 push-pull outputs are tied together. | Give each its own net, or put a gate or a multiplexer between them. |
> | `not judged: bus address: J2 ...` | The schematic cannot say what is behind a connector, or a part is in no table. | State it in `buses.json`. |
>
> `buses.json` stands beside the schematic:
>
> ```json
> {
>   "parts": {
>     "J2": {"addresses": [], "source": "the header of the controller off the board: it answers at none"},
>     "U7": {"addresses": ["0x3C"], "source": "its datasheet's number, page 12"}
>   },
>   "joined": {
>     "+3V3": {"parts": ["U1", "U2"], "source": "the datasheet's number, page 20: the outputs may be joined"}
>   }
> }
> ```
>
> - An address is the 7-bit one: 0x6A, never 0xD4. `[]` says the part answers at no address (a controller).
> - A part's source names the page. A part of the table is held to its own wiring: a statement that says
>   another address fails, and the wiring is judged.
> - A statement nothing needs fails: take it out when the part goes.
> - A part marked DNP is not on the bus. A part left out of the BOM is.

When this section stands, `tools/guide.py`'s hint marked `bus-addresses` points at it: change
`"Common violations"` there to `"2 parts on 1 bus"` (a test holds that the heading exists).

## .claude/skills/board-design/SKILL.md, and its copy

One line in the steps, where parts get their nets: "Give each I2C part an address of its own by its address
pins, and each SPI part a select of its own; write `buses.json` for each connector that carries the bus
(board-gates, "2 parts on 1 bus")."

## .claude/skills/blocks/SKILL.md, and its copy

After the I2C and sensor blocks: "A bus that leaves the board on a connector is `not judged` until
`buses.json` says what is behind the connector."

## WORKCENTER.md

ERC's row: "KiCad's ERC, and from the netlist: no 2 I2C parts at 1 address, no 2 SPI parts on 1 select, no 2
outputs or supplies on 1 net. A project states what is behind a connector in `buses.json`."

## CONFIGURATION.md

| File | Key | Holds |
|---|---|---|
| `buses.json`, beside the schematic | `parts.<REF>.addresses` | The 7-bit I2C addresses a connector, a part in no table or a part strapped by firmware answers at; `[]` for none |
| | `parts.<REF>.source` | Where that comes from; for a part with an address, the datasheet and page |
| | `joined.<NET>.parts` | The regulators whose outputs the maker lets be joined on the net, or the SPI parts meant to take 1 write together |
| | `joined.<NET>.source` | The maker's document and page |
| `rules/buses/addresses.json`, in Via | `devices` | A part's address by its pins, with its document and page |

A new part goes into `devices` with: `match` (the start of its part number; a sibling at another address is kept
out, `TCA9534(?!A)`), and 1 of `fixed`, `base` with `pins`, `weights` and `levels`, or `pull_up`. Its datasheet goes
into `documents` and into `rules/references/index.json`.

## MISTAKES.md

M___ (next number): **2 parts at 1 address passed every gate.**
What happened: A board with a TCA9534 and a PCF8574, both strapped to 0x20 on 1 bus, passed `workcenter erc
--strict` with 0 errors and 0 warnings. So did 2 flash memories on 1 chip select, and 2 buck regulators whose
inductors ended on 1 rail. The fixtures `fail-bus-*` are those boards.
Root cause: The gates judged what KiCad's pin types know and what a project declared. Nobody declares that 2 parts
must not share an address, and a pin type holds no address. KiCad's pin conflict check stops at an inductor.
Also found: KiCad's symbol of the MCP3201 types its data output `output`, not `tri-state`, so 2 of them on 1 SPI bus
with a select each are an ERC error KiCad raises on a correct board. `busaddr` does not count such an output.
Process: P16

## PROCESSES.md, P16 (a pin plan), 1 step more

"List each bus of the board with its parts: the I2C address of each from its address pins and its datasheet's page,
the select line of each SPI part. No address and no select stands 2 times. State each connector that carries the bus
in `buses.json`. `workcenter erc --strict` holds the list."

## ROUTING.md

"2 parts answer at 1 address, or `not judged: bus`": the board-gates skill, "2 parts on 1 bus".

## STATUS.md

| Item | State | Evidence |
|---|---|---|
| 1 address, 1 select, 1 driver to a part | done | `tools/busaddr.py` in the ERC gate. 72 tests in `tests/test_busaddr.py`: 63 on netlists with addresses worked out by hand from the datasheets of the 18-entry table, 9 through `workcenter erc` and `design` on 6 fixtures. |

`tests/test_references.py::test_every_document_a_rule_of_the_repository_names_is_in_the_index` holds exact counts,
and each new rule file moves them: this check adds rules/buses/addresses.json with 17 documents. Add up the counts
of every branch when they meet.

## DEVLOG.md

The ERC gate reads each bus from the netlist. The address of a part is its datasheet's table read against the nets
of its address pins. A part whose address nothing gives is `not judged` only beside another part that can answer.
Sweep of 2026-12-24: every fixture and the newest version of every example. No true fault. 2 example projects have a
line that is not judged, and each is right: ring-mouse v0.5's motion board (what J2 joins) and
universal-controller v0.3 (DS1, a display in no table).
