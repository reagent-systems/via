---
name: Board Design
description: Writes a KiCad 10 schematic and board as a Python design file built from the installed libraries, routes it headless, and iterates until the gates are GREEN.
---

# Board Design

The agent designs a board as code. A design file exposes `build()` that
returns a `kicadgen.Design`: parts from the KiCad libraries, nets as
names, positions on the board. `workcenter design` turns it into a KiCad
project and routes it with FreeRouting. No GUI at any step.

## When

- A new board, from a spec to fabrication outputs.
- A board change that is easier to express in Python than by hand in
  KiCad: moving a block, swapping a part, adding a channel.

## Inputs

1. A spec: what the board must do, the body it must fit, the connectors.
2. `python3 tools/kicadgen.py pins Lib:Symbol` and
   `python3 tools/kicadgen.py footprint Lib:Footprint` to read pins, pad
   numbers, and courtyards before placing anything.
3. The `attached-repos` roles: the design file lives in the project
   repository, never in Via.

## Blocks and calculators first

Compose the design from blocks and calculators. Write a part by hand only
for what neither covers.

The gates check a board's power with nothing declared (the board-gates
skill, "What nobody declares"). Design for them from the first part:

- Each way in for power gets a fuse, something against a reversed source
  and, over 5.5 V, a clamp: `blocks.guard`. A USB port's VBUS meets 10 uF
  at the most.
- A cell gets its protector in the same step as its connector
  (`blocks.protect`), or `power.json` states its pack's cut-offs.
- For each part on 2 supplies or more, read the power-up section of its
  datasheet before the schematic, and wire the second supply's enable to
  the first.
- A switching regulator is placed in the order input capacitor, diode,
  inductor, output capacitor, divider; its input loop and its sense line
  are drawn by hand (PROCESSES.md P4 step 18).
- Each net that carries a load gets a net class wide enough for it, and 2
  grounds get 1 joint (P4 steps 19 and 20).

1. For each circuit of the spec, look in the `blocks` skill's table. A
   regulator, a USB-C port, a charger, a cell's protector, a current sense,
   a load, heater or motor switch, an NTC, an input's fuse and
   reverse-polarity protection, a debug header, an I2C sensor and a
   display's connector are each 1 call: `blocks.<name>(d, ...)`. The block
   works the values out, takes the parts from your stock, and returns its
   sums, its `ratings.json` entries, its `parts.csv` rows and its deck.
2. For a value no block sets (a divider to an ADC, a filter's corner, a
   pull-up, a fuse), call `tools/blockcalc.py`: `blockcalc.divider`,
   `shunt`, `ldo`, `capacitor`, `buck_output`, `fuse`, `ntc`, `rc`,
   `pullup`. Each returns the standard value, its error and the formula's
   source. `blockcalc.text(ohms)` writes the value as the schematic shows it.
   Put the call in the design file, not its result: the next reader sees
   where the value came from.
3. Place by rules. Give a block no `pcb_at` and its parts are the
   placer's: `block.place(rules)` adds the block's own rules (its
   decoupling by its pins, a sense amplifier by its resistor's sense pads),
   `placer.place(d, rules)` places, `block.finish(d)` draws the block's own
   tracks, and `block.net_classes(d)` adds its net classes.

```python
rules = placer.Rules()
guard = blocks.guard(d, vin=(3.0, 4.2), amps=0.5, withstand=12, nets=("VBAT", "VSYS", "GND"), **common)
sense = blocks.shunt(d, amps=(0.2, 2.0), full_scale=3.3, supply=(3.135, 3.465), bus=(3.0, 4.2),
                     nets=("VSYS", "VLOAD", "ISENSE", "+3V3", "GND"),
                     refs={"ic": "U2", "shunt": "R5", "bypass": "C5"}, **common)
for block in (guard, sense):
    block.place(rules)
placer.place(d, rules)
for block in (guard, sense):
    block.finish(d)
    block.net_classes(d)
```

`common` is `stock=STOCK, facts=HERE / "library" / "facts", sch_at=(x, y)`.
A net 2 blocks both class (VSYS here, the guard's output and the shunt's
input) stays in the first block's class, at the wider of the 2 widths.
A block that cannot be built as asked raises `blocks.Refused` with 1 line:
the value, the limit, the datasheet and its page. Change the number or the
stock; do not write the block's parts by hand to get round it.

## Steps

1. **Pick parts from the libraries.** Check each symbol and footprint
   exists first; several common modules are not in KiCad's libraries.
   Record the choice and the reason in the project README.
2. **Write `design.py`.** Start with `workcenter new <dir>`. It writes
   Via's `templates/project/design.py` into the folder, under
   the folder's name and with a namespace of its own, and `.gitignore`,
   `README.md` with its status paragraph, `claims.json` (the `verification`
   skill, "What the README says"),
   `parts.csv` and `library/sources.csv` with their headers. It refuses a
   folder that holds a design. Its last line names the next command.
   The template is the smallest complete design file: it
   generates, routes and passes `workcenter gates . --strict` as it stands,
   and a comment states the rule on each line a first design gets wrong.
   Its 2 resistors come from `blockcalc.divider`, and a comment shows a
   block's call. For a part no block covers, one `d.add(ref, "Lib:Symbol",
   value, "Lib:Footprint", sch_at=(x, y), pcb_at=(x, y), nets={pin: net})`
   per part. Rules:
   - The design is `d = kicadgen.Design("name", uuid.UUID("..."))`, with
     `import uuid` above it. The name is the name of the generated files.
     The namespace is a `uuid.UUID`, never a string: every UUID in the
     generated files comes from it. Make 1 for each design
     (`python3 -c "import uuid; print(uuid.uuid4())"`) and keep it. A
     design without one stops with the call to write.
   - Power nets go in `d.power_nets` and get power symbols. Nets with no
     power-output pin (GND, VBUS from a connector) go in `d.flagged_nets`
     for a PWR_FLAG. A net that already has a power-output pin must not be
     flagged: two drivers is an ERC error.
     `d.power_nets` is a dict, never a list: each power net, then the
     symbol of KiCad's `power` library that draws it, as
     `d.power_nets = {"VCC": "VCC", "GND": "GND"}`. A net with no symbol of
     its own name takes another (`{"VIN": "VBUS"}`). `d.flagged_nets` is a
     list, and each net in it is in `d.power_nets` too. A design that
     breaks one of these stops when it is loaded, with the line to write.
   - `outline=(x1, y1, x2, y2)` on `Design` is the board's edge in mm, y
     downward: (100, 100) to (125, 120) unless the design gives another.
     Every `pcb_at`, track, via, text and keep-out is in those same board
     coordinates: a part 3 mm inside the left edge of that board is at
     x = 103, not 3. `workcenter design` prints a `part:` line for each
     part whose pads all lie outside the outline, and exits 1. The line
     names the board's top left corner, and the place to write when the
     part's numbers are an offset from that corner. A part with 1 pad on
     the board (a connector over the edge) passes.
   - Stacked hidden connector pins (USB-C VBUS A4/A9/B4/B9, GND A1/B1/A12/
     B12) all need the net, or their pads stay open.
   - Every unused pin is left out of `nets`; the generator places a
     no-connect and names its pad net the way KiCad does, so parity passes.
   - Schematic positions on the 1.27 mm grid, as multiples of 2.54.
   - **The schematic is a drawing someone reads** (P24). Set `d.sch_wires =
     True`: the generator draws wires between the pins of each net round the
     parts, a junction dot at each tee, every power pin's symbol pointing away
     from its part, and each net's name once along its wire. Without it every
     pin gets a stub and a label and nothing is joined on the page. Lay the
     parts out in blocks the way the signal flows, power left to right
     along the top, as a schematic in a service manual does: keep a table
     `SCHEMATIC = {ref: (x, y, angle)}` in 2.54 mm steps and apply it after
     the parts are added (`part.sch_at`, `part.sch_rot`). `sch_rot` turns a
     symbol 90, 180 or 270 degrees counter-clockwise, as KiCad shows it: a
     resistor at 90 has pin 1 on the left. Turn two-pin parts so the end
     that joins a wire faces it, put each decoupling or pull part beside the
     pin it serves, and let a connector face the circuit it feeds.
     `d.sch_label_nets` keeps labels for nets that cross the whole sheet;
     a pin no wire reaches gets a label by itself. `d.sheet` picks the paper
     (A4 to A0; A0 holds a processor of a thousand pins drawn as banks). The generator raises on a pin off the grid, two pins on one
     point, or a pin whose first cell out is taken: move the part. Plot the
     sheet (`workcenter render . --views schematic`) and read it before the
     close-out.
   - Pulls (P16 step 5): `d.check_pulls = True` makes `workcenter design`
     fail on a control input that can float in reset: a gate, a logic
     input, a switch or an I2C line that no output drives and no resistor
     holds at a rail (or a gate at its own source). Every design prints these
     as `pull:` lines. A net held elsewhere goes in `d.defined_nets` with the
     reason: `{"BTN": "PB7's internal pull-up, set in firmware gpio.c"}`,
     `{"I2C_SDA": "4.7k to 3V3 on the display board, R4"}`.
     Each `pull:` line ends with that entry for its own net, as
     `d.defined_nets["BTN"] = "..."`: write the reason that is true for it.
   - Simulation: say how each part simulates, so the schematic runs in
     KiCad's simulator and `kicad-cli sch export netlist --format spice`
     writes a netlist ngspice reads. Without it KiCad writes `U2 __U2` for
     every part but a plain R, C or L.
     `d.sim("U2", library="sim/models/reg.lib", name="REG", pins={"1":
     "OUT", "2": "GND", "3": "EN", "4": "IN", "5": None})` binds a part to a
     `.subckt` or a `.model` in a file. The path starts at the design's
     folder. `pins` names every pin number of the symbol: the model's node,
     or `None` for a pin the model has no node for. A `.model`'s nodes are
     `A K` for a diode, `C B E` for a transistor, `D G S` for a MOSFET.
     `d.sim("F1", device="R", params="r=0.13")` gives a part a value of its
     own. `d.no_sim("J1", "a connector")` leaves a part out, with the
     reason. `d.sim_directives = [".param V_out=3.1"]` puts SPICE lines on
     the sheet. `d.check_sim = True` makes `workcenter design` fail until
     every part has a `sim` or a `no_sim`; a part named R, C or L and a
     number (R7, C5) with a value KiCad reads as a number (`10k`, `4.7uF`,
     `4k7`) needs neither. Each problem prints as a `sim:` line. KiCad
     binds a node the map leaves out to a pin by position and says nothing
     (a regulator's rail read 1981 V with exit code 0), so the check refuses
     a map that is not whole. A model file KiCad cannot load fails the ERC
     gate as `simulation_model_issue`. The template turns `check_sim` on.
     An IC, a transistor or a diode takes its maker's model, fetched into
     `library/` (the `simulate` skill, "A vendor's model"). A deck that
     stands in for such a part with a source of its own proves another
     part.
   - Net classes before any hand track: `d.net_class("Power", ["VBUS",
     "GND"], width=0.5, via=0.8, via_drill=0.4)`, a value not given is the
     board's own; `route="hand"` keeps a class from the router for the few
     nets the design draws itself (the autoroute skill, "A repeatable route
     and net classes"). 10 lines of classes, then the router; a `d.track`
     only for what the `open:` lines of the route say no placement fixes.
     The nets a design draws by hand are the few whose shape is the
     circuit: a switching loop, a current-sense pair, an antenna feed, a
     heater's return. Every other net is the router's: fan-bulb v0.1's
     brain board with every hand track taken out, 72 connections, routed
     with `--router auto` in 45 s with 0 open and 0 DRC errors (the
     autoroute skill, "Steps, which router").
   - `d.net_classes` for heavy nets. The widest track that enters a pad is
     the pad pitch minus the pad width minus 2 x clearance: 0.6 mm for
     SOT-23 and 0603, 0.5 mm for 0402, 0.4 mm for TSSOP. Put the ADC sense
     pin behind a series resistor so it is not on the heavy net; a sense
     tap may be drawn thinner than its class with `width=` on `d.track`.
   - `pcb_layer="B.Cu"` puts a part on the bottom face. The generator
     mirrors it the way KiCad does. On the back face a part at rotation 0
     has its pad 1 on the left and its pads' y mirrored: a SOT-23 has gate
     bottom-left, source top-left, drain right. Read positions from a DRC
     report (`workcenter drc`) rather than from memory before hand-routing
     to a back-side pad.
   - `corner_radius=` on `Design` rounds the board corners; the outline becomes
     four lines and four arcs, the router's boundary and the default pour
     follow them, and the via check knows the corners. Pads near a corner
     need `edge_clearance` from the arc, not from the rectangle. Half the
     short side makes a stadium (round ends, two arcs meeting). Four radii,
     `(top-left, top-right, bottom-right, bottom-left)`, give each corner its
     own: `(6.35, 1.0, 1.0, 6.35)` rounds the left end into a half circle and
     leaves the right end flat for a board that stands on it; 0 is a square
     corner.
   - `thickness=` on `Design` sets the finished board (1.6 mm unless told
     otherwise); any other value writes a stackup, on two layers too. A
     daughter board soldered upright on another is often 0.8 mm. Say it in
     the README's fab notes.
   - `mask_color=`, `silk_color=` and `copper_finish=` on `Design` name the
     solder mask's colour, the legend's colour and the pads' finish. A
     colour is `Green`, `Red`, `Blue`, `Purple`, `Black`, `White`, `Yellow`
     or `"#RRGGBBAA"`; a finish is `ENIG`, `HAL lead-free` or another name
     of KiCad's list, which `workcenter design` prints when it refuses one.
     They go into the board's stackup: `workcenter render` draws the board
     in them, and the fab's job file carries them. Under the named `Black`
     a copper pour shows brown through the mask in the 3D views;
     `"#0B0C0EFF"` is an opaque black, and the job file then says
     `R11G12B14`, so the README's fab notes say "black". Never override
     `Design._stackup` for them.
   - A part the library lacks gets a project footprint: a `.pretty` folder
     in the project, named in `d.footprint_dirs = {"Name": path}` and used
     as `"Name:Footprint"`. Read it with
     `python3 tools/kicadgen.py footprint --lib Name=path Name:Footprint`
     before placing; the generated project gets an `fp-lib-table` for it.
   - A symbol the library lacks, or draws only in several units (a dual
     MOSFET: the generator places one unit per part), gets a project symbol:
     a `.kicad_sym` file in the project, named in
     `d.symbol_dirs = {"Name": path}` and used as `"Name:Symbol"`, one unit
     with every pin. Read it with
     `python3 tools/kicadgen.py pins --lib Name=path Name:Symbol`; the
     schematic embeds it and the project gets a `sym-lib-table`.
   - `d.keepout(d.circle(cx, cy, r), layers=("F.Cu",), name="collar")` keeps
     tracks and vias out of an area (under grounded metal, a mounting
     screw, an antenna). KiCad gets a rule area, the router a keepout, and
     the generator's own vias stay out of it.
     A keep-out's via ban holds on every layer, since a via passes them
     all: a part placed inside one is wired out on its own face to a via
     outside (the strips along the board edges, past the keep-out circle).
     `workcenter design` lists every hand via that lands in a keep-out or
     on any face's pad, and exits 1.
   - The board's mechanical neighbours go in the design too: a strip
     standing on the face, a spacer, a cell or body over the board.
     `d.keepout(polygon, layers=("F.Cu",), name="positive strip",
     parts=True, copper=False)` keeps every footprint out (KiCad gets a rule
     area with footprints disallowed) and lets tracks and vias pass under it;
     leave `copper` at its default when they may not. `workcenter design`
     prints each part whose courtyard enters one as a `part:` line and exits
     1. An assembly script that places the strip is not enough: the
     generator and the DRC never read it (M87).
   - A board that must grow at a cut: `python3 tools/stretch.py design.py
     --cut X --grow G --dry-run`, read what it moves and the numbers it
     lists as left, then run it without `--dry-run`. It moves every board
     x-coordinate east of X in the code, never in a comment or a string, and
     takes the board's extent from the outline.
   - The fab, before anything is placed: `d.fab = "sierra-circuits-web"`
     (or another set in `rules/`) writes its limits into the project as
     `<name>.kicad_dru` and raises the board's own minimums to its
     board-wide ones, so the via check below and the DRC hold the board to
     what the fab can make. Sierra's Web PCB wants a 6 mil (0.1524 mm) ring,
     so Via's 0.6/0.3 mm via does not do (0.65/0.3 does), 5 mil
     legend text (`d.text(..., thickness=0.13)`), and 13 mil from every
     hole to inner-layer copper.
   - Via sizes (`via_size`, `via_drill`, each net class's `via` and
     `via_drill`, any hand via) must meet the board's rules: a 0.3 mm hole,
     a 0.5 mm via, a 0.1 mm ring unless `d.rules` lowers them or the fab
     raises them.
     `workcenter design` lists every size the rules refuse and exits 1,
     before routing (P3 step 5, M46).
   - `d.model(ref, "${KIPRJMOD}/models/x.wrl")` gives a part a 3D body for the
     renders and the STEP export when the library has none (vertical
     receptacles, wire pads with a stud). `python3 tools/wrlgen.py` writes
     parametric bodies (`usb-c-vertical`, `threaded-stud`) in KiCad's VRML
     units; keep them in the project under `models/` with the command that
     made them.
   - KiCad's library footprints name 3D bodies its 3D library does not ship
     (QFN-28 4 x 4 mm without a pad, DFN-8 3 x 2 mm, SOT-523): those parts
     render as bare pads. `workcenter render` names each one ("parts drawn
     without a 3D body"); give each a body with `wrlgen leadless` (QFN, DFN,
     SON) or `wrlgen gullwing` (SOT-23, SOT-523, SC-70) sized from the
     package drawing, attached with `d.model(ref, path, replace=True)`.
   - A model's rotation in KiCad 10 turns each axis the opposite way from
     the right-hand rule, about the footprint's fixed axes, x before z; its
     offset has y up. A board exported with `kicad-cli pcb export vrml`
     lies with y up its face and z out of it: (-90, 0, -90) stands it on
     edge with its face along +x, (90, 0, 90) hangs it below the board
     (M42, M47). Render once before composing views (P7 step 4). In a
     `tools/scene.py` scene, `place` measures a height from the scene
     board's outer face and a `board_body` has its origin at its mid-plane:
     a body at -T/2 lies flush with a board T thick (M131, P23 step 7).
   - `d.text(label, x, y, "F.SilkS", size, thickness)` for contact labels.
     The DRC gate holds every text to the fab's least height and stroke
     (0.8 mm high and 0.0762 mm stroke when the design names no fab), and
     `d.rules` does not lower it: write each label at least that size.
   - `d.place_designators = True` places every designator round its part
     when the board is written, the same on every run; one with no room
     goes to the Fab layer with a line. `d.designator("U1", x, y, angle)`
     fixes one by hand. `workcenter legend .` judges every text without
     KiCad (the `legend` skill).
   - A mounting hole is `d.mounting_hole("H1", (103.8, 103.8), fastener="M3",
     front="washer", back="standoff", bond="none", sch_at=(50.8, 50.8))`,
     never `d.add()`: `workcenter design` refuses a mounting hole placed as a
     plain part. State the screw, the widest metal on each face (`pan head`,
     `socket head`, `washer`, `standoff`, `insulated`) and the net the screw
     is tied to, or `none`. The call takes KiCad's hole for the screw, keeps
     tracks, vias and pours out from under the metal on each layer, and
     writes `mounting.json`, which the DRC gate reads (`board-gates`,
     "Mounting holes"). With `bond="GND"` the hole is plated and its pad
     keeps every other net off. Set `fab` and `copper_layers` first: the
     room comes from them, and `design` refuses a hole placed before them
     whose room is then too small. `room=3.0` asks for more, in mm from the
     hole's wall; a room under the check's distance is refused. Any other
     hole from 2.0 mm (a connector's pegs or shell tabs, a window) is
     `d.no_fastener("J4", "<why>")` after its part. Leave 4 mm
     from an M3 hole's centre free of parts: the placer does, and `design`
     names a fixed part whose pad lies in a hole's room.
   - Every other hole, cutout and the edge need no call: the generator
     keeps pours, tracks and vias off them by the DRC gate's own distances
     on every layer, also where `d.rules` asks less. To widen it, raise
     `min_hole_clearance` in `d.rules` or `edge_clearance`, or draw a
     `d.keepout(..., pours=True)`.
   - `d.keepout(polygon, layers=..., pours=True)` keeps pours out as well as
     tracks and vias. Without `pours=True` a pour fills the area.
   - Nets that must stay apart (mains and logic, a 0 V and the enclosure)
     are declared: `d.isolation = {"barriers": {...}}`, with each distance's
     document. The DRC gate measures them on every layer and fails a part
     across that nobody named (`board-gates`, "Isolation").
   - `d.zone("GND", layers=("F.Cu", "B.Cu"))` for a ground pour on both
     faces: thermal relief, the default. The router treats it as a plane
     and routes no ground track; KiCad fills it when the design is written.
     The DRC gate fails a through-hole pin joined solid to a plane (its
     plated hole cannot be soldered) and a chip part with 1 pad solid on a
     pour and the other on a track (it stands up in reflow). A pad between
     2 tracks may get 1 spoke, and KiCad then says `starved_thermal`:
     narrow the relief (`thermal_gap=0.15, thermal_bridge=0.25`), or put
     `zone_connect=0` on the part and join the pad with a track of its own
     and a via. Never answer it with `connect="solid"`. An exposed pad and
     an IC's pins may be solid: `zone_connect=2` on that part alone. A pin
     that carries more than 4 spokes do stays solid: state its current in
     `ratings.json` (`"J2.2": {"amps": 12, "source": ...}`).
   - `d.files["mechanical.json"]` states what the board cannot say of its
     build, before a part is placed: the space the enclosure leaves, the
     edges and the side the user reaches, who assembles the board (the
     `board-gates` skill, "The mechanical checks"). Then place ports,
     terminal blocks, card slots, buttons and lights first: a port's drawn
     `PCB Edge` line on the board's edge, its mouth outwards, nothing
     before it. Keep ceramic capacitors 5 mm from a screw hole and a break
     line. Leave room for 3 fiducial marks a side where a machine places
     the parts (the `fabrication` skill).
   - Four layers, when two cannot route the board: `copper_layers=4` on
     `Design` (set it first; tracks, zones and keepouts check their layer
     against it) adds `In1.Cu` and `In2.Cu` and a 1.6 mm stackup. A ground
     plane is `plane_layers=("In1.Cu",)` with `d.zone("GND",
     layers=("In1.Cu",))`: no track goes there, the router
     never sees it, and KiCad clears every other-net via when it fills it.
     Every through pad and via of the net lands on the plane, so each top or
     bottom island needs one via, and a face pour can be cut freely. The
     other inner layer routes like a face. Say in the README that the fab
     order is four layers; it costs more than two.
   - What the gates check with nothing declared (the `board-gates` skill,
     "What the gates check that nobody declares") is cheapest to meet here:
     - A board with a clock, a USB pair, a switching regulator or a flash
       chip has 1 layer of whole ground beside the layer those nets run
       on: `d.zone("GND", layers=("B.Cu",))` on 2 layers, `In1.Cu` on 4.
     - A crystal stands beside its 2 pins before anything else is placed:
       its wires under 10 mm, its capacitors at its pads, ground under it,
       a keepout over it on the other layers.
     - A module with an antenna is placed first. Its antenna goes past the
       board's edge, near a corner, with no board, copper, part or screw
       within the maker's distance (15 mm for Espressif's modules, in all
       directions). The generator does not write the rule areas a library
       footprint carries, and `d.keepout` does not stop a pour: give the
       pour a `polygon` that ends at the antenna's room. KiCad warns
       `silk_edge_clearance` where the module's outline crosses the
       board's edge, and `--strict` fails on that warning.
     - Write `firmware/pins.h` in the same change as the
       microcontroller's nets, 1 name a net. ERC holds the 2 together.
     - Bring each hand-drawn track into its pad square, and branch off a
       track at 90 degrees: the DRC gate fails an acute junction.
3. **Place by rules** where a part's place follows from what it is for:
   state the rule, not the coordinate (`tools/placer.py`). A part added
   with `pcb_at` is fixed (a connector, a cell, a hole where the mechanics
   put it); every part added without one is placed. In `build()`, after
   every `d.add` and before any `d.track`:

   ```python
   import placer

   r = placer.Rules()
   r.edge("J2", "right")                    # its courtyard on the right edge
   r.group("U1", "L1", "C1", "R1", "R2")    # the regulator's parts together
   r.decouple("U2", "C4", within=1.0)       # C4 by a supply pin of U2
   r.near("R3", "U2", pin="4", within=1.5)  # R3's pad on pin 4's net, 1.5 mm from it
   r.side("TP1", "B.Cu")
   placer.place(d, r)
   ```

   Areas no part enters are the design's: `d.keepout(..., parts=True)` and
   `d.cutouts`. The placer keeps courtyards apart by the board's
   clearance (`Rules(spacing=)` for another), every courtyard inside the
   outline and every pad `edge_clearance` inside it, and among the places
   that hold every rule takes the shortest airwire; the same input gives
   the same board. A `near` gap is copper to copper. A part whose place
   holds no rule of the board's function can stay unnamed: its nets pull
   it. `workcenter design` prints `placed:` with the airwire and 1 `place:`
   line for each rule that does not hold, and exits 1: loosen the rule, give
   the board room, or fix the part by hand. A block that places its own
   parts (`blocks.mcu`) is let go with `r.free("U1", ...)`. Courtyards
   that touch leave the router no way between them; `r.margin("U1", 0.5)` keeps room round a
   part on every side.

   A placement is kept: `workcenter design` (and `design --check`, which
   `next` runs) reads the places found for the same inputs from
   `build/place-cache.json`, and `placed:` ends in `cached`. The key is
   everything the placer reads (each part's footprint, pins, nets and
   face, a fixed part's place, the rules, the outline, keep-outs,
   cutouts, pours, classes and the board's rules, and the placer's own
   source); a value, a field or a schematic place is not in it, so a
   changed resistor value places in well under a second. Every rule is
   checked again on a cached place, so a `place:` line is never hidden.
   `--no-cache` places again.

   Room the placer leaves by itself: a row of 4 pads or more that no
   track passes between (a QFN, a TSSOP, an LGA module) gets fan-out
   room in front of it, by its pitch and its pins on nets: 1.0 mm for 2
   pins, 1.45 mm for 3 or 4, 1.8 mm for 5 or more, at a 0.25 mm track, a
   0.2 mm clearance and a 0.6 mm via. A pad that would stand there in
   front of another net's pin goes to the end of its `near` rule's reach
   or beside the row. So give a decoupling capacitor at a fine-pitch
   chip a reach of 2 mm, not 1: at 1 mm it stands in the room, since a
   `near` rule outranks it. `r.escape("U1", 1.2)` sets another depth, 0
   none; `placer.escape_room(d, "U1")` gives the rooms of a placed part.
   A part and the parts its `near` rules hold move as 1 piece where that
   shortens the airwire by 2 mm or more.

   Clearances the placer holds between 2 parts' pads: a net class's own
   (`d.net_class("HV", [...], clearance=0.8)`), and what the board's rule
   file says and no class does, stated once:
   `r.apart("LNK_SW", "LNK_FB", mm=0.8)` keeps those nets' pads 0.8 mm
   from every net outside the list. A pair too near is 1 `place:` line
   with the 2 pads.

   An outline the design draws itself (a `Design` subclass with its own
   `outline_polygon`, and `hole_polygons` where it has holes) is read as
   drawn: every courtyard inside the polygon, every pad the edge
   clearance inside it. A part with pins through the board takes the
   other face only at its holes, so a part on the back may stand under a
   header's or a lying capacitor's body. A hole counts with no copper too:
   a USB receptacle's pegs are NPTH holes with `*.Mask` alone.

   Set `d.place_designators = True`: packed
   parts leave the library's designators on pads. Read the result
   with `workcenter render` and kistack's `placement_audit` as for a hand
   placement; hand tracks (`d.pad_at`) follow the parts wherever they land.
   The rules versions of 3 of Via's boards are `tests/boards/placed_boards.py`.

   **Place by hand** what no rule says. Keep courtyards apart; read them with the `footprint`
   command. Group by current: heater copper short, connectors at edges,
   decoupling beside the IC on the same face as its pins. Rotate with
   `pcb_rot`, 90 degrees at a time. Leave the router room: 0402 columns
   2.3 mm apart let one track pass, rows 1.7 mm apart let a via sit between
   them. A TSSOP's pads block its sides; signals reach them from under the
   body or from the row ends. On a board that has been routed, a new or
   moved part follows `PROCESSES.md` P29: the spot is read with `workcenter
   inspect map`, `crossed` and `islands`, and taken only when `workcenter
   inspect probe . --part REF --at X,Y` (with `--footprint LIB:NAME --nets
   1=NET,2=NET` for a new part) says `clear`.
4. **Generate and check.** `workcenter design design.py` then
   `workcenter erc .` and `workcenter drc .`. Fix every error except
   unconnected items before routing. Courtyard overlaps and pad clearance
   are placement mistakes the router cannot fix. Then, for each IC whose
   parts moved, `workcenter placement placement_audit . --ic U1` and
   `workcenter placement route_check . --ic U1` (kistack's checks; the
   `kistack` skill and its layout-placement guide say what to fix first).
   Hold the schematic to its parts' ratings before the board is routed:
   `workcenter ratings .` (the `ratings` skill). A part it fails is a
   line of `design.py` now, and a board routed again later.
   Read the parts' stock before the board is routed too:
   `workcenter stock . --boards <N> --assembler jlcpcb` (the `procurement`
   skill, "Stock before routing"). Take a part the assembler has first.
   Change a line it calls short now, or name an approved alternate.
   Run `workcenter erc .` before the route too. It costs seconds, and it
   names each crossed signal, each input nothing holds, each reset, strap
   and enable with no state at power-up, 2 parts at 1 address and each
   output the input it drives does not read (the `board-gates` skill,
   "What nobody declares"). A crossing found after the route is a new
   route. Stand each supply pin's capacitor beside the pin, its rail pad
   turned to it, and put the debug header or the test pads down with the
   microcontroller: the DRC gate measures both on the routed copper.
5. **Route.** `workcenter design design.py --route --passes 60`. The
   router is `auto` when none is named: FreeRouting first, Tracewright
   after it left a connection open, Tracewright first from 60 connections
   to make and FreeRouting only where it fails; the `router:` line says
   which ran and why. A route that leaves the board of the same design it
   would write over worse (more connections open, or as many and more DRC
   errors) is not kept: `route: not kept: ...` names both counts, the board stays, and the
   route's board is in `build/route/rejected/` (M369). The
   command prints what the router did, a `stitch:` line for each via it
   dropped through a pour's island with the pads that island holds, and
   which ground pads ended up on an island; `workcenter drc .` lists what
   stayed unrouted. Its exit code is the verdict: on exit 1 every file is
   still written and the last line says `red` with each failure, and a CI
   regenerate check fails on it (M85). A route that leaves every
   connection without copper (parts placed off the board, a width that
   enters no pad) prints the count as `unrouted` and exits 1; a board with
   nothing to route exits 0. After the route the command reads KiCad's
   DRC of the board it wrote and prints 1 `route:` line. `route: 0
   unconnected`: every connection has copper. `route: N unconnected; first
   <net>: <end> to <end>`: the route left N connections open and exits 1;
   the next line, `inspect: workcenter inspect net <board> <net>`, is the
   command that shows the net's pieces. Run it, then fix the first open
   net as below and route again. On a board copied from a routed
   version, a FreeRouting route takes `--seed <previous>/<name>.kicad_pcb`
   (with `--router auto` no seed is used: `seed: not used: ...`): the old
   router copper that still fits stays and only the rest is rerouted, so a
   part placed on a routed path costs its own nets, not the whole board
   (M89). With `d.fab` set, router vias and the generator's own vias keep
   each layer's hole clearance (Sierra's 13 mil on the inner layers, M79).
   FreeRouting stops early when it decides a connection cannot be made;
   more passes do not help. On a dense board (60 connections or more to
   make, or connections FreeRouting left open) the default router runs
   Tracewright where `workcenter doctor` shows `tracewright ok` (every
   installer builds it): it routes a copy of the board. A
   `router rule:` line then names a rule the router's own copper broke
   (a rule of the fab's rule file, which it does not read): that is the
   router's limit, so raise the named nets' class clearance to the rule's
   or route with `--router freerouting`; draw a net by hand only in a
   hand class; do not move parts for it (the autoroute skill,
   "Steps, a board router" and "Steps, which router"). The `open:` lines name each net left open and
   its likely cause (a class too wide for a pad, a pad walled in, no lane
   between the ends, a hand class with no copper); fix the placement or the
   class first. The `repeat:` line's hashes say whether 2 runs had 1 input:
   the same input routes to the same board. For each one left:
   - A width that cannot enter a pad, a crowded region, or a board too
     small: change the design, not the router settings.
   - A link the router could not find but a person can: draw it with
     `d.track(net, [(x, y), ...], layer)` and `d.via(net, x, y)` at the
     end of `build()`. The router keeps hand-routed copper and routes
     around it. Draw the heavy loop first (battery feed, heater return),
     then the taps and gate drives, one net at a time, with
     `workcenter drc .` between rounds: the DRC names the pad or track
     each slip touches. End tracks on pad centres, taken from the design:
     `d.pad_at("J1", "2")` is the pad's centre as the generator places it
     (mirrored for a part on the back, turned with the part), and
     `d.pad_box("J1", "2")` its copper. Never type a pad's place or work
     it out from the footprint. A part moved in the same change then takes
     its tracks with it. A long hand route is a wall on its layer: list the pads it
     cuts off from their nets first, and move a part rather than draw a
     lane that leaves one with no way in.
   - A ground pad cut off from the pour: the design command already
     routes again with a via reserved beside it (`--rounds`); if it still
     reports the island, move the walling track or the part.
   - Pours split into halves (a column of tracks across the board on both
     faces): keep a ground corridor, a `d.keepout` strip along one edge of
     one face with tracks and vias forbidden and the pour allowed. The pour
     then runs end to end on that face and every island on the other face
     can be stitched to it.

   Read the routed board with `workcenter inspect`, never with a script of
   your own; it uses KiCad's geometry and the board's own rules:
   - `inspect map . --box X0 X1 Y0 Y1` before any hand route or move: one
     PNG per copper layer of the window in `build/inspect/`, with pad names,
     nets, tracks, vias, pours, keep-outs and courtyards on a 1 mm grid.
     `inspect list . --box ...` prints the same items with their
     coordinates (`--json`, `--layer`, `--net`), the source for a
     coordinate in `d.track` or `d.via`.
   - `inspect probe . --via X,Y --net N` and `--track "X,Y X,Y" --layer L
     --net N` before every hand via and track: every other-net item nearer
     than its clearance on each layer, hole to copper with the project's
     `.kicad_dru` (13 mil on inner layers for Sierra), hole to hole, the
     edge, and each keep-out by name. Write it into `design.py` only when the
     probe says `clear` (M91).
   - `inspect net . N` when the DRC reports a net unconnected: its connected
     groups and the pads each holds, so the missing link is named.
   - `inspect islands .` (GND by default) when the design prints an
     `island:` line, and before and after a change in a poured area: each
     piece per layer, what it holds, and the pieces no via reaches.
   - `inspect crossed <old board> --box ... --new .` after a part moved
     onto routed copper: the nets that ran through the spot, and the ones
     the new route left open.
   - `inspect resistance . N --from R.P --to R.P` for a track's resistance
     in a deck or a calculation: each layer's thickness from the stackup
     (inner layers are often 15 µm, not 35), each via barrel, 20 °C or
     `--temp`. Never estimate it by habit (M93).

   Run `workcenter decisions . --no-source`. Each entry is a choice nothing explains: a block's own
   offset from its IC, Via's default track width on a net that carries current. For each on a power part
   or a power net, open the datasheet's layout section, then state the choice in the design file: a
   `placer.Rules` rule, or a net class with a width.
6. **Gates.** `workcenter gates .` until GREEN. `workcenter render .` for
   the images: schematic, both faces, 3D top, bottom and isometric, and every
   layer on its own (`layers/`, `layers.png`); `--views spin` adds a GIF of
   the 3D board turning round, which a finished version carries for every
   board and its assembly (`PROCESSES.md` P23). Commit
   `design.py`, any `models/*.wrl`, and the generated `.kicad_*` files
   together; the generated files are what KiCad opens.

## The loop

After the first route, work in this order: `check`, `check`, `check`,
`gates`, `finish`.

1. Edit `design.py` or a deck. Run `workcenter check design.py`. It does
   steps 4 and 5 and the quick judgments in 1 command: generate, place,
   route, ERC, DRC with the legend, and SIM as written.
2. Read its lines. A stage reads `PASS`, `FAIL` or `SKIPPED-unchanged`.
   A failed stage names its first problems with the net or the part and
   the place. Fix the first one in `design.py` and run it again.
3. A stage whose files did not change is not run again, so a run after a
   small edit is short. `workcenter check design.py --force` runs every
   stage. Its router is `design --route`'s default, `auto` (a board placed
   by rules too); `--router freerouting` or `tracewright` names 1. A route
   by another router, or another version of it, runs again, and a route
   that leaves the board worse than it was is not kept.
4. `check` is no gate. It runs no corner, no frequency plan and no
   export, and it prints no verdict. When no stage fails, run
   `workcenter gates . --strict`. A red gate sends you back to step 1.
5. On GREEN, run `workcenter finish .` (the version folder, for a project
   kept as version folders). It runs the gates with their report, the
   pictures, the costs, the sources, the verification and the contents,
   and prints 1 table and what is left for a person.

The other commands of steps 4 to 6 stay for what `check` does not run:
`workcenter ratings .`, the placement checks, `inspect`, and a route with
`--seed` or `--order`. `check` routes as `workcenter design design.py
--route` does, with that command's defaults.

## Checks

- `python3 tools/kicadgen.py pins` was run for every symbol with more than
  2 pins before nets were assigned.
- ERC: 0 errors and 0 warnings. Library-table warnings are suppressed in
  the generated project because every symbol and footprint is embedded.
- The schematic is wired (`sch_wires`) and its plot was read; DRC shows no
  parity warning (each wired net carries its own name).
- A design that declares simulation prints no `sim:` line, and the netlist
  KiCad exports from its schematic ran once in ngspice.
- `workcenter render` names no part drawn without a 3D body.
- DRC: 0 errors. Silkscreen warnings near board edges are acceptable;
  clearance and courtyard warnings are not.
- The design file is the only hand-written source; nobody edits the
  generated KiCad files. Hand-routed copper lives in `build()` too.
- The README names each part choice and the reason, and lists every
  external contact with its net, pad and position.
