"""`workcenter feasible`: a spec against the limits of rules/feasibility/limits.json (tools/feasible.py).

The fixtures under tests/feasibility are specs of made-up products. Each expected number is worked out in
the test that holds it. No engine runs."""

from __future__ import annotations

import copy
import json
import re
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import feasible  # noqa: E402
from ratings import Refusal  # noqa: E402

CLI = ROOT / "tools" / "workcenter"
SPECS = ROOT / "tests" / "feasibility"
SCHEMA = json.loads((feasible.RULES / "spec.schema.json").read_text(encoding="utf-8"))
NAMES = sorted(p.parent.name for p in SPECS.glob("*/feasibility.json"))


def spec(name: str) -> dict:
    return json.loads((SPECS / name / "feasibility.json").read_text(encoding="utf-8"))


def text(data: dict) -> str:
    return "\n".join(feasible.lines(feasible.answer(data)))


def small(**keys) -> dict:
    base = {
        "product": "p",
        "sources": [{"name": "in", "kind": "dc", "volts": 12, "amps": 5}],
        "loads": [{"name": "load", "watts": 10}],
    }
    return {**base, **keys}


def failed(data: dict) -> list[str]:
    return [c["check"] for c in feasible.answer(data)["checks"] if not c["ok"] and c["hard"]]


def test_5_kw_on_usb_c_alone_prints_the_report_of_the_handoff():
    """5000 W of 240 W: 20.83 times. 5000 / 48 V = 104.2 A. A P45B gives 3.6 V x 45 A = 162 W, so 5000 W
    takes 31 cells; 31 x 15.5 Wh / 5000 W = 5.77 minutes."""
    head = text(spec("usb-only-5kw")).split("\n\n  Checks:")[0]
    assert re.sub(r" +cost:", "  cost:", head).splitlines() == [
        "INFEASIBLE",
        "  required:  5 kW continuous",
        "  available: 240 W max (USB-C PD 3.3 EPR)",
        "  short by:  ~20.8x",
        "",
        "  Ranked relaxations:",
        "  1. Add a separate DC input  cost: one more connector, one more rail (~104 A at 48 V; "
        "no connector of the table carries it on 1 contact)",
        "  2. Add a battery, USB-C trickle  cost: runtime limited to ~5.77 minutes a charge "
        "(31 cells INR-21700-P45B)",
        "  3. Scale the loads to 240 W in all  cost: changes the product",
    ]


def test_the_arm_is_short_by_its_stall_current_and_a_cap_clears_it():
    """5 motors x 20 V x 20 A = 2000 W, and 3.3 V x 0.5 A = 1.65 W, of 100 W. The cap: (100 - 1.65) W /
    (5 x 20 V) = 0.9835 A, down to 0.98 A, 4.9 % of 20 A."""
    found = feasible.answer(spec("arm-uncapped"))
    assert found["verdict"] == "INFEASIBLE"
    assert found["checks"][0]["factor"] == pytest.approx(2001.65 / 100)
    first = found["relaxations"][0]
    assert (first["id"], first["says"]) == ("cap-motors", "Cap each motor at 0.98 A")
    assert first["cost"].startswith("4.9 % of the stall current")
    assert feasible.answer(first["spec"])["verdict"] == "FEASIBLE"


def test_the_capped_arm_and_the_dock_are_feasible():
    """The arm: 5 x 20 V x 0.8 A + 1.65 W = 81.65 W of 100 W. The dock: 100 + 3 x 4.5 + 10 / 0.85 W =
    125.26 W of its charger's 140 W."""
    arm, dock = (feasible.answer(spec(n)) for n in ("arm-capped", "dock"))
    assert arm["verdict"] == dock["verdict"] == "FEASIBLE"
    power = {n: next(c for c in f["checks"] if c["check"] == "power") for n, f in (("a", arm), ("d", dock))}
    assert power["a"]["factor"] == pytest.approx(0.8165)
    assert power["d"]["factor"] == pytest.approx((100 + 13.5 + 10 / 0.85) / 140)
    assert arm["relaxations"] == dock["relaxations"] == []
    assert "USB-C: over 60 W it needs a 5 A cable" in arm["guides"]


def test_the_pack_is_short_4_ways_with_the_worst_first():
    """Energy: (30 x 0.1 + 2) W x 8 h = 40 Wh of 2 x 9.56. Power: 32 W of 7.2 V x 3 A = 21.6 W through the
    connector. Size: 2 cells of 18.6 x 65.2 mm, 35.4 cm3, of 60 x 40 x 12 mm. Cold: -30 C, the connector's
    least is -25 C."""
    found = feasible.answer(spec("pack-short"))
    short = [c for c in found["checks"] if not c["ok"]]
    assert [c["check"] for c in short] == ["energy", "power", "size", "temperature"]
    assert [c["short_by"] for c in short] == ["~2.09x", "~1.48x", "~1.23x", "5 C"]
    assert "guide pack: INR-18650-P28A takes charge from 0 to 60 C alone" in "\n".join(feasible.lines(found))


@pytest.mark.parametrize("name", NAMES)
def test_each_relaxation_clears_what_it_says_and_fails_no_new_check(name):
    data = spec(name)
    before = set(failed(data))
    found = feasible.answer(data)
    ranks = [r["id"] for r in json.loads((feasible.RULES / "relaxations.json").read_text())["relaxations"]]
    assert [r["id"] for r in found["relaxations"]] == sorted(
        (r["id"] for r in found["relaxations"]), key=ranks.index
    )
    for r in found["relaxations"]:
        after = set(failed(r["spec"]))
        assert after < before and set(r["clears"]) == before - after and set(r["leaves"]) == after, r["id"]


@pytest.mark.parametrize(
    ("change", "wanted", "says"),
    [
        # 12 V x 5 A held to 2 A by a JST PH: 24 W of 40 W, and an XH gives 36 W, so the VH's 10 A is next
        (
            {
                "sources": [{"name": "in", "kind": "dc", "volts": 12, "amps": 5, "connector": "jst-ph"}],
                "loads": [{"name": "load", "watts": 40}],
            },
            "larger-connector",
            "Use JST VH for in",
        ),
        # 120 W of 100 W: the EPR level gives 240 W
        (
            {
                "sources": [{"name": "in", "port": "usb-pd-spr"}],
                "loads": [{"name": "load", "watts": 120}],
            },
            "higher-usb-level",
            "Ask the USB source for USB-C PD 3.3 EPR, 240 W",
        ),
        (
            {"interfaces": [{"name": "disk", "interface": "usb-2.0", "mbps": 6000}]},
            "faster-interface",
            "Use USB 3.2 Gen 2x1 for disk",
        ),
        # 10 W for 4 h is 40 Wh: 3 cells of 15.5 Wh
        (
            {
                "sources": [
                    {"name": "in", "kind": "battery", "cell": "inr-21700-p45b", "series": 1, "parallel": 1}
                ],
                "runtime_h": 4,
            },
            "more-cells",
            "Put 3 cells in parallel",
        ),
    ],
)
def test_the_relaxation_a_shortfall_asks_for(change, wanted, says):
    offered = {r["id"]: r["says"] for r in feasible.answer(small(**change))["relaxations"]}
    assert offered.get(wanted) == says, offered


def test_a_cap_never_raises_the_cap_a_motor_has():
    """60 W over 2 motors of 12 V is 2.5 A each: the arm takes it, and the hand keeps its 1 A."""
    motors = [
        {"name": "hand", "motor": {"volts": 12, "stall_amps": 9, "limit_amps": 1}},
        {"name": "arm", "motor": {"volts": 12, "stall_amps": 9}},
    ]
    (cap, *_) = feasible.answer(small(loads=motors))["relaxations"]
    assert [x["motor"]["limit_amps"] for x in cap["spec"]["loads"]] == [1, 2.5]


def test_a_shortfall_that_bends_never_stands_before_one_that_does_not():
    """The energy is short 2.09 times and bends; the power is short 1.48 times: `next` names the power."""
    data = {**spec("pack-short"), "soft": {"energy": "8 h would be nice"}}
    assert [c["check"] for c in feasible.answer(data)["checks"]][:2] == ["power", "size"]


def test_a_battery_that_must_carry_the_product_alone_is_judged_alone():
    """200 W of a 240 W USB level holds plugged in; 1 cell gives 162 W off it."""
    data = small(
        sources=[
            {"name": "usb", "port": "usb-pd-epr"},
            {"name": "pack", "kind": "battery", "cell": "inr-21700-p45b", "series": 1, "parallel": 1},
        ],
        loads=[{"name": "load", "watts": 200, "duty": 0.05}],
        runtime_h=1,
    )
    assert failed(data) == ["battery-power"]


def test_a_voltage_over_the_connectors_rating_fails():
    source = {"name": "in", "kind": "dc", "volts": 90, "volts_max": 120, "amps": 1, "connector": "jst-ph"}
    assert failed(small(sources=[source])) == ["voltage"]


def test_a_wish_bends_a_soft_check_and_never_a_limit_of_physics():
    data = spec("pack-short")
    data["soft"] = {"energy": "8 h would be nice", "size": "as small as it goes"}
    assert failed(data) == ["power", "temperature"]
    assert "  bends energy: 40 Wh" in text(data)
    data["soft"] = {"power": "please"}
    with pytest.raises(Refusal, match="no wish bends it"):
        feasible.answer(data)


def test_guidance_turns_no_verdict():
    """A maker's note on a topology and a first-order figure for still air are guidance. 10 W/m2K x 2
    faces x 0.02 m x 0.02 m x (85 - 25) K = 0.48 W."""
    found = feasible.answer(
        small(
            converters=[{"name": "step-up", "topology": "boost", "watts": 400}],
            size={"w_mm": 20, "h_mm": 20, "heat_w": 5, "board_celsius": 85},
            environment={"celsius": [0, 25]},
        )
    )
    assert found["verdict"] == "FEASIBLE"
    assert any("400 W from a boost" in g and "150 W" in g for g in found["guides"])
    assert any("about 0.48 W" in g for g in found["guides"])


def test_exactly_the_limit_is_feasible_and_1_percent_over_is_not():
    """3 x (24 V x 0.1 A) of 24 V x 0.3 A: in binary the 2 products differ in the 16th digit."""
    source = [{"name": "in", "kind": "dc", "volts": 24, "amps": 0.3}]
    load = {"name": "load", "volts": 24, "amps": 0.1, "count": 3}
    assert failed(small(sources=source, loads=[load])) == []
    assert failed(small(sources=source, loads=[{**load, "amps": 0.101}])) == ["power"]


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"loads": [{"name": "m", "motor": {"volts": 20}}]}, "state stall_amps"),
        ({"sources": [{"name": "u", "port": "usb-pd-spr", "limit_w": 140}]}, "over the 100 W"),
        ({"sources": [{"name": "u", "port": "usb-9"}]}, "it holds usb-2.0, usb-3.2"),
        ({"sources": []}, "a list with 1 entry"),
        ({"sources": [{"name": "u", "watts": 5}]}, 'kind "dc"'),
        ({"loads": [{"name": "x", "watts": 0}]}, "not above 0"),
        ({"loads": [{"name": "x", "watts": 1, "duty": 1.5}]}, "over 1"),
        ({"loads": [{"name": "x", "watts": 1}, {"name": "x", "watts": 2}]}, "stands 2 times"),
        ({"runtime_h": 2}, "no source is a battery"),
        ({"size": {"w_mm": 1, "h_mm": 1, "heat_w": 1}}, "stated together"),
        ({"volts": 5}, "no key here"),
    ],
)
def test_a_spec_that_cannot_be_judged_is_refused(change, message):
    with pytest.raises(Refusal, match=re.escape(message)):
        feasible.answer(small(**change))


def test_a_connector_and_a_cell_of_the_specs_own_name_their_sheet():
    own = {
        "label": "XT",
        "amps": 60,
        "volts": 500,
        "celsius": [-20, 120],
        "sheet": "the maker's sheet, page 1",
    }
    source = {"name": "in", "kind": "dc", "volts": 24, "amps": 40, "connector": own}
    assert "the maker's sheet, page 1" not in text(small(sources=[source]))  # it holds nothing back
    source["amps"] = 80
    assert "the maker's sheet, page 1: as the spec states it" in text(small(sources=[source]))
    with pytest.raises(Refusal, match="`sheet` is missing"):
        del own["sheet"]
        feasible.answer(small(sources=[source]))


def test_the_command_gives_the_same_bytes_and_its_exit_codes():
    """0 FEASIBLE, 1 INFEASIBLE, 2 not judged; 2 runs of 1 spec print the same bytes."""

    def run(*args: str) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, str(CLI), "feasible", *args], capture_output=True)

    first, again = run(str(SPECS / "pack-short")), run(str(SPECS / "pack-short" / "feasibility.json"))
    assert first.returncode == again.returncode == 1
    assert first.stdout == again.stdout and first.stdout
    held = run(str(SPECS / "dock"), "--json")
    assert held.returncode == 0 and json.loads(held.stdout)["verdict"] == "FEASIBLE"
    assert run(str(SPECS)).returncode == 2


def test_an_answer_takes_milliseconds():
    """The best of 5 runs, read and judged and written: 0.5 s is 10 times and more what a run took."""
    best = 9.0
    for _ in range(5):
        start = time.perf_counter()
        feasible.lines(feasible.answer(spec("pack-short")))
        best = min(best, time.perf_counter() - start)
    assert best < 0.5


def test_next_stops_a_folder_whose_spec_no_design_can_meet(tmp_path):
    path = tmp_path / feasible.SPEC_FILE
    assert feasible.next_step(str(tmp_path)) is None
    path.write_text(json.dumps(spec("arm-uncapped")), encoding="utf-8")
    step = feasible.next_step(str(tmp_path))
    assert "relaxation" in step[0] and step[1].startswith("workcenter feasible ") and "~20x" in step[2]
    path.write_text("{", encoding="utf-8")
    assert "not JSON" in feasible.next_step(str(tmp_path))[2]
    path.write_text(json.dumps(spec("arm-capped")), encoding="utf-8")
    assert feasible.next_step(str(tmp_path)) is None


# ---------------------------------------------------------------- the tables


def test_every_limit_names_a_document_of_the_index_and_a_page():
    index = {d["id"] for d in json.loads(feasible.INDEX.read_text(encoding="utf-8"))["documents"]}
    for name, rows in feasible.tables().items():
        for key, row in rows.items() if isinstance(rows, dict) else ():
            for source in (row, row.get("needs", row)):
                assert source["document"] in index, f"{name}: {key}"
                assert re.search(r"\bpage \d", source["where"]), f"{name}: {key}"


def test_the_usb_rows_hold_their_own_arithmetic():
    for key, row in feasible.tables()["ports"].items():
        assert row["watts"] == pytest.approx(row["volts"] * row["amps"]), key


def fits(value: object, schema: dict) -> bool:
    """The part of JSON Schema that spec.schema.json uses."""
    if "$ref" in schema:
        return fits(value, SCHEMA["$defs"][schema["$ref"].rsplit("/", 1)[1]])
    if "oneOf" in schema:
        return sum(fits(value, s) for s in schema["oneOf"]) == 1
    if "enum" in schema or "const" in schema:
        return value in schema.get("enum", [schema.get("const")])
    kind = schema["type"]
    if kind == "object":
        known = schema.get("properties", {})
        extra = schema.get("additionalProperties")
        return (
            isinstance(value, dict)
            and all(k in value for k in schema.get("required", ()))
            and all(k in known or (extra and fits(value[k], extra)) for k in value)
            and all(fits(value[k], s) for k, s in known.items() if k in value)
            and ("anyOf" not in schema or any(set(s["required"]) <= set(value) for s in schema["anyOf"]))
        )
    if kind == "array":
        return isinstance(value, list) and all(fits(v, schema["items"]) for v in value)
    if kind == "string":
        return isinstance(value, str) and bool(value)
    return isinstance(value, int if kind == "integer" else (int, float)) and value <= schema.get(
        "maximum", value
    )


@pytest.mark.parametrize("name", NAMES)
def test_the_schema_takes_the_fixtures_and_each_relaxed_spec(name):
    data = spec(name)
    assert fits(data, SCHEMA)
    for r in feasible.answer(data)["relaxations"]:
        assert fits(r["spec"], SCHEMA), r["id"]
    wrong = copy.deepcopy(data)
    wrong["loads"][0]["color"] = "red"
    assert not fits(wrong, SCHEMA)


def test_the_schema_and_the_reader_ask_the_same_keys():
    props = SCHEMA["properties"]
    assert set(props) == {*feasible.TOP, *feasible.TOP_MAY} and SCHEMA["required"] == list(feasible.TOP)
    for shapes, shown, may in (
        (feasible.SOURCE_KEYS, props["sources"], ()),
        (feasible.LOAD_KEYS, props["loads"], feasible.LOAD_MAY),
    ):
        asked = [set(must) | set(extra) | set(may) for must, extra in shapes.values()]
        assert [set(s["properties"]) - {"kind"} for s in shown["items"]["oneOf"]] == asked
    tables = feasible.tables()
    assert props["sources"]["items"]["oneOf"][0]["properties"]["port"]["enum"] == list(tables["ports"])
    assert props["interfaces"]["items"]["properties"]["interface"]["enum"] == list(tables["interfaces"])
    assert props["converters"]["items"]["properties"]["topology"]["enum"] == list(tables["topologies"])
    assert SCHEMA["$defs"]["connector"]["required"] == list(feasible.CONNECTOR_KEYS)
    assert SCHEMA["$defs"]["cell"]["required"] == list(feasible.CELL_KEYS)
