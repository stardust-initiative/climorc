#!/bin/bash
# =============================================================================
# Install Observability Tools (Rocky Linux 8 / RHEL)
# =============================================================================
# Compiles Darshan from source. Everything else (otelcol-contrib,
# prometheus-slurm-exporter, crons, systemd units, configs) is installed
# at apply time by Ansible — see shared/ansible/roles/observability-base
# and gcp/ansible/roles/gcp-packages.
# =============================================================================

set -euo pipefail

echo "Installing Darshan (other observability tooling is Ansible-managed)..."

# -----------------------------------------------------------------------------
# Darshan (I/O profiling, always-on via LD_PRELOAD)
# -----------------------------------------------------------------------------

DARSHAN_VERSION="3.4.6"
echo "Installing Darshan ${DARSHAN_VERSION}..."

# Download from a GCS cache if one is configured (primary), fallback to ANL FTP.
# CESM_GCS_BUCKET is optional — unset just means "always fetch upstream".
if [ -n "${CESM_GCS_BUCKET:-}" ] && command -v gsutil &>/dev/null; then
    gsutil cp "gs://${CESM_GCS_BUCKET}/tools/darshan-${DARSHAN_VERSION}.tar.gz" /tmp/darshan.tar.gz 2>/dev/null || true
fi
if [ ! -f /tmp/darshan.tar.gz ]; then
    curl -fsSL "https://web.cels.anl.gov/projects/darshan/releases/darshan-${DARSHAN_VERSION}.tar.gz" -o /tmp/darshan.tar.gz
fi

cd /tmp && tar xzf darshan.tar.gz

# Generate configure scripts (Darshan 3.4.x ships without them)
cd "darshan-${DARSHAN_VERSION}"
dnf install -y autoconf automake libtool 2>/dev/null || true
bash prepare.sh

# Build darshan-runtime with MPI support (Intel MPI + base GCC 11.5)
cd darshan-runtime
source /opt/intel/mpi/latest/env/vars.sh
CC=mpicc ./configure \
    --with-log-path=/shared/cesm/logs/darshan \
    --with-jobid-env=SLURM_JOB_ID \
    --with-mem-align=8
make -j"$(nproc)" && make install

# Build darshan-util (log parser for post-mortem analysis)
cd ../darshan-util
./configure
make -j"$(nproc)" && make install
ldconfig

echo "Darshan ${DARSHAN_VERSION} installed (runtime + util)"
echo "Darshan install complete."
