### Changed
- EXPORT writes the plated and the unplated holes as 2 drill files (`<name>-PTH.drl`, `<name>-NPTH.drl`) where it wrote 1 merged file, reads them back, and fails when a hole is in the file of the other plating, in no file, of another size or not on the board. A panel's drill files are read back too.
