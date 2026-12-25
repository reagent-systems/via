---
name: Layout-lock
description: Keeps a layout a person or a review accepted when the board is generated again - each part's place, angle and side, and a net's copper, read from the board file (a board edited by hand in KiCad too) into design.lock.json beside the design file, held by every later workcenter design, and refused with the reason when the part, its footprint or a rule no longer allows it.
---

# Layout lock

`workcenter design` writes the board from `design.py` again, so a part moved by hand in KiCad goes back on
the next run. A lock keeps it: `design.lock.json` beside `design.py` holds each accepted place and each
accepted net's copper, and every command that loads the design holds to it (`tools/layoutlock.py`).

## When

- A person moved, turned or flipped a part in KiCad, or drew a track there, and the change must stay.
- A review accepted a placement, and a later change elsewhere must not move it.
- `workcenter design` prints a line that starts `lock:`.

## Lock what was accepted

1. Save the board in KiCad. What is not saved is not read; the command says so when KiCad has the board open.
2. Do not run `workcenter design` before the lock: it writes the board over.
3. Lock:

```sh
workcenter lock <project> U1 C1 C2 --note "loop reviewed"   # these parts, as the board has them
workcenter lock <project> --net SW                          # all of net SW's copper on the board
workcenter lock <project>                                   # every part, and each track and via locked in KiCad
workcenter lock <project> --list                            # what is locked; writes nothing
workcenter unlock <project> C2 --net SW                     # give these up; --all for every lock
```

4. Read the line `not locked, and the next design moves N: ...`: each part named stands elsewhere on the
   board than the design puts it. Lock it too, or let it go.
5. Commit `design.lock.json` with the board. It holds 1 line for a part and 1 for a track.

`lock` first loads the design with the new locks, then runs KiCad's DRC on the board the design would write.
A place that breaks a rule is refused with the rule's name, and nothing is written. With no KiCad nothing is
judged: exit 2, nothing written.

## What holds a lock

| Step | What it does with a lock |
|---|---|
| `Design.add` | The part stands at its accepted place, so a hand track drawn from `pad_at` follows it. |
| `placer.place` | The part is fixed, `rules.free` or not. Free parts keep their pads off accepted copper. Both are in the placement cache's key. |
| The router | Accepted copper is hand copper, which every router keeps. A net with all its copper locked replaces what the design draws on it. Name the net in a class with `route="hand"` to have the router add nothing to it. |
| The guard | A route of the same design and the same locks that leaves the board worse is not kept. A changed lock is another placement, and the 2 boards are not compared. |
| After the write | The board is read back: a locked part or track that is not where it was locked is red. |

## When a lock cannot be kept

`design` prints 1 `lock:` line for each, exits 1 and writes nothing.

| Line says | Do |
|---|---|
| the design has no such part any more | `workcenter unlock <project> REF`. |
| its footprint was A and is B now, or the pads or the courtyard changed | `unlock` it, run `design`, look at the new place, and lock it again. |
| a pad moved under the copper | Lock the net again from a board that has the new copper, or `unlock --net` it. |
| a rule: `courtyards_overlap`, `clearance`, `shorting_items`, `hole_clearance`, `copper_edge_clearance`, `items_not_allowed` | Move the other part in the design file, or `unlock` this one. The line names both. |
| the design's rule (`near`, `edge`, `side`, `rotations`, `courtyards`, ...) | The design states a placement rule the accepted place breaks. Change the rule or the lock. |

A `lock note:` line stops nothing: the part's value or nets changed since it was accepted (a renumbered design
can hold another part under the name), or an accepted gap is under the room the placer keeps by itself.

Never edit `design.lock.json` by hand to make a refusal go away, and never delete it: `unlock` names what is
given up.

## Not held

- Pours. A zone is the design's own (`d.zone`).
- Arc tracks and blind, buried or micro vias: `lock` refuses a net that has one.
- A designator's place: `d.designator` fixes it in the design file.
