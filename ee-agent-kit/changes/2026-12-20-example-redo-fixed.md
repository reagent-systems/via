### Fixed
- Path (c) holds an input on a pulled-up line and supply pins on a filtered rail, and a pin that reaches a load only through resistors by its stated current; an "Environmental Condition" temperature row is the ambient (M394).
- The SIM gate's least heat counts no current a source pin feeds in and no load past a rectifier's cathode, works a digital IC's core regulator as a linear regulator, and reads a regulator's input from ratings' own spans instead of asking ratings.json for it (M394).
- A regulator on a project's own symbol is asked for its load-step deck by its facts' family (M395).
- A stated inductor current settles its peak-current line; a facts refusal names a pin by its name; `kicadgen.py pins` names a missing symbol on 1 line; the gates report leaves a deck's `* deck:` marker out of its description (M391, M396).
