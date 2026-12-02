#!/bin/bash
# =============================================================================
# GCP Network Tuning for HPC (H4D Instances)
# =============================================================================
# Optimizes network settings for Cloud RDMA and high-performance MPI
# communication on H4D instances (AMD EPYC Turin with Cloud RDMA).
#
# Usage: sudo ./gcp_network_tuning.sh
# =============================================================================

set -euo pipefail

echo "================================================"
echo "GCP Network Tuning for HPC"
echo "================================================"

# -----------------------------------------------------------------------------
# Detect Instance Type
# -----------------------------------------------------------------------------

echo "Detecting instance type..."

# Get machine type from metadata
MACHINE_TYPE=$(curl -s -H "Metadata-Flavor: Google" \
    http://169.254.169.254/computeMetadata/v1/instance/machine-type 2>/dev/null \
    | cut -d'/' -f4 || echo "unknown")

echo "Machine type: ${MACHINE_TYPE}"

# Check if this is an H4D instance (supports Cloud RDMA)
if [[ "${MACHINE_TYPE}" == h4d-* ]]; then
    echo "H4D instance detected - enabling Cloud RDMA optimizations"
    HAS_RDMA=true
else
    echo "Non-H4D instance - applying standard network tuning"
    HAS_RDMA=false
fi

# -----------------------------------------------------------------------------
# Network Sysctl Tuning
# -----------------------------------------------------------------------------

echo "Applying network sysctl tuning..."

cat > /etc/sysctl.d/99-gcp-network.conf << 'EOF'
# =============================================================================
# GCP Network Tuning for HPC Workloads
# =============================================================================

# TCP Buffer Sizes (for large MPI messages)
net.core.rmem_max = 67108864
net.core.wmem_max = 67108864
net.core.rmem_default = 67108864
net.core.wmem_default = 67108864
net.ipv4.tcp_rmem = 4096 87380 67108864
net.ipv4.tcp_wmem = 4096 65536 67108864

# Network backlog (high packet rates)
net.core.netdev_max_backlog = 250000
net.core.netdev_budget = 600
net.core.netdev_budget_usecs = 8000

# TCP Performance
net.ipv4.tcp_timestamps = 1
net.ipv4.tcp_sack = 1
net.ipv4.tcp_low_latency = 1
net.ipv4.tcp_window_scaling = 1
net.ipv4.tcp_adv_win_scale = 1
net.ipv4.tcp_moderate_rcvbuf = 1

# Reduce latency
net.ipv4.tcp_fastopen = 3
net.ipv4.tcp_mtu_probing = 1

# Jumbo frames support
net.ipv4.ip_local_port_range = 1024 65535

# Connection tracking for HPC (many connections)
net.netfilter.nf_conntrack_max = 1048576
net.nf_conntrack_max = 1048576

# Memory pressure handling
net.ipv4.tcp_mem = 8388608 12582912 16777216
net.core.optmem_max = 25165824

# RDMA-specific tuning (if supported)
# These help with memory registration for RDMA
vm.zone_reclaim_mode = 0
EOF

# Apply sysctl settings
sysctl -p /etc/sysctl.d/99-gcp-network.conf || true

echo "Network sysctl settings applied"

# -----------------------------------------------------------------------------
# IRQ Affinity Tuning
# -----------------------------------------------------------------------------

echo "Configuring IRQ affinity for network devices..."

# Create IRQ affinity script
cat > /usr/local/bin/tune-irq-affinity << 'EOF'
#!/bin/bash
# Distribute network IRQs across CPU cores for better performance

# Find network interface IRQs (typically eth0 or ens*)
for iface in $(ls /sys/class/net/ | grep -E '^(eth|ens)'); do
    irq_dir="/sys/class/net/${iface}/device/msi_irqs"
    if [ -d "$irq_dir" ]; then
        cpu=0
        num_cpus=$(nproc)
        for irq in $(ls "$irq_dir" 2>/dev/null); do
            # Set affinity to specific CPU
            echo $cpu > /proc/irq/${irq}/smp_affinity_list 2>/dev/null || true
            cpu=$(( (cpu + 1) % num_cpus ))
        done
        echo "Configured IRQ affinity for ${iface}"
    fi
done
EOF

chmod +x /usr/local/bin/tune-irq-affinity

# Run IRQ tuning at boot
cat > /etc/systemd/system/irq-affinity.service << 'EOF'
[Unit]
Description=Tune IRQ affinity for network devices
After=network.target

[Service]
Type=oneshot
ExecStart=/usr/local/bin/tune-irq-affinity
RemainAfterExit=yes

[Install]
WantedBy=multi-user.target
EOF

systemctl daemon-reload
systemctl enable irq-affinity.service
/usr/local/bin/tune-irq-affinity || true

echo "IRQ affinity configured"

# -----------------------------------------------------------------------------
# Cloud RDMA Configuration (H4D instances only)
# -----------------------------------------------------------------------------

if [ "${HAS_RDMA}" = true ]; then
    echo "Configuring Cloud RDMA for H4D instances..."

    # Enable RDMA-related modules
    modprobe rdma_ucm 2>/dev/null || true
    modprobe ib_uverbs 2>/dev/null || true

    # Create RDMA configuration
    cat > /etc/rdma/rdma.conf << 'EOF'
# RDMA Configuration for GCP Cloud RDMA

# Load RDMA kernel modules
RDMA_LOAD_KERNEL_MODULES=yes

# Enable user-space RDMA
IPOIB_LOAD=no
SRP_LOAD=no
ISER_LOAD=no
RDS_LOAD=no
NFSoRDMA_LOAD=no
FIXUP_MTRR_REGS=no
EOF

    # Persist RDMA modules
    cat > /etc/modules-load.d/rdma.conf << 'EOF'
rdma_ucm
ib_uverbs
EOF

    echo "Cloud RDMA configured"
fi

# -----------------------------------------------------------------------------
# MPI Environment Configuration
# -----------------------------------------------------------------------------

echo "Configuring MPI environment for GCP..."

# Create MPI environment script
cat > /etc/profile.d/gcp-mpi.sh << 'EOF'
# GCP MPI Environment Configuration

# OpenMPI settings for GCP
export OMPI_MCA_btl="^openib,tcp"
export OMPI_MCA_pml=ob1
export OMPI_MCA_mtl=^mxm

# Memory settings for large jobs
export OMPI_MCA_mpi_leave_pinned=1
export OMPI_MCA_mpi_yield_when_idle=0

# Process binding (optimize for NUMA on H4D)
export OMPI_MCA_hwloc_base_binding_policy=core

# Disable UCX warnings
export UCX_LOG_LEVEL=error

# If Cloud RDMA is available (H4D instances)
if [ -d /sys/class/infiniband ]; then
    export OMPI_MCA_btl_openib_allow_ib=1
fi
EOF

chmod +x /etc/profile.d/gcp-mpi.sh

echo "MPI environment configured"

# -----------------------------------------------------------------------------
# NUMA Configuration
# -----------------------------------------------------------------------------

echo "Configuring NUMA settings..."

# Install numactl if not present
dnf install -y numactl || true

# Create NUMA-aware job helper script
cat > /usr/local/bin/run-numa-aware << 'EOF'
#!/bin/bash
# Run a command with optimal NUMA settings
# Usage: run-numa-aware <command>

# Get NUMA topology
NODES=$(numactl --hardware | grep "available:" | awk '{print $2}')

if [ "$NODES" -gt 1 ]; then
    echo "Running with NUMA-aware settings ($NODES nodes)"
    exec numactl --interleave=all "$@"
else
    exec "$@"
fi
EOF

chmod +x /usr/local/bin/run-numa-aware

echo "NUMA configuration complete"

# -----------------------------------------------------------------------------
# Summary
# -----------------------------------------------------------------------------

echo ""
echo "================================================"
echo "GCP Network Tuning Complete"
echo "================================================"
echo ""
echo "Applied optimizations:"
echo "  - Network sysctl tuning (buffer sizes, TCP performance)"
echo "  - IRQ affinity distribution"
if [ "${HAS_RDMA}" = true ]; then
echo "  - Cloud RDMA configuration (H4D instances)"
fi
echo "  - MPI environment (/etc/profile.d/gcp-mpi.sh)"
echo "  - NUMA-aware execution helper"
echo ""
echo "Helper commands:"
echo "  tune-irq-affinity     - Rebalance network IRQs"
echo "  run-numa-aware <cmd>  - Run with NUMA optimization"
echo ""
