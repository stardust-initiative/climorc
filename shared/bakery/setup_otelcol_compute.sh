#!/bin/bash
# =============================================================================
# OTel Collector Init for Compute Nodes
# =============================================================================
# Runs at boot via systemd on ALL nodes. On head nodes / controllers it exits
# immediately (the Ansible observability roles configure them). On compute nodes it:
#   1. Waits for /shared to be mounted
#   2. Waits for /shared/.otelcol-env (written by head node)
#   3. Copies credentials and config to local paths
#   4. Starts otelcol-contrib
#
# Installed as otelcol-compute-init.service by install_observability.sh.
# =============================================================================

set -euo pipefail

# Head nodes / controllers are configured by the Ansible observability roles instead.
# Detect role using cloud-specific metadata, falling back to scontrol.
ROLE=""
# GCP: instance metadata has slurm_instance_role
ROLE=$(curl -sf --connect-timeout 1 -H 'Metadata-Flavor: Google' \
  http://169.254.169.254/computeMetadata/v1/instance/attributes/slurm_instance_role 2>/dev/null || echo "")
# AWS: scontrol works on head node at boot (Slurm is already running)
if [ -z "$ROLE" ] && scontrol show config &>/dev/null 2>&1; then
    ROLE="controller"
fi
if [ "$ROLE" = "controller" ]; then
    echo "Controller/head node detected — skipping compute init (configured by Ansible)"
    exit 0
fi

echo "Compute node: initializing OTel Collector..."

# Wait for shared filesystem (max 5 minutes)
WAIT=300
while [ ! -d /shared ] && [ $WAIT -gt 0 ]; do
    sleep 5
    WAIT=$((WAIT - 5))
done

if [ ! -d /shared ]; then
    echo "ERROR: /shared not mounted after 5 minutes — skipping observability"
    exit 0
fi

# Wait for head node to write credentials (max 5 minutes)
WAIT=300
while [ ! -f /shared/.otelcol-env ] && [ $WAIT -gt 0 ]; do
    echo "Waiting for /shared/.otelcol-env (head node writes this)..."
    sleep 10
    WAIT=$((WAIT - 10))
done

if [ ! -f /shared/.otelcol-env ]; then
    echo "WARNING: /shared/.otelcol-env not found — observability disabled"
    exit 0
fi

# Copy credentials
cp /shared/.otelcol-env /etc/default/otelcol
chmod 600 /etc/default/otelcol

# Copy compute config
if [ -f /shared/.otelcol-config/compute.yaml ]; then
    mkdir -p /etc/otelcol
    cp /shared/.otelcol-config/compute.yaml /etc/otelcol/config.yaml
fi

# Start OTel Collector
if [ -f /etc/otelcol/config.yaml ]; then
    systemctl start otelcol-contrib 2>/dev/null || true
    echo "Started otelcol-contrib on compute node"
fi
