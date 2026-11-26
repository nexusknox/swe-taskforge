#!/usr/bin/env bash
# Build a minimal Python base image from the HOST's Python installation.
#
# WHY THIS EXISTS: some sandboxed/air-gapped build environments cannot reach
# Docker Hub, so `FROM python:3.12-slim` cannot be pulled. This script creates
# an equivalent minimal base (stdlib + pip + /bin/sh, no site-packages) via
# `docker import`, so docker/runtime.Dockerfile can be built with
#   --build-arg BASE_IMAGE=taskforge-offline-base:local
#
# In normal environments (CI, laptops) you do NOT need this script; the
# Dockerfile defaults to the official python:3.12-slim image.
#
# Usage: scripts/make_offline_base_image.sh [tag]
set -euo pipefail

TAG="${1:-taskforge-offline-base:local}"
PY="$(command -v python3)"
PY_REAL="$(readlink -f "$PY")"
PY_VER="$("$PY" -c 'import sys; print(f"{sys.version_info[0]}.{sys.version_info[1]}")')"
PY_PREFIX="$("$PY" -c 'import sys; print(sys.base_prefix)')"
STDLIB="$PY_PREFIX/lib/python$PY_VER"

ROOT="$(mktemp -d)"
trap 'rm -rf "$ROOT"' EXIT

mkdir -p "$ROOT"/{bin,tmp,work,etc,usr/local/bin,usr/local/lib}
chmod 1777 "$ROOT/tmp"

# Python interpreter + stdlib (excluding third-party packages and test suites).
cp -L "$PY_REAL" "$ROOT/usr/local/bin/python$PY_VER"
ln -s "python$PY_VER" "$ROOT/usr/local/bin/python3"
ln -s "python$PY_VER" "$ROOT/usr/local/bin/python"
tar -C "$PY_PREFIX/lib" \
    --exclude="python$PY_VER/site-packages" \
    --exclude="python$PY_VER/dist-packages" \
    --exclude="python$PY_VER/test" \
    --exclude="python$PY_VER/idlelib" \
    --exclude="python$PY_VER/tkinter" \
    --exclude="__pycache__" \
    -cf - "python$PY_VER" | tar -C "$ROOT/usr/local/lib" -xf -
cp -a "$PY_PREFIX"/lib/libpython3*.so* "$ROOT/usr/local/lib/" 2>/dev/null || true

# A POSIX shell so Dockerfile RUN steps work.
cp -L /bin/sh "$ROOT/bin/sh"

# Shared libraries needed by the interpreter, extension modules and the shell.
{
  ldd "$ROOT/usr/local/bin/python$PY_VER"
  ldd "$ROOT/bin/sh"
  find "$ROOT/usr/local/lib/python$PY_VER/lib-dynload" -name '*.so' -exec ldd {} \;
} 2>/dev/null | grep -oE '/[^ ]+\.so[^ ]*' | sort -u | while read -r lib; do
  mkdir -p "$ROOT$(dirname "$lib")"
  cp -L "$lib" "$ROOT$lib"
done

cat > "$ROOT/etc/passwd" <<'EOF'
root:x:0:0:root:/root:/bin/sh
nobody:x:65534:65534:nobody:/nonexistent:/usr/sbin/nologin
EOF
cat > "$ROOT/etc/group" <<'EOF'
root:x:0:
nogroup:x:65534:
EOF

# pip, via the stdlib's bundled wheel (no network needed).
mkdir -p "$ROOT/usr/local/lib/python$PY_VER/site-packages"
"$PY" -m pip install --quiet --no-index --no-deps --root-user-action=ignore \
  --target "$ROOT/usr/local/lib/python$PY_VER/site-packages" \
  "$STDLIB"/ensurepip/_bundled/pip-*.whl

tar -C "$ROOT" -c . | docker import \
  --change 'ENV PATH=/usr/local/bin:/usr/bin:/bin' \
  --change 'ENV LD_LIBRARY_PATH=/usr/local/lib' \
  - "$TAG" >/dev/null
echo "built $TAG (python $PY_VER)"
