# Runner image for user-supplied candidates. Build it with: veriphys runner build-image
#
# The base image is pinned by digest and every wheel by hash. The build needs the network; the
# containers started from this image never have it.
FROM python:3.12-slim-bookworm@sha256:98cf8a2fa29362c1e5e12f3dd2f8c664a983f97a1cb73b6f068ce8c10ff80fc2

COPY requirements.lock /tmp/requirements.lock
RUN python -m pip install --no-cache-dir --disable-pip-version-check --no-deps \
        --only-binary :all: --require-hashes --requirement /tmp/requirements.lock \
    && python -m pip uninstall --yes --quiet pip \
    && rm /tmp/requirements.lock \
    && mkdir -p /veriphys/candidate /veriphys/input /veriphys/plan /scratch

COPY harness.py /veriphys/harness.py
RUN chmod 0444 /veriphys/harness.py

USER 65532:65532
WORKDIR /scratch
ENTRYPOINT ["python", "-I", "-B", "/veriphys/harness.py"]
