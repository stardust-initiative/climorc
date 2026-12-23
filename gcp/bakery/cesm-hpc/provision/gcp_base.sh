#!/bin/bash
# =============================================================================
# GCP Base Setup Script
# =============================================================================
# GCP-specific base setup including:
#   - Google Cloud Ops Agent installation
#   - Metadata configuration
#   - Base packages for Rocky Linux 9
#
# Usage: sudo ./gcp_base.sh
# =============================================================================

set -euo pipefail

echo "================================================"
echo "GCP Base Setup for CESM Cluster"
echo "================================================"

# -----------------------------------------------------------------------------
# Wait for Base Image Package Operations
# -----------------------------------------------------------------------------

# The SchedMD base image runs dnf operations on first boot (google_install_integ_tests,
# google_osconfig_agent, etc). We must wait for ALL of these to complete.
# Using the dnf lock file is the most reliable approach.
echo "Waiting for any running package manager operations to complete..."
MAX_WAIT=300
WAITED=0
while [ -f /var/run/dnf.pid ] || [ -f /var/cache/dnf/metadata_lock.pid ] || pgrep -x dnf > /dev/null 2>&1 || pgrep -x rpm > /dev/null 2>&1 || pgrep -x yum > /dev/null 2>&1; do
    if [ $WAITED -ge $MAX_WAIT ]; then
        echo "WARNING: Waited ${MAX_WAIT}s for package manager, proceeding anyway"
        break
    fi
    echo "  Package manager still running, waiting 5 seconds... (${WAITED}s elapsed)"
    sleep 5
    WAITED=$((WAITED + 5))
done
# Extra safety: wait for any google-specific post-install scripts
sleep 10
echo "Package manager is free (waited ${WAITED}s + 10s safety margin)"

# Clean package cache to avoid stale cached RPMs from base image operations
dnf clean all

# -----------------------------------------------------------------------------
# Pin the bootable kernel to the base image's own series (issue #91 image rebuild)
# -----------------------------------------------------------------------------
# The base image's lustre-client DKMS module is built for the kernel series that
# image ships, and only that series. An unpinned `dnf install` pulls a newer
# kernel from the rolling repos; that kernel becomes default-boot, but
# lustre-client cannot build against it, so the /shared Lustre mount fails on the
# controller AND compute nodes. releasever can't be pinned (the ciq-sigcloud-next
# repo is rolling and 404s on older minors), so instead exclude the bootable-kernel
# packages and keep the kernel the image already boots. kernel-devel/headers are
# intentionally left installable so lustre DKMS still has its build deps.
# pin_boot_kernel.sh (the next provisioner) re-asserts that series as the default
# boot entry, as a guard against any newer kernel pre-staged in the base image.
#
# (#239) The base moved 9.7 -> 9.8. As of
# slurm-gcp-6-12-hpc-rocky-linux-9-20260812 the series is el9_8 and lustre-client
# is 2.14.0_ddn256, prebuilt for that kernel. The series lives in ONE place --
# the boot_kernel_series Packer variable -- so it is deliberately not named here.
printf 'exclude=kernel kernel-core kernel-modules kernel-modules-core\n' >> /etc/dnf/dnf.conf

# -----------------------------------------------------------------------------
# No automatic package updates: a node's packages are the image's
# -----------------------------------------------------------------------------
# Rocky's dnf-makecache timer and the base image's dnf-automatic timer (with
# apply_updates = yes) ran on compute nodes in the middle of CESM jobs: CPU and
# disk spent on dnf, and packages that could change under a running model. Nobody
# can tell whether a mid-job update changed a run's performance or results, so no
# node updates itself: every node runs exactly the packages its image was built
# with. The cost: security fixes reach a cluster only when the image is rebuilt
# (`climorc gcp image build`) and the cluster redeployed onto it. Masked rather
# than disabled, so installing or updating dnf-automatic cannot re-enable them.
# AWS needs nothing: ParallelCluster already turns off Ubuntu's unattended upgrades.
AUTO_UPDATE_TIMERS="dnf-makecache.timer dnf-automatic.timer dnf-automatic-install.timer dnf-automatic-download.timer dnf-automatic-notifyonly.timer"
for timer in ${AUTO_UPDATE_TIMERS}; do
    systemctl disable --now "${timer}" 2>/dev/null || true
    systemctl mask "${timer}"
done
for timer in ${AUTO_UPDATE_TIMERS}; do
    state=$(systemctl is-enabled "${timer}" 2>/dev/null || true)
    if [ "${state}" != "masked" ]; then
        echo "ERROR: ${timer} is '${state}', expected masked" >&2
        exit 1
    fi
done
echo "Automatic package updates masked: ${AUTO_UPDATE_TIMERS}"

# -----------------------------------------------------------------------------
# Install Base Packages
# -----------------------------------------------------------------------------

echo "Installing base packages..."

# Enable EPEL repository
dnf install -y epel-release

# Install essential packages
dnf install -y \
    git \
    wget \
    curl \
    vim \
    htop \
    tmux \
    tree \
    jq \
    unzip \
    tar \
    bzip2 \
    patch \
    make \
    cmake \
    gcc \
    gcc-c++ \
    gcc-gfortran \
    python3 \
    python3-pip \
    python3-devel \
    perl \
    perl-XML-LibXML \
    tcsh \
    zlib-devel \
    openblas-devel \
    openssl-devel \
    libxml2-devel \
    environment-modules \
    subversion

# Base-system GCC/gfortran 11.5 (Rocky 9 default toolchain).
# Deliberately the base-system 11.5, NOT a gcc-toolset SCL:
#   * Toolchain parity with AWS (gfortran 11.4, clean) for cross-cloud FP
#     behavior (issue #91); 11.5 is the closest available match.
#   * Avoids the gfortran-13 codegen regression that whole-block-NaN-crashes
#     CARMA column physics on h4d (Zen 5); gcc-toolset-11 is not available
#     in Rocky/EPEL (only 12/14), so base 11.5 is the AWS-parity compiler.
#   * Base gcc uses base binutils + /usr/lib64 — no gcc-toolset LIBCTF_1.1/ld
#     LD_LIBRARY_PATH workaround needed (see config_machines_h4d.xml).
dnf install -y \
    gcc \
    gcc-c++ \
    gcc-gfortran

# Ensure 'python' command exists (Rocky has python3 but no bare 'python' by default)
alternatives --set python /usr/bin/python3 2>/dev/null || ln -sf /usr/bin/python3 /usr/local/bin/python

echo "Base packages installed (GCC $(gcc --version | head -1))"

# -----------------------------------------------------------------------------
# Pinned CMake (CESM 2.1.5 / PIO1 compatibility)
# -----------------------------------------------------------------------------
# Rocky 9's distro CMake (3.31.x) infinite-loops while configuring CESM 2.1.5's
# PIO1 CMake modules (the build hangs forever with cmake spinning in userspace).
# Install a known-good CMake 3.26.4 into /opt and put it first on PATH for CESM
# builds (config_machines.xml prepends /opt/cmake-3.26.4/bin). Self-contained
# binary tarball — no extra deps. (issue #91 Rocky 9 bring-up.)
CMAKE_PINNED_VERSION="3.26.4"
CMAKE_PINNED_DIR="/opt/cmake-${CMAKE_PINNED_VERSION}"
if [ ! -x "${CMAKE_PINNED_DIR}/bin/cmake" ]; then
    echo "Installing pinned CMake ${CMAKE_PINNED_VERSION} to ${CMAKE_PINNED_DIR}..."
    curl -fsSL -o /tmp/cmake-pinned.tar.gz \
        "https://github.com/Kitware/CMake/releases/download/v${CMAKE_PINNED_VERSION}/cmake-${CMAKE_PINNED_VERSION}-linux-x86_64.tar.gz"
    mkdir -p "${CMAKE_PINNED_DIR}"
    tar xzf /tmp/cmake-pinned.tar.gz -C "${CMAKE_PINNED_DIR}" --strip-components=1
    rm -f /tmp/cmake-pinned.tar.gz
    echo "Pinned CMake: $(${CMAKE_PINNED_DIR}/bin/cmake --version | head -1)"
fi

# -----------------------------------------------------------------------------
# Install Intel MPI 2021
# -----------------------------------------------------------------------------
# The HPC VM base image includes the google_install_intelmpi script.
# Intel MPI is the Google-supported MPI for GCP HPC instances, with proper
# Slurm PMI integration and libfabric support for Cloud RDMA (H4D).

echo "Installing Intel MPI 2021..."

if command -v google_install_intelmpi &>/dev/null; then
    google_install_intelmpi --impi_2021
    echo "Intel MPI 2021 installed to /opt/intel/"

    # Verify installation
    if [ -x /opt/intel/mpi/latest/bin/mpicc ]; then
        echo "  mpicc: $(/opt/intel/mpi/latest/bin/mpicc --version 2>&1 | head -1)"
        echo "  mpif90: $(/opt/intel/mpi/latest/bin/mpif90 --version 2>&1 | head -1)"
    else
        echo "ERROR: Intel MPI installation failed - mpicc not found"
        exit 1
    fi
else
    echo "ERROR: google_install_intelmpi not found. Is this an HPC VM image?"
    exit 1
fi

# -----------------------------------------------------------------------------
# Install Google Cloud Ops Agent
# -----------------------------------------------------------------------------

echo "Installing Google Cloud Ops Agent..."

# Remove legacy monitoring/logging agents that conflict with ops-agent
for pkg in stackdriver-agent google-fluentd; do
    if rpm -q "$pkg" &>/dev/null; then
        echo "Removing legacy $pkg (conflicts with ops-agent)..."
        dnf remove -y "$pkg"
    fi
done

# Download and run the installation script
curl -sSO https://dl.google.com/cloudagents/add-google-cloud-ops-agent-repo.sh
bash add-google-cloud-ops-agent-repo.sh --also-install
rm -f add-google-cloud-ops-agent-repo.sh

# Enable and start the agent
systemctl enable google-cloud-ops-agent
systemctl start google-cloud-ops-agent

echo "Google Cloud Ops Agent installed and started"

# -----------------------------------------------------------------------------
# Configure Ops Agent for Slurm Monitoring
# -----------------------------------------------------------------------------

echo "Configuring Ops Agent for Slurm monitoring..."

# Write main config.yaml with the structure that Slurm's setup.py expects.
# setup.py modifies this file at boot to add cluster info processors and
# update log paths. It expects: logging.receivers.{setup,slurm,syslog},
# logging.processors, logging.service.pipelines.{slurmlog_pipeline,slurmlog2_pipeline}.
cat > /etc/google-cloud-ops-agent/config.yaml << 'EOF'
logging:
  receivers:
    syslog:
      type: files
      include_paths:
        - /var/log/messages
        - /var/log/syslog
    setup:
      type: files
      include_paths:
        - /var/log/slurm/setup.log
    slurm:
      type: files
      include_paths:
        - /var/log/slurm/*.log
      record_log_file_path: true
  processors: {}
  service:
    pipelines:
      slurmlog_pipeline:
        receivers: [slurm]
        processors: []
      slurmlog2_pipeline:
        receivers: [setup]
        processors: []
      default_pipeline:
        receivers: [syslog]
metrics:
  receivers:
    hostmetrics:
      type: hostmetrics
      collection_interval: 60s
  service:
    pipelines:
      default_pipeline:
        receivers: [hostmetrics]
EOF

# CESM files (CaseStatus, timing, run logs) are NOT shipped by the Ops Agent: every
# node sees /shared, so each one would ship the same files again. The controller's
# OpenTelemetry collector ships them once, structured (shared/observability).

# Restart the agent to apply configuration
systemctl restart google-cloud-ops-agent

echo "Ops Agent configured for Slurm monitoring"

# -----------------------------------------------------------------------------
# Configure Metadata
# -----------------------------------------------------------------------------

echo "Configuring GCP metadata..."

# Create a script to fetch and display metadata
cat > /usr/local/bin/gcp-metadata << 'EOF'
#!/bin/bash
# Fetch GCP instance metadata

METADATA_URL="http://169.254.169.254/computeMetadata/v1"
HEADER="Metadata-Flavor: Google"

echo "=== GCP Instance Metadata ==="
echo "Project ID: $(curl -s -H "$HEADER" "$METADATA_URL/project/project-id")"
echo "Zone: $(curl -s -H "$HEADER" "$METADATA_URL/instance/zone" | cut -d'/' -f4)"
echo "Machine Type: $(curl -s -H "$HEADER" "$METADATA_URL/instance/machine-type" | cut -d'/' -f4)"
echo "Instance Name: $(curl -s -H "$HEADER" "$METADATA_URL/instance/name")"
echo "Instance ID: $(curl -s -H "$HEADER" "$METADATA_URL/instance/id")"
echo "Internal IP: $(curl -s -H "$HEADER" "$METADATA_URL/instance/network-interfaces/0/ip")"
echo ""
echo "Service Account: $(curl -s -H "$HEADER" "$METADATA_URL/instance/service-accounts/default/email")"
EOF

chmod +x /usr/local/bin/gcp-metadata

echo "GCP metadata script installed at /usr/local/bin/gcp-metadata"

# -----------------------------------------------------------------------------
# Configure System Limits
# -----------------------------------------------------------------------------

echo "Configuring system limits for HPC workloads..."

# Set file descriptor limits
cat >> /etc/security/limits.conf << 'EOF'

# CESM HPC limits
*               soft    nofile          65536
*               hard    nofile          65536
*               soft    nproc           65536
*               hard    nproc           65536
*               soft    memlock         unlimited
*               hard    memlock         unlimited
*               soft    stack           unlimited
*               hard    stack           unlimited
EOF

# Configure sysctl for HPC
cat > /etc/sysctl.d/99-cesm-hpc.conf << 'EOF'
# Network tuning for HPC
net.core.rmem_max = 16777216
net.core.wmem_max = 16777216
net.core.rmem_default = 16777216
net.core.wmem_default = 16777216
net.core.optmem_max = 16777216
net.ipv4.tcp_rmem = 4096 87380 16777216
net.ipv4.tcp_wmem = 4096 65536 16777216
net.core.netdev_max_backlog = 30000

# Memory tuning
vm.swappiness = 10
vm.dirty_ratio = 40
vm.dirty_background_ratio = 10
EOF

# Apply sysctl settings
sysctl -p /etc/sysctl.d/99-cesm-hpc.conf

echo "System limits configured"

# -----------------------------------------------------------------------------
# Summary
# -----------------------------------------------------------------------------
# The boot-kernel pin and its lustre.ko check run next, as their own
# provisioner (pin_boot_kernel.sh), and report their own outcome.

echo ""
echo "================================================"
echo "GCP Base Setup Complete"
echo "================================================"
echo ""
echo "Installed:"
echo "  - Base development packages"
echo "  - Google Cloud Ops Agent"
echo "  - Slurm log monitoring"
echo "  - GCP metadata utility (/usr/local/bin/gcp-metadata)"
echo "  - HPC-optimized system limits"
echo "  - Kernel upgrades excluded from dnf (pin follows in pin_boot_kernel.sh)"
echo "  - Automatic package updates masked (security fixes come with a new image)"
echo ""
