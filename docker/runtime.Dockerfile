# Runtime image in which challenge test suites (and untrusted submissions) run.
#
# The image contains only a Python interpreter and pinned, hash-locked pytest.
# Challenge code and tests are NOT baked in: they are bind-mounted read-only at
# run time, so one image serves every challenge.
#
# Build (normal):     scripts/build_runtime_image.sh
# Build (no Docker Hub access): see scripts/make_offline_base_image.sh
ARG BASE_IMAGE=python:3.12-slim
FROM ${BASE_IMAGE}

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# Wheels are downloaded on the host by scripts/build_runtime_image.sh and
# installed offline with hash checking, so the build is reproducible and the
# build step itself needs no network access.
COPY requirements-runtime.txt /opt/taskforge/requirements-runtime.txt
COPY wheels/ /opt/taskforge/wheels/
RUN python -m pip install --no-cache-dir --no-index --require-hashes \
        --find-links /opt/taskforge/wheels \
        -r /opt/taskforge/requirements-runtime.txt \
    && python -c "import shutil; shutil.rmtree('/opt/taskforge/wheels')" \
    && python -m pip uninstall -y -q pip

LABEL org.opencontainers.image.title="taskforge-runtime" \
      org.opencontainers.image.description="Isolated pytest runtime for SWE TaskForge challenges"

USER 65534:65534
WORKDIR /work
