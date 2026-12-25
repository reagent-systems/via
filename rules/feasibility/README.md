# The feasibility limits

`workcenter feasible <spec>` checks a product's spec against `limits.json` before any design work. Each
row names its document by its id in `rules/references/index.json` and the page the number stands on.
`relaxations.json` holds the ways out in rank order. `spec.schema.json` is the spec's JSON Schema.

A check is a necessary condition. INFEASIBLE holds whatever the design. FEASIBLE says that no limit
here forbids the product; it does not say that a design exists.

## The spec, `feasibility.json`

| Key | What it states |
|---|---|
| `product` | 1 line of text |
| `sources` | Where the power comes from; every one gives at once. 1 of 3 shapes, below |
| `loads` | What takes it. 1 of 4 shapes, below. Each has `name`, and may have `count` (default 1), `duty` (the share of the time it is on, default 1) and `efficiency` (of the converter that feeds it, default 1: no loss) |
| `runtime_h` | The hours 1 charge must last with no other source |
| `size` | The product's `w_mm`, `h_mm` and `d_mm`. With `heat_w`, `board_celsius` and an environment, still air's share of the heat is given as guidance |
| `interfaces` | Each `name`, `interface` (a row of the table) and the `mbps` it must carry |
| `environment` | `celsius`: [least, greatest] of the air |
| `converters` | Each `name`, `topology` and `watts`, for the makers' guidance on topologies |
| `soft` | Wishes, each a text. A wish named `energy`, `size` or `rate` bends that check: its shortfall is printed and turns no verdict. `power`, `battery-power`, `voltage` and `temperature` never bend |

A source: `{"name", "port"}` (a USB row; may have `count`, and `limit_w` when the source is known to give
less), `{"name", "kind": "dc", "volts", "amps"}` (`volts` is the least of the input, `volts_max` the
greatest) or `{"name", "kind": "battery", "cell", "series", "parallel"}`. Each may name its
`connector` and how many `contacts` of a pole share the current: the connector then holds the source to
its rated current.

A load: `{"name", "watts"}`, `{"name", "volts", "amps"}`, `{"name", "port"}` (a USB port the product
feeds, at its full power) or `{"name", "motor": {"volts", "stall_amps", "limit_amps"}}`. A motor is
taken at its stall current, or at the current its driver holds it to. A motor with neither is refused.

`connector` and `cell` take a row of the table by name, or an object of the spec's own with the same
numbers and a `sheet`: the maker's document and page they were read from.

## The checks

| Check | Required | Available |
|---|---|---|
| `power` | every load on at once, over its efficiency | the sum of the sources, each held by its connector |
| `battery-power` | the same | the batteries alone, when `runtime_h` is stated beside another source |
| `energy` | the loads with their duty, times `runtime_h` | the cells' least energy |
| `voltage` | `volts_max` | the connector's rated voltage |
| `temperature` | the environment | the connector's range, the cell's discharge range |
| `size` | the cells' volume at their greatest dimensions | `w_mm` x `h_mm` x `d_mm` |
| `rate` | `mbps` | the interface's signaling rate, before its coding |

The shortfall is a factor. A temperature's shortfall is in degrees: a ratio of 2 Celsius temperatures
says nothing.

Guidance (`guide` lines) turns no verdict: a cable a USB level needs, the range a cell takes charge in, a
topology past the power its maker's note gives it, heat past what still air takes (the first-order figure
of `rules/copper/materials.json`).

## The documents, read on 2026-12-24

| Rows | Document | Where |
|---|---|---|
| `usb-2.0` | USB 2.0 | section 7.2.1, page 171; table 7-7, page 178; section 4.2.1, page 17 |
| `usb-3.2`, `usb-3.2-gen1` to `gen2x2` | USB 3.2 Revision 1.1 | section 11.4.1, page 463; sections 3.2.1 to 3.2.1.2, pages 20 and 21 |
| `usb-c-1.5a`, `usb-c-3a` | USB Type-C Release 2.5 | table 4-20, page 227 |
| `usb-pd-spr`, `usb-pd-epr` | USB Power Delivery Release 3.3, Version 1.0, October 16, 2026 | pages 22, 31, 39 and 44; tables 3.1 and 3.2, page 41 |
| `usb4105` | GCT, USB4105 product specification, Rev A3 | section 4, page 2 |
| `jst-ph`, `jst-xh`, `jst-vh` | JST, ePH, eXH, eVH | page 1, at the wire gauge each row names |
| `inr-21700-p45b`, `inr-18650-p28a` | Molicel, product data sheets | page 1 |
| `boost`, `flyback` | onsemi SMPSRM/D, Rev. 4 | pages 8 and 9 |

The text of the 3 JST sheets is in fonts most readers do not map: it was read by shifting each code by 31.

## What is not held

- A barrel jack and a screw terminal. Same Sky's sheets differ in bytes on each download, so no SHA256
  holds one, and Wuerth's site refuses Via's name. State the connector in the spec with its `sheet`.
- A LiFePO4, nickel or lead cell. State the cell in the spec with its `sheet`.
- A power range for buck, forward and bridge converters: the note gives those as a picture with no numbers.
- The note's rule that an input over 42.5 V needs isolation: it is a safety rule that depends on the
  product, and the safety standard behind it is paid.
