#!/bin/bash
# cesm-mpirun — thin wrapper that binds Intel-MPI / libfabric to the GCP Cloud
# RDMA (Falcon / Intel IRDMA) fabric when it is present, then execs the real
# mpirun. Installed to /usr/local/bin/cesm-mpirun by the cesm-helpers role and
# referenced as the CESM <mpirun><executable> in config_machines_h4d.xml.
#
# Why this exists:
#   On GCP H4D nodes with a Cloud RDMA vNIC, Intel-MPI's automatic libfabric
#   provider selection picks `psm3`, which ABORTS on this fabric; with no
#   explicit setting it otherwise falls back to TCP — which makes multi-node
#   CESM runs SLOWER than single-node (negative scaling). Google's documented
#   H4D Intel-MPI path is the `verbs;ofi_rxm` provider. Slurm jobs do NOT source
#   /etc/profile.d (where the Cluster Toolkit writes these vars), so a wrapper
#   set as CESM's mpirun executable is the reliable way to deliver them to the
#   job environment; Intel-MPI then propagates them to all ranks.
#
# Runtime detection: the RDMA vars are correct ONLY where an IRDMA device
# exists, so we gate on /sys/class/infiniband/irdma*. On non-RDMA nodes (e.g. a
# fallback partition, or another cloud) the wrapper is a transparent pass-through
# to mpirun — safe to reference unconditionally.

# IB sysfs dir; overridable for tests (defaults to the real path).
IB_DIR="${CESM_MPIRUN_IB_DIR:-/sys/class/infiniband}"

if ls -d "${IB_DIR}"/irdma* >/dev/null 2>&1; then
    export FI_PROVIDER="verbs;ofi_rxm"
    export FI_OFI_RXM_USE_RNDV_WRITE=0
    export FI_VERBS_INLINE_SIZE=39
    export FI_UNIVERSE_SIZE=1024
    export I_MPI_FABRICS="shm:ofi"
    export I_MPI_ADJUST_ALLTOALL=1
    export I_MPI_ADJUST_IALLTOALL=1
    export I_MPI_ADJUST_BCAST=4
    export I_MPI_ADJUST_IBCAST=1
fi

exec mpirun "$@"
