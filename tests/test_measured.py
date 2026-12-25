"""`workcenter measured`: a built board's bench readings against what its decks predicted
(tools/measured.py).

Every reading here is TEST DATA: no board was built. tests/samples/measured/measurements.csv is made up
against tests/boards/pass-first-design, whose deck predicts vout from 2.460502 to 2.541747 V inside a
bound of 2.45 to 2.55 V, and f3 from 280.2102 to 365.4749 Hz inside 250 to 400 Hz (the SIM gate's
corners, as tests/test_measureplan.py holds them). The command's tests hand it those numbers in place
of the gate; 1 test runs the gate itself.
"""

from __future__ import annotations

import csv
import hashlib
import importlib.machinery
import importlib.util
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import engine

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "tools" / "workcenter"
FIXTURE = ROOT / "tests" / "boards" / "pass-first-design"
SAMPLE = ROOT / "tests" / "samples" / "measured" / "measurements.csv"
sys.path.insert(0, str(ROOT / "tools"))
import enginelock  # noqa: E402
import measured  # noqa: E402

needs_engines = engine(
    pytest.mark.skipif(
        shutil.which("kicad-cli") is None or shutil.which("ngspice") is None,
        reason="kicad-cli or ngspice absent",
    )
)
NETS = {
    "VCC": ["J1 pad 1", "R1 pad 1"],
    "/OUT": ["J1 pad 2", "R1 pad 2", "TP1 pad 1"],
    "/SENSE": ["TP2 pad 1", "R3 pad 1"],
    "GND": ["J1 pad 3", "C1 pad 2"],
}
ENVELOPE = {
    "vout": {"min": 2.460502, "min_at": "w1", "max": 2.541747, "max_at": "w2", "missing": []},
    "f3": {"min": 280.2102, "min_at": "w3", "max": 365.4749, "max_at": "w4", "missing": []},
}
BOUND = {"min": 2.45, "max": 2.55}


def load_cli():
    loader = importlib.machinery.SourceFileLoader("workcenter_measured", str(CLI))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    sys.modules[loader.name] = module
    loader.exec_module(module)
    return module


# -- 1 reading ------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("value", "verdict", "off"),
    [
        (2.5, "inside-envelope", 0),
        (2.460502, "inside-envelope", 0),
        (2.455, "model-off", -0.005502),
        (2.549, "model-off", 0.007253),
        (2.45, "model-off", -0.010502),
        (2.44, "outside-bound", -0.01),
        (2.61, "outside-bound", 0.06),
    ],
)
def test_a_reading_is_inside_the_envelope_or_the_model_is_off_or_the_board_fails(value, verdict, off):
    got = measured.judge(value, BOUND, ENVELOPE["vout"])
    assert (got[0], got[1]) == (verdict, pytest.approx(off))


def test_a_reading_with_no_envelope_is_never_called_inside_it():
    """A deck that ran no corner predicts 1 number, and no reading equals it."""
    assert measured.judge(2.5, BOUND, None)[0] == "no-envelope"
    assert measured.judge(2.61, BOUND, None)[0] == "outside-bound"


def test_a_bound_held_as_written_only_fails_no_board():
    """`"at": "nominal"` says the bound does not hold over the parts' tolerance, so a real part may be
    outside it."""
    got = measured.judge(2.61, {**BOUND, "at": "nominal", "source": "fitted at 25 C"}, ENVELOPE["vout"])
    assert got[0] == "not-judged" and "as written only" in got[2]


def test_a_measure_with_no_bound_is_held_to_its_envelope():
    assert measured.judge(2.5, {}, ENVELOPE["vout"])[0] == "inside-envelope"
    assert measured.judge(9.0, {}, ENVELOPE["vout"])[0] == "model-off"


def test_units_are_read_with_their_prefix_and_no_other():
    assert measured.unit("mV") == ("V", 1e-3)
    assert measured.unit("kHz") == ("Hz", 1e3)
    assert measured.unit("\u00b5s") == measured.unit("us") == ("s", 1e-6)
    assert measured.unit("dB") == ("dB", 1.0)
    assert measured.unit("deck") == ("deck", 1.0)
    for bad in ("", "volts", "mdB", "v", "KHz"):
        assert measured.unit(bad) is None, bad


# -- the template ---------------------------------------------------------------------------------------


def rows_of(deck: str, bounds: dict, nets: dict = NETS) -> list[dict]:
    return measured.template_rows({"d": (deck, bounds)}, nets, "0" * 12)[0]


def test_the_template_has_a_row_for_each_measure_at_a_pad_and_each_test_point_no_deck_reads():
    deck = "V1 vcc 0 DC 5\n.control\nop\nlet vout = v(out)\nprint vout\nlet x = v(vcc)\n.endc\n"
    rows = rows_of(deck, {"vout": BOUND})
    assert [(r["deck"], r["measure"], r["node"], r["against"]) for r in rows] == [
        ("d", "vout", "TP1 pad 1 (/OUT)", "J1 pad 3 (GND)"),
        ("", "", "TP2 pad 1 (/SENSE)", "J1 pad 3 (GND)"),
    ]
    assert (rows[0]["unit"], rows[0]["use"], rows[0]["set"]) == ("V", "DC voltmeter", "V1 DC 5")


def test_the_template_leaves_every_column_of_the_bench_empty():
    for row in rows_of(".control\nop\nlet vout = v(out)\n.endc\n", {"vout": BOUND}):
        assert [row[c] for c in measured.BENCH] == [""] * len(measured.BENCH)
    assert set(measured.BENCH) >= {"serial", "date", "ambient_c", "condition", "value", "instrument"}


def test_a_measure_the_deck_prints_with_no_bound_has_its_row_too():
    deck = ".control\ntran 1u 1m\nmeas tran vpk max v(out)\n.endc\n"
    assert [r["measure"] for r in rows_of(deck, {}) if r["deck"]] == ["vpk"]


def test_a_negated_voltage_is_measured_with_the_probes_swapped():
    """`let vneg = -v(out)` is ground against /OUT: a meter the other way round reads its opposite."""
    deck = ".control\nop\nlet vneg = -v(out)\nlet back = -vneg\n.endc\n"
    rows = {r["measure"]: r for r in rows_of(deck, {"vneg": BOUND, "back": BOUND})}
    assert (rows["vneg"]["node"], rows["vneg"]["against"]) == ("J1 pad 3 (GND)", "TP1 pad 1 (/OUT)")
    assert (rows["back"]["node"], rows["back"]["against"]) == ("TP1 pad 1 (/OUT)", "J1 pad 3 (GND)")


def test_the_plan_of_measurements_swaps_them_too(bench, tmp_path):
    """`workcenter measure` planned `-v(out)` at /OUT against ground, where a right board reads -2.5 V
    against a span of 2.45 to 2.55 V."""
    deck = bench.project / "sim" / "divider.cir"
    deck.write_text(deck.read_text(encoding="utf-8").replace("vout = v(out)", "vout = -v(out)"))
    bench.run_measure()
    plan = json.loads((tmp_path / "out" / "measure" / "plan.json").read_text(encoding="utf-8"))
    row = next(r for r in plan["rows"] if r["measure"] == "vout")
    assert (row["probe"], row["reference"]) == ("J1 pad 3 (GND)", "J1 pad 2 (/OUT)")


def test_a_scaled_measure_is_written_in_the_deck_s_own_scale():
    deck = ".control\nop\nlet vout = v(out)\nlet half = vout / 2\n.endc\n"
    row = rows_of(deck, {"half": BOUND})[0]
    assert (row["unit"], row["reads"]) == ("deck", "half = vout / 2")


# -- the command ----------------------------------------------------------------------------------------


@pytest.fixture
def bench(tmp_path, monkeypatch, capsys):
    """A copy of pass-first-design, and `measured` run on it with the SIM gate's answer handed in."""
    cli = load_cli()
    folder = tmp_path / "board"
    shutil.copytree(FIXTURE, folder)

    class Bench:
        project = folder
        csv = folder / "measurements.csv"
        record = folder / "measured.json"
        status = "pass"
        asked = None
        corners = {"envelope": json.loads(json.dumps(ENVELOPE)), "temperatures": [-40.0, 85.0]}
        measures = {"vout": 2.5, "f3": 318.3124}

        def design(self):
            return "pcb-" + hashlib.sha256((folder / "divider.kicad_pcb").read_bytes()).hexdigest()[:12]

        def sample(self, *swaps):
            text = SAMPLE.read_text(encoding="utf-8").replace("@DESIGN@", self.design())
            for old, new in swaps:
                assert old in text, old
                text = text.replace(old, new)
            self.csv.write_text(text, encoding="utf-8")

        def run(self, *args):
            code = cli.main(["measured", str(folder), "--out", str(tmp_path / "out"), *args])
            return code, capsys.readouterr().out

        def run_measure(self):
            return cli.main(["measure", str(folder), "--out", str(tmp_path / "out")])

        def readings(self):
            data = json.loads(self.record.read_text(encoding="utf-8"))
            return {(r["serial"], r["measure"]): r for r in data["readings"]}

    b = Bench()

    def sim(project, out, **kw):
        b.asked = kw.get("both_ways")
        details = {"decks": {"divider": {"measures": b.measures, "corners": b.corners}}}
        return cli.Result("sim", b.status, "handed in by the test", details)

    monkeypatch.setattr(cli, "gate_sim", sim)
    monkeypatch.setenv("WORKCENTER_LOCK", "off")
    return b


ONLY_001 = (
    ("TEST-002,2026-01-05,23,TEST DATA: 5.00 V supply,2455", "TEST-002,,,,"),
    (
        "TEST-003,2026-01-05,23,TEST DATA: 5.00 V supply,2.61",
        "TEST-003,,,,",
    ),
)


def test_with_no_file_nothing_was_measured_and_nothing_is_written(bench):
    code, said = bench.run()
    assert code == 2 and "nothing was measured" in said and "--template" in said
    assert bench.asked is None, "SIM ran with nothing to compare"
    assert not bench.record.exists()


def test_the_template_as_written_is_no_measurement(bench):
    code, said = bench.run("--template")
    assert code == 0 and bench.csv.is_file(), said
    rows = list(csv.DictReader(line for line in bench.csv.open() if not line.startswith("#")))
    assert [r["measure"] for r in rows if r["deck"]] == ["vout", "f3"]
    assert {r["design"] for r in rows} == {bench.design()}
    code, said = bench.run()
    assert code == 2 and "nothing was measured" in said
    assert not bench.record.exists()


def test_a_template_never_replaces_a_file_of_readings(bench):
    bench.sample()
    before = bench.csv.read_bytes()
    code, said = bench.run("--template")
    assert code == 0 and bench.csv.read_bytes() == before
    assert "is kept" in said and "measurements.csv" in said


def test_each_reading_gets_its_verdict_and_how_far_it_is_off(bench):
    bench.sample()
    code, said = bench.run()
    assert code == 1
    got = bench.readings()
    assert {k: r["verdict"] for k, r in got.items()} == {
        ("TEST-001", "vout"): "inside-envelope",
        ("TEST-001", "f3"): "inside-envelope",
        ("TEST-002", "vout"): "model-off",
        ("TEST-003", "vout"): "outside-bound",
    }
    assert got["TEST-001", "f3"]["value"] == pytest.approx(318.3)
    assert got["TEST-002", "vout"]["off"] == pytest.approx(-0.005502)
    assert got["TEST-003", "vout"]["off"] == pytest.approx(0.06)
    assert "MODEL OFF" in said and "BOARD FAILS" in said and "1 row has no value" in said
    assert bench.asked == {"divider.vout", "divider.f3"}, "both ends of the envelope must be searched"


def test_test_data_says_so_in_every_place_it_goes(bench):
    bench.sample()
    _, said = bench.run()
    assert "TEST DATA" in said
    assert json.loads(bench.record.read_text(encoding="utf-8"))["test_data"] is True
    readings, why = measured.evidence(bench.project)
    assert readings == [] and "TEST DATA" in why


def test_readings_inside_the_envelope_exit_0_and_a_model_that_is_off_does_not(bench):
    bench.sample(*ONLY_001)
    assert bench.run()[0] == 0
    bench.sample(("TEST-003,2026-01-05,23,TEST DATA: 5.00 V supply,2.61", "TEST-003,,,,"))
    code, said = bench.run()
    assert code == 1 and "BOARD FAILS" not in said


@pytest.mark.parametrize(
    ("old", "new", "why"),
    [
        (",2.497,TEST DATA: no instrument", ",2.497,", "no instrument"),
        ("TEST-001,2026-01-05,23,TEST DATA: 5.00", "TEST-001,,23,TEST DATA: 5.00", "no date"),
        ("V,TEST-001,", "V,,", "no serial"),
        ("23,TEST DATA: 5.00 V supply,2.497", "23,,2.497", "no condition"),
        ("23,TEST DATA: 5.00 V supply,2.497", ",TEST DATA: 5.00 V supply,2.497", "ambient_c"),
        (",2.497,", ",2.497 V,", "is not a number"),
        (",2.497,", ",nan,", "is not a number"),
        ("TEST-001,2026-01-05,23,TEST DATA: 5.00", "TEST-001,05/01/2026,23,TEST DATA: 5.00", "yyyy-mm-dd"),
        ("TEST-001,2026-01-05,23,TEST DATA: 5.00", "TEST-001,2999-01-05,23,TEST DATA: 5.00", "after today"),
        (",V,TEST-001", ",A,TEST-001", "is no V"),
        (",V,TEST-001", ",,TEST-001", "unit"),
        ("divider,vout,J1 pad 2 (/OUT)", "divider,vout,J1 pad 1 (VCC)", "/OUT"),
        ("divider,vout", "divider,vuot", "vuot"),
        ("divider,vout", "divide,vout", "no sim/divide.cir"),
    ],
)
def test_a_reading_that_lacks_what_makes_it_a_measurement_is_refused(bench, old, new, why):
    """Nothing is filled in for whoever measured: the row is named with its line and not compared."""
    text = SAMPLE.read_text(encoding="utf-8")
    assert old in text
    lines = text.splitlines(keepends=True)
    lines[4] = lines[4].replace(old, new)
    bench.csv.write_text("".join(lines).replace("@DESIGN@", bench.design()), encoding="utf-8")
    code, said = bench.run()
    assert code == 1
    bad = [line for line in said.splitlines() if line.startswith("NOT TAKEN")]
    assert len(bad) == 1 and "line 5" in bad[0] and why in bad[0], said
    assert ("TEST-001", "vout") not in bench.readings()


def test_a_file_with_other_columns_is_refused_in_1_line(bench):
    bench.csv.write_text("deck;measure;value\ndivider;vout;2,5\n", encoding="utf-8")
    code, said = bench.run()
    assert code == 1 and "has no column" in said and not bench.record.exists()


def test_the_same_reading_twice_is_refused(bench):
    bench.sample(*ONLY_001)
    lines = bench.csv.read_text(encoding="utf-8").splitlines(keepends=True)
    bench.csv.write_text("".join([*lines, lines[4]]), encoding="utf-8")
    code, said = bench.run()
    assert code == 1 and "the same reading as line 5" in said


def test_a_reading_of_another_design_is_not_held_to_this_one(bench):
    """The board file changed after the reading: its record stays and proves nothing of the new board."""
    bench.sample(*ONLY_001)
    assert bench.run()[0] == 0
    old = bench.design()
    pcb = bench.project / "divider.kicad_pcb"
    pcb.write_text(pcb.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    code, said = bench.run()
    assert code == 2 and "OTHER DESIGN" in said and old in said
    kept = bench.readings()["TEST-001", "vout"]
    assert kept["current"] is False and kept["verdict"] == "inside-envelope"


def test_a_reading_outside_the_corners_temperatures_is_not_judged(bench):
    bench.sample(*ONLY_001, ("2026-01-05,23,", "2026-01-05,120,"))
    code, said = bench.run()
    assert code == 2 and "120 C" in said and "-40 to 85 C" in said
    assert {r["verdict"] for r in bench.readings().values()} == {"not-judged"}


def test_a_deck_with_no_corners_leaves_the_model_unjudged(bench):
    bench.corners = None
    bench.sample(*ONLY_001)
    code, _ = bench.run()
    assert code == 2 and {r["verdict"] for r in bench.readings().values()} == {"no-envelope"}


def test_a_red_or_absent_simulation_is_no_prediction_to_pass_against(bench):
    bench.sample(*ONLY_001)
    bench.status = "fail"
    assert bench.run()[0] == 1
    bench.record.unlink()
    bench.status = "skip"
    code, said = bench.run()
    assert code == 2 and "nothing was compared" in said and not bench.record.exists()


def test_a_test_point_no_deck_reads_is_recorded_and_called_not_predicted(bench):
    row = (
        f",,J1 pad 1 (VCC),J1 pad 3 (GND),,,,{bench.design()},V,A7,2026-01-05,23,TEST DATA,5.01,TEST DATA,\n"
    )
    bench.sample(*ONLY_001)
    bench.csv.write_text(bench.csv.read_text(encoding="utf-8") + row, encoding="utf-8")
    code, said = bench.run()
    assert code == 0 and "NOT PREDICTED" in said
    assert bench.readings()["A7", ""]["verdict"] == "not-predicted"


def test_a_current_no_pad_can_be_named_for_is_taken_with_the_place_the_person_wrote(bench):
    deck = bench.project / "sim" / "divider.cir"
    text = deck.read_text(encoding="utf-8").replace("print vout", "print vout\nlet iin = -i(v1)\nprint iin")
    deck.write_text(text, encoding="utf-8")
    bench.corners["envelope"]["iin"] = {"min": 2.4e-4, "max": 2.6e-4, "missing": []}
    bench.measures = {**bench.measures, "iin": 2.5e-4}
    bench.sample(*ONLY_001)
    told = f"divider,iin,in series with J1 pin 1,,,,,{bench.design()},uA"
    row = f"{told},A7,2026-01-05,23,TEST DATA,251,TEST DATA,\n"
    bench.csv.write_text(bench.csv.read_text(encoding="utf-8") + row, encoding="utf-8")
    code, said = bench.run()
    assert code == 0, said
    assert bench.readings()["A7", "iin"]["verdict"] == "inside-envelope"


# -- the record -----------------------------------------------------------------------------------------


def test_the_record_is_the_same_to_the_byte_when_nothing_changed(bench):
    bench.sample()
    bench.run()
    before = bench.record.read_bytes()
    bench.run()
    assert bench.record.read_bytes() == before


def test_a_model_changed_after_the_reading_keeps_its_first_prediction(bench):
    """A prediction made after the reading is a fit. The record says what the model said first."""
    bench.sample(("TEST-003,2026-01-05,23,TEST DATA: 5.00 V supply,2.61", "TEST-003,,,,"))
    bench.run()
    bench.corners["envelope"]["vout"].update(min=2.44, min_at="w9")
    code, said = bench.run()
    got = bench.readings()["TEST-002", "vout"]
    assert code == 0 and got["verdict"] == "inside-envelope"
    assert [h["verdict"] for h in got["history"]] == ["model-off"]
    assert got["history"][0]["envelope"] == [2.460502, 2.541747]
    assert "first compared: model off" in said


def test_a_reading_changed_or_taken_out_of_the_file_is_named(bench):
    bench.sample()
    bench.run()
    bench.sample(
        (",2.61,", ",2.51,"), ("TEST-002,2026-01-05,23,TEST DATA: 5.00 V supply,2455", "TEST-002,,,,")
    )
    _, said = bench.run()
    assert "CHANGED" in said and "2.61" in said
    assert "REMOVED" in said and "TEST-002" in said


def test_evidence_gives_the_readings_of_a_record_that_still_stands(bench):
    """What a checker of a README reads, with no engine: the readings and "", or none and why."""
    assert measured.evidence(bench.project) == ([], "no measured.json: nothing was measured")
    bench.sample(*ONLY_001)
    text = bench.csv.read_text(encoding="utf-8").replace("TEST DATA", "stand-in")
    bench.csv.write_text(text, encoding="utf-8")
    assert bench.run()[0] == 0
    readings, why = measured.evidence(bench.project, "divider", "vout")
    assert why == "" and [r["value"] for r in readings] == [2.497]
    assert {"what", "value", "instrument", "date"} <= set(readings[0])
    assert measured.evidence(bench.project, "divider", "gain")[1] == "no reading of divider gain"


def test_a_verdict_its_own_numbers_do_not_give_is_no_evidence(bench):
    bench.sample(*(("TEST DATA", "stand-in"),))
    bench.run()
    text = bench.record.read_text(encoding="utf-8")
    assert '"verdict": "outside-bound"' in text and measured.evidence(bench.project)[1] == ""
    new = text.replace('"verdict": "outside-bound"', '"verdict": "inside-envelope"')
    bench.record.write_text(new, encoding="utf-8")
    readings, why = measured.evidence(bench.project)
    assert readings == [] and "does not hold for its own numbers" in why


@pytest.mark.parametrize(
    ("name", "why"),
    [
        ("measurements.csv", "measurements.csv changed"),
        ("divider.kicad_pcb", "divider.kicad_pcb changed"),
        ("sim/divider.cir", "sim/divider.cir changed"),
        ("sim/divider.expect.json", "sim/divider.expect.json changed"),
        ("measured.json", "does not hold"),
    ],
)
def test_evidence_of_a_file_that_changed_since_is_refused(bench, name, why):
    bench.sample(*ONLY_001)
    path = bench.csv
    path.write_text(path.read_text(encoding="utf-8").replace("TEST DATA", "stand-in"), encoding="utf-8")
    bench.run()
    path = bench.project / name
    text = path.read_text(encoding="utf-8")
    new = text.replace('"value": 2.497', '"value": 2.5') if name == "measured.json" else text + "\n"
    assert new != text
    path.write_text(new, encoding="utf-8")
    readings, said = measured.evidence(bench.project)
    assert readings == [] and why in said, said


# -- the engine lock and the whole run --------------------------------------------------------------------


def test_the_template_starts_no_engine_and_waits_for_no_one():
    import argparse

    assert enginelock.is_long(argparse.Namespace(command="measured", template=False))
    assert not enginelock.is_long(argparse.Namespace(command="measured", template=True))


@needs_engines
def test_the_readings_are_held_to_the_sim_gate_s_own_corners(tmp_path):
    folder = tmp_path / "board"
    shutil.copytree(FIXTURE, folder)
    design = "pcb-" + hashlib.sha256((folder / "divider.kicad_pcb").read_bytes()).hexdigest()[:12]
    text = SAMPLE.read_text(encoding="utf-8").replace("@DESIGN@", design)
    (folder / "measurements.csv").write_text(text, encoding="utf-8")
    done = subprocess.run(
        [sys.executable, str(CLI), "measured", str(folder), "--out", str(tmp_path / "out")],
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 1, done.stdout + done.stderr
    data = json.loads((folder / "measured.json").read_text(encoding="utf-8"))
    got = {(r["serial"], r["measure"]): r for r in data["readings"]}
    assert got["TEST-001", "vout"]["envelope"] == pytest.approx([2.460502, 2.541747], abs=2e-4)
    assert [got[k]["verdict"] for k in sorted(got)] == [
        "inside-envelope",
        "inside-envelope",
        "model-off",
        "outside-bound",
    ]
    report = (tmp_path / "out" / "measure" / "measured.md").read_text(encoding="utf-8")
    assert "TEST DATA" in report and "| TEST-003 | divider vout |" in report
