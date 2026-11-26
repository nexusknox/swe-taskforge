# Verification reports

Generated with `taskforge verify <challenge> --markdown docs/verification/<id>.md`
on 2026-11-26 in the development sandbox:

* Docker 29.9.3 (cgroup v1), runtime image `taskforge-runtime:latest`
* image built with `BASE_IMAGE=taskforge-offline-base:local` (host CPython 3.13,
  via `scripts/make_offline_base_image.sh`, because Docker Hub was unreachable there)
  and pytest 8.3.5 installed from hash-locked wheels

Regenerate after changing a challenge. The integration test
`test_every_shipped_challenge_verifies` enforces the same result on every test run.
