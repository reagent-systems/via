"""Write the project footprints into Rosetta.pretty.

    python3 footprints/make_footprints.py      # from the board's folder

Thumbstick_ALPS_RKJXV122400R: ALPS Alpine's ThumbPointer RKJXV122400R (the stick of PlayStation and
Xbox pads) from the "Mounting Hole Dimensions" of its catalog page, Drawing No. 1, viewed from the
mounting side; the origin is the stick's centre. Hall-effect drop-in sticks use the same holes, with
VCC, the output and GND on each axis's 3 pins.

  6 x d1.0 axis pins, 2.5 mm pitch: A row at y -8.73 (1 at x +2.5), B column at x +8.73 (1 at y +2.5)
  4 x d1.5 frame legs at (+-6.325, +-5.0)
  2 x d1.6 +-0.05 locating holes at (+-4.3, 0), not plated
  4 x d1.2 push-switch pins a (-3.25, 5.6), c (3.25, 5.6), b (-3.25, 10.1), d (3.25, 10.1)
  the prohibited wiring area (d4 at the centre, d3.5 at (0, 8), a 2.2 mm slot between, 4 x d2.6
  at (+-3.5, +-3.4)) is a keep-out in design.py, so the router and the DRC hold it.

USB_C_Receptacle_GCT_USB4085_Edge and ESP32-WROOM-32E_Edge (v0.4): KiCad's own footprints, copied
from the installed library with the silkscreen lines that hang past the board's edge left out: the
receptacles' sides and front beyond y 6 mm (the tab's edge stands at 7.6 mm), and the module's pin-1
triangle, which stands on the dip's edge. A strict DRC fails on KiCad's silk_edge_clearance warning.
Pads, courtyards, the Fab drawing and the 3D body are KiCad's, unchanged.

LED_Vishay_VLMRGB1500 (v0.4): Vishay's 0404 RGB LED (document 80510, Rev. 1.1, page 5), seen from the
top: 4 pads 0.45 mm square, 0.40 mm apart, 1 the common anode (top right), 2 red (bottom right), 3
green (bottom left), 4 blue (top left), as the drawing's top view numbers them; the body 1.0 x 1.0 mm.

ST_DFN-10_2x3mm_P0.5mm (v0.4): the STC3115 gas gauge's DFN10 from ST's footprint recommendation (DocID023755
Rev 9, figure 20, page 31). KiCad's 2 x 3 mm DFN-10s all carry an exposed pad the STC3115 has not.
"""

from __future__ import annotations

import os
import re
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
NS = uuid.UUID("2f6f9d0e-8f5a-4f7e-9a51-0c6d1f0b7a11")


def uid(key: str) -> str:
    return str(uuid.uuid5(NS, key))


def text(kind: str, value: str, x: float, y: float, layer: str, hide: bool = False) -> str:
    return (f'\t(property "{kind}" "{value}"\n\t\t(at {x} {y} 0)\n\t\t(layer "{layer}")\n'
            + ("\t\t(hide yes)\n" if hide else "")
            + f'\t\t(uuid "{uid(kind)}")\n\t\t(effects\n\t\t\t(font\n\t\t\t\t(size 1 1)\n\t\t\t\t(thickness 0.15)\n\t\t\t)\n\t\t)\n\t)\n')


def fab_reference(size: float, thickness: float, key: str) -> str:
    """The part's designator inside its body on F.Fab, as KiCad's own footprints carry it: the EXPORT
    gate's assembly drawing prints it."""
    return (f'\t(fp_text user "${{REFERENCE}}"\n\t\t(at 0 0 0)\n\t\t(layer "F.Fab")\n\t\t(uuid "{uid(key)}")\n'
            f'\t\t(effects\n\t\t\t(font\n\t\t\t\t(size {size} {size})\n\t\t\t\t(thickness {thickness})\n\t\t\t)\n\t\t)\n\t)\n')


def rect(x1, y1, x2, y2, layer, width, key):
    return (f'\t(fp_rect\n\t\t(start {x1} {y1})\n\t\t(end {x2} {y2})\n\t\t(stroke\n\t\t\t(width {width})\n'
            f'\t\t\t(type solid)\n\t\t)\n\t\t(fill no)\n\t\t(layer "{layer}")\n\t\t(uuid "{uid(key)}")\n\t)\n')


def circle(cx, cy, r, layer, width, key):
    return (f'\t(fp_circle\n\t\t(center {cx} {cy})\n\t\t(end {cx + r} {cy})\n\t\t(stroke\n\t\t\t(width {width})\n'
            f'\t\t\t(type solid)\n\t\t)\n\t\t(fill no)\n\t\t(layer "{layer}")\n\t\t(uuid "{uid(key)}")\n\t)\n')


def pad(number, x, y, size, drill, key, shape="circle", kind="thru_hole"):
    layers = '"*.Cu" "*.Mask"'
    return (f'\t(pad "{number}" {kind} {shape}\n\t\t(at {x} {y})\n\t\t(size {size} {size})\n\t\t(drill {drill})\n'
            f'\t\t(layers {layers})\n\t\t(uuid "{uid(key)}")\n\t)\n')


def thumbstick() -> None:
    name = "Thumbstick_ALPS_RKJXV122400R"
    out = [f'(footprint "{name}"\n\t(version 20260206)\n\t(generator "rosetta")\n\t(layer "F.Cu")\n'
           '\t(descr "ALPS RKJXV122400R ThumbPointer, 2-axis stick with centre push; Hall-effect drop-ins share it. '
           'Catalog Drawing No. 1, mounting hole dimensions")\n\t(tags "thumbstick joystick hall")\n']
    out.append(text("Reference", "REF**", 0, -11.6, "F.SilkS"))
    out.append(text("Value", name, 0, 12.6, "F.Fab"))
    out.append("\t(attr through_hole)\n")
    out.append(fab_reference(1, 0.15, "fab-ref"))
    # The body, 18.2 x 21.7 (catalog), and its courtyard round every pad.
    out.append(rect(-9.1, -10.2, 10.1, 11.5, "F.Fab", 0.1, "fab"))
    out.append(rect(-9.6, -10.7, 10.6, 12.0, "F.CrtYd", 0.05, "crtyd"))
    out.append(rect(-9.2, -10.3, 10.2, 11.6, "F.SilkS", 0.12, "silk"))
    out.append(circle(0, 0, 9.0, "F.Fab", 0.1, "cap"))
    for k, x in ((1, 2.5), (2, 0.0), (3, -2.5)):
        out.append(pad(f"A{k}", x, -8.73, 1.6, 1.0, f"A{k}"))
    for k, y in ((1, 2.5), (2, 0.0), (3, -2.5)):
        out.append(pad(f"B{k}", 8.73, y, 1.6, 1.0, f"B{k}"))
    for n, x, y in (("a", -3.25, 5.6), ("c", 3.25, 5.6), ("b", -3.25, 10.1), ("d", 3.25, 10.1)):
        out.append(pad(n, x, y, 1.9, 1.2, n))
    for i, (x, y) in enumerate(((-6.325, -5.0), (6.325, -5.0), (-6.325, 5.0), (6.325, 5.0))):
        out.append(pad("MP", x, y, 2.3, 1.5, f"MP{i}"))
    for i, x in enumerate((-4.3, 4.3)):
        out.append(pad("", x, 0.0, 1.6, 1.6, f"loc{i}", kind="np_thru_hole"))
    out.append('\t(model "${KIPRJMOD}/models/thumbstick.wrl"\n\t\t(offset\n\t\t\t(xyz 0 0 0)\n\t\t)\n\t\t(scale\n'
               '\t\t\t(xyz 1 1 1)\n\t\t)\n\t\t(rotate\n\t\t\t(xyz 0 0 0)\n\t\t)\n\t)\n)\n')
    (HERE / "Rosetta.pretty" / f"{name}.kicad_mod").write_text("".join(out), encoding="utf-8")


def smd(number, x, y, size, key):
    return (f'\t(pad "{number}" smd rect\n\t\t(at {x} {y})\n\t\t(size {size} {size})\n'
            f'\t\t(layers "F.Cu" "F.Paste" "F.Mask")\n\t\t(uuid "{uid(key)}")\n\t)\n')


def vlmrgb1500() -> None:
    name = "LED_Vishay_VLMRGB1500"
    out = [f'(footprint "{name}"\n\t(version 20260206)\n\t(generator "rosetta")\n\t(layer "F.Cu")\n'
           '\t(descr "Vishay VLMRGB1500 0404 RGB LED, common anode, document 80510 page 5")\n\t(tags "LED RGB 0404")\n']
    out.append(text("Reference", "REF**", 0, -1.6, "F.SilkS"))
    out.append(text("Value", name, 0, 1.6, "F.Fab"))
    out.append("\t(attr smd)\n")
    out.append(fab_reference(0.35, 0.05, "led-fab-ref"))
    out.append(rect(-0.5, -0.5, 0.5, 0.5, "F.Fab", 0.05, "led-fab"))
    out.append(rect(-0.85, -0.85, 0.85, 0.85, "F.CrtYd", 0.05, "led-crtyd"))
    for n, x, y in (("1", 0.425, -0.425), ("2", 0.425, 0.425), ("3", -0.425, 0.425), ("4", -0.425, -0.425)):
        out.append(smd(n, x, y, 0.45, f"led-{n}"))
    out.append(")\n")
    (HERE / "Rosetta.pretty" / f"{name}.kicad_mod").write_text("".join(out), encoding="utf-8")


def st_dfn10() -> None:
    """ST's DFN10 2 x 3 mm of the STC3115 (DocID023755 Rev 9, table 16 and figure 20, page 31): 10 pads
    0.25 x 0.85 mm at 0.5 mm, the 2 rows 1.0 mm apart at their inner ends; no exposed pad. Pins 1-5 down
    the left (ALM at the top), 6-10 up the right, as figure 2's top view (page 5) numbers them."""
    name = "ST_DFN-10_2x3mm_P0.5mm"
    out = [f'(footprint "{name}"\n\t(version 20260206)\n\t(generator "rosetta")\n\t(layer "F.Cu")\n'
           '\t(descr "ST DFN10 2.0 x 3.0 mm, 0.5 mm pitch, no exposed pad: STC3115, DocID023755 Rev 9, page 31")\n'
           '\t(tags "DFN 10 ST STC3115")\n']
    out.append(text("Reference", "REF**", 0, -2.6, "F.SilkS"))
    out.append(text("Value", name, 0, 2.6, "F.Fab"))
    out.append("\t(attr smd)\n")
    out.append(fab_reference(0.6, 0.09, "dfn-fab-ref"))
    out.append(rect(-1.0, -1.5, 1.0, 1.5, "F.Fab", 0.1, "dfn-fab"))
    out.append(rect(-1.6, -1.75, 1.6, 1.75, "F.CrtYd", 0.05, "dfn-crtyd"))
    out.append(circle(-1.75, -1.45, 0.1, "F.SilkS", 0.2, "dfn-pin1"))
    for i in range(5):
        for number, x, y in ((i + 1, -0.925, -1.0 + 0.5 * i), (10 - i, 0.925, -1.0 + 0.5 * i)):
            out.append(f'\t(pad "{number}" smd rect\n\t\t(at {x} {y})\n\t\t(size 0.85 0.25)\n'
                       f'\t\t(layers "F.Cu" "F.Paste" "F.Mask")\n\t\t(uuid "{uid(f"dfn-{number}")}")\n\t)\n')
    out.append('\t(model "${KICAD10_3DMODEL_DIR}/Package_DFN_QFN.3dshapes/DFN-10-1EP_2x3mm_P0.5mm_EP0.64x2.4mm.step"'
               '\n\t\t(offset\n\t\t\t(xyz 0 0 0)\n\t\t)\n\t\t(scale\n\t\t\t(xyz 1 1 1)\n\t\t)\n\t\t(rotate\n\t\t\t(xyz 0 0 0)\n\t\t)\n\t)\n)\n')
    (HERE / "Rosetta.pretty" / f"{name}.kicad_mod").write_text("".join(out), encoding="utf-8")


KICAD_FOOTPRINTS = Path(os.environ.get("KICAD10_FOOTPRINT_DIR", "/usr/share/kicad/footprints"))


def edge_copy(lib: str, name: str, new: str, drop) -> None:
    """KiCad's footprint `lib`/`name` as `new` in Rosetta.pretty, without the top-level silkscreen items
    `drop` picks (its kind and its points)."""
    text = (KICAD_FOOTPRINTS / f"{lib}.pretty" / f"{name}.kicad_mod").read_text(encoding="utf-8")
    out, dropped = [], 0
    for item in re.split(r"(?=\n\t\()", text):
        body = item.strip()
        kind = body[1:].split(None, 1)[0] if body.startswith("(") else ""
        pts = [(float(x), float(y)) for x, y in re.findall(r"\((?:start|end|xy|mid) ([-\d.]+) ([-\d.]+)\)", body)]
        if "SilkS" in body and kind.startswith("fp_") and drop(kind, pts):
            dropped += 1
            continue
        out.append(item)
    text = "".join(out).replace(f'(footprint "{name}"', f'(footprint "{new}"', 1)
    (HERE / "Rosetta.pretty" / f"{new}.kicad_mod").write_text(text, encoding="utf-8")
    print(f"{new}: {dropped} silkscreen items left out")


if __name__ == "__main__":
    thumbstick()
    vlmrgb1500()
    st_dfn10()
    edge_copy("Connector_USB", "USB_C_Receptacle_GCT_USB4085", "USB_C_Receptacle_GCT_USB4085_Edge",
              lambda kind, pts: kind == "fp_line" and max(y for _, y in pts) > 6.0)
    edge_copy("RF_Module", "ESP32-WROOM-32E", "ESP32-WROOM-32E_Edge",
              lambda kind, pts: kind == "fp_poly" and min(y for _, y in pts) < -6.0 + 1e-6 and len(pts) <= 4)
    print(f"wrote {HERE / 'Rosetta.pretty'}")
