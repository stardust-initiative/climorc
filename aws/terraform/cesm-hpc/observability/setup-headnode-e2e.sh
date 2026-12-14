#!/bin/bash
# =============================================================================
# E2E Observability Setup — Run on AWS head node via SSM
# =============================================================================
# Self-contained script that installs + configures + starts the full
# observability stack. For validation only — production setup will be
# baked into the AMI.
#
# Usage (via SSM from local machine):
#   climorc aws cesm ssh
#   sudo CLUSTER_NAME=<cluster_name> bash /tmp/setup-headnode-e2e.sh
# =============================================================================

set -euo pipefail

# Required up front, before anything is installed: the name metrics are labelled with.
: "${CLUSTER_NAME:?set CLUSTER_NAME to the name of this cluster, e.g. cesm-<code><zone>-<env>}"

echo "=== E2E Observability Setup ==="

# -----------------------------------------------------------------------------
# 1. Install otelcol-contrib
# -----------------------------------------------------------------------------

OTELCOL_VERSION="0.148.0"
if ! command -v otelcol-contrib &>/dev/null; then
    echo "[1/5] Installing otelcol-contrib ${OTELCOL_VERSION}..."
    curl -fsSLo /tmp/otelcol-contrib.deb \
      "https://github.com/open-telemetry/opentelemetry-collector-releases/releases/download/v${OTELCOL_VERSION}/otelcol-contrib_${OTELCOL_VERSION}_linux_amd64.deb"
    dpkg -i /tmp/otelcol-contrib.deb
    rm -f /tmp/otelcol-contrib.deb
else
    echo "[1/5] otelcol-contrib already installed"
fi

# Systemd override
mkdir -p /etc/systemd/system/otelcol-contrib.service.d
cat > /etc/systemd/system/otelcol-contrib.service.d/override.conf <<'EOF'
[Service]
EnvironmentFile=-/etc/default/otelcol
ExecStart=
ExecStart=/usr/bin/otelcol-contrib --config /etc/otelcol/config.yaml
EOF

# -----------------------------------------------------------------------------
# 2. Install prometheus-slurm-exporter
# -----------------------------------------------------------------------------

SLURM_EXPORTER_VERSION="1.8.0"
if ! command -v prometheus-slurm-exporter &>/dev/null; then
    echo "[2/5] Installing prometheus-slurm-exporter ${SLURM_EXPORTER_VERSION}..."
    curl -fsSLo /tmp/slurm-exporter.deb \
      "https://github.com/rivosinc/prometheus-slurm-exporter/releases/download/v${SLURM_EXPORTER_VERSION}/prometheus-slurm-exporter_${SLURM_EXPORTER_VERSION}_linux_amd64.deb"
    dpkg -i /tmp/slurm-exporter.deb
    rm -f /tmp/slurm-exporter.deb
else
    echo "[2/5] prometheus-slurm-exporter already installed"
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
# 3. Install GPTL timing parser
# -----------------------------------------------------------------------------

echo "[3/5] Installing GPTL timing parser..."

cat > /usr/local/bin/parse-cesm-timing <<'SCRIPT'
#!/bin/bash
CASES_DIR="/shared/cesm/cases"
TEXTFILE_DIR="/var/lib/otelcol/textfile_collector"
mkdir -p "$TEXTFILE_DIR"

for timing_file in "$CASES_DIR"/*/timing/cesm_timing.*; do
    [ -f "$timing_file" ] || continue
    case_name=$(echo "$timing_file" | sed 's|.*/cases/\([^/]*\)/.*|\1|')

    awk -v cn="$case_name" '
        /^\s+TOT Run Time/ { printf "cesm_total_walltime{case=\"%s\"} %s\n", cn, $4 }
        /^\s+ATM Run Time/ { printf "cesm_component_walltime{case=\"%s\",component=\"atm\"} %s\n", cn, $4 }
        /^\s+LND Run Time/ { printf "cesm_component_walltime{case=\"%s\",component=\"lnd\"} %s\n", cn, $4 }
        /^\s+ICE Run Time/ { printf "cesm_component_walltime{case=\"%s\",component=\"ice\"} %s\n", cn, $4 }
        /^\s+OCN Run Time/ { printf "cesm_component_walltime{case=\"%s\",component=\"ocn\"} %s\n", cn, $4 }
        /^\s+CPL Run Time/ { printf "cesm_component_walltime{case=\"%s\",component=\"cpl\"} %s\n", cn, $4 }
        /^\s+ROF Run Time/ { printf "cesm_component_walltime{case=\"%s\",component=\"rof\"} %s\n", cn, $4 }
        /^\s+GLC Run Time/ { printf "cesm_component_walltime{case=\"%s\",component=\"glc\"} %s\n", cn, $4 }
    ' "$timing_file" > "$TEXTFILE_DIR/cesm_timing_${case_name}.prom"
done
SCRIPT
chmod +x /usr/local/bin/parse-cesm-timing

cat > /etc/cron.d/cesm-timing <<'CRON'
*/5 * * * * root /usr/local/bin/parse-cesm-timing 2>/dev/null
CRON

# Run it once now to generate initial metrics
/usr/local/bin/parse-cesm-timing 2>/dev/null || true

# -----------------------------------------------------------------------------
# 4. Write ClickHouse credentials
# -----------------------------------------------------------------------------

echo "[4/5] Configuring ClickHouse credentials..."

# The instance's own region (IMDSv2, else v1); AWS_REGION in the env wins.
IMDS_TOKEN=$(curl -sf -X PUT --connect-timeout 2 -H "X-aws-ec2-metadata-token-ttl-seconds: 60" \
  http://169.254.169.254/latest/api/token 2>/dev/null || true)
IMDS_REGION=$(curl -sf --connect-timeout 2 ${IMDS_TOKEN:+-H "X-aws-ec2-metadata-token: ${IMDS_TOKEN}"} \
  http://169.254.169.254/latest/meta-data/placement/region 2>/dev/null || true)
AWS_REGION="${AWS_REGION:-${IMDS_REGION}}"
: "${AWS_REGION:?no region from instance metadata; set AWS_REGION}"
CH_CREDS=$(aws secretsmanager get-secret-value \
  --secret-id clickhouse-credentials \
  --region "$AWS_REGION" \
  --query SecretString \
  --output text 2>/dev/null || echo "")

if [ -z "$CH_CREDS" ]; then
    echo "ERROR: Could not fetch clickhouse-credentials from Secrets Manager"
    exit 1
fi

CLICKHOUSE_ENDPOINT=$(echo "$CH_CREDS" | python3 -c "import sys,json; print(json.load(sys.stdin)['endpoint'])")
CLICKHOUSE_USER=$(echo "$CH_CREDS" | python3 -c "import sys,json; print(json.load(sys.stdin)['user'])")
CLICKHOUSE_PASSWORD=$(echo "$CH_CREDS" | python3 -c "import sys,json; print(json.load(sys.stdin)['password'])")

cat > /etc/default/otelcol <<EOF
CLICKHOUSE_ENDPOINT=${CLICKHOUSE_ENDPOINT}
CLICKHOUSE_USER=${CLICKHOUSE_USER}
CLICKHOUSE_PASSWORD=${CLICKHOUSE_PASSWORD}
CLUSTER_NAME=${CLUSTER_NAME}
EOF
chmod 600 /etc/default/otelcol

# -----------------------------------------------------------------------------
# 5. Write OTel Collector config (embedded, head-node)
# -----------------------------------------------------------------------------

echo "[5/5] Writing OTel Collector config..."

mkdir -p /etc/otelcol
mkdir -p /var/lib/otelcol/textfile_collector

cat > /etc/otelcol/config.yaml <<'OTELCONFIG'
receivers:
  hostmetrics:
    collection_interval: 15s
    scrapers:
      cpu: {}
      memory: {}
      disk: {}
      filesystem: {}
      load: {}
      network: {}

  prometheus/slurm:
    config:
      scrape_configs:
        - job_name: slurm
          scrape_interval: 30s
          static_configs:
            - targets: ["localhost:9341"]

  filelog/slurm:
    include:
      - /var/log/slurm/*.log
    resource:
      job: slurm
    operators:
      - type: filter
        id: drop_slurmsync
        expr: 'body matches "installing custom script:"'

  filelog/cesm_casestatus:
    include:
      - /shared/cesm/cases/*/CaseStatus
    resource:
      job: cesm_casestatus
    operators:
      - type: filter
        id: drop_separators
        expr: 'body matches "^\\s*-+\\s*$"'
      - type: regex_parser
        regex: '^(?P<timestamp>\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}): (?P<event>\S+) (?P<status>\S+)\s*(?P<details>.*)?$'
        timestamp:
          parse_from: attributes.timestamp
          layout: "%Y-%m-%d %H:%M:%S"

  filelog/cesm_logs:
    include:
      - /shared/cesm/logs/*.log
      - /var/log/cesm-init.log
    resource:
      job: cesm

  filelog/syslog:
    include:
      - /var/log/syslog
    resource:
      job: syslog

processors:
  resource:
    attributes:
      - key: cluster
        value: "${env:CLUSTER_NAME}"
        action: upsert
      - key: cloud
        value: aws
        action: upsert
      - key: role
        value: head-node
        action: upsert

  batch:
    send_batch_size: 1000
    timeout: 10s

exporters:
  clickhouse:
    endpoint: "${env:CLICKHOUSE_ENDPOINT}"
    username: "${env:CLICKHOUSE_USER}"
    password: "${env:CLICKHOUSE_PASSWORD}"
    database: default
    async_insert: true
    compress: lz4
    create_schema: true
    ttl: 2160h
    retry_on_failure:
      enabled: true
      initial_interval: 5s
      max_interval: 30s
      max_elapsed_time: 300s

service:
  pipelines:
    metrics:
      receivers: [hostmetrics, prometheus/slurm]
      processors: [resource, batch]
      exporters: [clickhouse]
    logs:
      receivers: [filelog/slurm, filelog/cesm_casestatus, filelog/cesm_logs, filelog/syslog]
      processors: [resource, batch]
      exporters: [clickhouse]
OTELCONFIG

# -----------------------------------------------------------------------------
# Start everything
# -----------------------------------------------------------------------------

echo "Starting services..."
systemctl daemon-reload
systemctl enable --now slurm-exporter
systemctl enable --now otelcol-contrib

echo ""
echo "=== Checking service status ==="
echo ""
echo "--- slurm-exporter ---"
systemctl status slurm-exporter --no-pager -l 2>&1 | head -15
echo ""
echo "--- otelcol-contrib ---"
systemctl status otelcol-contrib --no-pager -l 2>&1 | head -15
echo ""

# Quick test: can slurm-exporter serve metrics?
echo "--- slurm-exporter metrics sample ---"
curl -sf localhost:9341/metrics 2>/dev/null | head -5 || echo "WARNING: slurm-exporter not responding on :9341 yet"
echo ""

# Check GPTL textfile output
echo "--- GPTL textfile metrics ---"
ls -la /var/lib/otelcol/textfile_collector/ 2>/dev/null || echo "No timing files yet"
echo ""

echo "=== Setup complete ==="
echo ""
echo "Next steps:"
echo "  1. Wait ~30s for data to flow"
echo "  2. Check ClickHouse: SELECT count() FROM otel_logs"
echo "  3. Check ClickHouse: SELECT count() FROM otel_metrics_gauge"
echo "  4. Check logs: journalctl -u otelcol-contrib -f"
