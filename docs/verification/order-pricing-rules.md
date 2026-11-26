# Verification: `order-pricing-rules` v1.0.0

- **Verdict:** VERIFIED
- **Runner:** docker (isolated: True, image `taskforge-runtime:latest`)
- **Runs:** 3 reference, 2 starter
- **Generated:** 2026-11-26T20:58:59+00:00

| Check | Result | Detail |
|-------|--------|--------|
| static_validation | ok | 0 error(s), 0 warning(s) |
| reference_passes | ok | all 7 criteria passed in 3 run(s) |
| reference_deterministic | ok | 3 runs, identical per-test outcomes |
| all_tests_mapped | ok | every executed test belongs to a criterion |
| starter_runs_cleanly | ok | completed without timeouts, crashes or collection errors |
| starter_fails:AC2 | ok | fails for the intended reason in every run |
| starter_fails:AC3 | ok | fails for the intended reason in every run |
| starter_fails:AC4 | ok | fails for the intended reason in every run |
| starter_fails:AC6 | ok | fails for the intended reason in every run |
| starter_passes_unbroken_criteria | ok | 3 non-broken criteria pass |
| starter_deterministic | ok | 2 runs, identical per-test outcomes |
| public_signal | ok | 6 public test case(s) fail on the starter |
