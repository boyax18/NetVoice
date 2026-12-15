# NetVoice server image (DEPLOYMENT.md section 8). Built by server/deploy/netvoice_deploy.py from a temporary
# build context that holds only server/ (without tests) and, for an offline build, wheels/.
#
# The base image must provide Python 3.11+ linked with a supported OpenSSL; Debian 13 (trixie) ships OpenSSL 3.5
# LTS. netvoice_deploy.py checks this inside the built image (python3 -m netvoice.deploycheck) before any
# container is changed. Override with --base-image to pin a digest.
ARG BASE_IMAGE=python:3.13-slim-trixie
FROM ${BASE_IMAGE}

ARG NETVOICE_VERSION=unknown
LABEL org.netvoice.component="server" \
      org.netvoice.version="${NETVOICE_VERSION}"

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /opt/netvoice/server
COPY server/ /opt/netvoice/server/
COPY wheels/ /tmp/netvoice-wheels/

# The only third-party package is the hash-pinned cryptography (with cffi and pycparser). With wheels supplied the
# build needs no network (netvoice_deploy.py builds with --network none); otherwise pip downloads from PyPI.
RUN if ls /tmp/netvoice-wheels/*.whl >/dev/null 2>&1; then \
        python3 -m pip install --no-cache-dir --no-index --find-links /tmp/netvoice-wheels \
            --require-hashes -r /opt/netvoice/server/requirements.txt; \
    else \
        python3 -m pip install --no-cache-dir --require-hashes -r /opt/netvoice/server/requirements.txt; \
    fi \
 && rm -rf /tmp/netvoice-wheels

# Metadata only: nothing is published unless the container is created with the existing port mappings.
EXPOSE 6000/tcp 6001/udp
# The deployment tool runs the container as the owner of the private key; this is the fallback.
USER 65534:65534
ENTRYPOINT ["python3", "/opt/netvoice/server/main.py"]
CMD ["--help"]
