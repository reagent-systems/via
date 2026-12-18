"""blockcalc — the sums a block makes, as plain functions: a value in, a standard value out.

Each function works 1 value out by 1 formula, takes the nearest value a maker sells (an E series of
IEC 60063, or a list the caller gives), and returns a `Calc`:

    value    the standard value chosen (2 values for a divider)
    error    how far the result with that value lies from the target, as a share of the target; under 0
             is under the target. A check (ldo, fuse, pullup) gives the share of its limit left over.
    source   where the formula stands: the document, its equation and its page
    sum      the calculation written out, with the numbers that went in
    more     what else the formula gives: a span at the tolerance, a power, a table of ADC codes

    blockcalc.divider(4.2, 1.2)              # 4.2 V to a 1.2 V ADC input
    blockcalc.shunt(2.0, 3.3, gain=200)      # 2 A on a 3.3 V ADC behind an INA180A4
    blockcalc.ntc(10e3, 3435, 3.3, 12)       # a 10 kohm NTC on a 12 bit ADC
    blockcalc.text(24.9e3)                   # "24.9k", the Value a part takes

The blocks of tools/blocks_battery.py, tools/blocks_power.py and tools/blocks_debug.py make their sums
with these functions; a design file may call them for a part no block covers.

Standard library only.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

CITES = {
    "ti-slva689a": "equations 1 and 6 and table 2-1, page 3",
    "ti-slva079": "equation 1, page 2; equations 10 and 11, page 11",
    "ti-slva477c": "equation 2, page 3; equation 12, page 5",
    "ti-sbos741h": "section 9.1.2, equations 1, 2 and 3, page 22",
    "vishay-28747": "page 1: the permissible continuous current; page 4: the pre-arcing I2t of each rating",
    "vishay-28372": "page 1: the values of E3 to E192",
    "vishay-29056": "page 1: R25 and B25/85 of each part",
}
E_SOURCE = "Vishay E-Series Values, document 28372, page 1"
E24 = (1.0, 1.1, 1.2, 1.3, 1.5, 1.6, 1.8, 2.0, 2.2, 2.4, 2.7, 3.0, 3.3, 3.6, 3.9, 4.3, 4.7, 5.1, 5.6, 6.2,
       6.8, 7.5, 8.2, 9.1)  # fmt: skip
KELVIN = 273.15


class Unfit(ValueError):
    """A sum no standard value answers: 1 line with the value, the limit and the source."""


@dataclass(frozen=True)
class Calc:
    value: float | tuple[float, float]
    error: float
    source: str
    sum: str
    more: dict = field(default_factory=dict)


def _g(x: float) -> str:
    return f"{x:.4g}"


def text(x: float) -> str:
    """A value as a schematic writes it: 10000 is 10k, 4.7e-06 is 4.7u, 0.005 is 5m."""
    for scale, suffix in (
        (1e6, "M"),
        (1e3, "k"),
        (1, ""),
        (1e-3, "m"),
        (1e-6, "u"),
        (1e-9, "n"),
        (1e-12, "p"),
    ):
        if x >= scale * (1 - 1e-9):
            return f"{x / scale:.4g}{suffix}"
    raise Unfit(f"text({x!r}): a value of 1 p or more is asked")


def series(name: str) -> tuple[float, ...]:
    """The values of 1 decade of an E series, 1.0 to under 10. E6 and E12 are every fourth and second
    value of E24; E48, E96 and E192 are 10^(i/n) at 3 digits, and E192 holds 9.20 where that gives 9.19."""
    steps = {"E6": 4, "E12": 2, "E24": 1}
    if name in steps:
        return E24[:: steps[name]]
    if name in ("E48", "E96", "E192"):
        n = int(name[1:])
        values = [round(10 ** (i / n), 2) for i in range(n)]
        return tuple(9.2 if v == 9.19 else v for v in values)  # noqa: PLR2004
    raise Unfit(f"series {name!r}: one of E6, E12, E24, E48, E96, E192 [{E_SOURCE}]")


def standard(x: float, name: str = "E96", side: str = "nearest") -> float:
    """The value of the series nearest `x`, or the nearest at or under it (`down`) or at or over it (`up`)."""
    if not (isinstance(x, (int, float)) and math.isfinite(x) and x > 0):
        raise Unfit(f"standard({x!r}): a finite value over 0 is asked")
    if side not in ("nearest", "down", "up"):
        raise Unfit(f"standard(side={side!r}): nearest, down or up")
    decade = math.floor(math.log10(x))
    near = [round(v * 10.0 ** (decade + k), 12 - decade) for k in (-1, 0, 1) for v in series(name)]
    eps = 1e-9 * x
    if side == "down":
        return max(v for v in near if v <= x + eps)
    if side == "up":
        return min(v for v in near if v >= x - eps)
    return min(near, key=lambda v: (abs(v - x), v))


def divider(  # noqa: PLR0913
    vin: float, vout: float, name: str = "E96", tolerance: float = 0.01, total: float = 100e3, load: float = 0
) -> Calc:
    """2 resistors that bring `vin` down to `vout`: VOUT = VIN x R2 / (R1 + R2). R2 is tried at every value
    of the series from `total` / 10 to `total`, R1 is the series' nearest to R2 x (VIN / VOUT - 1), and the
    pair with the least error is taken (of 2 equal, the one whose sum is nearer `total`). `load` is a
    resistance from the output to ground, 0 for none. `more` holds the output and its span when both
    resistors stand at the ends of their tolerance."""
    if not 0 < vout < vin:
        raise Unfit(f"divider: VOUT of {_g(vout)} V is not between 0 V and VIN, {_g(vin)} V")
    ratio = vin / vout - 1
    best = None
    low = standard(total / 10, name, "up")
    r2 = low
    while r2 <= total * (1 + 1e-9):
        below = r2 * load / (r2 + load) if load else r2
        r1 = standard(below * ratio, name)
        out = vin * below / (r1 + below)
        key = (round(abs(out - vout) / vout, 9), abs(r1 + r2 - total))
        if best is None or key < best[0]:
            best = (key, r1, r2, out, below)
        r2 = standard(r2 * 1.0001, name, "up")
    _, r1, r2, out, below = best

    def at(top: float, bottom: float) -> float:
        b = bottom * load / (bottom + load) if load else bottom
        return vin * b / (top + b)

    span = (at(r1 * (1 + tolerance), r2 * (1 - tolerance)), at(r1 * (1 - tolerance), r2 * (1 + tolerance)))
    loaded = f" (R2 with the load of {_g(load)} ohm is {_g(below)} ohm)" if load else ""
    return Calc(
        (r1, r2),
        (out - vout) / vout,
        f"the voltage divider, VOUT = VIN x R2 / (R1 + R2); the values of {name}: {E_SOURCE}",
        f"R1 = R2 x (VIN / VOUT - 1) = {_g(r2)} x ({_g(vin)} / {_g(vout)} - 1) = {_g(below * ratio)} ohm, "
        f"{name}'s nearest is {_g(r1)} ohm{loaded}; VOUT = {_g(vin)} x {_g(below)} / ({_g(r1)} + "
        f"{_g(below)}) = "
        f"{_g(out)} V, {_g(span[0])} V to {_g(span[1])} V at {tolerance * 100:g} %",
        {"vout": out, "span": span, "tolerance_error": max(abs(s - out) for s in span) / out},
    )


SHUNT_SOURCE = "TI SBOS741H, section 9.1.2, equations 1, 2 and 3, page 22"


def shunt(  # noqa: PLR0913
    amps_max: float,
    volts_full_scale: float,
    gain: float = 1.0,
    name: str = "E24",
    watts_max: float | None = None,
    amps_min: float | None = None,
    volts_low: float = 0.0,
) -> Calc:
    """The sense resistor of a current range on an ADC whose full scale is `volts_full_scale`, behind an
    amplifier of `gain` (1 for none): the greatest value of the series with IMAX x R x GAIN at or under
    the full scale (equation 2). `watts_max` is the resistor's rating (equation 1) and `amps_min` the
    least current, whose output must stay over `volts_low` (equation 3). `more` holds the power at
    IMAX and the output at each end."""
    if not (amps_max > 0 and volts_full_scale > 0 and gain > 0):
        raise Unfit("shunt: IMAX, the full scale and the gain are each over 0")
    ideal = volts_full_scale / (amps_max * gain)
    r = standard(ideal, name, "down")
    watts = amps_max**2 * r
    out = amps_max * r * gain
    line = (
        f"R = VFS / (IMAX x GAIN) = {_g(volts_full_scale)} V / ({_g(amps_max)} A x {_g(gain)}) = {_g(ideal)} "
        f"ohm, {name}'s next under is {_g(r)} ohm; VOUT = {_g(amps_max)} A x {_g(r)} ohm x {_g(gain)} = "
        f"{_g(out)} V; P = {_g(amps_max)}^2 x {_g(r)} = {_g(watts)} W"
    )
    if watts_max is not None and watts > watts_max:
        raise Unfit(f"shunt: {line}, over the resistor's {_g(watts_max)} W [{SHUNT_SOURCE}]")
    more = {"watts": watts, "volts_max": out}
    if amps_min is not None:
        least = amps_min * r * gain
        more["volts_min"] = least
        if least <= volts_low:
            raise Unfit(
                f"shunt: {line}; at IMIN, {_g(amps_min)} A, VOUT = {_g(least)} V, not over {_g(volts_low)} V "
                f"[{SHUNT_SOURCE}]"
            )
    return Calc(r, (out - volts_full_scale) / volts_full_scale, SHUNT_SOURCE, line, more)


def ldo(  # noqa: PLR0913
    vin: tuple[float, float],
    vout: float,
    amps: float,
    dropout: tuple[float, float],
    theta_ja: float,
    ambient: float,
    junction_max: float,
    ground_amps: float = 0.0,
) -> Calc:
    """A linear regulator's dropout and junction from its datasheet's figures: `dropout` is (the greatest
    VDO, the current it is stated at), `theta_ja` in C/W. The dropout at the load is IOUT x VDO / I(VDO)
    (TI SLVA079 equation 1), the dissipation (VIN - VOUT) x IOUT + VIN x IGND at the greatest input
    (equation 11), the junction TA + thetaJA x PD (equation 10). `value` is the junction in C and `error`
    the share of the span from the ambient to `junction_max` left over; `more` holds the dropout, the
    least input that regulates and the dissipation."""
    low, high = vin
    vdo = amps * dropout[0] / dropout[1]
    head = vout + vdo
    source = "TI SLVA079, equation 1, page 2; equations 10 and 11, page 11"
    if low <= head:
        raise Unfit(
            f"ldo: VDO = {_g(amps)} A x {_g(dropout[0])} V / {_g(dropout[1])} A = {_g(vdo)} V; VOUT + VDO = "
            f"{_g(head)} V, not under the least input, {_g(low)} V [{source}]"
        )
    watts = (high - vout) * amps + high * ground_amps
    junction = ambient + theta_ja * watts
    line = (
        f"VDO = {_g(amps)} A x {_g(dropout[0])} V / {_g(dropout[1])} A = {_g(vdo)} V; PD = ({_g(high)} V - "
        f"{_g(vout)} V) x {_g(amps)} A + {_g(high)} V x {_g(ground_amps)} A = {_g(watts)} W; TJ = "
        f"{_g(ambient)} C + {_g(theta_ja)} C/W x {_g(watts)} W = {_g(junction)} C"
    )
    if junction > junction_max:
        raise Unfit(f"ldo: {line}, over {_g(junction_max)} C [{source}]")
    left = (junction_max - junction) / (junction_max - ambient)
    return Calc(junction, left, source, line, {"dropout": vdo, "vin_min": head, "watts": watts})


def capacitor(farads: float, name: str = "E6", tolerance: float = 0.1, kept: float = 1.0) -> Calc:
    """The least value of the series that still gives `farads` at the low end of its tolerance and at the
    share of its value it keeps under its voltage (`kept`, from the capacitor's curve): a regulator's
    datasheet asks an effective capacitance, and this is the part to buy for it."""
    if not (farads > 0 and 0 <= tolerance < 1 and 0 < kept <= 1.5):  # noqa: PLR2004
        raise Unfit("capacitor: farads over 0, a tolerance from 0 to under 1, a kept share over 0")
    ideal = farads / ((1 - tolerance) * kept)
    c = standard(ideal, name, "up")
    gives = c * (1 - tolerance) * kept
    return Calc(
        c,
        (gives - farads) / farads,
        f"the effective capacitance, C x (1 - tolerance) x the share kept; the values of {name}: {E_SOURCE}",
        f"C = {_g(farads)} F / ((1 - {tolerance:g}) x {kept:g}) = {_g(ideal)} F, {name}'s next over is "
        f"{_g(c)} F, which gives {_g(gives)} F",
        {"effective": gives},
    )


def buck_output(  # noqa: PLR0913
    vin: float, vout: float, hertz: float, henries: float, ripple_volts: float, name: str = "E6"
) -> Calc:
    """A buck regulator's least output capacitance for an output ripple: the inductor's ripple current
    dIL = (VIN - VOUT) x D / (fS x L) with D = VOUT / VIN (TI SLVA477C equation 2), then COUT(min) =
    dIL / (8 x fS x dVOUT) (equation 12). `value` is the series' next value over it; `more` holds dIL."""
    if not 0 < vout < vin:
        raise Unfit(f"buck_output: VOUT of {_g(vout)} V is not between 0 V and VIN, {_g(vin)} V")
    duty = vout / vin
    ripple = (vin - vout) * duty / (hertz * henries)
    least = ripple / (8 * hertz * ripple_volts)
    c = standard(least, name, "up")
    return Calc(
        c,
        (c - least) / least,
        "TI SLVA477C, equation 2, page 3; equation 12, page 5",
        f"dIL = ({_g(vin)} V - {_g(vout)} V) x {_g(duty)} / ({_g(hertz)} Hz x {_g(henries)} H) = "
        f"{_g(ripple)} "
        f"A; COUT(min) = {_g(ripple)} A / (8 x {_g(hertz)} Hz x {_g(ripple_volts)} V) = {_g(least)} F, "
        f"{name}'s "
        f"next over is {_g(c)} F",
        {"ripple_amps": ripple, "farads_min": least},
    )


# Vishay MFU 0603, document 28747, page 4: each rated current and its pre-arcing I2t in A2s.
MFU0603 = (
    (0.5, 0.0009), (0.63, 0.0014), (0.75, 0.0020), (0.8, 0.0023), (1.0, 0.0028), (1.25, 0.0039),
    (1.5, 0.0059), (1.6, 0.0065), (1.75, 0.0077), (2.0, 0.0101), (2.5, 0.0157), (3.0, 0.0227),
    (3.15, 0.0250), (3.5, 0.0308), (4.0, 0.0403), (5.0, 0.2275),
)  # fmt: skip
FUSE_SOURCE = "Vishay MFU, document 28747, page 1: the permissible continuous current is 0.7 x IR; page 4"


def inrush_i2t(farads: float, volts: float, ohms: float) -> float:
    """The I2t of a capacitor charged to `volts` through `ohms`: the resistance turns 1/2 C V^2 into
    heat, so the integral of i^2 dt is C x V^2 / (2 x R)."""
    return farads * volts**2 / (2 * ohms)


# The share of a fuse's pre-arcing I2t an inrush may take. An inrush comes at every plug-in, and each
# pulse near the melting I2t ages the element; Vishay 28747 prints the I2t at 10 x IR alone (page 4) and
# no share for repeated pulses. 0.3 is the design's own margin, not a maker's number: a design with a
# fuse maker's pulse table states its share with `pulse=` and names that table.
PULSE_SHARE = 0.3
PULSE_SOURCE = (
    "the inrush held to 30 % of the pre-arcing I2t, the block's own margin for a pulse at every plug-in: "
    "Vishay 28747 prints no share for repeated pulses"
)


def fuse(  # noqa: PLR0913
    amps: float,
    i2t: float = 0.0,
    ratings: tuple[tuple[float, float], ...] = MFU0603,
    share: float = 0.7,
    pulse: float = PULSE_SHARE,
) -> Calc:
    """The least rated current that carries `amps` for good and lets the inrush pass: IR x `share` at
    or over the load (0.7 for Vishay's MFU), and the inrush's `i2t` at or under `pulse` of the fuse's
    pre-arcing I2t (PULSE_SHARE). `ratings` is the maker's list of (rated current, pre-arcing I2t).
    `error` is the share of the permissible current left over; `more` holds the fuse's I2t and the share
    of it the inrush takes."""
    need = amps / share
    for rated, melt in sorted(ratings):
        if rated * share >= amps * (1 - 1e-9) and i2t <= pulse * melt * (1 + 1e-9):
            took = f", {i2t / melt * 100:.3g} % of it, at or under {pulse * 100:g} %" if i2t else ""
            return Calc(
                rated,
                (rated * share - amps) / (rated * share),
                FUSE_SOURCE + ("; " + PULSE_SOURCE if i2t and pulse == PULSE_SHARE else ""),
                f"IR >= {_g(amps)} A / {share:g} = {_g(need)} A; {_g(rated)} A is the least rating whose "
                f"pre-arcing I2t, {_g(melt)} A2s, takes the inrush's {_g(i2t)} A2s{took}",
                {"i2t": melt, "i2t_share": i2t / melt},
            )
    raise Unfit(
        f"fuse: no rating carries {_g(amps)} A (IR >= {_g(need)} A) with the inrush's {_g(i2t)} A2s at or "
        f"under {pulse * 100:g} % of its pre-arcing I2t; "
        f"the greatest is {_g(max(r for r, _ in ratings))} A [{FUSE_SOURCE}"
        f"{'; ' + PULSE_SOURCE if pulse == PULSE_SHARE else ''}]"
    )


NTC_SOURCE = (
    "R(T) = R25 x exp(B x (1 / T - 1 / 298.15 K)), the definition of the B25/85 a datasheet states (exact at "
    "25 C and 85 C); R25 and B25/85: Vishay NTCS0603E3, document 29056, page 1"
)


def ntc_ohms(r25: float, beta: float, celsius: float) -> float:
    return r25 * math.exp(beta * (1 / (celsius + KELVIN) - 1 / (25 + KELVIN)))


def ntc(  # noqa: PLR0913
    r25: float,
    beta: float,
    vref: float,
    bits: int,
    celsius: tuple[float, ...] = (-20, 0, 25, 45, 60),
    name: str = "E96",
    fixed: float | None = None,
) -> Calc:
    """The fixed resistor of an NTC divider and its ADC codes: the NTC from the ADC input to ground, the
    fixed resistor from the input up to `vref`, the ADC's reference. The fixed resistor is the series'
    nearest to the NTC's resistance at the middle of `celsius`, where the divider then stands at half
    the reference and its slope is steepest; `fixed` names another. `more["table"]` holds (C, the NTC's
    ohms, the input's volts, the code) for each temperature; `error` is the chosen value against the
    NTC's resistance at the middle."""
    if not (r25 > 0 and beta > 0 and vref > 0 and bits > 0 and celsius):
        raise Unfit("ntc: R25, B, the reference and the bits are each over 0, and 1 temperature at least")
    middle = (min(celsius) + max(celsius)) / 2
    ideal = ntc_ohms(r25, beta, middle)
    r = standard(ideal, name) if fixed is None else fixed
    full = 2**bits - 1
    table = []
    for c in celsius:
        ohms = ntc_ohms(r25, beta, c)
        volts = vref * ohms / (r + ohms)
        table.append((c, ohms, volts, round(volts / vref * full)))
    return Calc(
        r,
        (r - ideal) / ideal,
        NTC_SOURCE,
        f"R({_g(middle)} C) = {_g(r25)} x exp({_g(beta)} x (1 / {_g(middle + KELVIN)} - 1 / 298.15)) = "
        f"{_g(ideal)} ohm; the fixed resistor is {_g(r)} ohm; code = {full} x R(T) / ({_g(r)} + R(T)): "
        + ", ".join(f"{_g(c)} C {code}" for c, _, _, code in table),
        {"table": table, "middle": middle},
    )


def rc(hertz: float, ohms: float | None = None, farads: float | None = None, name: str = "E24") -> Calc:
    """The other part of a first-order RC low-pass with its corner at `hertz`: fc = 1 / (2 pi R C). Give
    the resistor to get the series' nearest capacitor, or the capacitor to get the resistor. `more` holds
    the corner the 2 parts make and the time constant."""
    if (ohms is None) == (farads is None):
        raise Unfit("rc: give the resistor or the capacitor, 1 of the 2")
    given = ohms if farads is None else farads
    ideal = 1 / (2 * math.pi * hertz * given)
    value = standard(ideal, name)
    corner = 1 / (2 * math.pi * given * value)
    unit, other = ("F", "ohm") if farads is None else ("ohm", "F")
    return Calc(
        value,
        (corner - hertz) / hertz,
        f"the corner of a first-order RC low-pass, fc = 1 / (2 pi R C); the values of {name}: {E_SOURCE}",
        f"1 / (2 pi x {_g(hertz)} Hz x {_g(given)} {other}) = {_g(ideal)} {unit}, {name}'s nearest is "
        f"{_g(value)} {unit}; fc = {_g(corner)} Hz",
        {"hertz": corner, "seconds": given * value},
    )


PULLUP_SOURCE = "TI SLVA689A, equations 1 and 6 and table 2-1, page 3"
RISE_FACTOR = 0.8473  # SLVA689A equation 6: the rise from 0.3 to 0.7 of the supply takes 0.8473 x R x C


def pullup(  # noqa: PLR0913
    volts: float,
    farads: float,
    rise: float = 300e-9,
    vol: float = 0.4,
    sink: float = 3e-3,
    name: str = "E24",
    tolerance: float = 0.01,
) -> Calc:
    """An open-drain bus's pull-up from its capacitance and its rise time: RP(min) = (VCC - VOL) / IOL
    (equation 1) and RP(max) = tr / (0.8473 x Cb) (equation 6); the defaults are fast mode's 300 ns, 0.4 V
    and 3 mA (table 2-1). The greatest value of the series that holds both at its tolerance is taken: it
    draws the least current. `error` is the share of the rise time left over."""
    least = (volts - vol) / sink
    most = rise / (RISE_FACTOR * farads)
    line = (
        f"RP(min) = ({_g(volts)} V - {_g(vol)} V) / {_g(sink)} A = {_g(least)} ohm; RP(max) = {_g(rise)} s / "
        f"({RISE_FACTOR} x {_g(farads)} F) = {_g(most)} ohm"
    )
    r = standard(most / (1 + tolerance), name, "down")
    if r * (1 - tolerance) < least:
        raise Unfit(
            f"pullup: {line}: no value of {name} lies between them at {tolerance * 100:g} % [{PULLUP_SOURCE}]"
        )
    took = RISE_FACTOR * r * (1 + tolerance) * farads
    return Calc(
        r,
        (rise - took) / rise,
        PULLUP_SOURCE,
        f"{line}; {name}'s greatest between them at {tolerance * 100:g} % is {_g(r)} ohm, which rises in "
        f"{_g(took)} s at the most",
        {"min": least, "max": most, "rise": took},
    )
