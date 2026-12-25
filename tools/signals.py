#!/usr/bin/env python3
"""signals — a schematic whose signals cross where they must and do not where they must not.

KiCad's ERC knows that a pin is an input or an output. It does not know that a UART's TX goes to the
other side's RX, that SDA goes to SDA, that D+ goes to D+, or that a crystal belongs on the oscillator's
own pins. The ERC gate asks this module, which reads the netlist and judges each net by its pins' names:

    I2C, USB, CAN, SWD    like to like: SDA to SDA, D+ to D+, CANH to CANH, SWDIO to SWDIO
    UART                  crossed: a pin that drives (TX) meets a pin that listens (RX); a CAN or RS-485
                          transceiver's TXD or DI listens
    SPI                   MOSI to MOSI and MISO to MISO; SDI and SDO are read from the side of their own
                          part, the controller or the peripheral; SCK to SCK, a chip select on no data line
    differential pairs    P to P and N to N, unless the receiver inverts by its standard or its datasheet
    I2C pull-ups          1 resistor on each line, to 1 supply, between the least and the greatest value
                          NXP's UM10204 gives
    crystals              both signal pins on the 2 pins of 1 oscillator, of the crystal's own range

A pin's functions come from its name (`GPIO19/USB_D-`), from the alternates its symbol lists (KiCad's
STM32 symbols), or from rules/signals/signals.json, which holds the function tables of chips whose
symbols list none. A net is followed through series resistors, capacitors, ferrites, common mode chokes,
level shifters and flow-through ESD parts, so a crossing behind one of them is the same crossing. A part
marked DNP keeps its pads, so its pins are judged; a series part or a pull-up marked DNP joins nothing.

What the files cannot say, `pins.json` beside the schematic says once, under "swapped-signals"
(tools/pinsfile.py):

    {"swapped-signals": {
       "pins": {"U1.GPIO16": {"as": "USB_DP", "software": true, "from": "firmware/usb.c, PIO USB"}},
       "pullups": {"I2C_SDA": {"board": "../motion", "net": "I2C_SDA"},
                   "SOM_SDA": {"inside": "U1", "from": "module datasheet, section 5, page 21"}},
       "speeds": {"I2C_SDA": "fast-plus"},
       "polarity": {"U2.RXN": "datasheet, section 8.3, page 20: the receiver inverts"}}}

A pin that nothing names a function for is `not judged`: a warning, and a failure under --strict.

Standard library only. `tools/workcenter` exports the netlist; no engine runs here.
"""

from __future__ import annotations

import json
import re
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

import pinsfile
import ratings
from simneeds import GROUND_RE, is_rail, schematic_texts

RULES = Path(__file__).resolve().parents[1] / "rules" / "signals" / "signals.json"
TAG = "swapped-signals"
STATED = pinsfile.label(TAG)  # the place of what the project states, as a line names it
# The documents this file cites, by their ids in rules/references/index.json (`workcenter references rules`).
CITES = {
    "nxp-um10204": "Rev. 7.0, section 3.1.1, page 8; tables 10 and 11, pages 43 and 44; section 7.1, page 50",
    "usb-20": "table 6-1, page 94: contact 2 is D-, contact 3 is D+",
    "usb-32": "section 6.4.2, page 70: a receiver inverts a swapped pair",
}
# The text a schematic must hold before its netlist is worth exporting for this check.
WORTH_RE = re.compile(
    r"SDA|SCL|SMB?DAT|MOSI|MISO|SIMO|SOMI|COPI|CIPO|SCK|SCLK|SWDIO|CANH|TXD|RXD|[\"/_\d]TX\d?[\"/_PNpn+-]"
    r"|[Dd][+-]\"|_D[PMN]\"|\"D[PMN]\"|Crystal|Resonator|XTAL|OSC_IN"
)
LIKE = {  # a family whose wires go like to like -> its name in a line
    "i2c": "I2C",
    "usb": "USB",
    "can": "CAN",
    "swd": "SWD",
    "sd": "SD card",
}
SAID = {
    **{("i2c", w): w for w in ("SDA", "SCL")},
    ("usb", "DP"): "D+",
    ("usb", "DM"): "D-",
    ("can", "H"): "CANH",
    ("can", "L"): "CANL",
    ("swd", "DIO"): "SWDIO",
    ("swd", "CLK"): "SWCLK",
    **{("sd", w): f"SD {w}" for w in ("CMD", "CLK", "D0", "D1", "D2", "D3")},
    ("serial", "TX"): "a transmitter's output",
    ("serial", "RX"): "a receiver's input",
    ("spi", "IN"): "SPI data in",
    ("spi", "OUT"): "SPI data out",
    **{("spi", w): w for w in ("MOSI", "MISO", "SCK", "CS")},
    **{("spi", f"Q{n}"): f"IO{n}" for n in range(4)},
}
CONTROLLER_LIB_RE = re.compile(r"(MCU_|CPU|FPGA_|DSP_|RF_Module|MCU)")
PERIPHERAL_LIB_RE = re.compile(r"(Memory_|Sensor|Analog_|Driver_|Display)")
CONNECTOR_RE = re.compile(r"Connector")
CONNECTOR_REF_RE = re.compile(r"(J|P|CN|CON|X?USB)\d+")
INERT_LIB_RE = re.compile(
    r"(Device|Diode\w*|LED|Switch|Jumper|Mechanical|Power_Protection|Transistor_\w+|Filter|Fiducial"
    r"|TestPoint|Relay\w*|Battery|NetTie|Transformer|RF_Switch|RF_Amplifier|RF_Filter|power|Graphic)"
)
INERT_REF_RE = re.compile(r"(R|C|L|D|FB|F|TP|H|SW|Q|LED|JP|NT|RN|BT|FID|MH|K|T|LS|ANT|AE)\d+")
GPIO_RE = re.compile(r"(P[A-Z]{0,2}\d{1,3}([._]\d+)?|GPIO[A-Z]?[._]?\d*|IO[A-Z]?\d+\w*|GP\d+|DIO\d+)", re.I)
CRYSTAL_RE = re.compile(r"(Crystal|XTAL|Resonator)", re.I)


# ---------------------------------------------------------------- a pin's name


def plain(name: str) -> str:
    """A pin's name without KiCad's marks: `~{CS}` is CS, `DI/IO_{0}` is DI/IO0."""
    return re.sub(r"~|\{|\}", "", re.sub(r"_\{(\w*)\}", r"\1", name))


def alternates(name: str) -> list[str]:
    """`GPIO19/USB_D-` is GPIO19 and USB_D-; `DI(IO0)` is DI and IO0."""
    return [a for a in re.split(r"[/()|,;\s]+", plain(name).upper()) if a]


PRE = r"(?:[A-Z0-9]*\d|I2C|TWI|UART|USART|SPI|U)?"  # an instance before a function: UCB0SDA, U0TXD
I2C_RE = re.compile(PRE + r"(SDA|SCL)[ABIOS]?\d*")
SMB_RE = re.compile(r"SMB?(DATA?|CLK)\d*")
SERIAL_RE = re.compile(PRE + r"(TX|RX)D?\d*")
USB_RE = re.compile(r"(?:USB\d?|U)?D(P|M|N|\+|-)\d?")
CAN_RE = re.compile(r"CAN_?(H|L)\d*")
FIXED_RE = re.compile(PRE + r"(MOSI|SIMO|COPI|PICO|MISO|SOMI|CIPO|POCI)\d*")
CLOCK_WORDS = {"SCK", "SCLK", "SPC", "SPICLK"}
SELECT_RE = re.compile(r"N?(CS|SS|SCS|CSN|CSB|CSX|SSEL|SPICS)N?\d*")
IN_WORDS = {"SDI", "SI", "DIN", "DI", "MTSR"}
OUT_WORDS = {"SDO", "SO", "DOUT", "DO", "MRST"}
SD_RE = re.compile(r"((SDC|SDIO|SDMMC|MMC|EMMC|SD)\d?_)?(CMD|CLK|CK|D(?:AT|ATA)?_?[0-3])")
QUAD_NAMES = {"SPID": 0, "SPIQ": 1, "SPIWP": 2, "SPIHD": 3}
# A name whose TX or RX is no UART's: a differential pair's, an Ethernet MAC's, an audio port's.
NOT_SERIAL_RE = re.compile(r"I2S|SAI|SPDIF|ETH|RMII|MII|SPI|SSP|SSI|CEC|IR_|HSTX|EN$|^SD_|^F?EC\d?_|^NC_SI")
NOT_USB_RE = re.compile(r"DSI|CSI|CAM|ADC|PGA|HDMI|LVDS")  # a camera's, a display's or a converter's pair
NOT_SPI_RE = re.compile(r"I2S|PCM|SAI|^NC_SI")


def functions(alt: str, part: Names | None) -> set[tuple[str, str]]:
    """The bus functions 1 name says, as (family, wire). `part` is what its other pins say: a CLK, a DI
    or a CS is SPI's only on a part that has the rest of an SPI port."""
    words = alt.split("_")
    last = words[-1]
    out: set[tuple[str, str]] = set()
    port = re.search(r"SPI|SSP|SQI", alt) is not None  # the name itself says its port
    spi = (port or bool(part and part.spi)) and not NOT_SPI_RE.search(alt)
    if re.search(r"(^|_)D_[PNM]$", alt):
        out.add(("usb", "DP" if last == "P" else "DM"))
    elif NOT_USB_RE.search(alt):
        pass
    elif USB_RE.fullmatch(last) or (len(words) > 1 and USB_RE.fullmatch(words[-2]) and "USB" in alt):
        sign = USB_RE.fullmatch(last) or USB_RE.fullmatch(words[-2])
        if part is None or part.usb:
            out.add(("usb", "DP" if sign.group(1) in "P+" else "DM"))
    if CAN_RE.fullmatch(alt):
        out.add(("can", CAN_RE.fullmatch(alt).group(1)))
    for w in words:
        if I2C_RE.fullmatch(w):
            out.add(("i2c", I2C_RE.fullmatch(w).group(1)))
        elif SMB_RE.fullmatch(w) and (w != "SMCLK" or part is None or part.smbus):
            out.add(("i2c", "SCL" if "CLK" in w else "SDA"))
        elif w in ("SWDIO", "SWCLK", "SWDCLK"):
            out.add(("swd", "DIO" if w == "SWDIO" else "CLK"))
        elif FIXED_RE.fullmatch(w):
            word = FIXED_RE.fullmatch(w).group(1)
            out.add(("spi", "MOSI" if word in ("MOSI", "SIMO", "COPI", "PICO") else "MISO"))
        elif w == "SCK" or re.fullmatch(r"UC[AB]\dCLK", w) or spi and w in CLOCK_WORDS:
            out.add(("spi", "SCK"))
        elif w == "CLK" and spi and (port or alt == w):  # not REF_CLK, not CLK_OUT
            out.add(("spi", "SCK"))
        elif spi and SELECT_RE.fullmatch(w):
            out.add(("spi", "CS"))
        elif spi and w in (words[0], last) and (w in IN_WORDS or re.fullmatch(r"SDI\d", w)):
            out.add(("spi", "IN"))
        elif spi and w in (words[0], last) and (w in OUT_WORDS or re.fullmatch(r"SDO\d", w)):
            out.add(("spi", "OUT"))
        elif w in QUAD_NAMES:
            out.add(("spi", f"Q{QUAD_NAMES[w]}"))
        elif SERIAL_RE.fullmatch(w) and not NOT_SERIAL_RE.search(alt) and not (part and part.no_uart):
            out.add(("serial", SERIAL_RE.fullmatch(w).group(1)))
    shifted = re.fullmatch(r"(?:.*SPI\d?|SSI\d)_?(TX|RX)", alt)  # RP2040's SPI TX, TI's SSI0TX
    if shifted:
        out.add(("spi", "OUT" if shifted.group(1) == "TX" else "IN"))
    if spi and "SPI" in alt:
        quad = re.fullmatch(r"(?:SD|IO|D|DQ)([0-3])", last)
        if quad and re.search(r"(Q|QUAD|OCTO|O|X)SPI", alt):
            out.add(("spi", f"Q{quad.group(1)}"))
    if part and part.memory and re.fullmatch(r"(?:S?IO|DQ|SD|D)([0-3])", alt):
        out.add(("spi", f"Q{alt[-1]}"))
    sd = SD_RE.fullmatch(alt)
    if sd and (sd.group(1) or part and part.card):
        wire = sd.group(3)
        wire = {"CK": "CLK"}.get(wire, wire if wire in ("CMD", "CLK") else f"D{wire[-1]}")
        out = {("sd", wire)}
        if not sd.group(1):  # a card in SPI mode
            out |= {
                ("spi", w)
                for n, w in (("CMD", "IN"), ("D0", "OUT"), ("D3", "CS"), ("CLK", "SCK"))
                if wire == n
            }
    if part and part.transceiver:
        for names, wire in ((("D", "DI", "TXD", "TX"), "RX"), (("R", "RO", "RXD", "RX"), "TX")):
            if alt in names:
                out = {("serial", wire)}
    return out


def gpio_like(pin: Pin) -> bool:
    return any(GPIO_RE.fullmatch(a) for a in alternates(pin.name))


class Names:
    """What the names of 1 part's pins say of it as a whole."""

    def __init__(self, lib: str, names: list[str]):
        alts = {a for n in names for a in alternates(n)}
        words = {w for a in alts for w in a.split("_")}
        clock = bool(words & (CLOCK_WORDS | {"CLK", "SCL"}))
        data = bool(words & (IN_WORDS | OUT_WORDS)) or any(FIXED_RE.fullmatch(w) for w in words)
        select = any(SELECT_RE.fullmatch(w) for w in words)
        self.spi = clock and data and select
        self.usb = any(re.search(r"(^|[_U]|USB\d?)D_?(P|\+)\d?$", a) for a in alts) and any(
            re.search(r"(^|[_U]|USB\d?)D_?(M|N|-)\d?$", a) for a in alts
        )
        self.smbus = any(re.fullmatch(r"SMB?DATA?\d*", w) for w in words)
        self.memory = lib.startswith("Memory_") or self.spi and {"IO0", "IO1"} <= alts and len(names) <= 16
        self.card = {"CMD", "DAT0"} <= alts
        self.no_uart = bool(alts & {"TXEN", "TX_EN", "MDC", "TXC", "TX_CLK"})
        bus = {"CANH", "CANL"} <= alts or "LIN" in alts or {"A", "B"} <= alts and bool(alts & {"DE", "RE"})
        self.transceiver = bus


# ---------------------------------------------------------------- the board


@dataclass
class Pin:
    ref: str
    number: str
    name: str
    net: str
    kind: str
    part: ratings.Part
    opts: set[tuple[str, str]] = field(default_factory=set)
    named: bool = False  # its functions stand in its own name, or the project states them
    flexible: bool = False  # software may give it another function
    matrix: bool = False  # the chip routes any UART, I2C or SPI signal to it
    listed: str = ""  # where its functions come from, when not its name

    def wires(self, family: str) -> set[str]:
        return {w for f, w in self.opts if f == family}

    def __str__(self) -> str:
        shown = plain(self.name)
        return (
            f"{self.ref}.{shown} (pin {self.number})"
            if shown and shown != self.number
            else f"{self.ref} pin {self.number}"
        )


@dataclass
class Found:
    fails: list[str] = field(default_factory=list)
    unjudged: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    judged: int = 0


class Join:
    """Nets that are 1 wire for a signal: a union of net names."""

    def __init__(self):
        self.up: dict[str, str] = {}

    def of(self, net: str) -> str:
        while self.up.get(net, net) != net:
            net = self.up[net]
        return net

    def add(self, a: str, b: str) -> None:
        a, b = self.of(a), self.of(b)
        if a != b:
            self.up[max(a, b)] = min(a, b)


def lib_of(part: ratings.Part) -> str:
    return part.symbol.split(":", 1)[0]


def symbol_of(part: ratings.Part) -> str:
    return part.symbol.split(":", 1)[-1]


def is_supply(net: str, nodes: list) -> bool:
    bare = net.rsplit("/", 1)[-1]
    grounded = any(n.kind.startswith("power") and GROUND_RE.fullmatch(plain(n.name)) for n in nodes)
    return bool(GROUND_RE.fullmatch(bare)) or grounded or is_rail(net, nodes)


def is_connector(part: ratings.Part) -> bool:
    if CONTROLLER_LIB_RE.match(lib_of(part)):
        return False
    return bool(CONNECTOR_RE.match(lib_of(part)) or CONNECTOR_REF_RE.fullmatch(part.ref))


def is_inert(part: ratings.Part) -> bool:
    """A part whose pins carry a signal and have no function of their own: by its library, or by its
    reference, unless its pins say otherwise (a bus chip called D7 is still a bus chip)."""
    if CONTROLLER_LIB_RE.match(lib_of(part)):
        return False
    if INERT_LIB_RE.fullmatch(lib_of(part)):
        return True
    if not INERT_REF_RE.fullmatch(part.ref):
        return False
    names = list(NAMES.get(id(part), {}).values())
    known = Names(lib_of(part), names)
    return sum(any(functions(a, known) for a in alternates(n)) for n in names) < 2


def symbol_alternates(texts: list[str]) -> dict[str, dict[str, set[str]]]:
    """The alternate names each symbol of the schematic lists: {lib:part: {pin number: names}}."""
    out: dict[str, dict[str, set[str]]] = {}
    token = re.compile(r'\((symbol|name|number|alternate)\s+"((?:[^"\\]|\\.)*)"|\(pin\s')
    for text in texts:
        at = text.find("(lib_symbols")
        if at < 0 or "(alternate " not in text:
            continue
        symbol, number = "", ""
        for m in token.finditer(text, at):
            what, value = m.group(1), m.group(2)
            if what == "symbol":
                symbol = value if ":" in value else symbol
            elif what is None:
                number = ""
            elif what == "number":
                number = value
            elif what == "alternate" and symbol and number:
                out.setdefault(symbol, {}).setdefault(number, set()).add(value)
    return out


# ---------------------------------------------------------------- the project's part of pins.json


def read_stated(path: Path, parts: dict[str, ratings.Part], nets: dict) -> dict:
    """This check's part of pins.json (`path` is the file or its folder), or empty sections with none.
    Refuses what it does not know: a misspelt key would be a statement nobody reads."""
    empty = {"pins": {}, "pullups": {}, "speeds": {}, "polarity": {}}
    data = pinsfile.section(path, TAG) or {}
    if set(data) - set(empty):
        raise ValueError(f"{STATED}: an object of {', '.join(empty)} is asked, and nothing else")
    out = {k: data.get(k, {}) for k in empty}
    for section, value in out.items():
        if not isinstance(value, dict):
            raise ValueError(f"{STATED}: {section}: an object is asked")

    def said(value: object) -> bool:
        return isinstance(value, str) and bool(value.strip())

    pins = {}
    for section in ("pins", "polarity"):
        for key, value in out[section].items():
            ref, _, pin = key.partition(".")
            part = parts.get(ref)
            number = pin_number(part, pin) if part else None
            if number is None:
                raise ValueError(f"{STATED}: {section}: {key}: the schematic has no such pin")
            if section == "polarity":
                if not said(value):
                    raise ValueError(
                        f"{STATED}: polarity: {key}: the document that allows it is asked, as a text"
                    )
                continue
            ok = isinstance(value, dict) and said(value.get("as")) and said(value.get("from"))
            if not ok or set(value) - {"as", "from", "software"}:
                raise ValueError(
                    f'{STATED}: pins: {key}: {{"as": "I2C0_SDA", "from": "<the document or the firmware '
                    f'file>"}} '
                    'is asked, with "software": true for a function no hardware table gives the pin'
                )
            pins[(ref, number)] = value
    out["pins"] = pins
    out["polarity"] = {
        (k.partition(".")[0], pin_number(parts[k.partition(".")[0]], k.partition(".")[2])): v
        for k, v in out["polarity"].items()
    }
    for section in ("pullups", "speeds"):
        for net in out[section]:
            if net not in nets:
                raise ValueError(f"{STATED}: {section}: {net}: the schematic has no such net")
    for net, speed in out["speeds"].items():
        if speed not in ("standard", "fast", "fast-plus"):
            raise ValueError(f"{STATED}: speeds: {net}: standard, fast or fast-plus is asked")
    for net, up in out["pullups"].items():
        board = isinstance(up, dict) and set(up) == {"board", "net"}
        inside = isinstance(up, dict) and set(up) == {"inside", "from"}
        if not (board or inside) or not all(said(v) for v in up.values()):
            raise ValueError(
                f'{STATED}: pullups: {net}: {{"board": "../other", "net": "SDA"}} or '
                '{"inside": "U1", "from": "<document, page>"} is asked'
            )
        if inside and up["inside"] not in parts:
            raise ValueError(f"{STATED}: pullups: {net}: the schematic has no part {up['inside']}")
    # A pull-up inside a part that the file states under "logic-levels" (`pulls`, with its ohms and its
    # source) is not asked for a second time here.
    for net, up in ((pinsfile.section(path, "logic-levels") or {}).get("pulls") or {}).items():
        ref = str(up.get("pin", "")).partition(".")[0] if isinstance(up, dict) else ""
        if net in nets and net not in out["pullups"] and ref in parts and said(up.get("source")):
            out["pullups"][net] = {"inside": ref, "from": up["source"]}
    return out


NAMES: dict[int, dict[str, str]] = {}


def pin_number(part: ratings.Part, pin: str) -> str | None:
    """A pin by its number, or by a name (or 1 of the names in it) that only 1 pin has."""
    if pin in part.pins:
        return pin
    names = NAMES.get(id(part), {})
    found = [n for n, name in names.items() if pin in (name, plain(name)) or pin.upper() in alternates(name)]
    return found[0] if len(found) == 1 else None


# ---------------------------------------------------------------- the pins' functions


def read_pins(net: ratings.Netlist, alts: dict, rules: dict, stated: dict) -> dict[str, list[Pin]]:
    """Each part's pins with their functions, by reference."""
    nodes: dict[str, list] = defaultdict(list)
    for name, on in net.nets.items():
        for node in on:
            nodes[node.ref].append((name, node))
    out: dict[str, list[Pin]] = {}
    for ref, part in net.parts.items():
        names = Names(lib_of(part), [n.name for _, n in nodes[ref]])
        lists = alts.get(part.symbol, {})
        chip = next(
            (
                c
                for c in rules["chips"]
                for s in (symbol_of(part), part.value)
                if re.fullmatch(c["symbol"], s, re.I)
            ),
            None,
        )
        quiet = is_inert(part)
        found = []
        for name, node in nodes[ref]:
            pin = Pin(ref, node.pin, node.name, name, node.kind, part)
            out.setdefault(ref, [])
            found.append(pin)
            if quiet or node.kind.startswith("power") or node.kind == "no_connect":
                continue
            own = alternates(node.name)
            by_name = [functions(a, names) for a in own]
            pin.opts = set().union(*by_name)
            pin.named = bool(pin.opts)
            pin.opts = by_kind(pin.opts, node.kind)
            loose = [a for a, f in zip(own, by_name, strict=True) if not f]
            quad = pin.named and all(re.fullmatch(r"WP|HOLD|RESET|RST|TMS|TCK", a) for a in loose)
            software = any(GPIO_RE.fullmatch(a) for a in loose)
            pin.flexible = not is_connector(part) and not quad and bool(software or pin.named and loose)
            if node.pin in lists:
                more = set().union(*(functions(a.upper(), None) for a in lists[node.pin]))
                if not pin.named:
                    pin.listed = "its symbol's alternates"
                pin.opts |= more
                pin.flexible = True
            if chip and not pin.named:
                gpio = next((m for a in own if (m := re.fullmatch(chip["pin"], a))), None)
                if gpio and chip.get("any"):
                    pin.matrix = pin.flexible = True
                if gpio and "by_number" in chip:
                    row = chip["by_number"].get(gpio.group(1), [])
                    pin.opts = set().union(*(functions(f.upper(), None) for f in row), set())
                if gpio and "by_remainder" in chip:
                    table = chip["by_remainder"]
                    row = table[int(gpio.group(1)) % len(table)]
                    pin.opts = set().union(*(functions(f.upper(), None) for f in row))
                if gpio:
                    doc = rules["documents"][chip["doc"]]
                    pin.listed, pin.flexible = f"{doc['number']}, {chip['where']}", True
        by_mode(found, net)
        for pin in found:
            say = stated["pins"].get((ref, pin.number))
            if say:
                pin_stated(pin, say)
        out[ref] = found
    return out


def by_kind(opts: set, kind: str) -> set:
    """A TX pin the symbol draws as an input is named from the other side, as an old modem's is: it
    listens. An RX pin drawn as an output drives."""
    turn = {("serial", "TX", "input"): "RX", ("serial", "RX", "output"): "TX"}
    return {(f, turn.get((f, w, kind), w)) for f, w in opts}


def by_mode(pins: list[Pin], net: ratings.Netlist) -> None:
    """A sensor that speaks I2C and SPI on the same pins is told which by its chip select: held at the
    supply, SCK is SCL and SDI is SDA; on a line of its own, SCL is SCK and SDA is the data in."""
    selects = [p for p in pins if ("spi", "CS") in p.opts]
    if (
        len(selects) != 1
        or any(f == "i2c" for f, _ in selects[0].opts)
        or pins[0].part.symbol.startswith("Memory_")
    ):
        return
    if CONTROLLER_LIB_RE.match(lib_of(pins[0].part)) or sum(gpio_like(p) for p in pins) > 8:
        return
    where = selects[0].net
    held = is_supply(where, net.nets[where]) and not GROUND_RE.fullmatch(where.rsplit("/", 1)[-1])
    to_i2c = {("spi", "SCK"): ("i2c", "SCL"), ("spi", "IN"): ("i2c", "SDA"), ("spi", "MOSI"): ("i2c", "SDA")}
    to_spi = {("i2c", "SCL"): ("spi", "SCK"), ("i2c", "SDA"): ("spi", "IN")}
    for p in pins:
        if held:
            p.opts = {to_i2c.get(o, o) for o in p.opts if o not in (("spi", "OUT"), ("spi", "MISO"))}
        elif where and any(o[0] == "i2c" for o in p.opts):
            p.opts = {to_spi.get(o, o) for o in p.opts}


def pin_stated(pin: Pin, say: dict) -> None:
    """The project's word for a pin. It may choose among what the pin can do. A pin whose name is its
    function takes no other, and a function no table gives the pin is `software`."""
    asked = set().union(*(functions(a, None) for a in alternates(say["as"]))) or osc_functions(say["as"])
    where = f"{STATED}: pins: {pin.ref}.{plain(pin.name)}"
    if not asked:
        raise ValueError(
            f"{where}: `{say['as']}` names no function: write it as SDA, SCL, TXD, RXD, MOSI, MISO, SCK, "
            "USB_DP, USB_DM, XIN or XOUT, with its instance before it"
        )
    families = {f for f, _ in asked}
    has = {o for o in pin.opts if o[0] in families}
    if pin.named and not pin.flexible and not has >= asked:
        raise ValueError(f"{where}: the pin's own name is its function; no statement changes it")
    if has and not has & asked and say.get("software") is not True:
        can = ", ".join(sorted(SAID[o] for o in has))
        raise ValueError(
            f"{where}: `{say['as']}` is stated and {pin.listed or 'its name'} gives the pin {can}: wire "
            "it to a "
            'pin that has the function, or state "software": true where the firmware drives the line itself'
        )
    pin.opts, pin.named, pin.flexible, pin.matrix = asked, True, False, False


# ---------------------------------------------------------------- the wires


def pairs(part: ratings.Part, pins: list[Pin], net: ratings.Netlist) -> list[tuple[str, str, bool]]:
    """The nets a part joins for a signal, as (net, net, whether it is 1 wire for a pull-up too)."""
    by = {p.number: p for p in pins}
    names = {plain(p.name).upper(): p.net for p in pins if p.name}
    symbol, lib = symbol_of(part), lib_of(part)
    if "Open" in symbol and lib == "Jumper":
        return []
    passive = lib in ("Device", "Jumper", "NetTie", "Filter") or re.fullmatch(
        r"(R|C|L|FB|F|JP|NT|SJ)\d+", part.ref
    )
    if (
        len(by) == 2
        and passive
        and not CRYSTAL_RE.search(symbol)
        and not re.match(r"(LED|D_|Battery)", symbol)
    ):
        a, b = by.values()
        capacitor = part.ref.startswith("C") and not part.ref.startswith("CN")
        return [(a.net, b.net, not capacitor)]
    elements = [
        (names[n], names[n[:-2] + ".2"], True) for n in names if n.endswith(".1") and n[:-2] + ".2" in names
    ]
    if elements:  # KiCad's R_Pack: R1.1 and R1.2
        return elements
    order = re.search(r"(?:Choke_CommonMode\w*|L_Coupled\w*?)_?([1-4]{4})?$", symbol)
    if order and len(by) == 4:
        a, b, c, d = order.group(1) or "1234"
        return [(by[a].net, by[b].net, True), (by[c].net, by[d].net, True)]
    if {"D", "G", "S"} <= set(names) and len(names) == 3:  # a transistor that shifts a level
        rail = is_supply(names["G"], net.nets[names["G"]])
        ends = [names["D"], names["S"]]
        return [(*ends, False)] if rail and not any(is_supply(n, net.nets[n]) for n in ends) else []
    out = []
    same = defaultdict(list)
    for p in pins:
        if is_inert(part) and p.name and p.name != p.number:
            same[p.name].append(p.net)
    out += [(on[0], n, True) for on in same.values() for n in on[1:] if n != on[0]]  # flow-through ESD
    two_supplies = "VCCA" in names or "VCCB" in names or "VREF1" in names
    for name, here in names.items():
        other = None
        if two_supplies:
            other = re.sub(r"^A(\d*)$", r"B\1", re.sub(r"^(\d*)A(\d*)$", r"\1B\2", name))
        elif not re.fullmatch(r"\d*A\d*", name) or re.sub("A", "B", name) not in names:
            other = re.sub(r"^(\d*)A(\d*)$", r"\1Y\2", name)
        if other in (None, name) and re.match(r"Isolator", lib):
            other = re.sub(r"^(V?)I(N?)([A-D\d])$", lambda m: f"{m[1]}O{'UT' if m[2] else ''}{m[3]}", name)
        if other not in (None, name) and other in names:
            out.append((here, names[other], False))
    return out


class Board:
    """The netlist with its pins' functions, its wires joined, and what is found on it."""

    def __init__(self, text: str, texts: list[str], stated_file: Path, rules: dict):
        fitted = ratings.read_netlist(text)
        self.absent = set(fitted.absent)
        # A part marked DNP keeps its pads and its copper: its pins are judged as if it were fitted.
        whole = re.sub(r'<property name="dnp"\s*(?:/>|>\s*</property>)', "", text)
        self.net = ratings.read_netlist(whole)
        self.rules = rules
        NAMES.clear()
        for on in self.net.nets.values():
            for node in on:
                NAMES.setdefault(id(self.net.parts[node.ref]), {})[node.pin] = node.name
        self.stated = read_stated(stated_file, self.net.parts, self.net.nets)
        self.pins = read_pins(self.net, symbol_alternates(texts), rules, self.stated)
        self.on: dict[str, list[Pin]] = defaultdict(list)
        for pins in self.pins.values():
            for p in pins:
                self.on[p.net].append(p)
        self.carried: set[tuple[str, str]] = set()  # pins of parts that hand a signal on
        self.supply = {n for n, nodes in self.net.nets.items() if is_supply(n, nodes)}
        self.signal, self.wire = Join(), Join()
        self.links: list[tuple[str, str, bool]] = []
        self.halves = {r: poles(p) for r, p in self.pins.items() if not is_inert(self.net.parts[r])}
        busy = {
            n: {p.ref for p in self.on[n] if p.opts or p.number in self.halves.get(p.ref, {})}
            for n in self.net.nets
        }
        for ref, part in self.net.parts.items():
            if ref in self.absent:
                continue
            for a, b, wire in pairs(part, self.pins.get(ref, []), self.net):
                if a == b or {a, b} & self.supply or busy[a] & busy[b]:
                    continue  # a part with a function on both sides: a termination, not a series part
                self.signal.add(a, b)
                self.carried |= {(ref, p.number) for p in self.pins.get(ref, []) if p.net in (a, b)}
                if wire:
                    self.wire.add(a, b)
        self.found = Found()

    def groups(self, join: Join) -> dict[str, list[str]]:
        out = defaultdict(list)
        for n in self.net.nets:
            if n not in self.supply:
                out[join.of(n)].append(n)
        return out

    def pins_of(self, nets: list[str]) -> list[Pin]:
        return [p for n in nets for p in self.on[n]]

    def cite(self, entry: dict) -> str:
        doc = self.rules["documents"][entry["doc"]]
        name = doc["title"] if entry["doc"] in ("usb20", "usb32", "typec") else doc["number"]
        return f"{name} {doc['revision'].split(',')[0]}, {entry['where']}"


def net_functions(net: str) -> set[tuple[str, str]]:
    """What a net's name says it carries. TX, RX, SDI and SDO are said from 1 side and say nothing here."""
    said = set().union(*(functions(a, None) for a in alternates(net.rsplit("/", 1)[-1])), set())
    return {o for o in said if o[0] in ("i2c", "usb", "can", "swd") or o[1] in ("MOSI", "MISO")}


def roles(board: Board) -> dict[str, str]:
    """Which side of an SPI bus each part is: `controller` or `peripheral`, by its clock pin's direction,
    its library, and the other parts on its clock."""
    out: dict[str, str] = {}
    clocks: dict[str, list[Pin]] = defaultdict(list)
    for ref, pins in board.pins.items():
        part = board.net.parts[ref]
        on_clock = [p for p in pins if ("spi", "SCK") in p.opts]
        for p in on_clock:
            clocks[board.signal.of(p.net)].append(p)
        kinds = {p.kind for p in on_clock if p.named}
        if "output" in kinds or CONTROLLER_LIB_RE.match(lib_of(part)) or sum(gpio_like(p) for p in pins) > 8:
            out[ref] = "controller"
        elif "input" in kinds or PERIPHERAL_LIB_RE.match(lib_of(part)):
            out[ref] = "peripheral"
    for on in clocks.values():
        known = {out[p.ref] for p in on if p.ref in out}
        for p in on:
            if p.ref not in out and len(known) == 1:
                out[p.ref] = "peripheral" if known == {"controller"} else "controller"
    return out


def spi_wires(pin: Pin, role: str | None) -> set[str]:
    """A pin's SPI wires with SDI and SDO turned into the bus's wires by its part's side. The first 2
    lines of a quad port are the data in and out of a memory's single-line commands."""
    out = set()
    for w in pin.wires("spi"):
        if w in ("IN", "OUT") and role:
            w = "MOSI" if (w == "IN") == (role == "peripheral") else "MISO"
        out |= {w} | ({"MOSI"} if w == "Q0" else {"MISO"} if w == "Q1" else set())
    return out


# ---------------------------------------------------------------- the judgements


def meet(a: Pin, b: Pin) -> str:
    """`U1.TXD (pin 2, TX1) and U2.TXD (pin 5) meet`, with the nets when they are 2."""
    nets = a.net if a.net == b.net else f"{a.net} and {b.net}, joined by a series part"
    return f"{a} and {b} meet on net {nets}"


def why_listed(*pins: Pin) -> str:
    said = [f"{p.ref} pin {p.number} by {p.listed}" for p in pins if p.listed and not p.named]
    return f" ({'; '.join(said)})" if said else ""


def judge_like(board: Board, family: str, pins: list[Pin], nets: list[str]) -> list[str]:
    """SDA with SCL, D+ with D-: 2 pins of 1 net that share no wire of the family."""
    entry = {"i2c": board.rules["i2c"]["names"], "usb": board.rules["usb2"]}.get(family)
    limit = f" ({board.cite(entry)})" if entry else ""
    ordered = sorted(pins, key=lambda p: not p.named)
    for i, a in enumerate(ordered):
        for b in ordered[i + 1 :]:
            x, y = a.wires(family), b.wires(family)
            if x & y:
                continue
            said = [SAID[(family, sorted(w)[0])] for w in (x, y)]
            both = " and ".join(sorted({SAID[(family, w)] for w in wires_of(family)}))
            return [
                f"{LIKE[family]} crossed: {meet(a, b)}: {a.ref} says {said[0]} and {b.ref} says {said[1]}"
                f"{why_listed(a, b)}; {both} go like to like{limit}: exchange the 2 nets at 1 of the parts "
                "in the design file"
            ]
    if len({p.ref for p in pins}) == 1:  # 1 part and a connector: the net's name is what the cable gets
        for net in nets:
            said_net = {w for f, w in net_functions(net) if f == family}
            wrong = next((p for p in pins if said_net and not p.wires(family) & said_net), None)
            if wrong:
                name, mine = (
                    SAID[(family, sorted(said_net)[0])],
                    SAID[(family, sorted(wrong.wires(family))[0])],
                )
                return [
                    f"{LIKE[family]} crossed: net {net} says {name} and {wrong} on it is {mine}"
                    f"{why_listed(wrong)}{limit}: exchange the 2 nets at {wrong.ref}, or correct their names"
                ]
    return []


def wires_of(family: str) -> list[str]:
    return [w for f, w in SAID if f == family]


def judge_serial(pins: list[Pin], others: list[Pin]) -> list[str]:
    """Pins of 2 parts that all drive, or all listen."""
    if len({p.ref for p in pins}) < 2 or any(p.flexible and not p.opts for p in others):
        return []
    for wire, all_do, lack in (
        ("TX", "both drive it", "nothing listens"),
        ("RX", "both listen to it", "nothing drives"),
    ):
        if all(p.wires("serial") == {wire} for p in pins):
            a = pins[0]
            b = next(p for p in pins if p.ref != a.ref)
            return [
                f"UART not crossed: {meet(a, b)}: {all_do}{why_listed(a, b)} and {lack}: TX goes "
                "to the other part's RX: exchange the 2 nets at 1 of the parts in the design file"
            ]
    return []


def judge_spi(pins: list[Pin], side: dict[str, str], others: list[Pin]) -> list[str]:
    """MOSI with MISO, a data line with the clock or a chip select, IO0 with IO1."""
    free = [p for p in pins if p.flexible and not p.named]
    led = any(side.get(p.ref) == "controller" for p in pins) or bool(free) or any(p.flexible for p in others)
    ordered = sorted(pins, key=lambda p: not p.named)
    for i, a in enumerate(ordered):
        for b in ordered[i + 1 :]:
            if a.ref == b.ref:
                continue
            x, y = spi_wires(a, side.get(a.ref)), spi_wires(b, side.get(b.ref))
            if x & y:
                continue
            if "CS" in x and b in free or "CS" in y and a in free:
                continue  # any output serves as a chip select
            raw = {"IN", "OUT"}
            if x & raw or y & raw:  # a side nobody can tell
                names = x | y
                if names & {"MOSI", "MISO"} or names <= raw:
                    continue
            if not led and {*x, *y} <= {"MOSI", "MISO", "IN", "OUT"}:
                continue  # peripherals in a chain: 1's data out feeds the next one's data in
            if not led and {*x, *y} <= {"Q2", "Q3"}:
                continue  # no controller on the net: write protect and hold, tied off together
            told = [
                f"{p.ref}'s is {' or '.join(sorted(SAID[('spi', w)] for w in s))}"
                + (f" (it is the bus's {side[p.ref]})" if p.ref in side and p.wires("spi") & raw else "")
                for p, s in ((a, x), (b, y))
            ]
            return [
                f"SPI crossed: {meet(a, b)}: {told[0]} and {told[1]}{why_listed(a, b)}; MOSI goes to "
                "MOSI, MISO "
                "to MISO, SCK to SCK: exchange the nets at 1 of the parts in the design file"
            ]
    named = {frozenset(p.wires("spi")) for p in pins}
    if len({p.ref for p in pins}) > 1 and named in ({frozenset({"IN"})}, {frozenset({"OUT"})}) and not others:
        if not any(p.ref in side for p in pins):
            a, b = pins[0], next(p for p in pins if p.ref != pins[0].ref)
            return [
                f"SPI crossed: {meet(a, b)}: both are {SAID[('spi', *named.pop())] if named else ''}; a "
                "data out "
                "goes to a data in: exchange the 2 data nets at 1 of the parts in the design file"
            ]
    return []


def judge_signals(board: Board) -> dict[str, str]:
    """Every net group's family, judged; returns the I2C groups' nets, for the pull-ups."""
    side = roles(board)
    asked: dict[str, list[str]] = defaultdict(list)
    i2c: dict[str, str] = {}
    for key, nets in sorted(board.groups(board.signal).items()):
        pins = [p for p in board.pins_of(nets) if not is_inert(p.part)]
        pins = [p for p in pins if p.opts or (p.ref, p.number) not in board.carried]
        useful = [p for p in pins if p.opts]
        said = set().union(*(net_functions(n) for n in nets), set())
        strict = [p for p in useful if p.named and not p.flexible]
        if strict:
            shared = set.intersection(*({f for f, _ in p.opts} for p in strict))
            if not shared:
                a = strict[0]
                b = next(
                    (p for p in strict if not {f for f, _ in p.opts} & {f for f, _ in a.opts}), strict[-1]
                )
                board.found.judged += 1
                board.found.fails.append(
                    f"2 buses on 1 net: {meet(a, b)}: {a.ref} says {SAID[sorted(a.opts)[0]]} and {b.ref} "
                    "says "
                    f"{SAID[sorted(b.opts)[0]]}: put each on its own net in the design file"
                )
                continue
            families = sorted(shared)
        else:
            count = defaultdict(set)
            for p in useful:
                for f, _ in p.opts:
                    count[f].add(p.ref)
            loose = {f for p in useful if p.named for f, _ in p.opts}
            families = sorted({f for f in loose if len(count[f]) > 1} | {f for f, _ in said})
        best = None
        for family in families:
            members = [p for p in useful if p.wires(family)]
            others = [p for p in pins if not p.wires(family)]
            if family in LIKE:
                fails = judge_like(board, family, members, nets)
            elif family == "serial":
                fails = judge_serial(members, others)
            else:
                fails = judge_spi(members, side, others)
            fails = fails or cannot_drive(family, members, others)
            unknown = [] if fails else unnamed(family, members, others, nets, said)
            rank = (bool(fails), bool(unknown), family != "i2c")
            if best is None or rank < best[0]:
                best = (rank, family, fails, unknown, members)
        if best is None:
            continue
        _, family, fails, unknown, members = best
        if len({p.ref for p in pins}) > 1:
            board.found.judged += 1
        board.found.fails += fails or reaches_none(board, family, members, nets)
        for p, wants in unknown:
            asked[p.ref].append(f'{plain(p.name) or p.number} on net {p.net} ("as": "{wants}")')
        if family == "i2c" and (members or unknown):
            for n in nets:
                i2c[n] = key
    for ref, items in asked.items():
        part = board.net.parts[ref]
        board.found.unjudged.append(
            f"not judged: nothing names the function of {ref}'s ({part.value}) pins {', '.join(items)}: read "
            f"the datasheet's pin table, then state each once in {STATED} under `pins`, as "
            f'"{ref}.<pin>": {{"as": "...", "from": "<document, page or firmware file>"}}'
        )
    return i2c


def reaches_none(board: Board, family: str, members: list[Pin], nets: list[str]) -> list[str]:
    """An SPI peripheral whose clock comes from nowhere: it never answers, whatever its other pins do."""
    clock = next(
        (p for p in members if ("spi", "SCK") in p.opts and p.kind == "input" and not p.flexible), None
    )
    if family != "spi" or not clock:
        return []
    if any(
        n.ref != clock.ref and not (is_inert(p) and p.ref[0] in "RCD")
        for net in nets
        for n in board.net.nets[net]
        for p in [board.net.parts[n.ref]]
    ):
        return []
    return [
        f"SPI with no controller: {clock}'s clock is on net {clock.net}, which reaches no other part's "
        "pin: wire "
        f"it to the controller's SCK, or take {clock.ref} out"
    ]


def cannot_drive(family: str, members: list[Pin], others: list[Pin]) -> list[str]:
    """A pin that is an input alone on a line that asks it to drive (ESP32's IO34 to IO39)."""
    for p in others:
        if not (p.matrix and p.kind == "input"):
            continue
        listens = (
            members
            and family in ("serial", "spi")
            and any(m.wires(family) & {"TX", "OUT", "MISO"} for m in members)
        )
        if members and not listens:
            return [
                f"{family} on an input: {meet(members[0], p)}: {p.ref} pin {p.number} is an input alone "
                "and the "
                "line asks it to drive: take a pin that drives"
            ]
    return []


def unnamed(
    family: str, members: list[Pin], others: list[Pin], nets: list[str], said: set
) -> list[tuple[Pin, str]]:
    """The software pins of a line whose function nothing names, each with what the line asks of it."""
    wires = set().union(*(p.wires(family) for p in members), {w for f, w in said if f == family})
    if family == "spi" and wires <= {"CS"}:
        return []  # any output serves
    here = {p.ref for p in members}
    out = []
    for p in others:
        if is_connector(p.part) or p.ref in here or p.kind.startswith("power"):
            continue
        if p.matrix and family in ("i2c", "serial", "spi"):
            continue
        if len({m.ref for m in members}) > 1 and not (p.flexible or not p.name or p.name == p.number):
            continue  # 2 parts judged against each other: a third pin of another kind may stand there
        turned = {"TX": "RXD", "RX": "TXD", "DP": "USB_DP", "DM": "USB_DM", "IN": "MOSI", "OUT": "MISO"}
        turned |= {w: f"SD_{w}" for w in ("CMD", "CLK", "D0", "D1", "D2", "D3")} if family == "sd" else {}
        turned |= {} if family == "sd" else {"H": "CANH", "L": "CANL", "DIO": "SWDIO", "CLK": "SWCLK"}
        out.append((p, " or ".join(sorted({turned.get(w, w) for w in wires}))))
    return out


# ---------------------------------------------------------------- pull-ups


def volts_of(net: str) -> float | None:
    """A supply's voltage as its name says it: +3V3, 1V8, +5V, VDD_3.3V."""
    m = re.search(r"(?<![\d.])(\d+)V(\d+)?(?![\dA-Z])", net.upper())
    if m:
        return float(f"{m.group(1)}.{m.group(2) or 0}")
    m = re.search(r"(?<!\d)(\d+\.\d+)V?", net.upper())
    return float(m.group(1)) if m else None


def stated_volts(path: Path, net: str) -> float | None:
    """The least voltage ratings.json states for a net, where it states one."""
    try:
        said = json.loads(path.read_text(encoding="utf-8"))["nets"][net]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    said = said.get("volts", said) if isinstance(said, dict) else said
    if isinstance(said, list) and all(isinstance(v, (int, float)) for v in said) and said:
        return float(max(said))
    return float(said) if isinstance(said, (int, float)) else None


def judge_pullups(board: Board, i2c: dict[str, str], project_dir: Path, elsewhere) -> None:
    """1 pull-up on each I2C line, SDA and SCL to 1 supply, its value between UM10204's least and most."""
    rules, found = board.rules["i2c"], board.found
    ups: dict[str, list[tuple[ratings.Part, str]]] = defaultdict(list)
    off: dict[str, list[str]] = defaultdict(list)
    for ref, part in board.net.parts.items():
        resistor = ref[0] == "R" or symbol_of(part).startswith("R_") or symbol_of(part) == "R"
        if not resistor or is_connector(part):
            continue
        ends = [(a, b) for a, b, _ in pairs(part, board.pins.get(ref, []), board.net)]
        shared = next((p.net for p in board.pins.get(ref, []) if p.name == "common"), None)
        if shared:
            ends = [(p.net, shared) for p in board.pins[ref] if p.name != "common"]
        for a, b in ends:
            for line, rail in ((a, b), (b, a)):
                if line in i2c and rail in board.supply and is_rail(rail, board.net.nets[rail]):
                    if ref in board.absent:
                        off[board.wire.of(line)].append(ref)
                    else:
                        ups[board.wire.of(line)].append((part, rail))
    rails: dict[tuple[str, str], set] = defaultdict(set)
    for key, nets in sorted(board.groups(board.wire).items()):
        if not any(n in i2c for n in nets):
            continue
        pins = [p for p in board.pins_of(nets) if not is_inert(p.part)]
        lines = [p for p in pins if p.wires("i2c") or p.flexible or p.matrix]
        plugs = sorted({p.ref for p in pins if is_connector(p.part) and not p.wires("i2c")})
        shifter = any(re.search(r"TXS|TXB|Level", p.part.symbol) for p in pins)
        chips = {p.ref for p in lines}
        if len(chips) + len(plugs) < 2:
            continue
        shown = next((n for n in nets if net_functions(n)), next(n for n in nets if n in i2c))
        have = ups.get(key, [])
        say = next((board.stated["pullups"][n] for n in nets if n in board.stated["pullups"]), None)
        where = board.cite(rules["names"])
        if say and have:
            found.fails.append(
                f"I2C pull-ups: net {shown} has {have[0][0].ref} ({have[0][0].value}) and {STATED} states "
                "another "
                f"at {say.get('board') or say.get('inside')}: a line has 1 pull-up: leave "
                f"{have[0][0].ref} out"
            )
        elif say:
            problem = elsewhere(say) if "board" in say else ""
            if problem:
                found.fails.append(f"I2C pull-ups: net {shown}: {STATED} states {say['board']}: {problem}")
        elif not have:
            dnp = f" ({', '.join(off[key])} is marked DNP, so not fitted)" if off.get(key) else ""
            who = ", ".join(map(str, lines[:3]))
            text = f"net {shown} ({who}) has no pull-up resistor to a supply{dnp} ({where})"
            if plugs or shifter:
                out = f"leaves the board at {', '.join(plugs)}" if plugs else "meets a level shifter"
                found.unjudged.append(
                    f"not judged: I2C pull-ups: {text}, and the line {out}: fit 1 here, or state where it "
                    "is in "
                    f'{STATED}: "pullups": {{"{shown}": {{"board": "../<other board>", "net": "<its '
                    f'net>"}}}} or '
                    '{"inside": "<ref>", "from": "<document, page>"}'
                )
            else:
                found.fails.append(f"I2C pull-ups: {text}: add 1 resistor from it to the bus's supply")
        elif len(have) > 1:
            refs = ", ".join(f"{p.ref} ({p.value})" for p, _ in have)
            found.fails.append(
                f"I2C pull-ups: net {shown} has {len(have)}: {refs}: they act in parallel; a bus has 1 "
                "set: keep 1 "
                f"and take the rest out ({where})"
            )
        else:
            judge_value(board, shown, nets, *have[0], len(lines), project_dir)
        for p in lines:
            for _, rail in have:
                for w in p.wires("i2c"):
                    if p.named:
                        rails[(p.ref, re.sub(r"SDA|SCL|SM\w*(DATA?|CLK)", "", plain(p.name).upper()))].add(
                            (w, rail, shown)
                        )
    told = set()
    for (ref, _), on in sorted(rails.items()):
        data = {(r, n) for w, r, n in on if w == "SDA"}
        clock = {(r, n) for w, r, n in on if w == "SCL"}
        if len(data) == 1 and len(clock) == 1 and {r for r, _ in data} != {r for r, _ in clock}:
            (r1, n1), (r2, n2) = *data, *clock
            if (n1, n2) not in told:
                told.add((n1, n2))
                found.fails.append(
                    f"I2C pull-ups: at {ref}, {n1} is pulled to {r1} and {n2} to {r2}: a bus has 1 "
                    "supply: move 1 "
                    f"resistor ({board.cite(rules['names'])})"
                )


def judge_value(
    board: Board, shown: str, nets: list[str], part, rail: str, count: int, project_dir: Path
) -> None:
    rules, found = board.rules["i2c"], board.found
    ohms = ratings.part_value(part.value)
    if ohms is None:
        found.unjudged.append(
            f"not judged: I2C pull-ups: {part.ref} on net {shown} has the value `{part.value}`, which "
            "holds no "
            "number: write its resistance"
        )
        return
    speed = next((board.stated["speeds"][n] for n in nets if n in board.stated["speeds"]), "")
    volts = volts_of(rail) or stated_volts(project_dir / "ratings.json", rail)
    supply = volts or rules["volts_most"]["value"]
    if supply > rules["sink"]["above_volts"]:
        amps, entry = rules["sink"]["amps"][speed or "standard"], rules["sink"]
        least = (supply - rules["sink"]["volts"]) / amps
    else:
        amps, entry = rules["sink_low"]["amps"], rules["sink_low"]
        least = supply * (1 - rules["sink_low"]["share"]) / amps
    farads = rules["pin_farads"]["value"] * count
    most = rules["rise"]["seconds"][speed or "standard"] / (rules["rise_factor"]["value"] * farads)
    name = f"{part.ref} ({part.value}) from net {shown} to {rail}"
    if ohms < least and volts is None:
        found.unjudged.append(
            f"not judged: I2C pull-ups: {name}: {least:.0f} ohm is the least at {supply} V, and the name "
            f"{rail} "
            f"says no voltage: state it under `nets` in ratings.json ({board.cite(rules['volts_most'])})"
        )
    elif ohms < least:
        found.fails.append(
            f"I2C pull-ups: {name}: too strong: at {supply:g} V a device that sinks {amps * 1e3:g} mA "
            "holds a low "
            f"level only from {least:.0f} ohm up ({board.cite(entry)}): take a larger resistor"
        )
    elif ohms > most:
        found.fails.append(
            f"I2C pull-ups: {name}: too weak: {count} pins of 10 pF rise in time in {speed or 'standard'} "
            "mode only "
            f"up to {most:.0f} ohm ({board.cite(rules['rise'])}; {rules['rise_factor']['where']}): take a "
            "smaller resistor"
        )


# ---------------------------------------------------------------- differential pairs

POLE_RES = (
    re.compile(r"(.+?)_?([+-])"),
    re.compile(r"(.+)_([PNM])"),
    re.compile(r"(.*(?:TX|RX|TD|RD|CLK|CK|DAT|LVDS|TMDS)[A-Z]?\d*)([PNM])"),
    re.compile(r"(.*(?:TX|RX|TD|RD|CLK|CK|D|O|I))([PNM+-])(\d+)"),
)
PAIR_RE = re.compile(r"TX|RX|TD|RD|LVDS|TMDS|HDMI|DSI|CSI|PCIE|PE[TR]|CLK|CK|LANE|SS|MDI|ML\d|(^|_)D(AT)?\d")
USB3_RE = re.compile(r"USB_?C\w*Receptacle|USB3_\w+|USB_[AB]_?3", re.I)


def poles(pins: list[Pin]) -> dict[str, tuple[str, str]]:
    """The pins of a part that are 1 half of a pair: {pin number: (the pair, P or N)}."""
    seen: dict[str, dict[str, list[str]]] = defaultdict(lambda: defaultdict(list))
    for p in pins:
        for alt in alternates(p.name):
            m = next((m for r in POLE_RES if (m := r.fullmatch(alt))), None)
            if m and (PAIR_RE.search(m.group(1)) or lib_of(p.part).startswith("Interface")):
                base = m.group(1) + (m.group(3) if m.lastindex == 3 else "")
                seen[base]["P" if m.group(2) in "P+" else "N"].append(p.number)
                break
    return {n: (b, s) for b, ends in seen.items() if len(ends) == 2 for s, ns in ends.items() for n in ns}


def judge_pairs(board: Board) -> None:
    halves = board.halves
    done = set()
    for _, nets in sorted(board.groups(board.signal).items()):
        pins = [p for p in board.pins_of(nets) if p.number in halves.get(p.ref, {}) and not p.wires("usb")]
        for i, a in enumerate(pins):
            for b in pins[i + 1 :]:
                if a.ref == b.ref:
                    continue
                (base_a, pole_a), (base_b, pole_b) = halves[a.ref][a.number], halves[b.ref][b.number]
                key = frozenset({(a.ref, base_a), (b.ref, base_b)})
                if key in done:
                    continue
                board.found.judged += 1
                usb3 = [p for p in (a, b) if USB3_RE.search(symbol_of(p.part))]
                if usb3 and {bool(re.search("TX", base)) for base in (base_a, base_b)} == {True, False}:
                    done.add(key)
                    entry = board.rules["superspeed"]["receptacle"]
                    board.found.fails.append(
                        f"USB SuperSpeed crossed: {meet(a, b)}: the receptacle's TX goes to the board's "
                        "TX, its RX "
                        f"to the board's RX ({board.cite(entry)}): exchange the pairs in the design file"
                    )
                elif pole_a != pole_b:
                    done.add(key)
                    allowed = board.stated["polarity"].get((a.ref, a.number)) or board.stated["polarity"].get(
                        (b.ref, b.number)
                    )
                    ss = usb3 or all(re.search(r"(^|_)SS|USB3", base) for base in (base_a, base_b))
                    entry = board.rules["superspeed"]["polarity"]
                    said = f"pair with P and N exchanged: {meet(a, b)}"
                    if ss or allowed:
                        by = board.cite(entry) if ss else f"{STATED}: {allowed}"
                        board.found.notes.append(f"{said}: the receiver inverts it ({by})")
                    else:
                        board.found.fails.append(
                            f"{said}: P goes to P and N to N: exchange the 2 nets at 1 of the parts, or, "
                            "where the "
                            f"receiver inverts by its datasheet, state the page in {STATED}: "
                            f'"polarity": {{"{b.ref}.{b.number}": "<document, page>"}}'
                        )


# ---------------------------------------------------------------- crystals

OSC_RE = re.compile(
    r"(?:RCC_)?(?P<low>LF|LSE_?|32K?_|32K|S|T|RTC_?)?"
    r"(?:X(?:TAL)?_?(?P<k>32K?)?_?(?P<side>I|O|IN|OUT|P|N|1|2|L1|L2|C1|C2)"
    r"|HFX(?:TAL)?_?(?:IN|OUT|P|N|I|O)|OSC(?P<n>32)?_?(?:IN|OUT|I|O|1|2)|XTAL_?(?P<m>32)K?_?(?:P|N|IN|OUT))"
    r"(?P<tail>32)?"
)


def osc_kind(name: str) -> str | None:
    """`low` for a 32 kHz oscillator's pin (OSC32_IN, LFXIN, XL1), `main` for another's, else None."""
    for alt in alternates(name):
        m = OSC_RE.fullmatch(alt)
        if m:
            low = m["low"] or m["k"] or m["n"] or m["m"] or m["tail"] or (m["side"] or "").startswith("L")
            return "low" if low else "main"
    return None


def osc_functions(name: str) -> set[tuple[str, str]]:
    kind = osc_kind(name)
    return {("osc", kind)} if kind else set()


def hertz(value: str) -> float | None:
    m = re.search(r"(\d+(?:\.\d+)?)\s*([kM])(\d+)?(?:Hz)?", value)
    if not m:
        return None
    number = f"{m.group(1)}.{m.group(3)}" if m.group(3) and "." not in m.group(1) else m.group(1)
    return float(number) * (1e3 if m.group(2) == "k" else 1e6)


def judge_crystals(board: Board, alts: dict) -> None:
    found = board.found

    def kind_of(p: Pin) -> str | None:
        own = next((w for f, w in p.opts if f == "osc"), None) or osc_kind(p.name)
        listed = [osc_kind(a) for a in alts.get(p.part.symbol, {}).get(p.number, ())]
        return own or next((k for k in listed if k), None)

    def reached(net: str, not_net: str) -> list[Pin]:
        """The IC pins on a net, else those behind 1 series resistor of it."""
        here = [p for p in board.on[net] if not is_inert(p.part) and not CRYSTAL_RE.search(p.part.symbol)]
        if here:
            return here
        out = []
        for p in board.on[net]:
            if p.part.ref[0] == "R" and len(p.part.pins) == 2 and p.ref not in board.absent:
                far = next((n for n in p.part.pins.values() if n != net), None)
                if far and far not in board.supply and far != not_net:
                    out += [q for q in board.on[far] if not is_inert(q.part)]
        return out

    for ref, part in sorted(board.net.parts.items()):
        pins = board.pins.get(ref, [])
        looks = CRYSTAL_RE.search(symbol_of(part)) or re.fullmatch(r"[XY]\d+", ref) and hertz(part.value)
        if (
            not looks
            or is_connector(part)
            or any(p.kind.startswith("power") or p.kind == "output" for p in pins)
        ):
            continue
        case = re.search(r"GND(\d+)", symbol_of(part))
        if case:
            signal = [p for p in pins if p.number not in case.group(1)]
        elif CRYSTAL_RE.search(symbol_of(part)) and symbol_of(part).startswith("Resonator"):
            signal = [p for p in pins if p.number != "2"]
        else:
            signal = [p for p in pins if not (p.net in board.supply and len(pins) > 2)]
        found.judged += 1
        name = f"crystal {ref} ({part.value})"
        grounded = next((p for p in signal if p.net in board.supply), None)
        if grounded:
            found.fails.append(
                f"{name}: its signal pin {grounded.number} is on the supply net {grounded.net}: the "
                "oscillator's 2 "
                "pins go to its 2 signal pins, and only its case pins go to ground: correct the nets, or "
                "the symbol "
                "against the datasheet's pin drawing"
            )
            continue
        if len(signal) != 2:
            found.unjudged.append(
                f"not judged: {name} has {len(signal)} signal pins by its symbol {part.symbol}: use KiCad's "
                "Device:Crystal symbol with its case pins' numbers"
            )
            continue
        a, b = signal
        on = [(p, reached(p.net, q.net)) for p, q in ((a, b), (b, a))]
        lost = next((p for p, ics in on if not ics), None)
        if a.net == b.net or lost:
            why = (
                f"both its signal pins are on net {a.net}"
                if a.net == b.net
                else f"its pin {lost.number} on net {lost.net} reaches no IC"
            )
            found.fails.append(f"{name}: {why}: each of the 2 goes to 1 pin of the oscillator")
            continue
        ends = [(ics, [(q, k) for q in ics if (k := kind_of(q))]) for _, ics in on]
        wrong = next((ics[0] for ics, good in ends if not good), None)
        if wrong:
            known = [q for q in board.pins[wrong.ref] if kind_of(q)]
            if known or is_connector(wrong.part):
                can = ", ".join(str(q) for q in known[:4])
                found.fails.append(
                    f"{name}: {meet(a if wrong.net == a.net or wrong in on[0][1] else b, wrong)}, which "
                    "is no "
                    f"oscillator pin; {wrong.ref}'s are {can or 'not named'}: move the crystal's nets there"
                )
            else:
                found.unjudged.append(
                    f"not judged: {name}: nothing names an oscillator pin on {wrong}: read the "
                    "datasheet's pin table "
                    f'and state both pins in {STATED}: "pins": {{"{wrong.ref}.{wrong.number}": {{"as": '
                    '"XIN", "from": '
                    '"<document, page>"}}'
                )
            continue
        (q1, k1), (q2, k2) = ends[0][1][0], ends[1][1][0]
        if q1.ref != q2.ref or k1 != k2:
            found.fails.append(
                f"{name}: its pins reach {q1} and {q2}, which are 2 oscillators: both go to the 2 pins of 1"
            )
            continue
        rate = hertz(part.value)
        kinds = {kind_of(q) for q in board.pins[q1.ref]}
        slow = rate is not None and rate < 1e5
        if rate and {"low", "main"} <= kinds and slow != (k1 == "low"):
            other = [str(q) for q in board.pins[q1.ref] if kind_of(q) == ("low" if slow else "main")]
            found.fails.append(
                f"{name}: it is on {q1} and {q2}, {q1.ref}'s {'32 kHz' if k1 == 'low' else 'main'} "
                "oscillator; its "
                f"frequency is the other one's: move it to {' and '.join(other[:2])}"
            )


# ---------------------------------------------------------------- the gate


def read_rules(path: Path = RULES) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def judge(text: str, texts: list[str], project_dir: Path, elsewhere=lambda say: "") -> Found:
    """Everything the module holds, on 1 netlist (kicadxml) and the texts of its sheets. `elsewhere`
    answers a stated pull-up on another board: '' when it is there, else why not."""
    board = Board(text, texts, project_dir, read_rules())
    i2c = judge_signals(board)
    judge_pairs(board)
    judge_pullups(board, i2c, project_dir, elsewhere)
    judge_crystals(board, symbol_alternates(texts))
    board.found.fails = list(dict.fromkeys(board.found.fails))
    return board.found


def pulled_there(text: str, net: str) -> str:
    """Whether a net of another board's netlist has a pull-up: '' or why not."""
    other = ratings.read_netlist(text)
    if net not in other.nets:
        return f"that board has no net {net}"
    for node in other.nets[net]:
        part = other.parts[node.ref]
        far = next((n for n in part.pins.values() if n != net), None)
        if node.ref.startswith("R") and len(part.pins) == 2 and far and is_rail(far, other.nets[far]):
            return ""
    return f"no resistor of that board holds {net} to a supply"


def gate(project, out: Path, strict: bool, cli) -> dict:
    """The ERC gate's part: nothing to say for a schematic with none of these signals. Red on a failure,
    and with --strict on what was not judged."""
    quiet = {"red": False, "summary": "", "judged": 0, "failures": [], "warnings": [], "notes": []}
    texts, _ = schematic_texts(project.sch)
    try:
        stated = pinsfile.section(project.dir, TAG) is not None
    except ValueError as exc:
        line = f"{TAG}: {exc}"
        return {**quiet, "red": True, "summary": "signals: not run", "failures": [line]}
    if not stated and not any(WORTH_RE.search(t) for t in texts):
        return quiet
    folder = out / "pins"

    def elsewhere(say: dict) -> str:
        try:
            other = cli.find_project(str(project.dir / say["board"]))
        except SystemExit as exc:
            return str(exc)
        if not other.sch:
            return "no schematic there"
        text, stderr = pinsfile.netlist(other, folder / "other", cli)
        return (
            pulled_there(text, say["net"])
            if text
            else f"its netlist was not exported: {stderr.strip()[-200:]}"
        )

    text, stderr = pinsfile.netlist(project, folder, cli)
    try:
        if text is None:
            raise ValueError(f"kicad-cli exported no netlist: {stderr.strip()[-300:]}")
        found = judge(text, texts, project.dir, elsewhere)
    except ValueError as exc:
        line = f"{TAG}: {exc}"
        return {"red": True, "summary": "signals: not run", "failures": [line], "warnings": [], "notes": []}
    if not (found.judged or found.fails or found.unjudged):
        return quiet
    fails = [f"{TAG}: {line}" for line in found.fails]
    unjudged = [f"{TAG}: {line}" for line in found.unjudged]
    return {
        "red": bool(fails) or (strict and bool(unjudged)),
        # Said only where there is something to say: ERC's summary is quoted in every board's report.
        "summary": f"signals: {len(fails)} fail, {len(unjudged)} not judged" if fails or unjudged else "",
        "judged": found.judged,
        "failures": fails + (unjudged if strict else []),
        "warnings": [] if strict else unjudged,
        "notes": found.notes,
    }
