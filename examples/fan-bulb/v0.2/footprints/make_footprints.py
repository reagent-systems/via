"""Lark's own footprints, written into Lark.pretty/ from the joints in bulb.py.

    python3 footprints/make_footprints.py      # from the version's folder

For each joint of bulb.JOINTS:

- Tongue_<joint>: the pads on a tongue's face, TP_W (or HV_W) along the tongue and PAD_Z high,
  above the disc's top face. The origin is the bulb's axis at the pads' middle height, so the
  design places it at bulb.tongue_at(), on bulb.tongue_layer().
- SlotPads_<joint>: the pads beside the slot that tongue passes through, TP_D deep from EDGE_PAD
  outside the slot's edge: on the light disc's top face, or on the ear's underside. The origin is
  the board's centre.

A solder fillet joins each tongue pad to its disc pad across the corner they make.

And 2 parts KiCad's library draws only another way: CP_Radial_D8.0mm_L11.5mm_P3.50mm_Lying, the
driver's bulk capacitors laid along the board, and RV_Radial_D7.0mm_T4.4mm_P5.00mm_Vishay_VDRS05_Lying,
its varistor laid the same way.

And the ear's microphones (v0.2): Infineon_PG-LLGA-5-4_Port0.66, KiCad's Infineon_PG-LLGA-5-1 (the
IM69D130's lands, which Infineon draws the same for the IM67D130A, datasheet rev 1.00, figure 8,
page 16) with the port drilled 0.66 mm, not 0.8 mm: Infineon's ring of copper starts at R0.58, and
0.66 mm leaves the board's least hole clearance, 0.25 mm, between the hole and the ring. Infineon
asks only that the board's port be larger than the microphone's own, 0.325 mm (figure 7, page 15),
and recommends 0.8 mm.

And 2 of KiCad's footprints with their outline taken off the silkscreen (v0.2), for parts that
stand past their board's edge, where the fab prints nothing; each outline stays on F.Fab and its
courtyard on F.CrtYd: ESP32-C6-MINI-1_NoSilk, the brain's radio module, whose antenna stands past
the mast, and L_Radial_D9.5mm_P5.00mm_Fastron_07HVP_NoSilk, the driver's chokes in the neck's cone.
"""

from __future__ import annotations

import sys
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import bulb  # noqa: E402
import kicadgen  # noqa: E402

NS = uuid.UUID("5b1f0d3e-7a9c-4e21-b8d4-0c6f2e9a1b73")


def uid(key: str) -> str:
    return str(uuid.uuid5(NS, key))


def fmt(v: float) -> str:
    s = f"{v:.4f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def text(kind: str, value: str, y: float, layer: str, key: str) -> str:
    return (
        f'\t(property "{kind}" "{value}"\n\t\t(at 0 {fmt(y)} 0)\n\t\t(layer "{layer}")\n\t\t(hide yes)\n'
        f'\t\t(uuid "{uid(key)}")\n\t\t(effects\n\t\t\t(font\n\t\t\t\t(size 0.6 0.6)\n\t\t\t\t(thickness 0.1)\n\t\t\t)\n\t\t)\n\t)\n'
    )


def rect(layer: str, x0: float, y0: float, x1: float, y1: float, key: str) -> str:
    return (
        f"\t(fp_rect\n\t\t(start {fmt(x0)} {fmt(y0)})\n\t\t(end {fmt(x1)} {fmt(y1)})\n"
        f"\t\t(stroke\n\t\t\t(width 0.05)\n\t\t\t(type solid)\n\t\t)\n\t\t(fill no)\n"
        f'\t\t(layer "{layer}")\n\t\t(uuid "{uid(key)}")\n\t)\n'
    )


def footprint(name: str, descr: str, pads: list[tuple[float, float, float, float]]) -> str:
    """SMD pads given as boxes (x0, y0, x1, y1) in the footprint's frame, numbered in order."""
    body = []
    for k, (x0, y0, x1, y1) in enumerate(pads):
        cx, cy, w, h = (x0 + x1) / 2, (y0 + y1) / 2, x1 - x0, y1 - y0
        body.append(
            f'\t(pad "{k + 1}" smd rect\n\t\t(at {fmt(cx)} {fmt(cy)})\n\t\t(size {fmt(w)} {fmt(h)})\n'
            f'\t\t(layers "F.Cu" "F.Mask")\n\t\t(uuid "{uid(f"{name}/pad/{k}")}")\n\t)'
        )
    xs = [p[0] for p in pads] + [p[2] for p in pads]
    ys = [p[1] for p in pads] + [p[3] for p in pads]
    c = 0.15
    return (
        f'(footprint "{name}"\n\t(version 20241229)\n\t(generator "make_footprints")\n\t(layer "F.Cu")\n'
        f'\t(descr "{descr}")\n\t(tags "joint tongue slot bulb")\n'
        + text("Reference", "J**", min(ys) - 1.0, "F.SilkS", f"{name}/ref")
        + text("Value", name, max(ys) + 1.0, "F.Fab", f"{name}/value")
        + "\t(attr smd exclude_from_pos_files exclude_from_bom)\n"
        + rect("F.CrtYd", min(xs) - c, min(ys) - c, max(xs) + c, max(ys) + c, f"{name}/court")
        + "\n".join(body)
        + "\n)\n"
    )


def tongue(j: bulb.Joint) -> tuple[str, str]:
    """The tongue's pads: x along the tongue, y down the board. A part on a back face is mirrored
    in y (kicadgen, as KiCad flips it), so the same pads serve either face."""
    zc = (j.pad_z[0] + j.pad_z[1]) / 2
    h = j.pad_z[1] - j.pad_z[0]
    pads = []
    for at in j.along:
        pads.append((at - j.width / 2, -h / 2, at + j.width / 2, h / 2))
    name = f"Tongue_{j.name}"
    descr = (
        f"Lark joint {j.name}: {len(j.along)} pads on the {j.board}'s tongue, {fmt(j.width)} x {fmt(h)} mm, "
        f"their middle at z {fmt(zc)} mm; place at the bulb's axis"
    )
    return name, footprint(name, descr, pads)


def slot(j: bulb.Joint) -> tuple[str, str]:
    """The slot board's pads from its centre, x bulb x. On the light disc's top face y is minus bulb
    y; on the ear's underside the footprint goes on B.Cu, which kicadgen mirrors in y, so y is bulb y."""
    pads = []
    for _, (x0, y0, x1, y1) in bulb.joint_pad_boxes(j):
        pads.append((x0, -y1, x1, -y0) if j.slot == "light" else (x0, y0, x1, y1))
    name = f"SlotPads_{j.name}"
    descr = f"Lark joint {j.name}: {len(pads)} pads beside the slot of the {j.board}'s tongue; place at the disc's centre"
    return name, footprint(name, descr, pads)


def tht_pad(num: str, x: float, y: float, size: float, drill: float, key: str, shape: str = "circle") -> str:
    return (
        f'\t(pad "{num}" thru_hole {shape}\n\t\t(at {fmt(x)} {fmt(y)})\n\t\t(size {fmt(size)} {fmt(size)})\n'
        f'\t\t(drill {fmt(drill)})\n\t\t(layers "*.Cu" "*.Mask")\n\t\t(remove_unused_layers no)\n\t\t(uuid "{uid(key)}")\n\t)'
    )


def smd_pad(num: str, x: float, y: float, w: float, h: float, key: str) -> str:
    return (
        f'\t(pad "{num}" smd rect\n\t\t(at {fmt(x)} {fmt(y)})\n\t\t(size {fmt(w)} {fmt(h)})\n'
        f'\t\t(layers "F.Cu" "F.Mask" "F.Paste")\n\t\t(uuid "{uid(key)}")\n\t)'
    )


def designator(x: float, y: float, key: str) -> str:
    """The part's designator inside its body on F.Fab, as KiCad's own footprints carry it: the EXPORT gate's
    assembly drawing prints it."""
    return (
        f'\t(fp_text user "${{REFERENCE}}"\n\t\t(at {fmt(x)} {fmt(y)} 0)\n\t\t(layer "F.Fab")\n\t\t(uuid "{uid(key)}")\n'
        f"\t\t(effects\n\t\t\t(font\n\t\t\t\t(size 1 1)\n\t\t\t\t(thickness 0.15)\n\t\t\t)\n\t\t)\n\t)\n"
    )


def lying_cap(d: float, length: float, pitch: float) -> tuple[str, str]:
    """A radial electrolytic laid on the board: its 2 leads bent 90 degrees into holes `pitch` apart
    on the x axis, the can lying along +y from 1.0 mm past them. The leads are 0.6 mm (Nichicon ULD,
    phi-d for phi-D 8): 0.9 mm holes. Pad 1 is +."""
    name = f"CP_Radial_D{d:.1f}mm_L{length}mm_P{pitch:.2f}mm_Lying"
    y0, y1 = 1.0, 1.0 + length + 0.5  # the sleeve stands 0.5 mm past the can's end
    body = [
        tht_pad("1", -pitch / 2, 0.0, 1.6, 0.9, f"{name}/1", "rect"),
        tht_pad("2", pitch / 2, 0.0, 1.6, 0.9, f"{name}/2"),
    ]
    return name, (
        f'(footprint "{name}"\n\t(version 20241229)\n\t(generator "make_footprints")\n\t(layer "F.Cu")\n'
        f'\t(descr "Radial electrolytic {fmt(d)} x {fmt(length)} mm laid on the board, leads bent into {fmt(pitch)} mm '
        f'holes, the can along +y; Lark\'s bulk capacitors in the bulb\'s neck")\n\t(tags "capacitor electrolytic lying")\n'
        + text("Reference", "C**", -2.0, "F.SilkS", f"{name}/ref")
        + text("Value", name, y1 + 1.0, "F.Fab", f"{name}/value")
        + "\t(attr through_hole)\n"
        + rect("F.CrtYd", -d / 2 - 0.25, -1.05, d / 2 + 0.25, y1 + 0.25, f"{name}/court")
        + rect("F.Fab", -d / 2, y0, d / 2, y1, f"{name}/fab")
        + designator(0.0, (y0 + y1) / 2, f"{name}/fab-ref")
        + "\n".join(body)
        + "\n)\n"
    )


def lying_varistor() -> tuple[str, str]:
    """Vishay VDRS05C150 laid on the board: a 7.0 mm disc, 4.4 mm thick at the most, 9.0 mm from its
    seating plane to its top (Vishay 29081, page 5: D 7.0, A 9.0, 0.6 mm leads 5 +- 1.0 mm apart; page 3:
    T 4.4), its 2 leads bent 90 degrees into 0.9 mm holes 5.0 mm apart on the x axis, the disc along +y
    from 1.0 mm past them."""
    name = "RV_Radial_D7.0mm_T4.4mm_P5.00mm_Vishay_VDRS05_Lying"
    d, a, pitch = 7.0, 9.0, 5.0
    body = [tht_pad("1", -pitch / 2, 0.0, 1.5, 0.9, f"{name}/1"), tht_pad("2", pitch / 2, 0.0, 1.5, 0.9, f"{name}/2")]
    return name, (
        f'(footprint "{name}"\n\t(version 20241229)\n\t(generator "make_footprints")\n\t(layer "F.Cu")\n'
        f'\t(descr "Vishay VDRS05 disc varistor, 7.0 x 9.0 x 4.4 mm, laid on the board, leads bent into 5.0 mm holes")\n'
        f'\t(tags "varistor MOV radial lying")\n'
        + text("Reference", "RV**", -2.0, "F.SilkS", f"{name}/ref")
        + text("Value", name, a + 1.0, "F.Fab", f"{name}/value")
        + "\t(attr through_hole)\n"
        + rect("F.CrtYd", -d / 2 - 0.25, -1.0, d / 2 + 0.25, a + 0.25, f"{name}/court")
        + rect("F.Fab", -d / 2, 1.0, d / 2, a, f"{name}/fab")
        + designator(0.0, (1.0 + a) / 2, f"{name}/fab-ref")
        + "\n".join(body)
        + "\n)\n"
    )


def infineon_llga_port(drill: float = 0.66) -> tuple[str, str]:
    """KiCad's Infineon_PG-LLGA-5-1 with its port hole drilled `drill` mm: every pad and line as KiCad
    draws them, the name and the hole changed."""
    src = Path(kicadgen.FOOTPRINT_DIR) / "Sensor_Audio.pretty" / "Infineon_PG-LLGA-5-1.kicad_mod"
    text = src.read_text(encoding="utf-8")
    name = f"Infineon_PG-LLGA-5-4_Port{drill:.2f}"
    old = '(pad "" np_thru_hole circle\n\t\t(at 0.68 0)\n\t\t(size 0.8 0.8)\n\t\t(drill 0.8)'
    if old not in text:
        raise SystemExit(f"{src}: its port hole is not where make_footprints.py looks for it")
    text = text.replace(old, old.replace("0.8 0.8", f"{fmt(drill)} {fmt(drill)}").replace("(drill 0.8)", f"(drill {fmt(drill)})"))
    text = text.replace('(footprint "Infineon_PG-LLGA-5-1"', f'(footprint "{name}"', 1)
    return name, text


def no_silk(lib: str, base: str) -> tuple[str, str]:
    """KiCad's footprint `base` of `lib` with every line, circle and polygon of F.SilkS left out."""
    src = Path(kicadgen.FOOTPRINT_DIR) / f"{lib}.pretty" / f"{base}.kicad_mod"
    lines = src.read_text(encoding="utf-8").split("\n")
    out, block, kept = [], [], 0
    for line in lines:
        if block:
            block.append(line)
            if line == "\t)":
                text = "\n".join(block)
                if '(layer "F.SilkS")' not in text:
                    out.extend(block)
                else:
                    kept += 1
                block = []
            continue
        if line.startswith("\t(fp_"):
            block = [line]
            continue
        out.append(line)
    if not kept:
        raise SystemExit(f"{src}: no line of F.SilkS found to leave out")
    name = f"{base}_NoSilk"
    text = "\n".join(out).replace(f'(footprint "{base}"', f'(footprint "{name}"', 1)
    return name, text


def main() -> None:
    lib = HERE / "Lark.pretty"
    lib.mkdir(exist_ok=True)
    made = [lying_cap(8.0, 11.5, 3.5), lying_varistor(), infineon_llga_port(), no_silk("RF_Module", "ESP32-C6-MINI-1"),
            no_silk("Inductor_THT", "L_Radial_D9.5mm_P5.00mm_Fastron_07HVP")]
    for j in bulb.JOINTS:
        made += [tongue(j), slot(j)]
    for name, body in made:
        (lib / f"{name}.kicad_mod").write_text(body, encoding="utf-8")
        print(f"wrote {lib / name}.kicad_mod")


if __name__ == "__main__":
    main()
