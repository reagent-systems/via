---
name: Feasible
description: Says whether a product can exist before any design work - writes its power sources, loads, runtime, size, interfaces and environment into feasibility.json and runs `workcenter feasible`, which answers FEASIBLE, or INFEASIBLE with what is required, what is available, the shortfall as a factor and ranked relaxations with their costs, each limit with its document and page.
---

# Feasible

Some products no design can meet: 5 kW from a USB-C port. This check finds
them in milliseconds, before a part is chosen.

## When

- A new product: before `workcenter new`.
- `workcenter next` names `feasibility.json`.
- The product's power, runtime, size or environment changes.

## Steps

1. Write `feasibility.json` in the project's folder with the Write tool.
   Copy the nearest of `tests/feasibility/*/feasibility.json` in Via and
   change it. `rules/feasibility/README.md` says what each key means, and
   `workcenter feasible --list` prints the names the tables hold.
   - Write what the owner said. Do not make up a number: ask for it.
   - Ask for a motor's stall current, from its maker's sheet. If the
     driver holds the current, write `limit_amps` too.
   - Put a wish (cost, "as small as possible") under `soft`.
   - A connector or a cell the table lacks goes in as an object with its
     maker's sheet and page under `sheet`.
2. Run `workcenter feasible <project>`.
3. Act on the first line:
   - `FEASIBLE` (exit 0): go to `workcenter next <project>`. Each
     `guide` line is a condition the design keeps, such as a 5 A cable.
     `left:` is what the converters may lose: when it is under what
     they lose, state each load's `efficiency` and run again.
   - `INFEASIBLE` (exit 1): show the owner the report as printed. The
     owner picks the relaxation, not you. Write it into
     `feasibility.json` and go to step 2. `--json` holds the changed spec
     of each relaxation under `spec`. A line that ends `still short`
     needs a second one.
   - `feasible: <place>: <reason>` (exit 2): the spec was not judged.
     Mend the key the line names.

## Done when

`workcenter feasible <project>` prints FEASIBLE and exits 0. That says no
limit forbids the product. The gates judge the design.
