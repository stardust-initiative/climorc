#!/bin/bash
# =============================================================================
# Set Case Environment (Cloud-Agnostic)
# =============================================================================
# This script sets up the environment for CESM case builds and runs.
# Supports both AWS ParallelCluster and GCP Cluster Toolkit environments.
#
# Usage: source /path/to/scripts/set_case_env.sh
#        (Must be executed from within a CESM case directory)
# =============================================================================

# Unlimit stack size
ulimit -s unlimited

# Determine the case directory (current working directory)
CASE_DIR=$(pwd)

# Check that we're in a CESM case directory
if [ ! -f "${CASE_DIR}/README.case" ]; then
    echo "ERROR: README.case not found in $CASE_DIR"
    echo "This script must be run from within a CESM case directory."
    return 1
fi

# -----------------------------------------------------------------------------
# Cloud Detection
# -----------------------------------------------------------------------------

detect_cloud_provider() {
    if [ -d "/opt/amazon" ]; then
        echo "aws"
    elif curl -s --connect-timeout 1 -H "Metadata-Flavor: Google" http://169.254.169.254/computeMetadata/v1/ &>/dev/null 2>&1; then
        echo "gcp"
    elif curl -s --connect-timeout 1 http://169.254.169.254/latest/meta-data/ &>/dev/null 2>&1; then
        echo "aws"
    else
        echo "unknown"
    fi
}

CLOUD_PROVIDER=$(detect_cloud_provider)

# Both clouds mount shared storage at /shared
CESM_DATA_ROOT="${CESM_DATA_ROOT:-/shared/cesm}"

# Which CESM version tree this case belongs to (side-by-side installs, #159).
# Defaults to 2.1.5 so existing single-version usage is unchanged; export
# CESM_VERSION=2.2.0 before sourcing to build a 2.2.0 case under its own tree.
CESM_VERSION="${CESM_VERSION:-2.1.5}"
CESM_VER_DIR="CESM${CESM_VERSION}"

echo "Cloud provider: ${CLOUD_PROVIDER}"
echo "CESM data root: ${CESM_DATA_ROOT}"
echo "CESM version:   ${CESM_VERSION}"

# -----------------------------------------------------------------------------
# Environment Cleanup
# -----------------------------------------------------------------------------

# Unset potentially conflicting env vars from earlier runs
unset MPI_HOME
unset HDF5_PATH
unset NETCDF_PATH
unset PNETCDF_PATH
unset PKG_CONFIG_PATH
unset CESM_LIB_BASE

# Initialize environment variables if not set
export LD_LIBRARY_PATH="${LD_LIBRARY_PATH:-}"
export PKG_CONFIG_PATH="${PKG_CONFIG_PATH:-}"

# -----------------------------------------------------------------------------
# MPI Library Detection
# -----------------------------------------------------------------------------

# Extract the MPILIB value from README.case
MPILIB=$(grep -- '--mpilib' "${CASE_DIR}/README.case" | sed -E 's/.*--mpilib[[:space:]]+([^[:space:]]+).*/\1/')

# Default to openmpi if not specified
if [ -z "$MPILIB" ]; then
    echo "MPILIB not specified in README.case, defaulting to openmpi"
    MPILIB="openmpi"
fi

# Set the CESM library base (same for both clouds)
export CESM_LIB_BASE="/opt/cesm"

# Clean up any lingering CESM-related paths from previous runs
PATH=$(echo "$PATH" | sed -E "s#${CESM_LIB_BASE}[^:]*:##g")
LD_LIBRARY_PATH=$(echo "$LD_LIBRARY_PATH" | sed -E "s#${CESM_LIB_BASE}[^:]*:##g")
PKG_CONFIG_PATH=$(echo "$PKG_CONFIG_PATH" | sed -E "s#${CESM_LIB_BASE}[^:]*:##g")

# -----------------------------------------------------------------------------
# MPI-Serial Configuration
# -----------------------------------------------------------------------------

if [ "$MPILIB" == "mpi-serial" ]; then
    echo "Setting environment for mpi-serial build..."
    export HDF5_PATH="$CESM_LIB_BASE/hdf5-serial"
    export NETCDF_PATH="$CESM_LIB_BASE/netcdf-serial"
    export PATH="$NETCDF_PATH/bin:$HDF5_PATH/bin:$PATH"
    export LD_LIBRARY_PATH="$NETCDF_PATH/lib:$HDF5_PATH/lib:$LD_LIBRARY_PATH"
    export PKG_CONFIG_PATH="$NETCDF_PATH/lib/pkgconfig:$PKG_CONFIG_PATH"

# -----------------------------------------------------------------------------
# OpenMPI Configuration
# -----------------------------------------------------------------------------

elif [ "$MPILIB" == "openmpi" ]; then
    echo "Setting environment for OpenMPI..."

    # Library paths (same for both clouds)
    export HDF5_PATH="$CESM_LIB_BASE/hdf5"
    export NETCDF_PATH="$CESM_LIB_BASE/netcdf"
    export PNETCDF_PATH="$CESM_LIB_BASE/pnetcdf"

    # Cloud-specific OpenMPI and Slurm paths
    if [ "${CLOUD_PROVIDER}" = "gcp" ]; then
        # GCP Cluster Toolkit paths
        OPENMPI_PATH="/usr/lib64/openmpi"
        if [ ! -d "${OPENMPI_PATH}" ]; then
            OPENMPI_PATH="/opt/openmpi"
        fi
        SLURM_PATH="/usr/local"

        # Update PATH
        export PATH="${SLURM_PATH}/bin:${OPENMPI_PATH}/bin:$NETCDF_PATH/bin:$HDF5_PATH/bin:$PNETCDF_PATH/bin:$PATH"

        # Update LD_LIBRARY_PATH
        export LD_LIBRARY_PATH="${OPENMPI_PATH}/lib:${OPENMPI_PATH}/lib64:$NETCDF_PATH/lib:$HDF5_PATH/lib:$PNETCDF_PATH/lib:$LD_LIBRARY_PATH"

        # GCP MPI tuning (Cloud RDMA for H4D instances)
        export OMPI_MCA_btl="^openib,tcp"
        export OMPI_MCA_pml=ob1

    else
        # AWS ParallelCluster paths
        OPENMPI_PATH="/opt/amazon/openmpi"
        SLURM_PATH="/opt/slurm"
        EFA_PATH="/opt/amazon/efa"

        # Update PATH
        export PATH="${SLURM_PATH}/bin:${OPENMPI_PATH}/bin:$NETCDF_PATH/bin:$HDF5_PATH/bin:$PNETCDF_PATH/bin:$PATH"

        # Update LD_LIBRARY_PATH (include EFA libraries)
        export LD_LIBRARY_PATH="${OPENMPI_PATH}/lib:$NETCDF_PATH/lib:$HDF5_PATH/lib:$PNETCDF_PATH/lib:${EFA_PATH}/lib64:$LD_LIBRARY_PATH"

        # AWS EFA/OpenMPI tuning
        export OMPI_MCA_mtl=ofi
        export OMPI_MCA_btl="^openib,tcp"
        export FI_PROVIDER=efa
        export FI_EFA_USE_DEVICE_RDMA=1

        # Disable memory registration cache (helps with large memory jobs)
        export FI_MR_CACHE_MAX_COUNT=0

        # OpenMPI binding
        export OMPI_MCA_hwloc_base_binding_policy=core
    fi

    # Update PKG_CONFIG_PATH
    export PKG_CONFIG_PATH="$NETCDF_PATH/lib/pkgconfig:$PNETCDF_PATH/lib/pkgconfig:$PKG_CONFIG_PATH"

else
    echo "ERROR: Unknown mpilib '$MPILIB' found in $CASE_DIR/README.case"
    echo "Supported values: mpi-serial, openmpi"
    return 1
fi

# -----------------------------------------------------------------------------
# Common Settings
# -----------------------------------------------------------------------------

# Ensure /usr/lib64 is in LD_LIBRARY_PATH only once (for BLAS/LAPACK)
case ":$LD_LIBRARY_PATH:" in
    *:/usr/lib64:*) ;;
    *) LD_LIBRARY_PATH="/usr/lib64:$LD_LIBRARY_PATH" ;;
esac
export LD_LIBRARY_PATH

echo "Environment loaded for MPILIB=$MPILIB"
echo "  HDF5_PATH:    $HDF5_PATH"
echo "  NETCDF_PATH:  $NETCDF_PATH"
if [ "$MPILIB" == "openmpi" ]; then
    echo "  PNETCDF_PATH: $PNETCDF_PATH"
fi

# -----------------------------------------------------------------------------
# Set EXEROOT
# -----------------------------------------------------------------------------

# Set EXEROOT to use shared storage for build artifacts
case_name=$(./xmlquery CASE --value)

# Use bld_cases directory for build artifacts (shared across nodes), scoped to
# this case's CESM version tree so 2.2.0 builds don't land under CESM2.1.5.
exeroot="${CESM_DATA_ROOT}/${CESM_VER_DIR}/bld_cases/${case_name}"
./xmlchange EXEROOT="${exeroot}"

echo "EXEROOT set to: $(./xmlquery EXEROOT --value)"

# Create temp directory on shared storage if it doesn't exist
mkdir -p "${CESM_DATA_ROOT}/tmp"
export TMPDIR="${CESM_DATA_ROOT}/tmp"

# -----------------------------------------------------------------------------
# Darshan I/O Profiling (always-on, <1% overhead)
# -----------------------------------------------------------------------------

# Check shared install first (accessible from compute nodes), then local install
if [ -f "${CESM_DATA_ROOT}/darshan/lib/libdarshan.so" ]; then
    export LD_PRELOAD="${CESM_DATA_ROOT}/darshan/lib/libdarshan.so"
    export DARSHAN_LOG_PATH="${CESM_DATA_ROOT}/logs/darshan"
    mkdir -p "${DARSHAN_LOG_PATH}" 2>/dev/null || true
    echo "Darshan I/O profiling enabled (logs: ${DARSHAN_LOG_PATH})"
elif [ -f /usr/local/lib/libdarshan.so ]; then
    export LD_PRELOAD=/usr/local/lib/libdarshan.so
    export DARSHAN_LOG_PATH="${CESM_DATA_ROOT}/logs/darshan"
    mkdir -p "${DARSHAN_LOG_PATH}" 2>/dev/null || true
    echo "Darshan I/O profiling enabled (logs: ${DARSHAN_LOG_PATH})"
fi

echo ""
echo "Environment ready. You can now run:"
echo "  ./case.setup"
echo "  ./case.build"
echo "  ./case.submit"
