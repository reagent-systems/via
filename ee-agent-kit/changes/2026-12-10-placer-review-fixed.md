### Fixed
- tools/placer.py counts every hole through the board, copper or none: a connector's peg is an NPTH with `*.Mask` alone, and the placer called a part on the back over the HCTL USB-C's peg legal and `check` passed it. The line names a hole with no number by where it stands.
