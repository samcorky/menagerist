FROM debian:trixie-slim@sha256:faa19aad47c2bab02ff384beff2e98af8a452d6a089015a639b502e123d48979 AS backend-builder

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        ca-certificates \
        git \
        ncurses-term \
    && rm -rf /var/lib/apt/lists/*

COPY --from=ghcr.io/astral-sh/uv:0.14.0@sha256:63f073253f2826c7776cfd6072c08003422c4ada0ed87c7edc734ad2358f2c7f \
    /uv /uvx /bin/

WORKDIR /app

ENV \
    UV_PYTHON_INSTALL_DIR=/opt/python \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_NO_DEV=1

COPY .python-version ./

RUN --mount=type=cache,target=/root/.cache/uv \
    uv python install

COPY pyproject.toml uv.lock ./
COPY backend/pyproject.toml backend/pyproject.toml

RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync \
        --frozen \
        --no-install-workspace

COPY backend/ backend/

ARG VERSION=""
ARG MENAGERIST_BUILD_COMMIT_SHA=""
ARG MENAGERIST_BUILD_BRANCH=""
ARG MENAGERIST_BUILD_REPOSITORY_URL=""
ARG MENAGERIST_BUILD_TIMESTAMP=""
ARG MENAGERIST_BUILD_DIRTY=""

# The repository is not mounted: in a worktree .git is a pointer file whose target
# does not exist here. The version and build info arrive as build arguments, computed
# on the host by `poe docker-build` and by CI. Without VERSION the package is 0.0.0.
RUN --mount=type=cache,target=/root/.cache/uv \
    SETUPTOOLS_SCM_PRETEND_VERSION=${VERSION:-0.0.0} \
    MENAGERIST_BUILD_COMMIT_SHA=${MENAGERIST_BUILD_COMMIT_SHA} \
    MENAGERIST_BUILD_BRANCH=${MENAGERIST_BUILD_BRANCH} \
    MENAGERIST_BUILD_REPOSITORY_URL=${MENAGERIST_BUILD_REPOSITORY_URL} \
    MENAGERIST_BUILD_TIMESTAMP=${MENAGERIST_BUILD_TIMESTAMP} \
    MENAGERIST_BUILD_DIRTY=${MENAGERIST_BUILD_DIRTY} \
    uv sync --locked --no-editable --reinstall-package menagerist

# The frontend build needs the API's OpenAPI schema to generate its typed
# client against - dump it now while the app is fully built, no DB needed
# (create_app().openapi() only introspects routes).
# The settings check their defaults against the shared units list, so the schema dump
# needs it too.
COPY shared/ /shared/
RUN mkdir -p /out \
    && MENAGERIST_SHARED_DIR=/shared \
       .venv/bin/menagerist schema dump --output /out/openapi.json

# Keep the minimal terminal database needed for readline/curses CLI usage.
RUN PYTHON_DIR="$(find /opt/python -mindepth 1 -maxdepth 1 -type d -name 'cpython-*' -print -quit)" \
    && echo "Python runtime: ${PYTHON_DIR}" \
    && STDLIB="$(find "${PYTHON_DIR}/lib" -mindepth 1 -maxdepth 1 -type d -name 'python3.*' -print -quit)" \
    && [ -n "${STDLIB}" ] || { echo "missing Python stdlib directory" >&2; exit 1; } \
    && PY_MM="${STDLIB##*/python}" \
    && echo "Python stdlib: ${STDLIB} (${PY_MM})" \
    \
    && echo "=== Before cleanup ===" \
    && du -sh "${PYTHON_DIR}" \
    && du -sh /usr/share/terminfo \
    \
    && rm -rf \
        "${PYTHON_DIR}/include" \
        "${PYTHON_DIR}/lib/tcl"* \
        "${PYTHON_DIR}/lib/tk"* \
        "${PYTHON_DIR}/lib/libtcl"* \
        "${PYTHON_DIR}/lib/libtk"* \
        "${STDLIB}/idlelib" \
        "${STDLIB}/tkinter" \
        "${STDLIB}/turtledemo" \
        "${STDLIB}/ensurepip" \
        "${STDLIB}/site-packages/pip" \
        "${STDLIB}/site-packages/setuptools" \
        "${STDLIB}"/config-"${PY_MM}"* \
    \
    && find /opt/python /app/.venv \
        \( \
            -type d -name 'tests' \
            -o -type d -name 'test' \
        \) \
        -prune -exec rm -rf '{}' + \
    \
    && find /opt/python /app/.venv \
        \( \
            -name '*.pyo' \
            -o -name '*.a' \
            -o -name '_test*.so' \
            -o -name '_ctypes_test*.so' \
            -o -name 'xxlimited*.so' \
            -o -name 'xxsubtype*.so' \
        \) \
        -delete \
    \
    && mkdir -p /opt/terminfo-min \
    && for term in xterm xterm-256color screen screen-256color \
                   tmux tmux-256color linux vt100 ansi dumb; do \
         first_char="$(printf '%s' "${term}" | cut -c1)"; \
         if [ -f "/usr/share/terminfo/${first_char}/${term}" ]; then \
             mkdir -p "/opt/terminfo-min/${first_char}"; \
             cp "/usr/share/terminfo/${first_char}/${term}" \
                "/opt/terminfo-min/${first_char}/${term}"; \
         fi; \
       done \
    \
    && echo "=== greenlet dependencies ===" \
    && ldd /app/.venv/lib/python"${PY_MM}"/site-packages/greenlet/_greenlet*.so \
    \
    && echo "=== After cleanup ===" \
    && du -sh "${PYTHON_DIR}" \
    && du -sh /app/.venv \
    && du -sh /opt/terminfo-min

# libgcc_s/libstdc++ are needed at runtime (e.g. by greenlet's C extension)
# but distroless doesn't ship them. Mirror wherever this build's own libc
# multiarch directory actually is (x86_64-linux-gnu, aarch64-linux-gnu, ...)
# under /opt/runtime-libs, so the runtime stage's COPY below works
# unmodified on every platform docker buildx bake builds for.
RUN for lib in libgcc_s.so.1 libstdc++.so.6; do \
        src="$(find /usr/lib -maxdepth 2 -name "${lib}" -print -quit)"; \
        [ -n "${src}" ] || { echo "missing ${lib}" >&2; exit 1; }; \
        dest="/opt/runtime-libs${src#/usr/lib}"; \
        mkdir -p "$(dirname "${dest}")"; \
        cp "${src}" "${dest}"; \
    done

RUN mkdir -p /data/media /data/backups && chown 1000:1000 /data/media /data/backups


FROM debian:trixie-slim@sha256:faa19aad47c2bab02ff384beff2e98af8a452d6a089015a639b502e123d48979 AS node-runtime

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        ca-certificates \
        curl \
        libatomic1 \
        xz-utils \
    && rm -rf /var/lib/apt/lists/*

# The Node version comes from .node-version, as the Python version does from
# .python-version. A major ("22") installs the latest release of that line; a full
# version ("22.13.0") installs exactly that. The download is checked against the
# SHASUMS256.txt published beside it.
COPY .node-version /tmp/.node-version
WORKDIR /tmp/node
RUN set -eu; \
    spec="$(tr -d '[:space:]' < /tmp/.node-version)"; \
    spec="${spec#v}"; \
    case "$(dpkg --print-architecture)" in \
        amd64) arch=x64 ;; \
        arm64) arch=arm64 ;; \
        *) echo "unsupported architecture" >&2; exit 1 ;; \
    esac; \
    case "${spec}" in \
        *.*.*) release="v${spec}" ;; \
        *) release="latest-v${spec%%.*}.x" ;; \
    esac; \
    base="https://nodejs.org/dist/${release}"; \
    curl -fsSLO "${base}/SHASUMS256.txt"; \
    archive="$(awk -v suffix="-linux-${arch}.tar.xz" 'index($2, suffix) { print $2 }' SHASUMS256.txt)"; \
    test -n "${archive}"; \
    curl -fsSLO "${base}/${archive}"; \
    grep " ${archive}\$" SHASUMS256.txt | sha256sum -c -; \
    tar -xJf "${archive}" -C /usr/local --strip-components=1 --no-same-owner; \
    cd /; \
    rm -rf /tmp/node; \
    node --version; \
    npm --version


FROM node-runtime AS frontend-deps

WORKDIR /app

# Only the lockfile determines install output, so this layer is cached
# across builds until dependencies actually change - unaffected by every
# other change below (generated client, source, config).
COPY frontend/package.json frontend/package-lock.json ./
RUN --mount=type=cache,target=/root/.npm npm ci


FROM frontend-deps AS frontend-generate

# The schema changes far less often than application source. Isolating
# codegen in its own layer means source-only edits (the common case) skip
# regenerating the API client entirely and reuse this layer from cache.
COPY frontend/openapi-ts.config.ts ./
# `npm run generate` also records which schema built the client.
COPY frontend/scripts/stamp-api-client.mjs ./scripts/
# The config reads ../openapi.json, which is /openapi.json from this stage's /app.
COPY --from=backend-builder /out/openapi.json /openapi.json
RUN npm run generate


FROM frontend-generate AS frontend-build

COPY frontend/*.json frontend/*.js frontend/*.mjs frontend/*.ts frontend/*.cjs frontend/*.config.* ./
COPY frontend/src ./src
COPY frontend/static ./static
# Shared data (see shared/). The frontend alias '$shared' resolves to /shared here.
COPY shared/ /shared/
# Keep the client generated from the schema rather than the ignored copy in the
# build context.
COPY --from=frontend-generate /app/src/lib/api/generated ./src/lib/api/generated

RUN --mount=type=cache,target=/app/node_modules/.vite \
    npm run build


FROM gcr.io/distroless/base-debian13:nonroot@sha256:90ec1ffea069bc956aefca8e868eaf22db7126950e25fc63913c07a5c518ec75 AS runtime

ARG VERSION=""
ARG DESCRIPTION=""
ARG MENAGERIST_BUILD_COMMIT_SHA=""
ARG MENAGERIST_BUILD_BRANCH=""
ARG MENAGERIST_BUILD_REPOSITORY_URL=""
ARG MENAGERIST_BUILD_TIMESTAMP=""
ARG MENAGERIST_BUILD_DIRTY=""

LABEL org.opencontainers.image.title="Menagerist" \
      org.opencontainers.image.description="${DESCRIPTION}" \
      org.opencontainers.image.licenses="Apache-2.0" \
      org.opencontainers.image.source="https://github.com/samcorky/menagerist" \
      org.opencontainers.image.url="https://github.com/samcorky/menagerist" \
      org.opencontainers.image.version="${VERSION}" \
      org.opencontainers.image.revision="${MENAGERIST_BUILD_COMMIT_SHA}" \
      org.opencontainers.image.created="${MENAGERIST_BUILD_TIMESTAMP}"

COPY --from=backend-builder /opt/runtime-libs/ /usr/lib/

COPY --from=backend-builder \
    /opt/terminfo-min \
    /usr/share/terminfo

WORKDIR /app

ENV \
    PATH="/opt/python/bin:/app/.venv/bin" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    MENAGERIST_API_FRONTEND_DIST_PATH=/app/frontend \
    MENAGERIST_SHARED_DIR=/app/shared \
    MENAGERIST_SERVER_IN_CONTAINER=1

COPY --from=backend-builder /opt/python /opt/python
COPY --from=backend-builder /app/.venv /app/.venv
COPY --from=backend-builder /app/backend/scripts/healthcheck.py /app/healthcheck.py
COPY --from=backend-builder --chown=1000:1000 /data/media /data/media
COPY --from=backend-builder --chown=1000:1000 /data/backups /data/backups
COPY --from=frontend-build --chown=1000:1000 /app/build /app/frontend
COPY shared/ /app/shared/

EXPOSE 8000

USER 1000:1000

# During the start period the probe runs every `start-interval`, so the container
# is reported healthy shortly after it can serve rather than up to `interval` later.
# A slow device may take a minute or more to import the application.
HEALTHCHECK \
    --interval=30s \
    --timeout=5s \
    --start-period=120s \
    --start-interval=2s \
    --retries=3 \
    CMD ["/app/.venv/bin/python", "/app/healthcheck.py"]

ENTRYPOINT ["menagerist"]
CMD ["serve", "--host", "0.0.0.0", "--migrate"]
