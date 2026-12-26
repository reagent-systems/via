#!/usr/bin/env python3
"""guide — the one next step for a project.

A project goes from a design file to fabrication outputs through a fixed order of steps, each with a
command and a check of its own. `workcenter next <project>` reads what is on disk and names the first
step that is not done: what to do, the command, why, what to read, and when the step is done. The
answer asks no judgement of its caller, so a person or an agent of any size follows the same path:

    NEXT       Run the gates.
    RUN        workcenter gates boards/psu
    WHY        build/gates.json is older than sim/ripple.cir
    READ       .claude/skills/board-gates/SKILL.md, "Steps"
    DONE WHEN  the last line starts with GREEN

The order: the path (a folder, or a KiCad file that names its project), the project's files, the
toolchain, the design file against the KiCad files it generates, a board with nets that hold no copper
(routed before the gates), the gates' report (run again when any
input is newer, or when it is from a run without an engine), the first failure of the first red gate,
the first warning of a GREEN run, the verification package when the project has one. A failure or a
warning is answered from HINTS: the fix this workcenter's skills give for that kind of line.

A reader runs every RUN line as written, so a RUN line is 1 command a shell takes, and an answer with
no such command has none. Each sentence of an answer is 1 instruction of at most 20 words
(ee-agent-kit/docs/STYLE.md, rules 1 and 2). The command writes nothing.

Standard library only. `tools/workcenter` supplies the engines' names, `find_project` and the verdicts.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import hostos  # tools/hostos.py, beside this file: the installer each system runs, its shell's quoting

# The documents this file cites, by their ids in rules/references/index.json (`workcenter references rules`).
CITES = {"ti-spra953d": "section 1.2, figure 1-1, page 3: a 2s2p theta_ja as little as half the 1s one"}

# The workcenter's checkout, whose installer a hint names: the CLI's SRC_DIR, found the same way.
SRC_DIR = Path(__file__).resolve().parent.parent

GATES = ".claude/skills/board-gates/SKILL.md"
DESIGN = ".claude/skills/board-design/SKILL.md"
SIMULATE = ".claude/skills/simulate/SKILL.md"
VERIFICATION = ".claude/skills/verification/SKILL.md"
RATINGS = ".claude/skills/ratings/SKILL.md"
PROCUREMENT = ".claude/skills/procurement/SKILL.md"
LEGEND = ".claude/skills/legend/SKILL.md"
CLAIMS = f'{VERIFICATION}, "What the README says"'
MOUNTING = f'{GATES}, "Mounting holes"'
ISOLATION = f'{GATES}, "Isolation"'
HIGHSPEED = ".claude/skills/highspeed/SKILL.md"
FABRICATION = ".claude/skills/fabrication/SKILL.md"
PINS = f'{GATES}, "pins.json"'  # what a project states for the checks of what nobody declares
POWER_UP = 'rules/README.md, "The power-up check, by part"'
INPUT_SUFFIXES = (".kicad_sch", ".kicad_pcb", ".kicad_pro", ".kicad_dru")
# EXPORT holds the parts list to the board, DRC a mounting hole to mounting.json, and ERC's and DRC's own
# checks the pins to pins.json and the supplies to power.json.
INPUT_NAMES = ("design.py", "parts.csv", "bom.json", "mounting.json", "pins.json", "power.json")
# A file of these names its project, as `find_project` reads it. Any other file is inside a project.
PROJECT_FILES = (".kicad_pro", ".kicad_sch", ".kicad_pcb")
# A path that is not there and ends like these is a file's name: a folder made under it is no project.
FILE_SUFFIXES = (*PROJECT_FILES, ".cir", ".json", ".py")
RULE = "A bound, a rule or a requirement is never changed to pass: the design changes."

# A failure or warning line, as `gate: line`, and the fix for its kind: (pattern, what to do, what to
# read). The first pattern that matches answers; the last one matches everything.
HINTS: list[tuple[str, str, str]] = [
    # hook, tools/bringup.py: a rail of the board no meter can be put on.
    (
        r"^bringup: ",
        "Put a test point on the net the line names, with its mask open and no part over it. Route the "
        "board again.",
        '.claude/skills/bringup/SKILL.md, "A rail with no pad"',
    ),
    # `workcenter ratings`: its lines begin with their status, and a file it does not take with its name.
    (
        r"^ratings: .*no facts for ",
        "Write the part's facts from its datasheet. `workcenter ratings <project> --facts-skeleton <REF> "
        "--out library/facts/<part>.json` writes the entry to fill.",
        f'{RATINGS}, "Steps"',
    ),
    (
        r"^ratings: .*can put a voltage on ",
        "A connector's pin. A source behind it: state the net under `nets`. A load: state its `amps` "
        "under `parts`.",
        f'{RATINGS}, "Steps"',
    ),
    (
        r"^ratings: not judged .*its facts hold no voltage rating",
        "Add `volts` to the capacitor's facts from its datasheet. With no datasheet in `library/`, "
        "get it first.",
        f'{RATINGS}, "A part\'s facts"',
    ),
    (
        r"^ratings: not judged .*its facts hold no current rating",
        "`ratings.json` states a current through the part. Add the rating to the part's facts from its "
        "datasheet. It is `amps_forward` for a diode, `amps_drain` for a transistor and `amps` for a "
        "ferrite or a switch.",
        f'{RATINGS}, "A part\'s facts"',
    ),
    (
        r"^ratings: not judged .* and has no facts",
        "Write the facts of the part the line names. `workcenter ratings <project> --facts-skeleton "
        "<REF> --out library/facts/<part>.json` writes the entry to fill.",
        f'{RATINGS}, "Steps"',
    ),
    (
        r"^ratings: not judged .*accepts a failure of .* is not judged now",
        "Give that part what its own `not judged` line asks for. The acceptance then meets its "
        "failure again.",
        f'{RATINGS}, "Steps"',
    ),
    (
        r"^ratings: not judged .*no source holds ",
        "No source the command knows holds the net. State the net in `nets`, or correct the facts of "
        "the part that drives it. For a net behind a sense resistor, state the resistor's current "
        "under `parts`.",
        f'{RATINGS}, "Steps"',
    ),
    (
        r"^ratings: not judged ",
        "Give the command what the line says is missing: a fact, a net's voltage or a load's current.",
        f'{RATINGS}, "Steps"',
    ),
    (
        r"^ratings: fail .*stands forward between 2 sources",
        "Turn the diode, or take 1 of the 2 sources off its nets. Nothing limits its current as drawn.",
        f'{RATINGS}, "How the command reads a circuit"',
    ),
    (
        r"^ratings: fail .*number the pins differently",
        "Hold the facts and the symbol to the datasheet's package drawing. An entry's pin numbers are "
        "the symbol's. A symbol that is wrong is a fault of the design.",
        f'{RATINGS}, "A part\'s facts"',
    ),
    (
        r"^ratings: fail .*accepts a failure of ",
        "Take that entry out of `accepted` in ratings.json: nothing fails there now.",
        f'{RATINGS}, "ratings.json"',
    ),
    (
        r"^ratings: fail ",
        "Change the design until the stress holds: a part with a higher rating, a lower voltage, a "
        "smaller load. Never change a fact, a net's voltage or a pack to pass.",
        f'{RATINGS}, "Steps"',
    ),
    # a refusal names the file first: a parts file's row, the schematic, the output folder, ratings.json
    # a name may hold a space ("My Board"), never a colon
    (
        r"^ratings: [^:]+\.csv:\d+: ",
        "Give the row of the parts file every field its header names, an empty one where nothing is "
        "known. `procure` and `sources` read the same file.",
        f'{RATINGS}, "Inputs"',
    ),
    (
        r"^ratings: [^:]+\.csv: ",
        "The parts file cannot be read, for the reason the line gives. It is not there, it is not UTF-8, "
        "or its CSV is broken. Name the file with `--parts`, or save it as UTF-8 CSV.",
        f'{RATINGS}, "Inputs"',
    ),
    (
        r"^ratings: [^:]+\.kicad_sch: ",
        "The netlist kicad-cli exports from the schematic holds what the line names. Correct the schematic "
        "in its design file and regenerate it, then run `workcenter erc` on it.",
        f'{RATINGS}, "Inputs"',
    ),
    (
        r"^ratings: (--out \S|(/[^:]*)?build: )",
        "The run cannot make its output folder there: a file stands in its place, or the folder cannot be "
        "written. Name another folder with `--out`, or move the file.",
        f'{RATINGS}, "Steps"',
    ),
    (
        r"^ratings: ratings\.json: ",
        "Correct the file at the place the line names. Each key of ratings.json is in the skill.",
        f'{RATINGS}, "ratings.json"',
    ),
    (
        r"^ratings: \S+\.json: ",
        "Correct the file at the place the line names. The skill has every key.",
        f'{RATINGS}, "A part\'s facts"',
    ),
    (r"^ratings: ", "Read build/ratings/report.md and act on its first line.", f"{RATINGS}"),
    # The checks of what nobody declares (tools/powerfile.py names the 4), by each line's id.
    (
        r"^(erc|drc): power\.json: ",
        "Correct power.json at the place the line names: 1 part for each check, under the check's id.",
        f'{GATES}, "What nobody declares"',
    ),
    (
        r"^erc: input-protection: not run: ",
        "Correct power.json at the place the line names.",
        f'{GATES}, "What nobody declares"',
    ),
    (
        r"^erc: input-protection: not judged: .*nothing says what stands behind it",
        'Say what feeds the connector in power.json, under "input-protection". Another board of the '
        "product: the entry on the line. A cell, an adapter or a cable: name it, and fit the protection "
        "the line names.",
        f'{GATES}, "What nobody declares"',
    ),
    (
        r"^erc: input-protection: ",
        "Do the step the line ends with, in the design file. Then regenerate the schematic. State a fact in "
        "power.json only from its document, with the page.",
        f'{GATES}, "What nobody declares"',
    ),
    # power-sequence: the lines of tools/powerseq.py, each of which ends in its own step.
    (
        r"^erc: power-sequence: (usb|source|fuse|switch|order|backfeed|stated): not judged",
        "Read the value from the datasheet the line asks for. "
        'State it in power.json, in the project folder, under "power-sequence", with that document as its '
        "source.",
        "rules/power/README.md",
    ),
    (
        r"^erc: power-sequence: not run: ",
        "Correct power.json at the place the line names.",
        "rules/power/README.md",
    ),
    (
        r"^erc: power-sequence: (usb|source|fuse|switch|order|backfeed|stated): ",
        "Change the design as the end of the line says, then regenerate the board.",
        "rules/power/README.md",
    ),
    (
        r"^erc: pin_not_connected",
        "Wire the pin, or place a no-connect flag on it.",
        f'{GATES}, "Common violations"',
    ),
    # The checks of what nobody declares: each line starts with its check's id (tools/pinsfile.py).
    (
        r"^(erc|drc): pins\.json",
        "Correct pins.json at the place the line names: 1 part for each check, under the check's id.",
        PINS,
    ),
    (
        r"^erc: floating-inputs: .*: not judged: ",
        "Open the datasheet of the part the line names, never another family's, at the pin's row. State what "
        "it says of the pin with its page, where the line says. Where it asks for a level, add the resistor.",
        PINS,
    ),
    (
        r"^erc: floating-inputs: ",
        "Hold the input: add the resistor the line names to the design file and regenerate. Where the "
        "datasheet gives the pin its own pull, state it with its page, where the line says.",
        PINS,
    ),
    (
        r"^erc: power-up-state: not judged",
        "Hold the pin with a resistor to a rail, in the design file. Its datasheet may say the part holds "
        'it inside. Then write that, with the page, in pins.json under "power-up-state".',
        POWER_UP,
    ),
    (
        r"^erc: power-up-state: pins\.json",
        "Correct pins.json at the entry the line names.",
        PINS,
    ),
    (
        r"^erc: power-up-state: ",
        "Do the last sentence of the line in the design file and write the schematic again. Never write a "
        "level in pins.json that the board does not want.",
        POWER_UP,
    ),
    (
        r"^erc: bus-addresses: ",
        "Do what the end of the line says. Wire the pin it names in the design file, and regenerate the "
        "board. State in pins.json only what the schematic cannot say.",
        PINS,
    ),
    (r"^erc: power_pin_not_driven", "Add a PWR_FLAG symbol to the net.", f'{GATES}, "Common violations"'),
    # firmware-pins: the lines of tools/firmwarepins.py, a part of the ERC gate
    (
        r"^erc: firmware pins: not judged: ",
        "Write the 1 thing the line asks for: the firmware's pin map, or a statement in firmware-pins.json.",
        'rules/firmware/README.md, "What the check asks"',
    ),
    (
        r"^erc: firmware pins: ",
        "The firmware and the schematic differ on the pin the line names. Correct the one that is wrong: the "
        "firmware's pin map, or the net in the design file.",
        'rules/firmware/README.md, "What the check asks"',
    ),
    (r"^erc: lib_symbol", "Update the symbol from its library.", f'{GATES}, "Common violations"'),
    # logic-levels (tools/logiclevels.py): each line names the part, the net, the limit and its fix.
    (
        r"^erc: logic-levels: not judged: ",
        "Write what the line asks for, from the part's datasheet or the project's own requirement: "
        "nothing else gives it. Never state a level or a voltage no document holds.",
        "rules/logic/README.md",
    ),
    (
        r"^erc: logic-levels: not run: ",
        "Correct the file the line names, at the place it names.",
        "rules/logic/README.md",
    ),
    (
        r"^erc: logic-levels: ",
        "Do what the line ends with, in the design file. That is a pull-up, a level shifter, or a part whose "
        "input reads the driver's high. Then regenerate and run the gates again. Never state another level.",
        "rules/logic/README.md",
    ),
    (
        r"^erc: simulation_model_issue",
        "KiCad cannot load the model a part names. The fault is the file, the name in it, or a node of "
        "its pin map. Correct the part's d.sim() in the design file. A part outside the simulation gets "
        "a d.no_sim() with the reason. Regenerate the KiCad project after the change.",
        f'{DESIGN}, "Steps"',
    ),
    (
        r"^design: sim: ",
        "Correct what the design file says about that part's simulation. A d.sim() names every pin "
        "number of the symbol in `pins`. Each pin maps to a node of the model, or to None. The d.sim() "
        "names every node of the model once. Its library path starts at the design's folder. A part "
        "outside the simulation gets a d.no_sim() with the reason.",
        f'{DESIGN}, "Steps"',
    ),
    (
        r"^design: pull: ",
        "Hold the net at a level with a resistor to a rail, or name it in d.defined_nets with why.",
        f'{DESIGN}, "Steps"',
    ),
    (
        r"^design: via: ",
        "Move the via, or give it a size the board's rules allow.",
        f'{DESIGN}, "Steps"',
    ),
    (
        r"^design: file: ",
        "Correct the design file as the line says: it names what to write.",
        f'{DESIGN}, "Steps"',
    ),
    (
        r"^design: part: .*every pad lies outside the outline",
        "Write the part's pcb_at in board coordinates, from the corner the line names.",
        f'{DESIGN}, "Steps"',
    ),
    (
        r"^design: part: ",
        "Move the part out of the area the design keeps parts out of.",
        f'{DESIGN}, "Steps"',
    ),
    (
        r"^drc: clearance",
        "Move the track or the pad apart; check the net class clearance.",
        f'{GATES}, "Common violations"',
    ),
    (r"^drc: track_width", "Widen the track to the net class minimum.", f'{GATES}, "Common violations"'),
    (
        r"^drc: unconnected_items",
        "Route again: `design --route` takes the default router, auto. If a connection stays open, follow "
        "its open: line (placement or class). Draw a link by hand only for a net of a hand class.",
        f'{GATES}, "Common violations"',
    ),
    (
        r"^drc: (schematic_parity|.*parity)",
        "The board differs from the schematic. Regenerate both from the design file.",
        f'{GATES}, "Common violations"',
    ),
    (r"^drc: courtyards_overlap", "Move the footprint.", f'{GATES}, "Common violations"'),
    (r"^drc: silk", "Move the silkscreen text off the copper or the edge.", f'{GATES}, "Common violations"'),
    # swapped-signals: the ERC gate's part in tools/signals.py; its lines end with the step that fixes them
    (
        r"^erc: swapped-signals: (not judged: )?pins\.json",
        "Correct the entry of pins.json the line names. Each key is in the file named under READ.",
        PINS,
    ),
    (
        r"^erc: swapped-signals: not judged: ",
        "Read the pin's function in its datasheet, or in the firmware that sets it. Correct the net in the "
        "design file where they differ. Then state the pin in pins.json with that document.",
        PINS,
    ),
    (
        r"^erc: swapped-signals: ",
        "Correct the nets the line names in the design file. Then write and route the board again.",
        f'{DESIGN}, "Steps"',
    ),
    (  # battery-safety (tools/battery.py)
        r"^erc: battery-safety",
        "Do what stands after `Fix:` on the line. Change the circuit in the design file. Write in "
        "power.json, under \"battery-safety\", only what the cell's or the part's datasheet says.",
        'rules/battery/README.md, "power.json"',
    ),
    (
        r"^drc: legend (size|overlap|hidden|nearest|direction|not judged): ",
        "Move or enlarge the text the line names in the design file. "
        "For a designator, set `d.place_designators = True` and write the board again.",
        f'{LEGEND}, "Steps"',
    ),
    (  # return-paths
        r"^drc: return path (gap|via|not judged|not run)\b",
        "A fast net has no whole ground under it. The line's last sentence says the fix. Pour ground "
        "under the track, move what cuts the plane, or add a ground via. Edit the design file, then "
        "route the board again.",
        f'{HIGHSPEED}, "Steps"',
    ),
    (  # copper-defects (tools/copperdefects.py)
        r"^drc: copper[: ]",
        "Do what the end of the line says to the copper it names. It is a `d.track`, a `d.via` or a "
        "`d.zone` of the design file. A track the router drew: route again, or draw that link by hand.",
        f'{GATES}, "Common violations"',
    ),
    (
        r"^drc: hole (\S+|cutout \S+): \S+ is a mounting hole and the project does not say",
        "Place the hole with `d.mounting_hole()` in the design file: it writes the entry and keeps copper "
        "off it. A board with no design file: write the entry in mounting.json.",
        MOUNTING,
    ),
    (
        r"^drc: hole .*(is not filled, so its distance|check not run)",
        "Fill the zones: run `workcenter design` on the design file, or press B in KiCad and save. For a "
        "check that did not run, follow its line, then `workcenter doctor`.",
        MOUNTING,
    ),
    (
        r"^drc: hole mounting\.json",
        "Correct mounting.json at the entry the line names. In a design, correct the call "
        "`d.mounting_hole()` and write the board again.",
        MOUNTING,
    ),
    (
        r"^drc: hole ",
        "Keep the copper the line names off the hole. In a design, place a mounting hole with "
        "`d.mounting_hole()`, or draw a `d.keepout(..., pours=True)` round another hole. Never name a "
        "smaller fastener than the one that is used.",
        MOUNTING,
    ),
    # The mechanical checks of the DRC gate (tools/mechfile.py names their part of mechanical.json). A line
    # that asks for a statement, then the line of each check that names a fault.
    (
        r"^drc: (footprint-drawing|polarity): not run\b",
        "Correct the file the line names: the board, parts.csv, or a drawing under library/packages. "
        "Then run the gates again.",
        f'{GATES}, "The mechanical checks"',
    ),
    (
        r"^drc: (part-clearance|access|edge-hole|solderability|assembly):? "
        r"(not run|stated|statement)\b|^drc: mechanical\.json",
        "Correct mechanical.json as the line says. Each check reads its part of the file, under its own id. "
        "Where the file and the board disagree, the maker's drawing decides.",
        f'{GATES}, "The mechanical checks"',
    ),
    (
        r"^drc: (part-clearance|access|edge-hole|assembly) not judged\b",
        "Write the fact the line asks for in mechanical.json beside the board, under the id the line names. "
        "Take each number and each side from the part's drawing. Never state a thing to pass.",
        f'{GATES}, "The mechanical checks"',
    ),
    (
        r"^drc: footprint-drawing: not judged: ",
        "Give the part its row in parts.csv with its MPN. For a part Via holds no drawing of, write "
        "library/packages/<maker>-<package>.json from the maker's package drawing.",
        f'{RATINGS}, "A package drawing"',
    ),
    (
        r"^drc: footprint-drawing: ",
        "Take the footprint drawn for the part's package, or order the part in the package of this "
        "footprint. Then generate the board again. The line names the drawing.",
        f'{GATES}, "The mechanical checks"',
    ),
    (
        r"^drc: polarity (missing|hidden|wrong pin|zero|levels|not judged): ",
        "For `wrong pin`, compare the pin numbers of the symbol, the footprint and the datasheet first. "
        "Give the part the KiCad library's footprint, whose silkscreen marks the pad. "
        "Or print the mark beside the pad with `d.text`, clear of every part.",
        f'{GATES}, "The mechanical checks"',
    ),
    (
        r"^drc: part-clearance height: ",
        "Take a lower part, move it to the other face, or give the enclosure more space there.",
        f'{GATES}, "The mechanical checks"',
    ),
    (
        r"^drc: part-clearance (off-board|overhang|edge|blocked|plugs|bodies|leads): ",
        "Move the part in the design file by the distance the line gives. Then route the board again.",
        f'{GATES}, "The mechanical checks"',
    ),
    (
        r"^drc: access ",
        "In the design file, move or turn the part the line names. Its mouth stands at an edge the user "
        "reaches, and nothing stands before it or over it. Then route again with `design --route`.",
        f'{GATES}, "The mechanical checks"',
    ),
    (
        r"^drc: edge-hole ",
        "Do what the line says after `Fix:` in the design file. Then route and fill the board again.",
        f'{GATES}, "The mechanical checks"',
    ),
    (
        r"^drc: solderability (relief|tombstone|paste|via|judged)\b",
        "Do what the line's last sentence says, in the design file. Then route and fill the board again.",
        f'{GATES}, "The mechanical checks"',
    ),
    (
        r"^(drc|export): .*assembly (mark|marks|local|sides|rails|edge|size|tooling): ",
        "Do what the line's last part says. The change goes into the design file or panel.json. "
        "mechanical.json states who assembles the board, and stays true.",
        f'{FABRICATION}, "Steps for marks, rails and tooling holes"',
    ),
    (  # the check debug-access, tools/debugaccess.py
        r"^drc: debug-access: ",
        "In the design file, bring each signal the line names to a connector or a Connector:TestPoint. "
        "Take off what loads it. Where the line asks for a statement, write it in pins.json.",
        PINS,
    ),
    (
        r"^drc: decoupling: not judged: ",
        "Give the schematic beside the board, or the value the line asks for. A part whose datasheet says "
        'otherwise is stated in pins.json under "decoupling", with the page.',
        PINS,
    ),
    (
        r"^drc: decoupling: ",
        "In the design file, add the capacitor the line asks for, or move it beside its pin. Then route "
        "the board again. Never state a distance no datasheet gives.",
        PINS,
    ),
    (  # current-paths (tools/currentpaths.py)
        r"^drc: current-paths: not run: ",
        "Correct power.json at the place the line names.",
        "rules/copper/README.md",
    ),
    (
        r"^drc: current-paths: not judged: ",
        "State what the line asks for, from the part's datasheet with its page. "
        'It goes in power.json, under "current-paths", as the line writes it.',
        "rules/copper/README.md",
    ),
    (
        r"^drc: current-paths: ",
        "Widen the track, add the vias or take the connector the line names, in the design file. Then "
        "route the board again.",
        "rules/copper/README.md",
    ),
    (
        r"^drc: hole (\S+|cutout \S+): \S+ is a mounting hole and the project does not say",
        "Place the hole with `d.mounting_hole()` in the design file: it writes the entry and keeps copper "
        "off it. A board with no design file: write the entry in mounting.json.",
        MOUNTING,
    ),
    (
        r"^drc: hole .*(is not filled, so its distance|check not run)",
        "Fill the zones: run `workcenter design` on the design file, or press B in KiCad and save. For a "
        "check that did not run, follow its line, then `workcenter doctor`.",
        MOUNTING,
    ),
    (
        r"^drc: hole .* screw passes it.* and the project does not say what goes through it",
        "Say what the hole is for. In a design, a screw's hole is `d.mounting_hole()`. A connector's peg, "
        "a window or a tooling hole is `d.no_fastener(<reference>, <why>)`. A board with no design file: "
        "write the entry in mounting.json.",
        MOUNTING,
    ),
    (
        r"^drc: hole .*(say `why` in its entry|: the source .* names no document)",
        "Write what the line asks into the hole's entry: `why`, or a `source`. A `source` names a document "
        "of the index or of library/sources.csv. In a design, both are arguments of `d.mounting_hole()`.",
        MOUNTING,
    ),
    (
        r"^drc: hole mounting\.json",
        "Correct mounting.json at the entry the line names. In a design, correct the call "
        "`d.mounting_hole()` and write the board again.",
        MOUNTING,
    ),
    (
        r"^drc: hole ",
        "Keep the copper the line names off the hole. In a design, place a mounting hole with "
        "`d.mounting_hole()`, or draw a `d.keepout(..., pours=True)` round another hole. Never name a "
        "smaller fastener than the one that is used.",
        MOUNTING,
    ),
    (
        r"^drc: isolation .*: the source .* names no document",
        "Name the document the distance or the rating was read from. Use its number when "
        "rules/references/index.json holds it. Else fetch it with `workcenter fetch`, which adds its row "
        "to library/sources.csv.",
        ISOLATION,
    ),
    (
        r"^drc: isolation .*(holds no copper and no metal|whether a screw of the chassis)",
        "Say what the chassis is. Write the entry of each screw's hole under `holes`, and the barrier's "
        "`edges` and `shells`. A group with no metal was not measured.",
        MOUNTING,
    ),
    (
        r"^drc: isolation .*(`bridges` does not name it|joins nothing across|in neither group)",
        "Take the part off the barrier, or name it under the barrier's `bridges`. There, give its reason, "
        "its rating and the rating's document. Put a net of neither group in the group it belongs to.",
        ISOLATION,
    ),
    (
        r"^drc: isolation (mounting\.json|.*(is no net of the board|in both groups|has no metal shell))",
        "Correct the entry of mounting.json the line names. In a design file, correct `d.isolation` and "
        "write the board again.",
        ISOLATION,
    ),
    (
        r"^drc: isolation (not judged|check not run)",
        "Fill the zones: run `workcenter design` on the design file, or press B in KiCad and save. For a "
        "check that did not run, follow its line, then `workcenter doctor`.",
        ISOLATION,
    ),
    (
        r"^drc: isolation ",
        "Move the copper the line names away from the barrier. Draw the zone's polygon further back, or "
        "a `d.keepout(..., pours=True)` over the strip on every layer. Never state a smaller distance "
        "than the document gives.",
        ISOLATION,
    ),
    (
        r"^drc: edge ",
        "Draw the pour or the track further in. `d.outline_polygon(<mm>)` gives a zone's polygon that far "
        "from the edge.",
        ISOLATION,
    ),
    (
        r"^drc: shell ",
        "Close the solder mask over the copper under the metal body, or move the copper out from under it. "
        "Correct `bodies` when the line names a pad the footprint lacks. Draw the body on the footprint's "
        "Fab layer when the line says it has none.",
        ISOLATION,
    ),
    (
        r"^sim: no sim/corners\.json",
        "Write sim/corners.json: the temperature range from the requirement it comes from and each part's "
        "tolerance from its datasheet. Copy templates/project/corners.json and fill every source.",
        f'{SIMULATE}, "Corners"',
    ),
    (
        r"^sim: the corners of sim/corners\.json were not run",
        "Run the gate without --nominal.",
        f'{SIMULATE}, "Corners"',
    ),
    (
        r"^sim: .*no measure moves with temperature",
        "Give the deck's parts their temperature behaviour. A resistor takes its coefficient from its "
        "datasheet: `R1 a b 10k tc1=100u`. Another part takes a model that carries temperature. The "
        "other way: set the deck's temperature to false in sim/corners.json, with why.",
        f'{SIMULATE}, "Corners"',
    ),
    (
        r"^sim: .*no tolerance covers",
        "Add the kind (R, C or L) or the part to tolerance in sim/corners.json, with its source.",
        f'{SIMULATE}, "Corners"',
    ),
    (
        r"^sim: .*which a corner cannot scale",
        "A corner scales the value `alter` sets only when the deck writes it as a number. Write that "
        "value as a number in the `alter` line.",
        f'{SIMULATE}, "Corners"',
    ),
    (
        r"^sim: .*which a corner cannot move",
        "Take that name out of tolerance.parts in sim/corners.json: no corner moves such a part. Write a "
        "value whose spread matters as a .param, and name the .param under tolerance.parts.",
        f'{SIMULATE}, "Corners"',
    ),
    (
        r"^sim: .*which no corner moves",
        "Write those parts in the deck, not in the file it includes. A corner reads the deck's own "
        "lines only.",
        f'{SIMULATE}, "Corners"',
    ),
    (
        r"^sim: .*in \.subckt \S+ is \d+ parts on the board",
        "Write each of those parts as its own element, outside the .subckt. A corner then moves each "
        "part on its own.",
        f'{SIMULATE}, "Corners"',
    ),
    (
        r"^sim: .*the worst case is searched",
        'Name monte_carlo in sim/corners.json with its runs and its seed: `"monte_carlo": {"runs": 100, '
        '"seed": 1}`. Its draws move the parts together.',
        f'{SIMULATE}, "Corners"',
    ),
    (
        r"^sim: .*is not printed at ",
        "The deck prints that measure as written and not at that corner. Read the corner's log under "
        "build/sim/corners/ at its first error line. Write the measure so it exists at every corner.",
        f'{SIMULATE}, "Corners"',
    ),
    (
        r"^sim: .*corners\.json: ",
        "Correct sim/corners.json as the line says.",
        f'{SIMULATE}, "Corners"',
    ),
    (
        r"^sim: .*: at .*(ran at|is not confirmed)",
        "The deck sets its own temperature in .control, so a corner cannot. Remove that line, or set the "
        "deck's temperature to false in sim/corners.json with why.",
        f'{SIMULATE}, "Corners"',
    ),
    (
        r"^sim: .*is held at its own temperature",
        "A part's line fixes its temperature (temp=27), so a hot or a cold run leaves it there. Remove "
        "the setting, or set the deck's temperature to false in sim/corners.json with why.",
        f'{SIMULATE}, "Corners"',
    ),
    (
        r"^sim: .*ngspice reads the value",
        "Write the value the way ngspice reads a number: 4.7k, not 4k7. It drops a digit after the scale "
        "letter and says nothing.",
        f'{SIMULATE}, "Steps"',
    ),
    (
        r"^sim: .*ngspice applies only the first parameter on the line",
        "Split the altermod line: 1 parameter to a line, each `altermod <model> <name>=<value>`. ngspice "
        "keeps the first parameter of a line and drops the rest without a word.",
        f'{SIMULATE}, "Corners"',
    ),
    (
        r"^sim: \S+?:\S+=None ",
        "The deck does not print that measure. Print it as `name = value`, or correct the name in the "
        "expect file. A complex value prints none: take its magnitude with vm().",
        f'{SIMULATE}, "Steps"',
    ),
    (
        r"^sim: .*the deck prints \S+ more than once",
        "Print each measure once: the gate holds every printed value to the bound. Give each further "
        "value a name of its own.",
        f'{SIMULATE}, "Steps"',
    ),
    (
        r"^sim: \S+?:\S+=\S+ at .* not in \[",
        "The circuit is inside its bound as written and outside it at that corner. Change the circuit: "
        f"a tighter part, another value, another topology. {RULE}",
        f'{SIMULATE}, "Corners"',
    ),
    (
        r"^sim: \S+?:\S+=\S+ not in \[",
        f"The circuit misses its bound. Change the values in the design, then the deck. {RULE}",
        f'{SIMULATE}, "Steps"',
    ),
    (
        r"^sim: .*ngspice exit",
        "ngspice did not run the deck to its end. Read the deck's log at its first error line; "
        "`Timestep too small` is a circuit ngspice cannot solve at that instant.",
        f'{SIMULATE}, "Steps"',
    ),
    (
        r"^sim: .*expect\.json: ",
        'Correct the expect file: each measure is {"min": n, "max": n} (one of them is enough) with its '
        "source.",
        f'{SIMULATE}, "Inputs"',
    ),
    (
        r"^sim: .*no bound in an expect file",
        "Write the deck's expect file: a bound for each value the deck exists to prove, with its source.",
        f'{SIMULATE}, "Inputs"',
    ),
    (
        r"^sim: .*ngspice: Warning: singular matrix",
        "A node has no path to ground at DC, so its voltage means nothing. Give it the path the real "
        "circuit has (the load, a bleed resistor), or remove the node.",
        f'{SIMULATE}, "Steps"',
    ),
    (
        r"^sim: thermal: .* junction \S+ C, over .*theta_ja on no board its facts name, taken 2 times",
        "The datasheet names no test board for theta_ja, so the gate takes it 2 times. A 2s2p figure is as "
        "little as half the 1s one (SPRA953D, section 1.2, figure 1-1, page 3). If the datasheet's thermal "
        "table names the JEDEC board, write it in `boards` with its page. "
        "The figure is then taken once. "
        "Otherwise take power off the part or choose a package with a lower RthetaJA. "
        f"Never delete a thermal figure the datasheet gives. {RULE}",
        f'{SIMULATE}, "A part\'s temperature"',
    ),
    (
        r"^sim: thermal: .* not held: its facts .* name no JEDEC board for ",
        "Write the board the datasheet's thermal table names for that figure (its footnote) in `boards`, "
        "with its page. SPRA953D bounds no other figure's board effect, so such a figure holds no part. "
        "Else give theta_ja, or state the temperature that figure starts from. Never "
        "delete a thermal figure the datasheet gives.",
        f'{SIMULATE}, "A part\'s temperature"',
    ),
    (
        r"^sim: thermal: .* junction \S+ C, over ",
        "The part runs past its derated junction limit at that corner. Take power off it, or choose a "
        f"package with a lower RthetaJA. Never narrow the corner. {RULE}",
        f'{SIMULATE}, "A part\'s temperature"',
    ),
    (
        r"^sim: thermal: .*which no row of sim/thermal\.json can name",
        "Give the part a number in parts.csv beside the schematic. Write a facts entry that names that "
        "number (the ratings skill). A row of sim/thermal.json names a part by its number, never by its "
        "symbol. Then write the part's row (step 3).",
        f'{SIMULATE}, "A part\'s temperature"',
    ),
    (
        r"^sim: thermal: \S+ not judged: .* give its part number in parts\.csv beside the schematic",
        "Give the part its number in parts.csv beside the schematic. The gate reads the number from that "
        "file alone. Then run the gate again; it asks for the part's row if its facts carry a thermal "
        "figure.",
        f'{SIMULATE}, "A part\'s temperature"',
    ),
    (
        r"^sim: thermal: .* is judged on facts that are not its own",
        "Write the board part's own number in its row of sim/thermal.json. That is the number parts.csv "
        "gives it, or the number its facts entry names. Never the number of another package or another "
        "part.",
        f'{SIMULATE}, "A part\'s temperature"',
    ),
    (
        r"^sim: thermal: \S+ of sim/thermal\.json is no fitted part of the board",
        "Write the row under the reference the board gives the part. If the part is not fitted, take the "
        "row out. If it is the only row, delete sim/thermal.json.",
        f'{SIMULATE}, "A part\'s temperature"',
    ),
    (
        r"^sim: thermal: which parts of the board carry a thermal figure is not judged: \S+ is not on PATH",
        "Install the toolchain: kicad-cli reads the schematic's parts. Run `{installer}`, then "
        "`workcenter doctor` prints ok. Then run the gate again.",
        "ee-agent-kit/docs/ENGINES.md",
    ),
    (
        r"^sim: thermal: .* not judged: its facts .* sim/thermal\.json names no row for it",
        "Write the part's row in sim/thermal.json, as the line gives it (step 3). Name the deck's measure "
        "that prints its power at every run, and where that power comes from. Print the power in a deck "
        "first if none does.",
        f'{SIMULATE}, "A part\'s temperature"',
    ),
    (
        r"^sim: (thermal: |.*thermal\.json: )",
        "Do what the line asks: write the part's thermal facts, print its power at every run, or correct "
        "sim/thermal.json.",
        f'{SIMULATE}, "A part\'s temperature"',
    ),
    (
        r"^sim: no sim/frequency-plan\.json",
        "Write sim/frequency-plan.json: every periodic source with its frequency and where that comes "
        "from, every resonance an .ac deck measured. Copy templates/project/frequency-plan.json.",
        f'{SIMULATE}, "The frequency plan"',
    ),
    (
        r"^sim: frequency plan: .*no overlap answers it",
        "A source and a resonance meet. Move the source's frequency or the resonance apart, or damp the "
        "resonance. If they still meet, write a deck that runs the source at the resonance. Bound the "
        "deck's result in its expect file. Name the deck under overlaps in sim/frequency-plan.json.",
        f'{SIMULATE}, "The frequency plan"',
    ),
    (
        r"^sim: frequency plan: .*which the plan does not name",
        "Name that source in sim/frequency-plan.json; a stimulus that is one event is written without a "
        "period.",
        f'{SIMULATE}, "The frequency plan"',
    ),
    (
        r"^sim: frequency plan: .*names no resonance",
        "Sweep each supply rail with an .ac deck. A 1 A AC current source at the load reads the rail's "
        "impedance in ohms. Name the peak under resonances in sim/frequency-plan.json.",
        f'{SIMULATE}, "The frequency plan"',
    ),
    (
        r"^sim: frequency plan: .*which no tolerance moves",
        "Give that deck its tolerances in sim/corners.json: the resonance then moves with its parts. A "
        "deck under `skip`, or with `tolerance` set to false, moves no part.",
        f'{SIMULATE}, "The frequency plan"',
    ),
    (
        r"^sim: .*is periodic and the deck gives its frequency as no number",
        "The plan reads the deck's text: it places a frequency only when the deck gives a number. Write "
        "the stimulus's period or frequency as a number. Write a PWL that repeats, or an expression of "
        "time, as a PULSE or a SIN.",
        f'{SIMULATE}, "The frequency plan"',
    ),
    (
        r"^sim: (frequency plan: |.*frequency-plan\.json: )",
        "Correct sim/frequency-plan.json as the line says.",
        f'{SIMULATE}, "The frequency plan"',
    ),
    (
        r"^sim: .*changed since its sources row",
        "A library file differs from its row in library/sources.csv. Restore the maker's file, or fetch "
        "its new revision and update the row. A maker's file is never edited.",
        "ee-agent-kit/PROCESSES.md, P27",
    ),
    (
        r"^sim: .*has no row in a library's sources\.csv",
        "Give the model its row: `workcenter fetch <url> --to library/<maker>/<file> --mpn <MPN> --row`.",
        "ee-agent-kit/PROCESSES.md, P27",
    ),
    (
        r"^verify: traceability: .* says PASS, .* is FAIL at ",
        "The requirement holds as the deck is written and fails at that corner. Change the design, or "
        "write FAIL in the row with its size and a proposed fix.",
        f'{VERIFICATION}, "Corners"',
    ),
    (
        r"^verify: REQ-\S+: judged as written only",
        "A requirement holds at every corner, and its deck ran none. Give the deck its corners in "
        "sim/corners.json. The line's last words say why it ran none.",
        f'{VERIFICATION}, "Corners"',
    ),
    (
        r"^verify: (REQ-\S+: (FAIL|OPEN)|.*no sim/corners\.json)",
        "A requirement is not met. FAIL: change the design. OPEN: produce the evidence the row names. "
        "No corners: write sim/corners.json.",
        f"{VERIFICATION}",
    ),
    (
        r"^claims: .*has no entry in claims\.json",
        "Give the sentence an entry in claims.json with the check that shows it. `workcenter claims "
        "<project> --init` writes each entry to fill. With no check, take the sentence out, or write in it "
        "that it is not verified.",
        CLAIMS,
    ),
    (
        r"^claims: .*says a board was built, measured or certified",
        "Name the check that was run (the gate, the deck) in the sentence. When a board was built, write "
        "build-record.json with who, when and each reading.",
        CLAIMS,
    ),
    (
        r"^claims: .*first section",
        "Write the status paragraph at the top of README.md. It says that the board is a design that has "
        "not been built. It names what stands behind the claims.",
        CLAIMS,
    ),
    (
        r"^claims: ",
        "Correct the sentence or its entry in claims.json as the line says. Evidence that fails means the "
        "sentence is wrong. Never loosen a bound to keep a sentence.",
        CLAIMS,
    ),
    (r"^verify: ", "Correct the verification package as the line says.", f"{VERIFICATION}"),
    # check bom-consistency: EXPORT's lines about the parts list (tools/bomcheck.py)
    (
        r"^export: bom: not judged: .*with no part number",
        "Choose a part for each line named. Write its row in parts.csv: the schematic's Value and "
        "Footprint, the maker and the maker's whole part number. A parts file kept elsewhere is named in "
        "bom.json, under `parts`.",
        f'{PROCUREMENT}, "Inputs"',
    ),
    (
        r"^export: bom: not judged: .*nothing Via holds gives the (package|value)",
        "Read the maker's document of the part. Write the number in bom.json, under `packages`, with its "
        "`package` and its `document`. Name the page there. A resistor, a capacitor or an inductor takes "
        "its `value` too.",
        f'{PROCUREMENT}, "Inputs"',
    ),
    (
        r"^export: bom: ",
        "Do what the line's last words say. Correct the parts file, or the design file and regenerate the "
        "board from it. A number, a package or a value is never written to pass.",
        f'{PROCUREMENT}, "Inputs"',
    ),
    (r"", f"Read the gate's report, then fix the design. {RULE}", f'{GATES}, "Steps"'),
]


@dataclass
class Step:
    """One answer of `next`."""

    next: str
    run: str = ""
    why: str = ""
    read: str = ""
    done_when: str = ""
    done: bool = False  # nothing is left to do


def hint(gate: str, line: str) -> tuple[str, str]:
    """What to do about a failure or warning line of a gate, and what to read. `{installer}` in a hint
    is this computer's install line (tools/hostos.py), as `next`'s install step prints it."""
    for pattern, do, read in HINTS:
        if re.search(pattern, f"{gate}: {line}"):
            return do.replace("{installer}", hostos.installer_command(SRC_DIR)), read
    raise AssertionError("the last hint matches every line")


def inputs_of(project) -> list[Path]:
    """The files a gates report is made from: when one is newer than the report, the report is stale."""
    found = [p for p in project.dir.iterdir() if p.suffix in INPUT_SUFFIXES or p.name in INPUT_NAMES]
    sim = project.dir / "sim"
    found += [p for p in sim.rglob("*") if p.is_file()] if sim.is_dir() else []
    import firmwarepins  # firmware-pins: the ERC gate reads the firmware's sources too

    found += firmwarepins.inputs(project.dir)
    import mechfile

    found += mechfile.files(project.dir)  # stated after the gates, mechanical.json asks for them again
    return sorted(found)


# The board file's text, as `unrouted` reads it: a quoted string (parentheses in it are no block), or a
# parenthesis. A block's head is the word after its parenthesis; a net is `(net 3 "GND")` in a pad,
# `(net 3)` or `(net "GND")` in a track, a via or a pour.
BOARD_TOKEN_RE = re.compile(r'"(?:[^"\\]|\\.)*"|[()]')
HEAD_RE = re.compile(r"[a-z_]+")
NET_RE = re.compile(r'\(net\s+(?:(\d+)\s*)?(?:"((?:[^"\\]|\\.)*)"\s*)?\)')
COPPER_HEADS = ("segment", "arc", "via", "zone")


def unrouted(pcb: Path) -> tuple[int, list[str]]:
    """The nets of 2 pads or more that hold no track, via or pour on the board, and their pads' count.
    A net with some copper is not named: whether it joins every pad is DRC's to judge."""
    # A byte that is not UTF-8 (a board saved by another tool) becomes U+FFFD: the nets are still told
    # apart, and `next` names a step rather than stopping on it.
    text = pcb.read_text(encoding="utf-8", errors="replace")
    names: dict[str, str] = {}
    pads: dict[str, int] = {}
    copper: set[str] = set()
    starts: list[int] = []
    for m in BOARD_TOKEN_RE.finditer(text):
        if m.group() == "(":
            starts.append(m.start())
        elif m.group() == ")" and starts:
            start = starts.pop()
            depth = len(starts)  # 1: a child of the board; 2: a pad of a footprint
            if depth not in (1, 2):
                continue
            head = HEAD_RE.match(text, start + 1)
            word = head.group() if head else ""
            if not (word == "net" and depth == 1 or word in COPPER_HEADS and depth == 1 or word == "pad"):
                continue
            net = NET_RE.search(text, start, m.end())
            if not net:
                continue
            if word == "net":
                names[net.group(1) or ""] = net.group(2) or ""
            elif word == "pad":
                name = net.group(2) if net.group(2) is not None else names.get(net.group(1), "")
                pads[name] = pads.get(name, 0) + 1
            else:
                copper.add(net.group(2) if net.group(2) is not None else names.get(net.group(1), ""))
    loose = sorted(
        n
        for n, count in pads.items()
        if count > 1 and n and not n.startswith("unconnected-") and n not in copper
    )
    return sum(pads[n] for n in loose), loose


def newest(report: Path, inputs: list[Path]) -> Path | None:
    """The first input newer than the report, or None."""
    made = report.stat().st_mtime
    return next((p for p in inputs if p.stat().st_mtime > made), None)


@dataclass
class Ratings:
    """Whether a project's ratings are held: the 1 definition `gates` and `next` both read."""

    asked: bool  # the project has a ratings.json and a schematic
    held: bool
    why: str
    rerun: bool = False  # no record of a run on the files there now: a fresh `ratings` run is the step

    def line(self, project: str) -> str:
        """The line `gates` prints above its verdict."""
        if not self.asked:
            return f"RATINGS not asked for: {self.why}"
        if self.held:
            return f"RATINGS held: {self.why}"
        return f"RATINGS not held: {self.why} (workcenter ratings {project})"


RECORD = "build/ratings/report.json"

# When a `design --route` step is done: its exit code, its count of open connections, no problem line.
ROUTED = (
    "the command exits 0, prints `route: 0 unconnected` "
    "and no file:, sim:, pull:, via:, part:, island:, open: or router rule: line"
)


def names_parts(cli, project) -> bool:
    """Whether the project's parts.csv names a part number: something `stock` can ask a source for."""
    try:
        return any(r.buys and r.mpn for r in cli.read_parts(project.dir / "parts.csv"))
    except (OSError, ValueError):
        return False


def ratings_record(cli, project):
    """The record of the last ratings run, or the 1 line that refuses it: a file that is no record of a
    run, named with the key that is wrong."""
    try:
        rated = cli.Result(**json.loads((project.dir / RECORD).read_text(encoding="utf-8")))
    except (ValueError, TypeError) as exc:
        return f"{RECORD} is no record of a run: {exc}"
    details = rated.details
    if not isinstance(details, dict):
        return f"{RECORD}: details is no object"
    if "verdict" in details and not isinstance(details["verdict"], str):
        return f"{RECORD}: details.verdict is no text"
    for key in ("failures", "warnings"):
        if not isinstance(details.get(key, []), list):
            return f"{RECORD}: details.{key} is no list"
    inputs = details.get("inputs", {"parts": [], "files": {}})
    if not (
        isinstance(inputs, dict)
        and isinstance(inputs.get("parts"), list)
        and all(isinstance(p, str) for p in inputs["parts"])
        and isinstance(inputs.get("files"), dict)
        and all(isinstance(v, str) for v in inputs["files"].values())
    ):
        return f"{RECORD}: details.inputs is no object of parts and files"
    return rated


def ratings_stale(cli, project, inputs: dict) -> str:
    """The first file a run read that is not there now as it was read, or that the run did not read and
    a run now would: '' when the record speaks of the files there now. Each file is held by its SHA256,
    so a file touched and not changed is the same file, and one put back with an old time is not."""
    ratings = cli.ratings()
    given = [project.dir / p for p in inputs["parts"]]
    if not given and (project.dir / "parts.csv").is_file():
        given = [project.dir / "parts.csv"]  # what `ratings` reads when it is given no --parts
    now = ratings.read_by_run(project, given, cli)
    for rel, digest in inputs["files"].items():
        path = now.get(rel)
        if path is None or not path.is_file():
            return f"{rel} is gone since the last run"
        try:
            if ratings.sha256(path) != digest:
                return f"{rel} changed after the last run"
        except OSError as exc:
            return f"{rel} cannot be read: {exc.strerror}"
    return next((f"{rel} is new since the last run" for rel in now if rel not in inputs["files"]), "")


def ratings_state(cli, project) -> Ratings:
    """Held: build/ratings/report.json says exactly RATINGS HELD and the files that run read are the
    files there now (ratings_stale). A record of other files, a record that names no file it read, and
    a file that is no record of a run are not held."""
    if not (project.dir / "ratings.json").is_file():
        return Ratings(False, False, "no ratings.json beside the schematic")
    if not project.sch:
        return Ratings(False, False, "no schematic beside ratings.json")
    if not (project.dir / RECORD).is_file():
        return Ratings(True, False, f"no {RECORD} yet", rerun=True)
    rated = ratings_record(cli, project)
    if isinstance(rated, str):
        return Ratings(True, False, rated, rerun=True)
    inputs = rated.details.get("inputs")
    stale = ratings_stale(cli, project, inputs) if inputs else ""
    if stale:
        return Ratings(True, False, stale, rerun=True)
    said = rated.details.get("verdict")
    if said == "RATINGS HELD" and not inputs:
        return Ratings(True, False, f"{RECORD} names no file its run read", rerun=True)
    if said == "RATINGS HELD":
        return Ratings(True, True, "build/ratings/report.json says RATINGS HELD")
    # The words of the ratings verdict itself (ratings.verdict), never a count made again here.
    for pattern, why in (
        (r"RATINGS HELD, (\d+) NOT JUDGED", r"\1 not judged"),
        (r"RATINGS NOT HELD \((.+)\)", r"\1"),
        (r"NOTHING JUDGED \((.+)\)", r"nothing judged (\1)"),
    ):
        if said and re.fullmatch(pattern, said):
            return Ratings(True, False, re.sub(pattern, why, said))
    if said:
        return Ratings(True, False, f"the last run says {said}")
    return Ratings(True, False, f"the last run judged nothing: {rated.summary}")


def trouble(cli, results: list) -> tuple[str, str, bool] | None:
    """The first thing a gates run asks for: (gate, line, whether it is a failure). A red gate's first
    failure, else the first warning of any gate, else None."""

    def lines(result, severity: str) -> list[str]:
        out = []
        for v in result.details.get("first", []):
            if str(v.get("severity", "")).lower() == severity:
                pos = v.get("pos") or {}
                at = f" at ({pos.get('x')}, {pos.get('y')})" if pos else ""
                out.append(f"{v.get('type')}: {v.get('description')}{at}")
        return out

    for r in results:
        if r.status in ("fail", "error"):
            said = lines(r, "error") + list(r.details.get("failures", [])) + lines(r, "warning")
            return r.gate, (said[0] if said else r.summary), True
    for r in results:
        said = lines(r, "warning") + [w for w in r.details.get("warnings", [])]
        if said:
            return r.gate, said[0], False
    return None


DECK_STEPS = {  # a template of templates/project/sim/ -> what to do once it is copied
    "i2c_rise": "Copy the I2C rise-time deck into sim/. Set each value its `* fill:` lines name, then "
    "delete those lines.",
    "load_step": "Copy the load-step deck into sim/. Include the regulator's model and set each value its "
    "`* fill:` lines name. Write each bound's source from the datasheet, then delete those lines.",
}


def copy_deck(cli, project, quoted: str, stem: str, line: str, gates: str) -> Step:
    """The step for a circuit the SIM gate found no deck for: copy the template's deck and its bounds
    under a name sim/ does not hold yet (tools/simneeds.py), then write the board's values into them.
    `new --deck` copies on every system; `mkdir -p` and `cp` run in a POSIX shell alone."""
    import simneeds

    name = simneeds.free_name(project.dir / "sim", stem)
    named = "" if name == stem else f" --as {name}"
    return Step(
        DECK_STEPS[stem],
        f"workcenter new {quoted} --deck {stem}{named}",
        f"SIM: {line}",
        f'{SIMULATE}, "Decks a board asks for"',
        f"sim/{name}.cir holds no `* fill:` line, and `{gates} --strict` runs it and asks for no deck "
        "it answers",
    )


def kicad_python_step(cli, project) -> Step | None:
    """The step for a generated board with a pour where KiCad's own Python is not found: `design
    --route` stitches the pours with KiCad's pcbnew, run in that Python (tools/kicadchild.py), and
    without it leaves the islands to the DRC. On Linux the venv's Python stands in, so this never
    comes; on macOS and Windows the installer puts KiCad in."""
    pcb = project.pcb
    if not ((project.dir / "design.py").is_file() and pcb and pcb.is_file()):
        return None
    if "(zone" not in pcb.read_text(encoding="utf-8", errors="replace"):
        return None
    import hostos
    import kicadchild

    if kicadchild.python() is not None:
        return None
    return Step(
        "Install KiCad 10 with its own Python: none is found. `design --route` stitches the pours with "
        "KiCad's pcbnew, run in that Python.",
        hostos.installer_command(cli.SRC_DIR),
        f"{pcb.name} has a pour, and {kicadchild.NOT_FOUND}",
        "ee-agent-kit/docs/ENGINES.md",
        "`workcenter doctor` shows the pcbnew row ok",
    )


def next_step(cli, target: str, run_check=True) -> Step:
    """The first step a project has not done. `run_check` runs `design --check` for a project with a
    design file (a few seconds); without it the design file is trusted to match."""
    wc = "workcenter"
    path = Path(target).resolve()
    quoted = hostos.shell_word(target)
    # A folder that holds a chip.json is a chip project: its steps are the chip gates' (chipguide.py).
    import chipguide

    if chipguide.is_chip(path):
        return chipguide.next_step(cli, target)
    # A folder with a feasibility.json that no design can meet stops here (tools/feasible.py).
    import feasible

    stop = feasible.next_step(target)
    if stop is not None:
        return Step(*stop)

    def to_folder(file: Path, why: str) -> Step:
        """A file is no project: the answer names its folder, the one above sim/ for a deck. Taken
        for a project, a deck gets its build/ inside sim/ and its next steps under its own name."""
        folder = file.parent.parent if file.parent.name == "sim" else file.parent
        again = f"{wc} next {hostos.shell_word(str(folder))}"
        return Step(
            "Name the project's folder: the path leads to a file, and a project is a folder.",
            again,
            why,
            done_when=f"`{again}` names another step",
        )

    if path.is_file() and path.suffix not in PROJECT_FILES:
        return to_folder(path, f"{path} is a file; a project is named by its folder")
    try:
        project = cli.find_project(str(path))
    except SystemExit as exc:
        why = str(exc)
        again = f"`{wc} next {quoted}` names another step"
        if not path.exists():
            above = next(p for p in path.parents if p.exists())
            if above.is_file():
                return to_folder(above, f"{why}; {above} is a file")
            if path.suffix in FILE_SUFFIXES:
                return to_folder(path, f"{why}; a project is named by its folder")
            return Step(
                "Create the project's folder: it does not exist yet.",
                f"{wc} new {quoted} --empty",
                why,
                done_when=again,
            )
        pros = sorted(path.glob("*.kicad_pro")) if path.is_dir() else []
        if len(pros) > 1:
            # Before the design file: generated again, the folder holds as many project files.
            one = f"{wc} next {hostos.shell_word(str(Path(target) / pros[0].name))}"
            return Step(
                f"Name one of the folder's {len(pros)} project files: {', '.join(p.name for p in pros)}. "
                "The RUN line names the first.",
                one,
                why,
                done_when=f"`{one}` names another step",
            )
        if (path / "design.py").is_file():
            return Step(
                "Generate the KiCad project from its design file.",
                # The whole path is 1 quoted word, by the system's separator, as the route step names it
                # (run 46089464718, Windows: `{board}/design.py` here, `{board}\design.py` there).
                f"{wc} design {hostos.shell_word(str(Path(target) / 'design.py'))} --route",
                "the folder holds a design file and no KiCad project",
                f'{DESIGN}, "Steps"',
                ROUTED,
            )
        # A board is the common start, and its command reads nothing but the template: this answer
        # runs no engine. A deck or a chip starts otherwise, and the answer says how.
        return Step(
            "Start a board project: the RUN line writes design.py from the template, and the files beside "
            f"it. To prove a circuit before any board, write its deck as {quoted}/sim/<name>.cir instead. "
            f"Write the deck's bounds in {quoted}/sim/<name>.expect.json "
            '(`{"vout": {"min": 2.4, "max": 2.6, "source": "the spec\'s line"}}`). '
            f"For a chip, `{wc} chip init {quoted} --top <module>` writes the project's first files.",
            f"{wc} new {quoted}",
            why,
            f'{DESIGN}, "Steps"; {SIMULATE}, "Steps"; {chipguide.DESIGN}, "Steps"',
            f"`{wc} next {quoted}` names the design step",
        )
    # A command takes the project as it was named, a KiCad file too. A path inside the project starts
    # at its folder.
    folder = quoted if path.is_dir() else hostos.shell_word(str(project.dir))
    has_kicad = bool(project.sch or project.pcb)
    decks = sorted((project.dir / "sim").glob("*.cir")) if (project.dir / "sim").is_dir() else []
    absent = [
        name
        for name, needed in ((cli.KICAD_CLI, has_kicad), (cli.NGSPICE, bool(decks)))
        if needed and not shutil.which(name)
    ]
    if absent:
        return Step(
            "Install the toolchain: a gate cannot run without its engine.",
            hostos.installer_command(cli.SRC_DIR),
            f"{', '.join(absent)} is not on PATH",
            "ee-agent-kit/docs/ENGINES.md",
            f"`{wc} doctor` prints ok or degraded",
        )

    stitch = kicad_python_step(cli, project)
    if stitch is not None:
        return stitch
    design = project.dir / "design.py"
    if design.is_file() and run_check:
        # The check imports the design file. Bytecode beside it would be a file `next` wrote.
        proc = subprocess.run(
            [sys.executable, str(cli.SRC_DIR / "tools" / "workcenter"), "design", str(design), "--check"],
            capture_output=True,
            text=True,
            check=False,
            env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
        )
        if proc.returncode != 0:
            said = [ln.strip() for ln in proc.stdout.splitlines() if ln.strip()]
            regenerate = f"{wc} design {hostos.shell_word(str(design))} --route"
            # The design step's own refusal comes before any comparison: regenerating a design file
            # that is refused gives the same refusal. Its red line names the kinds; the first printed
            # line of a kind it names is the problem to answer.
            red = next((ln for ln in said if re.match(r"design .+ red: ", ln)), "")
            kinds = [
                kind
                for kind, word in (
                    ("file", "the design file is refused"),
                    ("sim", "simulation"),
                    ("via", "via"),
                    ("part", "part("),
                    ("pull", "floating"),
                )
                if word in red
            ]
            first = next((ln for kind in kinds for ln in said if ln.startswith(f"{kind}: ")), None)
            if first:
                do, read = hint("design", first)
                return Step(
                    do,
                    regenerate,
                    f"the design file is refused: {first}",
                    read,
                    f"`{wc} design {hostos.shell_word(str(design))} --check` exits 0",
                )
            return Step(
                "Regenerate the KiCad project: it no longer matches its design file.",
                regenerate,
                said[-1] if said else "design --check exited 1",
                f'{DESIGN}, "Steps"',
                f"`{wc} design {hostos.shell_word(str(design))} --check` exits 0",
            )
    # A project with a ratings.json is held to its parts' ratings. A failure there comes before the
    # board's gates: a part that changes takes its routes with it. What is left not judged comes after.
    ratings = f"{wc} ratings {quoted}"
    rated = None  # the record of the last ratings run
    state = ratings_state(cli, project)
    if state.asked:
        if state.rerun:
            return Step(
                "Hold the schematic to its parts' ratings.",
                ratings,
                state.why,
                f'{RATINGS}, "Steps"',
                "the last line starts with RATINGS HELD",
            )
        rated = ratings_record(cli, project)
        failures = rated.details.get("failures", []) or ([rated.summary] if rated.status == "error" else [])
        if failures:
            do, read = hint("ratings", failures[0])
            return Step(
                do, ratings, f"RATINGS failed: {failures[0]}", read, "the last line starts with RATINGS HELD"
            )
    # A project with a stock.json is held to its parts' stock. A line no source has in the quantity
    # comes before the board's gates too: the part that takes its place takes its routes with it.
    stock = f"{wc} stock {quoted}"
    stocked = cli.stock().state(cli, project)
    if stocked.short:
        return Step(
            "Choose a part a supplier has. Change it in the parts file and the design, or name an "
            "approved alternate.",
            stock,
            f"STOCK short: {stocked.short[0]}",
            f'{PROCUREMENT}, "Stock before routing"',
            "the last line starts with STOCK HELD",
        )
    report = project.dir / "build" / "gates.json"
    gates = f"{wc} gates {quoted}"
    # A board generated without --route has nets with no copper: the gates would fail on each. The
    # route comes first, while the gates are still to run.
    if design.is_file() and project.pcb and (not report.is_file() or newest(report, inputs_of(project))):
        pads, loose = unrouted(project.pcb)
        if loose:
            # The stock is read before the route, while a part is still cheap to change: when there
            # is no record of the files there now. A record with a line no source could judge does
            # not hold the route back: the run's work list names that line.
            keyed = cli.stock().keyed(dict(os.environ))
            due = stocked.rerun if stocked.asked else names_parts(cli, project)
            if keyed and due:
                return Step(
                    "Read the parts' stock before routing, and take a part the assembler has first.",
                    stock,
                    f"{stocked.why}; {', '.join(keyed)} can be asked",
                    f'{PROCUREMENT}, "Stock before routing"',
                    "the last line starts with STOCK HELD",
                )
            shown = ", ".join(loose[:3]) + (f" and {len(loose) - 3} more" if len(loose) > 3 else "")
            return Step(
                "Route the board before the gates: nets on it have no copper yet.",
                f"{wc} design {hostos.shell_word(str(design))} --route",
                # A net of k pads and no copper is k - 1 connections: KiCad DRC's count, which
                # `design --route` prints on its `route: N unconnected` line.
                f"{pads} pads on {len(loose)} nets have no track, via or pour, "
                f"{pads - len(loose)} unconnected: {shown}",
                f'{DESIGN}, "Steps"',
                ROUTED,
            )
    if not report.is_file():
        return Step(
            "Run the gates.",
            gates,
            "no build/gates.json yet",
            f'{GATES}, "Steps"',
            "the last line starts with GREEN",
        )
    newer = newest(report, inputs_of(project))
    if newer:
        return Step(
            "Run the gates again: an input changed after the last run.",
            gates,
            f"build/gates.json is older than {newer.relative_to(project.dir)}",
            f'{GATES}, "Steps"',
            "the last line starts with GREEN",
        )
    results = [cli.Result(**r) for r in json.loads(report.read_text(encoding="utf-8"))]
    verdict, _ = cli.gates_verdict(results)
    if verdict.startswith("SKIPPED ("):
        # Every engine the project needs was found above, so the report is older than the toolchain.
        # An answer to install it here is given again after every installation.
        return Step(
            "Run the gates again: the report is from a run with an engine absent.",
            gates,
            f"build/gates.json says {verdict}; every engine the project needs is on PATH now",
            f'{GATES}, "Steps"',
            "the last line starts with GREEN",
        )
    if verdict == "SKIPPED":
        return Step(
            "Give the gates something to run: the project holds no schematic, no board and no deck. "
            f"Write {folder}/sim/<name>.cir, or {folder}/design.py for a board.",
            gates,
            "every gate was skipped: " + "; ".join(f"{r.gate}: {r.summary}" for r in results),
            f'{SIMULATE}, "Steps"; {DESIGN}, "Steps"',
            "the last line starts with GREEN",
        )
    found = trouble(cli, results)
    if found:
        gate, line, failed = found
        asked = re.search(r"copy templates/project/sim/(\w+)\.cir$", line) if gate == "sim" else None
        if asked:
            return copy_deck(cli, project, quoted, asked.group(1), line, gates)
        do, read = hint(gate, line)
        return Step(
            do,
            gates if failed else f"{gates} --strict",
            f"{gate.upper()} {'failed' if failed else 'warns'}: {line}",
            read,
            "the last line is GREEN, with no warning" if not failed else "the last line starts with GREEN",
        )
    if rated is not None and not state.held:
        left = rated.details.get("warnings", []) or [rated.details.get("verdict") or rated.summary]
        do, read = hint("ratings", left[0])
        return Step(
            do,
            f"{ratings} --strict",
            f"RATINGS not judged whole: {left[0]}",
            read,
            "the last line is RATINGS HELD",
        )
    # A record that said STOCK HELD and is only too old is the gates' warning and no step: the board
    # was held once. One that was not held is this step at any age (stock.judge).
    if stocked.asked and not stocked.held and not stocked.expired:
        return Step(
            "Read the parts' stock again: the record does not hold every line.",
            f"{stock} --strict",
            f"STOCK not held: {stocked.why}",
            f'{PROCUREMENT}, "Stock before routing"',
            "the last line is STOCK HELD",
        )
    import claims

    left, why = claims.state(project)
    if left:
        do, read = hint("claims", why) if left == "open" else ("Hold the README to its checks.", CLAIMS)
        return Step(
            do,
            f"{wc} claims {quoted} --strict",
            f"CLAIMS not held: {why}" if left == "open" else why,
            read,
            "the last line starts with CLAIMS HELD",
        )
    package = project.dir / "verification"
    if package.is_dir():
        verify = f"{wc} verify {quoted} --strict"
        record = project.dir / "build" / "verify.json"
        newer = (
            None
            if not record.is_file()
            else newest(record, inputs_of(project) + sorted(package.rglob("*.md")))
        )
        if not record.is_file() or newer:
            why = (
                "no build/verify.json yet"
                if not record.is_file()
                else f"{newer.name} changed after the last run"
            )
            return Step(
                "Check the verification package against a fresh run.",
                verify,
                why,
                f"{VERIFICATION}",
                "the last line starts with REQUIREMENTS MET",
            )
        result = cli.Result(**json.loads(record.read_text(encoding="utf-8")))
        said = cli.requirements_verdict(result)
        if not said.startswith("REQUIREMENTS MET"):
            failures = result.details.get("failures", [])
            line = failures[0] if failures else said
            do, read = hint("verify", line)
            return Step(do, verify, line, read, "the last line starts with REQUIREMENTS MET")
        return Step(
            "Nothing: the gates are GREEN with no warning and the requirements are met.",
            why="close out the change: ee-agent-kit/PROCESSES.md, P14",
            done=True,
        )
    # A finished project gets no RUN line: a reader who follows each line would run one more command.
    if not has_kicad:
        return Step(
            "Nothing: every deck holds its bounds, GREEN with no warning.",
            why="the project holds decks and no board; a board starts with a design file "
            f'({DESIGN}, "Steps")',
            done=True,
        )
    unrated = (
        f"`{ratings} --init` starts holding the schematic to its parts' ratings ({RATINGS}). "
        if rated is None
        else ""
    )
    return Step(
        "Nothing for the bench: the gates are GREEN with no warning.",
        why="a board that leaves the bench has its parts and its requirements proven first. "
        f"{unrated}"
        f"`{wc} sources {quoted}` holds each part to its datasheet and its model "
        "(ee-agent-kit/PROCESSES.md, P27). "
        f"`{wc} verify {quoted} --init` starts the requirements (ee-agent-kit/PROCESSES.md, P28)",
        done=True,
    )


def cmd_next(args, cli) -> int:
    step = next_step(cli, args.project, run_check=not args.trust_design)
    if args.json:
        print(json.dumps(step.__dict__, indent=2))
    else:
        for label, value in (
            ("NEXT", step.next),
            ("RUN", step.run),
            ("WHY", step.why),
            ("READ", step.read),
            ("DONE WHEN", step.done_when),
        ):
            if value:
                print(f"{label:10} {value}")
    return 0 if step.done else 1


def register(sub, cli) -> None:
    """Add this module's command to Via's parser; it sets `run` to its handler."""
    text = (
        "name the one next step for a project: what to do, the command, why, what to read, and when "
        "it is done; exit 0 when nothing is left, 1 when a step is named (no error: do the step). Reads "
        "build/gates.json and build/verify.json; writes nothing; runs no engine on a folder without a design"
    )
    p = sub.add_parser("next", help=text, description=text[0].upper() + text[1:] + ".")
    p.add_argument("project", help="the project directory")
    p.add_argument(
        "--trust-design",
        action="store_true",
        help="do not run `design --check` on the project's design file (it takes a few seconds)",
    )
    p.set_defaults(run=lambda a: cmd_next(a, cli))
