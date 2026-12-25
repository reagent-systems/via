"""The firmware's pin map held to the schematic: a part of the ERC gate ("firmware-pins").

A pins header, a board file or a devicetree says which pin of the microcontroller carries which signal;
the netlist says the same thing. Where they differ the board is built and does nothing. `gate` reads both
and fails each difference:

    net         a name of the map stands on a pin that carries another net, or none
    twice       2 names of the map on 1 pin of the package
    package     the part's package has no such pin, or the symbol numbers it otherwise than the maker
    function    the pin has not the function or the direction the firmware gives it, by the maker's table
                (rules/firmware/*.json, each with its document and pages)
    drive       the firmware drives a net another part's output drives, or a rail; or it listens to a net
                on which every other pin listens too
    unnamed     a net is wired to a pin of the microcontroller and the map does not name it

What it cannot tell is `not judged`: a warning, and a failure with --strict. The map is found by itself in
`firmware/`, `fw/` or `src/` of the project, or `firmware/` or `fw/` beside it. What no file can say, the
project states once in firmware-pins.json, by the microcontroller's reference:

    {"U1": {"map": ["firmware/pins.h"],            the files that hold the map, where more could
            "nets": {"PIN_STATUS": "LED"},         a name of the map whose net is called otherwise
            "use": {"PIN_STATUS": "out"},          in, out, inout, or a function: "UART1 TX", "ADC"
            "unused": {"BOOT": "a strap"},         a wired net the firmware never touches, and why
            "table": "library/pins/part.json"},    the maker's table of a part Via has none of
     "U2": {"no_firmware": "ships with its maker's firmware"}}

The standard library only; the engine run (kicad-cli's netlist) is tools/workcenter's.
"""

from __future__ import annotations

import json
import os
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

FILE = "firmware-pins.json"
TABLES = Path(__file__).resolve().parents[1] / "rules" / "firmware"
KEYS = {"map": list, "nets": dict, "use": dict, "unused": dict, "table": str, "no_firmware": str}
SOURCES = {".h", ".hpp", ".hh", ".c", ".cc", ".cpp", ".ino", ".py", ".dts", ".dtsi", ".overlay"}
DEVICETREE = {".dts", ".dtsi", ".overlay"}
UNITS = {".c", ".cc", ".cpp", ".ino"}
# Folders of a firmware that hold no pin of this board: tests, builds, other people's code.
SKIPPED = {"test", "tests", "build", "third_party", "vendor", "managed_components", "node_modules", "libdeps"}
BIGGEST = 1_000_000  # bytes: a longer source is a generated table, not a pin map
GPIO_PINS = 9  # a part of no known library with this many pins named as GPIOs is a microcontroller


@dataclass
class Signal:
    """One name of the firmware's map."""

    name: str
    pin: str  # PA5, P0.13, GPIO5, or "" when the value could not be read
    where: str  # file:line
    raw: str = ""
    origin: str = ""  # the name this one was defined as, `#define PIN_STATUS PIN_LED`
    uses: list[str] = field(default_factory=list)  # what the sources set the pin to
    weak: list[str] = field(default_factory=list)  # what they read or write, when nothing sets it


@dataclass
class Mcu:
    ref: str
    label: str  # the value and the symbol's name
    ids: dict[str, set[str]]  # pin number -> the GPIOs on it
    nets: dict[str, str]  # pin number -> net
    names: dict[str, str] = field(default_factory=dict)  # pin number -> the pin's name on the symbol
    table: dict | None = None
    sure: bool = True  # False: known by its GPIO pins alone, as a modem with its maker's firmware is too


# ---------------------------------------------------------------- names of pins

PORT_RE = re.compile(r"P([A-K])[._]?0*(\d{1,2})(?![0-9A-Za-z])")
DOT_RE = re.compile(r"P(\d)[._]0*(\d{1,2})(?![0-9A-Za-z])")
FLAT_RE = re.compile(r"(?:GPIO|IO|GP)(?:_NUM_|_)?0*(\d{1,2})(?![0-9A-Za-z])")


def pin_id(text: str) -> str:
    """The GPIO a text begins with, in 1 spelling: PA5, P0.13, GPIO5; "" for any other text."""
    text = text.strip().upper()
    if m := PORT_RE.match(text):
        return f"P{m[1]}{int(m[2])}"
    if m := DOT_RE.match(text):
        return f"P{m[1]}.{int(m[2])}"
    if m := FLAT_RE.match(text):
        return f"GPIO{int(m[1])}"
    return ""


def symbol_ids(name: str, table: dict | None) -> set[str]:
    """The GPIOs a symbol's pin name says: `PB7/PB8`, `GPIO26/ADC0`, `PA11 [PA9]`, `AIN0/P0.02`, and the
    maker's own names of a pin (`TXD0`, `SENSOR_VP`) by the part's table."""
    names = (table or {}).get("names", {})
    if name in names:
        return {names[name]}
    out = set()
    for word in re.split(r"[/\s\[\]()]+", name):
        if word in names:
            out.add(names[word])
        elif found := pin_id(word):
            out.add(found)
    return out


# ---------------------------------------------------------------- the maker's tables


def table_fault(data: object) -> str:
    """'' for a table of the form of rules/firmware/README.md, else what it lacks."""
    if not isinstance(data, dict):
        return "an object is asked"
    doc = data.get("document")
    if not isinstance(doc, dict) or not all(doc.get(k) for k in ("number", "url", "read")):
        return "document: number, url and read are asked: the maker's document the pins were read from"
    if not isinstance(data.get("where"), str) or not data["where"]:
        return "where: the tables and pages the pins were read from"
    if not isinstance(data.get("part"), str) or not isinstance(data.get("matches"), str):
        return "part and matches (a regular expression of its part numbers) are asked"
    try:
        re.compile(data["matches"])
    except re.error as exc:
        return f"matches: {exc}"
    pins = data.get("pins")
    if not isinstance(pins, dict) or not pins or not all(isinstance(p, dict) for p in pins.values()):
        return "pins: an object by GPIO is asked, {GPIO5: {functions: [...]}}"
    wrong = [name for name in pins if pin_id(name) != name]
    return f"pins: {wrong[0]} is no GPIO name (PA5, P0.13, GPIO5)" if wrong else ""


def read_table(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"{path.name}: {exc}") from None
    if fault := table_fault(data):
        raise ValueError(f"{path.name}: {fault}")
    return data


def tables() -> list[dict]:
    return [read_table(p) for p in sorted(TABLES.glob("*.json"))]


def cite(table: dict) -> str:
    doc = table["document"]
    return f"{doc['number']}, {table['where']}, read {doc['read']}"


FUNCTIONS = (
    (re.compile(r"(LPUART)[ _]?(\d*)[ _]?(TXD?|RXD?|CTS|RTS|CK)?(?:_\w+)?"), "LPUART"),
    (re.compile(r"(US?ART)[ _]?(\d*)[ _]?(TXD?|RXD?|CTS|RTS|CK)?(?:_\w+)?"), "UART"),
    (re.compile(r"(U)(\d)(TXD|RXD|CTS|RTS)"), "UART"),
    (re.compile(r"(SPI)[ _]?(\d*)[ _]?(SCK|CLK|CK|MOSI|MISO|TX|RX|NSS|CSN|CS|SS)?"), "SPI"),
    (re.compile(r"(I2S)[ _]?(\d*)[ _]?(\w+)?"), "I2S"),
    (re.compile(r"(I2C)[ _]?(\d*)[ _]?(SDA|SCL|SMBA)?"), "I2C"),
    (re.compile(r"(ADC)(\d*)[ _]?((?:CH|INP?|IN)\d+)?"), "ADC"),
    (re.compile(r"(TIM)(\d*)[ _]?(CH\d+N?|ETR|BKIN\d?)?"), "TIM"),
    (re.compile(r"(PWM)(\d*)[ _]?([AB])?"), "PWM"),
    (re.compile(r"(DAC)()[ _]?(\d*)"), "DAC"),
    (re.compile(r"(TOUCH)()[ _]?(\d*)"), "TOUCH"),
    (re.compile(r"(RMT|SIO|PIO)(\d*)()"), ""),
)
SAME = {
    "TXD": "TX", "RXD": "RX", "CLK": "SCK", "CK": "SCK", "CSN": "CS", "NSS": "CS", "SS": "CS",
}  # fmt: skip


def function(text: str) -> tuple[str, str, str] | None:
    """A peripheral's signal in 1 spelling, (kind, instance, signal), each "" when not said:
    `USART1_TX`, `UART1 TX` and `U1TXD` are ("UART", "1", "TX"). None for a text that is none."""
    text = text.strip().upper()
    for pattern, kind in FUNCTIONS:
        if m := pattern.fullmatch(text):
            signal = m[3] or ""
            if kind == "SPI":
                signal = {"TX": "MOSI", "RX": "MISO"}.get(signal, signal)
            if kind == "ADC":
                signal = re.sub(r"^(?:CH|INP?)", "", signal)
            return kind or m[1], m[2], SAME.get(signal, signal)
    return None


def offers(entry: dict, package: str = "") -> list[str]:
    """Every function the table gives a pin, as the maker spells it. `not_on` names the packages on which
    the pin lacks one of them."""
    lacking = {f for f, packages in entry.get("not_on", {}).items() if package in packages}
    said = [f for f in entry.get("functions", []) if f not in lacking]
    return said + [part for value in entry.get("af", {}).values() for part in value.split("/")]


def fits(wanted: tuple[str, str, str], offered: str) -> bool:
    got = function(offered)
    if got is None:
        return False
    if wanted == ("PWM", "", ""):  # PWM of no named timer: any timer's channel
        return got[0] == "PWM" or (got[0] == "TIM" and got[2].startswith("CH"))
    return got[0] == wanted[0] and all(
        not w or not g or w == g for w, g in zip(wanted[1:], got[1:], strict=True)
    )


def drives(use: str) -> bool:
    """The firmware puts a level on the pin by itself. A clock or a data line of a bus may be the other
    side's, so none of those is said to."""
    wanted = function(use)
    return use == "out" or (wanted is not None and (wanted[0] == "PWM" or wanted[2] in ("TX", "RTS")))


def listens(use: str) -> bool:
    wanted = function(use)
    return use == "in" or (wanted is not None and (wanted[0] == "ADC" or wanted[2] in ("RX", "CTS")))


def use_fault(mcu: Mcu, pin: str, use: str, package: str) -> str:
    """'' when the maker's table lets `pin` do `use`, else what it says."""
    table = mcu.table
    entry = table["pins"].get(pin)
    if entry is None:
        return f"{table['part']} has no {pin}"
    if entry.get("direction") == "in" and (use == "inout" or drives(use) or "I2C" in use.upper()):
        return f"{pin} is an input only and cannot be {'driven' if use in ('out', 'inout') else use}"
    if use in ("in", "out", "inout"):
        return ""
    if m := re.fullmatch(r"AF(\d+) (\w+)", use):  # STM32's HAL: GPIO_AF1_USART1
        at = entry.get("af", {}).get(f"AF{m[1]}", "")
        wanted = function(m[2]) or (m[2], "", "")
        if any(fits(wanted, f) for f in at.split("/")):
            return ""
        return f"AF{m[1]} of {pin} is {at or 'nothing'}, not {m[2]}"
    wanted = function(use)
    if wanted is None or wanted[0] in table.get("any_pin", []):
        return ""
    if any(fits(wanted, f) for f in offers(entry, package)):
        return ""
    here = [p for ids in mcu.ids.values() for p in ids]
    better = [p for p in sorted(set(here), key=order) if fits_any(table, p, wanted, package)]
    has = ", ".join(offers(entry, package)) or "no peripheral"
    return f"{pin} has no {use} (it has {has}); {use} is on {', '.join(better) or 'no pin of this part'}"


def fits_any(table: dict, pin: str, wanted: tuple[str, str, str], package: str) -> bool:
    return any(fits(wanted, f) for f in offers(table["pins"].get(pin, {}), package))


def order(pin: str) -> tuple[str, int]:
    m = re.fullmatch(r"(.*?)(\d+)", pin)
    return (m[1], int(m[2])) if m else (pin, 0)


# ---------------------------------------------------------------- the firmware's sources


def bare(text: str, suffix: str) -> str:
    """The source without its comments and its `#if 0` blocks, every line kept in its place."""

    def blank(m: re.Match) -> str:
        return m[0] if m[0][0] in "\"'" else re.sub(r"[^\n]", " ", m[0])

    if suffix == ".py":
        return re.sub(r"\"(?:\\.|[^\"\\\n])*\"|'(?:\\.|[^'\\\n])*'|#[^\n]*", blank, text)
    text = re.sub(r"\"(?:\\.|[^\"\\\n])*\"|'(?:\\.|[^'\\\n])*'|/\*.*?\*/|//[^\n]*", blank, text, flags=re.S)
    out, off = [], []  # off: 1 entry per open #if, True while its lines are not compiled
    for line in text.split("\n"):
        word = re.match(r"\s*#\s*(ifdef|ifndef|if|elif|else|endif)\b\s*(.*)", line)
        if word and word[1].startswith("if"):
            off.append(word[1] == "if" and re.fullmatch(r"\(?\s*0\s*\)?", word[2].strip()) is not None)
        elif word and word[1] in ("else", "elif") and off:
            off[-1] = False
        out.append("" if any(off) else line)
        if word and word[1] == "endif" and off:
            off.pop()
    return "\n".join(out)


def source_files(root: Path) -> list[Path]:
    if root.is_file():
        return [root]
    out = []
    for folder, names, files in os.walk(root):
        names[:] = sorted(n for n in names if n.lower() not in SKIPPED and not n.startswith("."))
        out += [Path(folder) / f for f in sorted(files) if Path(f).suffix.lower() in SOURCES]
    return [p for p in out if p.stat().st_size <= BIGGEST]


def read_sources(files: list[Path]) -> dict[Path, str]:
    return {p: bare(p.read_text(encoding="utf-8", errors="replace"), p.suffix.lower()) for p in files}


DEFINE_RE = re.compile(r"^[ \t]*#[ \t]*define[ \t]+(\w+)[ \t]+(\S.*?)[ \t]*$", re.M)
CONST_RE = re.compile(
    r"^[ \t]*(?:(?:static|const|constexpr|inline|volatile|unsigned|auto|int|byte|char|uint|"
    r"u?int\d+_t|gpio_num_t|PinName|pin_size_t)[ \t]+)+(\w+)[ \t]*(?:=[ \t]*([^;{]+?)|\{([^};]+)\})[ \t]*;",
    re.M,
)
ENUM_RE = re.compile(r"\benum\b[^{;]*\{([^}]*)\}", re.S)
ITEM_RE = re.compile(r"(\w+)[ \t]*=[ \t]*([^,}\n]+)")
PY_RE = re.compile(
    r"^[ \t]*(?:self\.)?(\w+)[ \t]*=[ \t]*(?:\w+\.)*(Pin|const|ADC|PWM)?\(?(.+?)\)*[ \t]*$", re.M
)
NUMBER_RE = re.compile(r"(0[xX][0-9a-fA-F]+|\d+)[uUlL]*")
PORT_NAME_RE = re.compile(r"(\w+?)_?(?:GPIO_?PORT|GPIO|PORT)$", re.I)


def words(name: str) -> list[str]:
    """The words of a name in upper case: PIN_LED, kPinLed and LED-pin's own."""
    name = re.sub(r"([a-z])([A-Z])", r"\1_\2", name)
    return [w.upper() for w in re.split(r"[^0-9A-Za-z]+", name) if w]


AFFIX = {"PIN", "PINS", "GPIO", "IO", "NUM", "K", "CONFIG", "PORT"}


def core(name: str) -> list[str]:
    """The words of a name without PIN, GPIO and such at its ends."""
    short = words(name)
    while len(short) > 1 and short[0] in AFFIX:
        short.pop(0)
    while len(short) > 1 and short[-1] in AFFIX:
        short.pop()
    return short


def spellings(name: str) -> set[str]:
    """A name as it is compared: its words joined, with and without PIN, GPIO and such at its ends."""
    return {"".join(words(name)), "".join(core(name))} - AFFIX


def alike(name: str, nets: set[str]) -> set[str]:
    """The 1 net whose words hold every word of the name, or the other way round: SDA_PIN and DISP_SDA,
    VBAT_PIN and VBAT_SENSE. Two such nets, and none is meant."""
    said = set(core(name))
    found = {n for n in nets if (net := set(core(n.rsplit("/", 1)[-1]))) and (said <= net or net <= said)}
    return found if len(found) == 1 else set()


NOT_A_PIN = {"COUNT", "MASK", "MAX", "MODE", "SPEED", "PULL", "TOTAL", "INPUT", "OUTPUT", "HIGH", "LOW"}


def pin_like(name: str) -> bool:
    """A name that says it is a pin's: PIN_LED, LED_PIN, GPIO_LED; not PIN_COUNT, not LED_PIN_MASK."""
    found = words(name)
    ends = {found[0], found[-1], *(found[1:2] if found[0] == "K" else [])}
    return len(found) > 1 and bool(ends & {"PIN", "GPIO"}) and not set(found) & NOT_A_PIN


def tidy(value: str) -> str:
    """A value without its casts and its outer brackets."""
    value = value.strip().rstrip(",;").strip().strip("\"'")
    while True:
        cut = re.sub(r"^\(\s*(?:gpio_num_t|u?int\d*(?:_t)?|unsigned|PinName)\s*\)\s*", "", value)
        if cut.startswith("(") and cut.endswith(")") and cut.count("(") == 1:
            cut = cut[1:-1].strip()
        if cut == value:
            return value
        value = cut


def plain_pin(value: str) -> tuple[str, str]:
    """(pin, port) of a value that says a pin by itself; ("", "") for any other."""
    value = tidy(value)
    if m := re.fullmatch(r"NRF_GPIO_PIN_MAP\(\s*(\d)\s*,\s*(\d+)\s*\)", value):
        return f"P{m[1]}.{int(m[2])}", ""
    if m := re.fullmatch(r"\{?\s*GPIO([A-K])\s*,\s*(?:GPIO_PIN_|LL_GPIO_PIN_)?(\d{1,2})[uU]?\s*\}?", value):
        return f"P{m[1]}{int(m[2])}", ""
    if re.fullmatch(r"\w+(?:\.\d+)?", value) and (found := pin_id(value)):
        return found, ""
    return "", ""


def number(value: str) -> int | None:
    value = tidy(value)
    if m := re.fullmatch(r"(?:LL_)?GPIO_PIN_(\d{1,2})", value):
        return int(m[1])
    if m := re.fullmatch(r"(?:BIT\(\s*|1[uUlL]*\s*<<\s*)(\d{1,2})[uU]?\s*\)?", value):
        return int(m[1])
    if m := NUMBER_RE.fullmatch(value):
        return int(m[1], 0) if not re.fullmatch(r"0\d+", m[1]) else int(m[1], 8)
    return None


def definitions(path: Path, text: str) -> list[tuple[str, str, int]]:
    """Every (name, value, line) a source gives a name to."""
    found = []
    line = lambda at: text.count("\n", 0, at) + 1  # noqa: E731
    if path.suffix.lower() == ".py":
        for m in PY_RE.finditer(text):
            value = m[3].split(",")[0]
            if m[2] in ("Pin", "ADC", "PWM") and value.strip().isdigit():
                value = f"GPIO{value.strip()}"  # Pin(5): the number is a GPIO's
            found.append((m[1], value, line(m.start(1))))
        return found
    found += [(m[1], m[2], line(m.start(1))) for m in DEFINE_RE.finditer(text)]
    found += [(m[1], m[2] or m[3], line(m.start(1))) for m in CONST_RE.finditer(text)]
    for block in ENUM_RE.finditer(text):
        for m in ITEM_RE.finditer(block[1]):
            found.append((m[1], m[2], line(block.start(1) + m.start(1))))
    return found


PINCTRL_RE = re.compile(r"&(\w+?)_(p[a-k]\d{1,2})\b")
RP_PINMUX_RE = re.compile(r"\b((?:UART|SPI|I2C|PWM|ADC)\w*?)_(?:P|GPIO)(\d{1,2})\b")
NRF_PSEL_RE = re.compile(r"NRF_PSEL\(\s*(\w+)\s*,\s*(\d)\s*,\s*(\d+)\s*\)")
GPIOS_RE = re.compile(r"([\w,-]*?)-?\bgpios\s*=\s*([^;]+);")
CELL_RE = re.compile(r"<\s*&(gpio\w*|pio\w*)\s+(\d+)[^>]*>")


def devicetree(path: Path, text: str, where: str, flat: bool) -> list[Signal]:
    """The pins of a devicetree: `usart1_tx_pb6`, `UART0_TX_P0`, `NRF_PSEL(UART_TX, 0, 6)` and each
    `<&gpioa 5 ...>` under a node's label. `flat`: the part numbers its GPIOs in 1 row."""
    out = []

    def add(name: str, pin: str, at: int, use: str = "") -> None:
        spot = f"{where}:{text.count(chr(10), 0, at) + 1}"
        out.append(Signal(name, pin, spot, uses=[use] if use else []))

    for m in PINCTRL_RE.finditer(text):
        name = m[1].upper()
        add(name, pin_id(m[2]), m.start(), name.replace("_", " ") if function(name) else "")
    for m in RP_PINMUX_RE.finditer(text):
        add(m[1], f"GPIO{int(m[2])}", m.start(), m[1].replace("_", " ") if function(m[1]) else "")
    for m in NRF_PSEL_RE.finditer(text):
        add(m[1], f"P{m[2]}.{int(m[3])}", m.start())
    for m in GPIOS_RE.finditer(text):
        before = text[: m.start()]
        opened = [n for n in re.finditer(r"(?:([\w-]+)\s*:\s*)?([\w,@.-]+)\s*\{", before)]
        depth, node = 0, ""
        for n in reversed(opened):
            depth = before[n.end() :].count("}") - before[n.end() :].count("{")
            if depth <= 0:
                node = n[1] or n[2]
                break
        cells = CELL_RE.findall(m[2])
        for k, (port, bit) in enumerate(cells):
            kind = m[1].split(",")[-1].strip("-")
            name = "_".join(w for w in (node, kind, str(k) if len(cells) > 1 else "") if w)
            letter = port.removeprefix("gpio").upper()
            if re.fullmatch(r"[A-K]", letter):
                pin = f"P{letter}{int(bit)}"
            elif flat:
                pin = f"GPIO{32 * int(letter if letter.isdigit() else 0) + int(bit)}"
            else:
                pin = f"P{letter or 0}.{int(bit)}"
            add(name.replace("-", "_"), pin, m.start())
    return out


def read_map(
    sources: dict[Path, str], base: Path, ids: set[str], nets: set[str]
) -> tuple[list[Signal], list[str]]:
    """(the names of the map, 1 line for each that cannot be read). `ids`: the GPIOs of the part, which say
    how a bare number is meant; `nets`: its nets' spellings, by which `#define LED 5` is a pin's name."""
    flat = any(i.startswith("GPIO") for i in ids)
    dotted = any(re.match(r"P\d\.", i) for i in ids)
    given: dict[str, list[tuple[str, str]]] = {}
    signals: list[Signal] = []
    problems: list[str] = []
    for path, text in sources.items():
        where = os.path.relpath(path, base).replace(os.sep, "/")
        if path.suffix.lower() in DEVICETREE:
            signals += devicetree(path, text, where, flat)
        for name, value, line in definitions(path, text):
            given.setdefault(name, []).append((value, f"{where}:{line}"))
    ports = {}
    for name, values in given.items():
        port = re.fullmatch(r"GPIO([A-K])", tidy(values[0][0]))
        if port and (m := PORT_NAME_RE.fullmatch(name)):
            ports[m[1].upper().rstrip("_")] = port[1]

    def resolve(name: str, value: str, depth: int = 0) -> tuple[str, str]:
        """(pin, origin): the pin of a value, through the names it goes by."""
        pin, _ = plain_pin(value)
        if pin:
            return pin, ""
        key = tidy(value)
        if key in given and key != name and depth < 10:
            found, _ = resolve(key, given[key][0][0], depth + 1)
            return found, key
        n = number(value)
        if n is None:
            return "", ""
        stem = re.sub(r"_?PIN$", "", name, flags=re.I).upper()
        if stem in ports:
            return (f"P{ports[stem]}{n}", "") if n < 16 else ("", "")
        if flat:
            return f"GPIO{n}", ""
        return (f"P{n // 32}.{n % 32}", "") if dotted else ("", "")

    for name, values in given.items():
        if (m := PORT_NAME_RE.fullmatch(name)) and m[1].upper().rstrip("_") in ports:
            if re.fullmatch(r"GPIO[A-K]", tidy(values[0][0])):
                continue
        said = any(plain_pin(v)[0] for v, _ in values)
        by_net = bool(spellings(name) & nets) and any(
            number(v) is not None or tidy(v) in given for v, _ in values
        )
        if not (said or by_net or pin_like(name)):
            continue
        found = [(*resolve(name, value), value, at) for value, at in values]
        pins = {f[0] for f in found}
        if len(pins) > 1:
            both = " and ".join(f"{tidy(f[2])} ({f[3]})" for f in found)
            problems.append(
                f"{name} is defined twice, as {both}: name the 1 file that is built for this board under "
                f"map in {FILE}"
            )
            continue
        pin, origin, value, at = found[0]
        if not pin:
            if not re.fullmatch(r"[\w.]+", tidy(value)):
                continue  # a sum or a call: a value, not a pin; a wired net it left out is named by itself
            problems.append(
                f"{name} is `{tidy(value)}` ({at}), which names no pin of the part: write the pin as its "
                "datasheet does (PA5, GPIO5, P0.13)"
            )
            continue
        signals.append(Signal(name, pin, at, tidy(value), origin))
    return signals, problems


# ---------------------------------------------------------------- what the sources do with a pin

CALL_RE = re.compile(
    r"\b(pinMode|digitalWrite|digitalRead|analogRead|analogWrite|gpio_set_dir|gpio_set_function|"
    r"adc_gpio_init|gpio_set_direction|gpio_set_level|gpio_get_level|gpio_put|gpio_get|uart_set_pin|"
    r"HAL_GPIO_WritePin|HAL_GPIO_TogglePin|HAL_GPIO_ReadPin)\s*\(([^;{}]*?)\)\s*[;)&|=!<>?+*/-]"
)
DIRECTION = {
    "OUTPUT": "out", "OUTPUT_OPEN_DRAIN": "out", "INPUT": "in", "INPUT_PULLUP": "in", "INPUT_PULLDOWN": "in",
    "GPIO_OUT": "out", "TRUE": "out", "1": "out", "GPIO_IN": "in", "FALSE": "in", "0": "in",
    "GPIO_MODE_OUTPUT": "out", "GPIO_MODE_OUTPUT_OD": "out", "GPIO_MODE_INPUT": "in",
    "GPIO_MODE_INPUT_OUTPUT": "inout", "GPIO_MODE_INPUT_OUTPUT_OD": "inout",
}  # fmt: skip
WEAK = {
    "digitalWrite": (0, "out"), "digitalRead": (0, "in"), "gpio_put": (0, "out"), "gpio_get": (0, "in"),
    "gpio_set_level": (0, "out"), "gpio_get_level": (0, "in"), "HAL_GPIO_WritePin": (1, "out"),
    "HAL_GPIO_TogglePin": (1, "out"), "HAL_GPIO_ReadPin": (1, "in"),
}  # fmt: skip
FIELDS = {
    "sda_io_num": "I2C SDA", "scl_io_num": "I2C SCL", "mosi_io_num": "SPI MOSI", "miso_io_num": "SPI MISO",
    "sclk_io_num": "SPI SCK",
}  # fmt: skip
HAL_RE = re.compile(r"\.(Pin|Mode|Alternate)\s*=\s*([^;]+);|\bHAL_GPIO_Init\s*\(")
PY_PIN_RE = re.compile(
    r"^[ \t]*(?:self\.)?(\w+)[ \t]*=[ \t]*(?:machine\.)?Pin\(\s*(\w+)\s*,\s*(?:machine\.)?Pin\.(OUT|IN)\b",
    re.M,
)


def read_uses(sources: dict[Path, str], signals: list[Signal]) -> None:
    """Give each signal the direction and the function its sources set: the calls of the Pico SDK,
    ESP-IDF, Arduino, STM32's HAL and MicroPython, where they name the pin by its name in the map."""
    named: dict[str, list[Signal]] = {}
    for s in signals:
        named.setdefault(s.name, []).append(s)

    def give(arg: str, use: str, weak: bool = False) -> None:
        for name in re.split(r"\s*\|\s*", tidy(arg)):
            for s in named.get(name, []):
                kept = s.weak if weak else s.uses
                if use not in kept:
                    kept.append(use)

    for text in sources.values():
        for m in CALL_RE.finditer(text):
            call, args = m[1], [a.strip() for a in m[2].split(",")]
            if call in WEAK:
                at, use = WEAK[call]
                if len(args) > at:
                    give(args[at], use, weak=True)
            elif call in ("analogRead", "adc_gpio_init"):
                give(args[0], "ADC")
            elif call == "analogWrite":
                give(args[0], "PWM")
            elif call in ("pinMode", "gpio_set_dir", "gpio_set_direction") and len(args) == 2:
                if use := DIRECTION.get(args[1].upper()):
                    give(args[0], use)
            elif call == "gpio_set_function" and len(args) == 2:
                kind = args[1].removeprefix("GPIO_FUNC_")
                if kind in ("UART", "SPI", "I2C", "PWM"):
                    give(args[0], kind)
                elif kind.startswith("PIO"):
                    give(args[0], "PIO")
            elif call == "uart_set_pin" and len(args) == 5:
                unit = re.search(r"(\d)$", args[0])
                for arg, signal in zip(args[1:], ("TX", "RX", "RTS", "CTS"), strict=True):
                    give(arg, f"UART{unit[1] if unit else ''} {signal}")
        for m in re.finditer(r"\.(\w+_io_num)\s*=\s*(\w+)", text):
            if m[1] in FIELDS:
                give(m[2], FIELDS[m[1]])
        for m in PY_PIN_RE.finditer(text):
            give(m[1], m[3].lower())
        state = {"Pin": "", "Mode": "", "Alternate": ""}
        for m in HAL_RE.finditer(text):
            if m[1]:
                state[m[1]] = m[2].strip()
                continue
            mode, af = state["Mode"], re.fullmatch(r"GPIO_AF(\d+)_(\w+)", state["Alternate"])
            if mode.startswith("GPIO_MODE_OUTPUT"):
                give(state["Pin"], "out")
            elif mode.startswith(("GPIO_MODE_INPUT", "GPIO_MODE_IT")):
                give(state["Pin"], "in")
            elif mode.startswith("GPIO_MODE_ANALOG"):
                give(state["Pin"], "ADC")
            elif mode.startswith("GPIO_MODE_AF") and af:
                give(state["Pin"], f"AF{af[1]} {af[2]}")


def use_by_name(name: str) -> str:
    """The function a name says: PIN_UART1_TX, I2C_SDA, ADC1_CH3, SCL; "" for one that says none."""
    text = "_".join(w for w in words(name) if w not in AFFIX)
    if m := re.search(
        r"(?:^|_)((?:LPUART|US?ART|SPI|I2C)\d*)_?(TXD?|RXD?|SCK|MOSI|MISO|SDA|SCL)(?=_|$)", text
    ):
        return f"{m[1]} {m[2]}"
    if m := re.search(r"(?:^|_)(ADC\d?_(?:CH|IN)\d+)(?=_|$)", text):
        return m[1]
    if m := re.search(r"(?:^|_)(SDA|SCL)(?=_|$)", text):
        return f"I2C {m[1]}"
    return "ADC" if "ADC" in text.split("_") else ""


# ---------------------------------------------------------------- the schematic's side


def symbol_pins(xml: str) -> dict[str, dict[str, str]]:
    """library:part -> pin number -> the pin's name on the symbol. A node of the netlist names the
    alternate function a sheet chose (`USART1_TX`) in the name's place, so the names are read here."""
    out = {}
    for part in ET.fromstring(xml).iter("libpart"):
        pins = {p.get("num", ""): p.get("name", "") for p in part.iter("pin")}
        out[f"{part.get('lib', '')}:{part.get('part', '')}"] = pins
    return out


def part_texts(part) -> list[str]:
    """What names a part, the maker's number first."""
    numbers = [
        v for k, v in part.fields.items() if k.upper().replace(" ", "") in ("MPN", "MANUFACTURERPARTNUMBER")
    ]
    return [t for t in (*numbers, part.value, part.symbol.split(":")[-1]) if t]


def table_of(part, known: list[dict]) -> tuple[dict | None, str]:
    """(the maker's table of a part, '' or how its value and its symbol name 2 parts)."""
    hits = []
    for text in part_texts(part):
        hits += [(text, t) for t in known if re.search(t["matches"], text, re.I)]
    if not hits:
        return None, ""
    first = hits[0]
    for text, table in hits[1:]:
        if table is not first[1]:
            return first[1], f"{part.ref} is {first[0]} by one field and {text} by another"
    return first[1], ""


def find_mcus(net, names: dict[str, dict[str, str]], known: list[dict]) -> tuple[dict[str, Mcu], list[str]]:
    """The microcontrollers of the netlist: a part of a KiCad MCU library, one a table names, or any part
    with GPIO_PINS pins named as GPIOs; and 1 line per part whose fields name 2 parts."""
    out, wrong = {}, []
    for ref, part in net.parts.items():
        table, fault = table_of(part, known)
        pins = names.get(part.symbol, {})
        ids = {number: symbol_ids(name, table) for number, name in pins.items()}
        ids = {number: found for number, found in ids.items() if found}
        library = part.symbol.split(":")[0]
        count = len(set().union(*ids.values())) if ids else 0
        if not (table or library.startswith("MCU_") or count >= GPIO_PINS):
            continue
        if fault:
            wrong.append(f"{fault}: the firmware is written for 1 of them; correct the field that is wrong")
        label = part.value or part.symbol.split(":")[-1]
        out[ref] = Mcu(
            ref,
            label,
            ids,
            dict(part.pins),
            pins,
            table,
            bool(table) or library.startswith(("MCU_", "RF_Module")),
        )
    return out, wrong


def package_of(mcu: Mcu, part) -> tuple[str, dict]:
    for name, package in (mcu.table or {}).get("packages", {}).items():
        if any(re.search(package["matches"], text, re.I) for text in part_texts(part)):
            return name, package
    return "", {}


def worth_reading(texts: list[str], known: list[dict]) -> bool:
    """A sheet names a microcontroller: its netlist is worth an engine run."""
    for text in texts:
        if re.search(r'\(lib_id "MCU_', text) or any(re.search(t["matches"], text, re.I) for t in known):
            return True
        found = {pin_id(w) for m in re.finditer(r'\(name "([^"]*)"', text) for w in re.split(r"[/\s]", m[1])}
        if len(found - {""}) >= GPIO_PINS:
            return True
    return False


# ---------------------------------------------------------------- the project's own file


def read_file(path: Path) -> tuple[dict, list[str]]:
    """(firmware-pins.json, its faults)."""
    if not path.is_file():
        return {}, []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return {}, [f"{FILE}: not JSON ({exc})"]
    if not isinstance(data, dict):
        return {}, [f'{FILE}: an object by the microcontroller\'s reference is asked, {{"U1": {{...}}}}']
    out, faults = {}, []
    for ref, entry in data.items():
        if not isinstance(entry, dict):
            faults.append(f"{FILE}: {ref}: an object is asked")
            continue
        for key, value in entry.items():
            if key not in KEYS:
                faults.append(f"{FILE}: {ref}: no key {key!r}; the keys are {', '.join(KEYS)}")
            elif not isinstance(value, KEYS[key]):
                kind = {list: "a list of files", dict: "an object of texts", str: "a text"}[KEYS[key]]
                faults.append(f"{FILE}: {ref}.{key}: {kind} is asked")
            else:
                each = value.values() if isinstance(value, dict) else [value] if key != "map" else value
                if not all(isinstance(v, str) and v.strip() for v in each):
                    faults.append(f"{FILE}: {ref}.{key}: an empty value: each is a text, a reason in words")
        for name, use in (entry.get("use") or {}).items() if isinstance(entry.get("use"), dict) else ():
            if isinstance(use, str) and use not in ("in", "out", "inout") and function(use) is None:
                faults.append(
                    f"{FILE}: {ref}.use.{name}: {use!r} is no use: in, out, inout, or a function as "
                    '"UART1 TX", "I2C SDA", "ADC", "PWM"'
                )
        if "no_firmware" in entry and len(entry) > 1:
            faults.append(f"{FILE}: {ref}: no_firmware stands alone: the other keys say there is one")
        out[ref] = entry
    return ({} if faults else out), faults


def firmware_roots(project: Path) -> tuple[list[Path], list[Path]]:
    """(the project's own firmware folders, those beside it, which its sibling boards may share)."""
    own = [project / n for n in ("firmware", "fw", "src") if (project / n).is_dir()]
    beside = [project.parent / n for n in ("firmware", "fw") if (project.parent / n).is_dir()]
    return own, beside


def inputs(project: Path) -> list[Path]:
    """The files the check reads beside the schematic: a gates report older than one of them is stale."""
    own, beside = firmware_roots(project)
    stated = [project / FILE] if (project / FILE).is_file() else []
    return stated + [f for root in own or beside for f in source_files(root)]


def says_pins(sources: dict[Path, str], base: Path) -> list[Signal]:
    """The names a firmware gives to pins whatever the part: values that say a pin by themselves, and
    numbers under a name that says it is a pin's."""
    return read_map(sources, base, {"GPIO0"}, set())[0]


# ---------------------------------------------------------------- the judgement


def judge(
    net, mcu: Mcu, signals: list[Signal], stated: dict, package: tuple[str, dict]
) -> tuple[list[str], list[str]]:
    """(failures, not judged) of 1 microcontroller against its map."""
    fails: list[str] = []
    open_: list[str] = []
    ref, table = mcu.ref, mcu.table
    pack_name, pack = package
    # the symbol against the maker's pin table: a wrong symbol makes every later line agree with itself
    for number, ids in sorted(mcu.ids.items(), key=lambda kv: order(kv[0])):
        real = set(pack.get("pins", {}).get(number, []))
        if pack and not ids <= real:
            fails.append(
                f"{ref} pin {number} is {'/'.join(sorted(ids, key=order))} on the symbol and "
                f"{'/'.join(sorted(real, key=order)) or 'no GPIO'} on the {pack_name} package "
                f"({table['document']['number']}, {pack['where']}): take the maker's symbol, or correct it"
            )
    at: dict[str, str] = {}  # GPIO -> pin number
    for number, ids in mcu.ids.items():
        for i in ids:
            at.setdefault(i, number)
    own = {n: net_name for n, net_name in mcu.nets.items() if n in mcu.ids}
    others = {name: [n for n in net.nets.get(name, []) if n.ref != ref] for name in set(own.values())}
    kinds = {n.pin: n.kind for nodes in net.nets.values() for n in nodes if n.ref == ref}
    # A rail stands on a supply pin of the part. A GPIO whose symbol calls it a supply makes none.
    supply = {number for number in mcu.nets if kinds.get(number) in ("power_in", "power_out")} - set(mcu.ids)
    rails = {mcu.nets[number] for number in supply}
    wired = {name for name, nodes in others.items() if nodes}
    by_spelling: dict[str, set[str]] = {}
    for name in wired:
        for spelling in spellings(name) | spellings(name.rsplit("/", 1)[-1]):
            by_spelling.setdefault(spelling, set()).add(name)
    pins_of = {name: sorted((n for n, x in own.items() if x == name), key=order) for name in wired}
    aliases, uses, unused = (stated.get(k) or {} for k in ("nets", "use", "unused"))

    def say(name: str) -> str:
        numbers = pins_of.get(name, [])
        return (
            f"{'/'.join(sorted(mcu.ids[numbers[0]], key=order))}, pin {numbers[0]}" if numbers else "no pin"
        )

    known = {s.name for s in signals}
    for key, names in (("nets", aliases), ("use", uses)):
        for name in sorted(set(names) - known):
            fails.append(f"{FILE}: {ref}.{key}.{name}: the firmware's map has no {name}: take the line out")
    for name in sorted(set(aliases.values()) - wired):
        fails.append(f"{FILE}: {ref}.nets: {name} is no net on a GPIO of {ref}: name a net of the schematic")
    named: dict[str, list[Signal]] = {}
    taken: dict[str, tuple[Signal, bool]] = {}  # pin number -> its first name, and whether that is its net's
    for s in signals:
        number = at.get(s.pin)
        spot = f"{s.name} is {s.pin} ({s.where})"
        if number is None:
            fails.append(
                f"{spot}, and {ref} ({mcu.label}) has no {s.pin}: write a pin the part has, "
                "the one that carries the net"
            )
            continue
        here = own.get(number, "")
        first = next((o for o in signals if o.name == s.origin), None)
        # what the name asks for: its stated net, else the net it spells
        spelled = set().union(*(by_spelling.get(x, set()) for x in spellings(s.name)))
        exact = {n for n in spelled if spellings(n) & spellings(s.name)} or spelled
        near = exact or alike(s.name, wired - rails)
        want = aliases.get(s.name)
        if want is None and first is not None and not near:
            want = aliases.get(first.name) or here  # `#define PIN_STATUS PIN_LED`: the same signal again
        if want is not None and s.name in aliases and exact and want not in exact:
            other = sorted(exact)[0]
            fails.append(
                f"{FILE}: {ref}.nets.{s.name} says {want}, and the schematic has the net {other} on "
                f"{say(other)}: take the line out and write that pin in the firmware, or rename the net"
            )
        wants = {want} if want else near
        before, holds = taken.get(number, (None, False))
        same = before is not None and before.pin == s.pin and (first is before or (holds and here in wants))
        if before is not None and not same:
            fails.append(
                f"{spot}, and {before.name} is {before.pin} ({before.where}): 2 signals on {ref} pin "
                f"{number}, net {here or 'none'}: give each the pin that carries its net"
            )
            named.setdefault(here, []).append(s)
            continue
        taken.setdefault(number, (s, here in wants))
        if here not in wired:
            if here and spellings(here.rsplit("/", 1)[-1]) & spellings(s.name):
                continue  # its own net on its own pin; the net's other parts are not fitted (DNP)
            target = sorted(wants & wired)
            step = (
                f"net {target[0]} is on {say(target[0])}: write that pin in the firmware"
                if target
                else "wire the net in the schematic, or take the name out of the firmware"
            )
            fails.append(f"{spot}, {ref} pin {number}, which the schematic connects to no other part; {step}")
            continue
        if not wants:
            fails.append(
                f"{spot}, {ref} pin {number}, net {here}, and no net on {ref} is called {s.name}: if they "
                f'are 1 signal, state it in {FILE}: {{"{ref}": {{"nets": {{"{s.name}": "{here}"}}}}}}; '
                "if not, correct the pin"
            )
            named.setdefault(here, []).append(s)
            continue
        if here not in wants:
            target = sorted(wants)[0]
            fails.append(
                f"{spot}, {ref} pin {number}, which carries net {here}; net {target} is on {say(target)}: "
                "write that pin in the firmware, or move the net in the schematic"
            )
            continue
        named.setdefault(here, []).append(s)
        # the function and the direction
        read = s.uses or (["inout"] if len(set(s.weak)) > 1 else s.weak)
        said = uses.get(s.name)
        against = [r for r in read if said and clash(said, r)]
        if against:
            fails.append(
                f"{FILE}: {ref}.use.{s.name} says {said}, and the firmware sets it as {against[0]} "
                f"({s.where}): correct the one that is wrong"
            )
        hint = "" if said or read else use_by_name(s.name)
        # a name that says its instance is held beside what the calls say of the kind
        by_name = use_by_name(s.name) if not said and re.search(r"\d", use_by_name(s.name)) else ""
        does = list(dict.fromkeys([*([said] if said else []), *read, *([hint] if hint else []),
                                   *([by_name] if by_name else [])]))  # fmt: skip
        if not does:
            open_.append(s.name)
            continue
        if table:
            faults = [f for f in (use_fault(mcu, s.pin, u, pack_name) for u in does) if f]
            if faults:
                fails.append(
                    f"{spot}, {ref} pin {number}, net {here}: {faults[0]} ({cite(table)}): move the net to "
                    "a pin that can and write it in the firmware, or correct the use"
                )
        fails += drive_faults(spot, ref, number, here, does, others[here], here in rails)
    # each net of the schematic the map leaves out
    for name in sorted(wired - rails - set(named)):
        if name in unused or default_net(net, mcu, name, pins_of[name]):
            continue
        if any(name in {own.get(at.get(s.pin, ""), "")} for s in signals):
            continue  # a line above names the pin already
        parts = ", ".join(f"{n.ref}.{n.pin}" for n in others[name][:3])
        fails.append(
            f"net {name} is wired to {ref} {say(name)} (and {parts}), and the firmware names no signal "
            f"there: add it to the map, or state why it is unused in {FILE}: "
            f'{{"{ref}": {{"unused": {{"{name}": "<why>"}}}}}}'
        )
    for name in unused:
        if name not in wired:
            fails.append(f"{FILE}: {ref}.unused.{name}: no such net on a GPIO of {ref}: take the line out")
        elif name in named:
            s = named[name][0]
            fails.append(
                f"{FILE}: {ref}.unused.{name}: the firmware names it, {s.name} ({s.where}): take the line out"
            )
    lines = []
    if open_:
        lines.append(
            f"what the firmware does with {', '.join(open_)} of {ref} is not read from its sources: state "
            f'each in {FILE}: {{"{ref}": {{"use": {{"{open_[0]}": "<use>"}}}}}} (in, out, inout, or a '
            'function as "UART1 TX")'
        )
    if not table:
        lines.append(
            f"Via has no table of the pins of {ref} ({mcu.label}), so no function is held: write one from "
            f"its datasheet in the form of rules/firmware/README.md and name it under table in {FILE}"
        )
    return fails, lines


def clash(said: str, read: str) -> bool:
    """2 uses of 1 pin that cannot both be true."""
    if said == read or "inout" in (said, read):
        return False
    if {said, read} == {"in", "out"}:
        return True
    a, b = function(said), function(read.split(" ")[-1] if read.startswith("AF") else read)
    if a and b:
        if {a[0], b[0]} == {"PWM", "TIM"}:
            return False
        return a[0] != b[0] or any(x and y and x != y for x, y in zip(a[1:], b[1:], strict=True))
    if said in ("in", "out"):
        return drives(read) if said == "in" else listens(read)
    if read in ("in", "out"):
        return drives(said) if read == "in" else listens(said)
    return False


def drive_faults(spot: str, ref: str, number: str, net: str, does, nodes, rail: bool) -> list[str]:
    """The firmware's direction against the other pins of the net."""
    if any(drives(u) for u in does):
        if rail:
            return [f"{spot}, {ref} pin {number}, and the firmware drives it: net {net} is a rail of {ref}"]
        out = [n for n in nodes if n.kind in ("output", "power_out")]
        if out:
            n = out[0]
            return [
                f"{spot}, {ref} pin {number}, and the firmware drives it: {n.ref} pin {n.pin} "
                f"({n.name or 'unnamed'}) is an output on net {net} too: read it instead, or swap the 2 nets"
            ]
    elif any(listens(u) for u in does) and nodes and all(n.kind == "input" for n in nodes):
        n = nodes[0]
        return [
            f"{spot}, {ref} pin {number}, and the firmware reads it: every other pin on net {net} is an "
            f"input ({n.ref} pin {n.pin}, {n.name or 'unnamed'}), so nothing drives it: drive it, or swap "
            "the 2 nets"
        ]
    return []


def signed(name: str) -> str:
    """D+ and D- as DP and DN: the sign is no letter, and the words of a name are its letters."""
    return re.sub(r"-$", "N", name.replace("+", "P"))


def default_net(net, mcu: Mcu, name: str, numbers: list[str]) -> bool:
    """A net the chip serves with no line in the firmware: its crystal, or a function the pin has by
    default by the maker's table (the debug port, the USB pair, the boot console) under that name. A part
    with no table has the names every Cortex-M board uses for its debug port and its reset, and USB's."""
    parts = {n.ref for n in net.nets.get(name, []) if n.ref != mcu.ref}
    if any(re.search("crystal|resonator", net.parts[p].symbol, re.I) for p in parts):
        return True
    if not mcu.table:
        return re.search(r"(SWDIO|SWCLK|NRST|USBD[PMN])$", "".join(words(signed(name)))) is not None
    spelled = "".join(words(signed(name)))
    for number in numbers:
        for gpio in mcu.ids[number]:
            has = set(offers(mcu.table["pins"].get(gpio, {})))
            has |= {alias for alias, target in mcu.table.get("names", {}).items() if target == gpio}
            has |= set(re.split(r"[/\s-]+", re.sub(r"~\{(\w+)\}", r"\1", mcu.names.get(number, ""))))
            for f in has & set(mcu.table.get("default", [])):
                keys = {"".join(words(signed(f)))}
                if (wanted := function(f)) and wanted[2]:
                    keys |= {wanted[2], wanted[2] + "D"}
                if f.startswith("USB_D"):
                    keys |= {"DP", "USBP"} if f.endswith("+") else {"DM", "DN", "USBN", "USBDM"}
                if any(k and spelled.endswith(k) for k in keys):
                    return True
    return False


def included(chosen: list[Path], sources: dict[Path, str]) -> list[Path]:
    """The headers named as the map that no other source of the firmware includes."""
    units = [p for p in sources if p.suffix.lower() in UNITS and p not in chosen]
    if not units:
        return []
    out = []
    for path in chosen:
        if path.suffix.lower() not in (".h", ".hpp", ".hh"):
            continue
        name = re.compile(r'#\s*include\s*[<"][^>"\n]*(?<![\w.-])' + re.escape(path.name) + '[>"]')
        if not any(name.search(text) for p, text in sources.items() if p != path):
            out.append(path)
    return out


def check(net, xml: str, project: Path) -> tuple[list[str], list[str], str]:
    """(failures, not judged, the summary) of a board against its firmware."""
    data, fails = read_file(project / FILE)
    if fails:
        return fails, [], "firmware pins not read"
    known = tables()
    for ref, entry in data.items():
        if "table" in entry:
            try:
                known.insert(0, read_table(project / entry["table"]))
            except ValueError as exc:
                fails.append(f"{FILE}: {ref}.table: {exc}")
    if fails:
        return fails, [], "firmware pins not read"
    mcus, wrong = find_mcus(net, symbol_pins(xml), known)
    fails += wrong
    for ref in data:
        if ref in mcus:
            continue
        why = (
            "is marked DNP: it is not fitted"
            if ref in net.absent
            else "is no microcontroller of the schematic"
        )
        fails.append(f"{FILE}: {ref} {why}: name the part the firmware runs on")
    own, beside = firmware_roots(project)
    roots = own or beside
    everything = read_sources([f for r in roots for f in source_files(r)])
    runs = {ref: m for ref, m in mcus.items() if "no_firmware" not in data.get(ref, {})}
    notes: list[str] = []
    held = 0
    # the parts a firmware found by itself may be for: the known microcontrollers, else the likely ones
    sharing = [ref for ref, m in runs.items() if m.sure] or list(runs)
    if not runs:
        pins = says_pins(read_sources([f for r in own for f in source_files(r)]), project)
        if pins and not fails:
            s = pins[0]
            absent = f" ({', '.join(net.absent)} marked DNP)" if net.absent else ""
            fails.append(
                f"the firmware names {len(pins)} pins ({s.name}, {s.where}), and the schematic has no "
                f"microcontroller it runs on{absent}: fit the part, or take {FILE}'s no_firmware out"
            )
    for ref, mcu in runs.items():
        stated = data.get(ref, {})
        if not mcu.ids:
            notes.append(
                f"no pin of {ref} ({mcu.label}) is named as a GPIO on its symbol: write a table of its pins, "
                f"with the symbol's names under names, in the form of rules/firmware/README.md, and name it "
                f'in {FILE}: {{"{ref}": {{"table": "<file>"}}}}'
            )
            continue
        ids = set().union(*mcu.ids.values())
        spelled = {x for number in mcu.ids for x in spellings(mcu.nets.get(number, "").rsplit("/", 1)[-1])}
        if "map" in stated:
            chosen = [(project / p).resolve() for p in stated["map"]]
            missing = [p for p, c in zip(stated["map"], chosen, strict=True) if not c.is_file()]
            if missing or not chosen:
                fails.append(f"{FILE}: {ref}.map: no file {missing[0] if missing else 'named'}")
                continue
            around = {p.resolve(): t for p, t in everything.items()}
            if not any(c in around for c in chosen):  # a map outside the usual folders: its own folder
                around = read_sources([f for c in chosen for f in source_files(c.parent)])
            maps = {c: around.get(c) or next(iter(read_sources([c]).values())) for c in chosen}
            for path in included(chosen, around):
                fails.append(
                    f"{FILE}: {ref}.map: no source of the firmware includes {path.name}: name the file the "
                    "firmware is built from"
                )
        elif len(sharing) > 1 and ref in sharing and says_pins(everything, project):
            notes.append(
                f"the board has {len(sharing)} microcontrollers ({', '.join(sharing)}): state which files "
                f'hold the pins of {ref} in {FILE}: {{"{ref}": {{"map": ["firmware/pins.h"]}}}}'
            )
            continue
        else:
            around = maps = everything if ref in sharing else {}
        base = project
        signals, problems = read_map(maps, base, ids, spelled)
        if not signals and not problems:
            what = "names no pin" if everything else "is not there"
            kind = "is a microcontroller" if mcu.sure else "has GPIO pins as a microcontroller has"
            notes.append(
                f"{ref} ({mcu.label}) {kind} and its firmware {what}: write its pin map, "
                f"1 name to a net, in firmware/pins.h, or state why it has none in {FILE}: "
                f'{{"{ref}": {{"no_firmware": "<why>"}}}}'
            )
            continue
        read_uses(around, signals)
        if "map" in stated:  # the same name with another pin elsewhere in the firmware
            rest = {p: t for p, t in around.items() if p not in maps}
            elsewhere = {s.name: s for s in read_map(rest, base, ids, spelled)[0]}
            for s in signals:
                o = elsewhere.get(s.name)
                if o and o.pin != s.pin:
                    fails.append(
                        f"{s.name} is {s.pin} in the map ({s.where}) and {o.pin} in {o.where}: keep 1 of them"
                    )
        wrong, open_ = judge(net, mcu, signals, stated, package_of(mcu, net.parts[ref]))
        fails += wrong
        notes += problems + open_
        held += len(signals)
    if not mcus and not fails:
        return [], [], ""
    summary = f"firmware pins: {held} names, {len(fails)} fail, {len(notes)} not judged"
    return fails, notes, summary


def gate(project, out: Path, strict: bool, cli) -> dict:
    """The check as the ERC gate runs it: {red, failures, warnings, summary}, with no summary for a
    board with no microcontroller and no firmware-pins.json."""
    quiet = {"red": False, "summary": "", "failures": [], "warnings": []}
    import ratings
    import simneeds

    texts, unread = simneeds.schematic_texts(project.sch)
    own, _ = firmware_roots(project.dir)
    named = (project.dir / FILE).is_file()
    if not (named or unread or own) and not worth_reading(texts, tables()):
        return quiet
    text, err = cli.schematic_netlist(project, out)
    try:
        net = ratings.read_netlist(text) if text is not None else None
    except ValueError as exc:
        net, err = None, str(exc)
    if net is None:
        fails, notes, summary = [], [f"no netlist to read ({err.strip()[-200:]})"], "firmware pins not read"
    else:
        fails, notes, summary = check(net, text, project.dir)
    if not summary:
        return quiet
    failures = [f"firmware pins: {f}" for f in fails]
    warnings = [f"firmware pins: not judged: {n}" for n in notes]
    return {
        "red": bool(failures) or (strict and bool(warnings)),
        "failures": failures + (warnings if strict else []),
        "warnings": [] if strict else warnings,
        "summary": summary,
    }
