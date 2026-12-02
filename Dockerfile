# MagnetDB api/worker image
#
# stages:
#   magnettools : magnettools-db image from the LNCMI registry (my-magnettools docker/Dockerfile-DB);
#                 it ships the magnettools Debian packages and their LNCMI-only dependencies as a
#                 local apt repository (/opt/magnettools/debs) and the python wheels
#                 (/opt/magnettools/wheels)
#   (final)     : runtime with system python3, libmagnettools1, magnettools wheel and uv
#
#   docker build -f Dockerfile .
#
# MAGNETTOOLS_IMAGE is pinned to a version tag, not latest-amd64: uv.lock records the magnettools
# wheel version. After changing it, run `uv lock --upgrade-package magnettools` in the api container.
# The magnettools-db image is built on Debian trixie: keep DEBIAN_DIST in step with it.
#
# security:
# - the local repository is unsigned (trusted=yes): its packages were verified against the LNCMI
#   repository signature when the magnettools-db image was built; the LNCMI apt repository itself
#   is not used here
# - nothing is copied from the build context (.dockerignore excludes the whole repo)

ARG DEBIAN_DIST=trixie
ARG MAGNETTOOLS_IMAGE=registry.lncmig.local/lncmi/magnettools-db:1.2.6-5-amd64
ARG UV_VERSION=0.12.23

FROM ghcr.io/astral-sh/uv:${UV_VERSION} AS uv

FROM ${MAGNETTOOLS_IMAGE} AS magnettools

FROM debian:${DEBIAN_DIST}
ARG USERNAME=feelpp
ARG USER_UID=1000
ARG USER_GID=$USER_UID
ENV LANG=C.UTF-8 LC_ALL=C.UTF-8 DEBIAN_FRONTEND=noninteractive

# magnettools Debian packages, as a local apt repository
COPY --from=magnettools /opt/magnettools/debs/ /opt/magnettools/debs/
RUN echo "deb [trusted=yes] file:/opt/magnettools/debs ./" > /etc/apt/sources.list.d/magnettools.list \
    && apt-get update \
    && apt-get install -y --no-install-recommends \
        python3 libmagnettools1 \
        ca-certificates curl git openssh-client sudo \
        iputils-ping vim-nox emacs-nox wait-for-it debconf-utils libpq-dev \
    && rm -rf /var/lib/apt/lists/*

# local user matching the host user id and group id (-l: no lastlog entry, large uids)
RUN if ! getent group ${USER_GID} >/dev/null; then groupadd -g ${USER_GID} ${USERNAME}; fi \
    && useradd -l -m -s /bin/bash -u ${USER_UID} -g ${USER_GID} -G sudo,video ${USERNAME} \
    && echo "${USERNAME} ALL=(root) NOPASSWD:ALL" > /etc/sudoers.d/${USERNAME} \
    && chmod 0440 /etc/sudoers.d/${USERNAME} \
    && mkdir -p /home/${USERNAME}/.ssh /home/${USERNAME}/.cache \
    && ssh-keyscan github.com >> /home/${USERNAME}/.ssh/known_hosts \
    && chown -R ${USER_UID}:${USER_GID} /home/${USERNAME}

ENV LD_LIBRARY_PATH="/usr/lib/x86_64-linux-gnu/MagnetTools/:${LD_LIBRARY_PATH:-}"

# magnettools wheels (one per CPython ABI), used as a flat index in pyproject.toml
COPY --from=magnettools /opt/magnettools/wheels/ /opt/wheels/

# uv replaces poetry to install python dependencies
COPY --from=uv /uv /uvx /usr/local/bin/
# - venv lives outside the bind-mounted sources (keep host .venv untouched)
# - copy mode since uv cache (volume) and venv are on different filesystems
# - only use system python3 (cp313 magnettools wheel)
ENV UV_PROJECT_ENVIRONMENT=/home/${USERNAME}/.venv \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PYTHON=/usr/bin/python3

USER $USERNAME
WORKDIR /home/$USERNAME
