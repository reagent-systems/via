### Fixed
- 5 tests of `install.sh`'s download watch no longer depend on the speed of the machine: the stand-in apt drives the watch's clock and waits until the watch has counted at each step. `test_a_file_removed_and_fetched_again_is_not_cut` had failed once in CI on a slow runner. `install.sh` is unchanged.
