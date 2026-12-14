#!/bin/bash
# =============================================================================
# E2E Observability Setup — Run on GCP controller via IAP SSH
# =============================================================================
# Self-contained script that installs + configures + starts the full
# observability stack. For validation only — production setup will be
# baked into the image.
#
# Usage:
#   gcloud compute scp this-script.sh CONTROLLER:~/setup-e2e.sh ...
#   gcloud compute ssh CONTROLLER ... --command "sudo DEPLOYMENT_NAME=<deployment> bash ~/setup-e2e.sh"
# =============================================================================

set -euo pipefail

# Required up front, before anything is installed: the name metrics are labelled with.
: "${DEPLOYMENT_NAME:?set DEPLOYMENT_NAME to the deployment name of this cluster, e.g. cesm-<code><zone>-dev}"

echo "=== E2E Observability Setup (GCP) ==="

# -----------------------------------------------------------------------------
# 1. Install otelcol-contrib
# -----------------------------------------------------------------------------

OTELCOL_VERSION="0.148.0"
if ! command -v otelcol-contrib &>/dev/null; then
    echo "[1/4] Installing otelcol-contrib ${OTELCOL_VERSION}..."
    dnf install -y \
      "https://github.com/open-telemetry/opentelemetry-collector-releases/releases/download/v${OTELCOL_VERSION}/otelcol-contrib_${OTELCOL_VERSION}_linux_amd64.rpm"
else
    echo "[1/4] otelcol-contrib already installed"
fi

# Systemd override
mkdir -p /etc/systemd/system/otelcol-contrib.service.d
cat > /etc/systemd/system/otelcol-contrib.service.d/override.conf <<'EOF'
[Service]
User=root
Group=root
EnvironmentFile=-/etc/default/otelcol
ExecStart=
ExecStart=/usr/bin/otelcol-contrib --config /etc/otelcol/config.yaml
EOF

# -----------------------------------------------------------------------------
# 2. Install prometheus-slurm-exporter
# -----------------------------------------------------------------------------

SLURM_EXPORTER_VERSION="1.8.0"
if ! command -v prometheus-slurm-exporter &>/dev/null; then
    echo "[2/4] Installing prometheus-slurm-exporter ${SLURM_EXPORTER_VERSION}..."
    dnf install -y \
      "https://github.com/rivosinc/prometheus-slurm-exporter/releases/download/v${SLURM_EXPORTER_VERSION}/prometheus-slurm-exporter_${SLURM_EXPORTER_VERSION}_linux_amd64.rpm"
else
    echo "[2/4] prometheus-slurm-exporter already installed"
fi

cat > /etc/systemd/system/slurm-exporter.service <<'EOF'
[Unit]
Description=Prometheus Slurm Exporter
After=slurmctld.service

[Service]
ExecStart=/usr/bin/prometheus-slurm-exporter
Restart=on-failure
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF

# -----------------------------------------------------------------------------
# 3. Configure ClickHouse credentials
# -----------------------------------------------------------------------------

echo "[3/4] Configuring ClickHouse credentials..."

GCP_PROJECT=$(curl -sf -H 'Metadata-Flavor: Google' http://169.254.169.254/computeMetadata/v1/project/project-id 2>/dev/null || echo "${CLIMORC_GCP_PROJECT:-}")

CH_CREDS=$(gcloud secrets versions access latest \
  --secret=clickhouse-credentials --project="$GCP_PROJECT" 2>/dev/null || echo "")

if [ -z "$CH_CREDS" ]; then
    echo "ERROR: Could not fetch clickhouse-credentials from Secret Manager"
    exit 1
fi

CLICKHOUSE_ENDPOINT=$(echo "$CH_CREDS" | python3 -c "import sys,json; print(json.load(sys.stdin)['endpoint'])")
CLICKHOUSE_USER=$(echo "$CH_CREDS" | python3 -c "import sys,json; print(json.load(sys.stdin)['user'])")
CLICKHOUSE_PASSWORD=$(echo "$CH_CREDS" | python3 -c "import sys,json; print(json.load(sys.stdin)['password'])")

cat > /etc/default/otelcol <<EOF
CLICKHOUSE_ENDPOINT=${CLICKHOUSE_ENDPOINT}
CLICKHOUSE_USER=${CLICKHOUSE_USER}
CLICKHOUSE_PASSWORD=${CLICKHOUSE_PASSWORD}
CLUSTER_NAME=${DEPLOYMENT_NAME}
CLOUD=gcp
EOF
chmod 600 /etc/default/otelcol

# -----------------------------------------------------------------------------
# 4. Download OTel config and start services
# -----------------------------------------------------------------------------

echo "[4/4] Downloading config and starting services..."

mkdir -p /etc/otelcol
GCS_BUCKET="${GCS_BUCKET:?set GCS_BUCKET to your CESM data bucket}"
gsutil -m cp "gs://${GCS_BUCKET}/config/observability/otelcol/*" /etc/otelcol/ 2>/dev/null || true

# Controller = head node
cp /etc/otelcol/head-node.yaml /etc/otelcol/config.yaml 2>/dev/null || true

systemctl daemon-reload
systemctl enable --now slurm-exporter
systemctl enable --now otelcol-contrib

echo ""
echo "=== Status ==="
systemctl is-active otelcol-contrib
systemctl is-active slurm-exporter
echo ""
echo "=== Done. Check ClickHouse in ~30s for cloud='gcp' data ==="
