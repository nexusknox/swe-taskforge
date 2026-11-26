#!/usr/bin/env bash
# Build the sandbox runtime image used to run challenge tests.
#
# Usage:
#   scripts/build_runtime_image.sh                       # FROM python:3.12-slim
#   BASE_IMAGE=taskforge-offline-base:local scripts/build_runtime_image.sh
#   TAG=taskforge-runtime:dev scripts/build_runtime_image.sh
set -euo pipefail

HERE="$(cd "$(dirname "$0")/.." && pwd)"
TAG="${TAG:-taskforge-runtime:latest}"
BASE_IMAGE="${BASE_IMAGE:-python:3.12-slim}"

CTX="$(mktemp -d)"
trap 'rm -rf "$CTX"' EXIT

cp "$HERE/docker/requirements-runtime.txt" "$CTX/"
mkdir -p "$CTX/wheels"
# Download on the host; the image build then installs offline with --require-hashes.
python3 -m pip download --quiet --only-binary=:all: --no-deps \
  --require-hashes -r "$HERE/docker/requirements-runtime.txt" -d "$CTX/wheels"

docker build --quiet \
  --build-arg "BASE_IMAGE=$BASE_IMAGE" \
  -f "$HERE/docker/runtime.Dockerfile" \
  -t "$TAG" "$CTX"
echo "built $TAG from $BASE_IMAGE"
