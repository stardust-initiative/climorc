#!/bin/bash
# shellcheck disable=SC2188  # bare `> file` truncations are deliberate (wiping logs/keys for AMI hygiene)
# =============================================================================
# AWS ParallelCluster AMI Cleanup Script
# =============================================================================
# This script prepares a custom AMI for use with AWS ParallelCluster by
# cleaning up instance-specific data and stopping services that should not
# persist across instance launches.
#
# IMPORTANT: This script must be run as the LAST step before creating the AMI.
#
# Reference: AWS ParallelCluster Custom AMI Guide
# https://docs.aws.amazon.com/parallelcluster/latest/ug/building-custom-ami-v3.html
# =============================================================================

set -euo pipefail

echo "=== Starting ParallelCluster AMI Cleanup ==="

# -----------------------------------------------------------------------------
# Stop ParallelCluster Services
# -----------------------------------------------------------------------------
echo "Stopping ParallelCluster services..."

# Stop clustermgtd if running
systemctl stop clustermgtd 2>/dev/null || true

# Stop slurmd if running
systemctl stop slurmd 2>/dev/null || true

# Stop supervisord (manages ParallelCluster daemons)
systemctl stop supervisord 2>/dev/null || true

# Stop cfn-hup (CloudFormation helper)
systemctl stop cfn-hup 2>/dev/null || true

# -----------------------------------------------------------------------------
# Clean ParallelCluster Configuration
# -----------------------------------------------------------------------------
echo "Cleaning ParallelCluster configuration..."

# Remove cluster-specific configuration
rm -rf /etc/parallelcluster/cfnconfig 2>/dev/null || true
rm -rf /var/spool/parallelcluster/* 2>/dev/null || true

# Clean Slurm state
rm -rf /var/spool/slurm/* 2>/dev/null || true
rm -f /var/log/slurm/* 2>/dev/null || true

# Clean Munge key (will be regenerated per cluster)
rm -f /etc/munge/munge.key 2>/dev/null || true
rm -rf /var/lib/munge/* 2>/dev/null || true
rm -rf /var/log/munge/* 2>/dev/null || true

# -----------------------------------------------------------------------------
# Clean SSH Keys and Host Data
# -----------------------------------------------------------------------------
echo "Cleaning SSH and host-specific data..."

# Remove SSH host keys (will be regenerated on first boot)
rm -f /etc/ssh/ssh_host_*

# Clean authorized keys for default user (keeps structure, removes keys)
# Support both Ubuntu (ubuntu) and Amazon Linux (ec2-user)
for user in ubuntu ec2-user; do
    if [ -d "/home/${user}/.ssh" ]; then
        > /home/${user}/.ssh/authorized_keys 2>/dev/null || true
        chmod 600 /home/${user}/.ssh/authorized_keys 2>/dev/null || true
        chown ${user}:${user} /home/${user}/.ssh/authorized_keys 2>/dev/null || true
    fi
done

# Remove root authorized keys
> /root/.ssh/authorized_keys 2>/dev/null || true

# Clean known_hosts
rm -f /home/ubuntu/.ssh/known_hosts 2>/dev/null || true
rm -f /home/ec2-user/.ssh/known_hosts 2>/dev/null || true
rm -f /root/.ssh/known_hosts 2>/dev/null || true

# -----------------------------------------------------------------------------
# Clean Instance Identity Data
# -----------------------------------------------------------------------------
echo "Cleaning instance identity data..."

# Remove machine-id (will be regenerated)
> /etc/machine-id

# Clean cloud-init data for fresh initialization
rm -rf /var/lib/cloud/instances/*
rm -rf /var/lib/cloud/instance
rm -rf /var/lib/cloud/data/*
rm -f /var/lib/cloud/sem/*

# Clean cloud-init logs
rm -f /var/log/cloud-init*.log

# -----------------------------------------------------------------------------
# Clean System Logs
# -----------------------------------------------------------------------------
echo "Cleaning system logs..."

# Clean general logs
find /var/log -type f -name "*.log" -exec truncate -s 0 {} \;
find /var/log -type f -name "*.gz" -delete
find /var/log -type f -name "*.old" -delete
find /var/log -type f -name "*.[0-9]" -delete

# Clean specific logs
> /var/log/messages 2>/dev/null || true
> /var/log/secure 2>/dev/null || true
> /var/log/maillog 2>/dev/null || true
> /var/log/cron 2>/dev/null || true
> /var/log/lastlog 2>/dev/null || true
> /var/log/wtmp 2>/dev/null || true
> /var/log/btmp 2>/dev/null || true

# Clean journal logs
journalctl --rotate 2>/dev/null || true
journalctl --vacuum-time=1s 2>/dev/null || true

# -----------------------------------------------------------------------------
# Clean Temporary Files
# -----------------------------------------------------------------------------
echo "Cleaning temporary files..."

# Clean tmp directories
rm -rf /tmp/*
rm -rf /var/tmp/*

# Clean package manager cache (support both apt and yum)
if command -v apt-get &> /dev/null; then
    apt-get clean
    rm -rf /var/cache/apt/archives/*
elif command -v yum &> /dev/null; then
    yum clean all
    rm -rf /var/cache/yum/*
fi

# Clean pip cache
rm -rf /root/.cache/pip
rm -rf /home/ubuntu/.cache/pip 2>/dev/null || true
rm -rf /home/ec2-user/.cache/pip 2>/dev/null || true

# -----------------------------------------------------------------------------
# Clean Bash History
# -----------------------------------------------------------------------------
echo "Cleaning shell history..."

# Clean bash history
> /root/.bash_history 2>/dev/null || true
> /home/ubuntu/.bash_history 2>/dev/null || true
> /home/ec2-user/.bash_history 2>/dev/null || true
history -c 2>/dev/null || true

# -----------------------------------------------------------------------------
# Clean Network Configuration
# -----------------------------------------------------------------------------
echo "Cleaning network configuration..."

# Remove udev rules for network interfaces (will be regenerated)
rm -f /etc/udev/rules.d/70-persistent-net.rules 2>/dev/null || true

# Clean DHCP leases
rm -f /var/lib/dhclient/*

# -----------------------------------------------------------------------------
# Verify Cleanup
# -----------------------------------------------------------------------------
echo "Verifying cleanup..."

# Check that critical files are cleaned
if [ -f /etc/ssh/ssh_host_rsa_key ]; then
    echo "WARNING: SSH host keys still present"
fi

if [ -s /etc/machine-id ]; then
    echo "WARNING: machine-id not empty"
fi

# -----------------------------------------------------------------------------
# Final Steps
# -----------------------------------------------------------------------------
echo "Final cleanup steps..."

# Sync filesystem
sync

echo "=== ParallelCluster AMI Cleanup Complete ==="
echo "The instance is now ready for AMI creation."
