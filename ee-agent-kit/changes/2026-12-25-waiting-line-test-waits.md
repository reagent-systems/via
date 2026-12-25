### Fixed
- `tests/test_enginelock.py`'s test of the waiting line waits for the waiter's third line, with a limit of 10 s. It slept 0.8 s and then asked for 3 lines at 1 line each 0.25 s, and a macOS runner in CI had printed 2 (M388).
