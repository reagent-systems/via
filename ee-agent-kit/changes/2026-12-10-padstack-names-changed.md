### Changed
- The DSN's padstack names hold whole micrometres (`Pad_rect_625x350_um_SMD` for `Pad_rect_0.625x0.35_SMD`): a router that drops `\.\d+` from a name, as FreeRouting's reader does, no longer takes 2 pad sizes for 1. 2 pads that differ below a micrometre keep 2 padstacks (`_2`).
- `--router freerouting2` runs FreeRouting 2.6.0's command line (`-mt 1 --gui.enabled=false --usage_and_diagnostic_data.disable_analytics=true`, no `-dct`); a 2.5.0 jar, which `install.sh` still pins, keeps `-da`.
