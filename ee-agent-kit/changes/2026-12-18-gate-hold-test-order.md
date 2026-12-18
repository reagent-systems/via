### Fixed
- The gate test that makes make's signal land in the test hook's DEBUG trap now builds that order in (make signals only once the hook stands in its trap) and asserts it happened; it had left the order to timing and missed its own scenario on CI's fast job.
