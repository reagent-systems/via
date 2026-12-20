# 3D bodies

KiCad's 3D library has no body for 2 of Hush's parts. `make_models.py` writes each from its
footprint's fab outline and the maker's drawing, with Via's `tools/wrlgen.py`:

```sh
python3 models/make_models.py      # from the board's folder
```

| File | Part | Size |
|---|---|---|
| `im73a135.wrl` | MIC1, Infineon IM73A135V01 | a 4.0 x 3.0 x 1.2 mm LGA: a laminate base under a steel lid |
| `trimmer_st4.wrl` | RV1, Nidec ST-4EA | a 5.0 x 4.5 mm body, the white rotor with its slot, 2.3 mm |

`design.py` names each with `d.model(..., replace=True)`. The jack (Same Sky SJ1-3523N) takes KiCad's
own body. J3, the speaker's 2 wire pads, has none: it is copper out of the bill of materials and the
placement file, and the SIM gate asks it nothing. The speaker driver under the board is not here:
[`../assembly.py`](../assembly.py) builds it for the assembly scene.
