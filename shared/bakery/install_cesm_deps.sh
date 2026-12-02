#!/bin/bash
# =============================================================================
# CESM Dependencies Installation Script (Cloud-Agnostic)
# =============================================================================
# This script installs scientific libraries required for CESM:
#   - HDF5 (with parallel I/O support)
#   - NetCDF-C
#   - NetCDF-Fortran
#   - PnetCDF
#
# Supports both AWS ParallelCluster and GCP Cluster Toolkit environments.
#
# Usage: sudo ./install_cesm_deps.sh
# =============================================================================

set -euo pipefail

# -----------------------------------------------------------------------------
# Configuration
# -----------------------------------------------------------------------------

# Installation prefix
INSTALL_PREFIX="/opt/cesm"

# Library versions (tested with CESM 2.2.x)
HDF5_VERSION="1.14.3"
NETCDF_C_VERSION="4.9.2"
NETCDF_FORTRAN_VERSION="4.6.1"
PNETCDF_VERSION="1.12.3"

# Build settings
BUILD_DIR="/tmp/cesm-build"
NUM_PROCS=$(nproc)

# Color output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m' # No Color

# -----------------------------------------------------------------------------
# Helper Functions
# -----------------------------------------------------------------------------

log_info() {
    echo -e "${GREEN}[INFO]${NC} $1"
}

log_warn() {
    echo -e "${YELLOW}[WARN]${NC} $1"
}

log_error() {
    echo -e "${RED}[ERROR]${NC} $1"
}

check_command() {
    if ! command -v "$1" &> /dev/null; then
        log_error "Required command '$1' not found"
        exit 1
    fi
}

# -----------------------------------------------------------------------------
# Cloud Detection
# -----------------------------------------------------------------------------

detect_cloud_provider() {
    if [ -d "/opt/amazon" ]; then
        echo "aws"
    elif curl -s --connect-timeout 1 -H "Metadata-Flavor: Google" http://169.254.169.254/computeMetadata/v1/ &>/dev/null; then
        echo "gcp"
    elif curl -s --connect-timeout 1 http://169.254.169.254/latest/meta-data/ &>/dev/null; then
        echo "aws"
    else
        echo "unknown"
    fi
}

# -----------------------------------------------------------------------------
# Environment Setup
# -----------------------------------------------------------------------------

setup_environment() {
    log_info "Setting up build environment..."

    CLOUD_PROVIDER=$(detect_cloud_provider)
    log_info "Detected cloud provider: ${CLOUD_PROVIDER}"

    # OpenMPI search paths based on cloud provider
    if [ "${CLOUD_PROVIDER}" = "aws" ]; then
        # AWS ParallelCluster OpenMPI locations
        OPENMPI_SEARCH_PATHS=(
            "/opt/amazon/openmpi"
            "/usr/lib64/openmpi"
            "/usr/lib/x86_64-linux-gnu/openmpi"
            "/usr/local/openmpi"
        )
        # EFA paths for AWS
        EFA_PATH="/opt/amazon/efa"
    else
        # GCP Cluster Toolkit MPI locations
        # Intel MPI (preferred, installed via google_install_intelmpi) first,
        # then system OpenMPI as fallback
        OPENMPI_SEARCH_PATHS=(
            "/opt/intel/mpi/latest"
            "/usr/lib64/openmpi"
            "/usr/lib/x86_64-linux-gnu/openmpi"
            "/opt/openmpi"
            "/usr/local/openmpi"
            "/apps/openmpi"
        )
        EFA_PATH=""
    fi

    # Find OpenMPI installation
    OPENMPI_PATH=""
    for path in "${OPENMPI_SEARCH_PATHS[@]}"; do
        if [ -x "${path}/bin/mpicc" ]; then
            OPENMPI_PATH="${path}"
            log_info "Found OpenMPI at: ${OPENMPI_PATH}"
            break
        fi
    done

    # If not found in common paths, try module system
    if [ -z "${OPENMPI_PATH}" ]; then
        log_info "OpenMPI not found in common paths, trying module system..."

        # Source environment modules
        if [ -f /etc/profile.d/modules.sh ]; then
            source /etc/profile.d/modules.sh
        fi
        if [ -f /usr/share/modules/init/bash ]; then
            source /usr/share/modules/init/bash
        fi

        # Try to load OpenMPI module (name varies by distro/image)
        module load openmpi 2>/dev/null || \
            module load mpi/openmpi-x86_64 2>/dev/null || \
            module load mpi/openmpi 2>/dev/null || \
            module load gnu-openmpi 2>/dev/null || true

        # Check if mpicc is now available
        if command -v mpicc &> /dev/null; then
            log_info "OpenMPI loaded via module system"
            OPENMPI_PATH=$(dirname "$(dirname "$(which mpicc)")")
        fi
    fi

    if [ -n "${OPENMPI_PATH}" ]; then
        # Set up environment for the found OpenMPI installation
        export PATH="${OPENMPI_PATH}/bin:${PATH}"
        export LD_LIBRARY_PATH="${OPENMPI_PATH}/lib:${OPENMPI_PATH}/lib64:${LD_LIBRARY_PATH:-}"
        export MANPATH="${OPENMPI_PATH}/share/man:${MANPATH:-}"

        # For AWS EFA support
        if [ -n "${EFA_PATH}" ] && [ -d "${EFA_PATH}" ]; then
            export PATH="${EFA_PATH}/bin:${PATH}"
            export LD_LIBRARY_PATH="${EFA_PATH}/lib64:${LD_LIBRARY_PATH}"
            log_info "EFA libraries added to environment"
        fi
    fi

    # Verify MPI is available
    if ! command -v mpicc &> /dev/null; then
        log_warn "mpicc not found in PATH. Searching for any MPI installation..."
        find /opt -name "mpicc" -type f 2>/dev/null || true
        find /usr -name "mpicc" -type f 2>/dev/null || true

        # Last resort: install openmpi-devel and use system MPI
        log_info "Installing openmpi-devel as fallback..."
        dnf install -y openmpi openmpi-devel 2>/dev/null || yum install -y openmpi openmpi-devel 2>/dev/null || true

        # Rocky 8 installs to /usr/lib64/openmpi
        if [ -x "/usr/lib64/openmpi/bin/mpicc" ]; then
            OPENMPI_PATH="/usr/lib64/openmpi"
            export PATH="${OPENMPI_PATH}/bin:${PATH}"
            export LD_LIBRARY_PATH="${OPENMPI_PATH}/lib:${OPENMPI_PATH}/lib64:${LD_LIBRARY_PATH:-}"
            log_info "Using system OpenMPI at ${OPENMPI_PATH}"
        fi
    fi

    if ! command -v mpicc &> /dev/null; then
        log_error "mpicc still not found after all attempts. Cannot proceed."
        exit 1
    fi

    if ! command -v mpif90 &> /dev/null; then
        log_error "mpif90 not found. MPI Fortran compiler is required for CESM."
        exit 1
    fi

    # Set compiler environment (use GCC for compatibility)
    export CC=gcc
    export CXX=g++
    export FC=gfortran
    export F77=gfortran
    export F90=gfortran

    # MPI compilers - use full paths if available
    if [ -n "${OPENMPI_PATH}" ]; then
        export MPICC="${OPENMPI_PATH}/bin/mpicc"
        export MPICXX="${OPENMPI_PATH}/bin/mpicxx"
        export MPIFC="${OPENMPI_PATH}/bin/mpif90"
        export MPIF77="${OPENMPI_PATH}/bin/mpif77"
        export MPIF90="${OPENMPI_PATH}/bin/mpif90"
    else
        export MPICC=mpicc
        export MPICXX=mpicxx
        export MPIFC=mpif90
        export MPIF77=mpif77
        export MPIF90=mpif90
    fi

    # Set paths
    export PATH="${INSTALL_PREFIX}/bin:${PATH}"
    export LD_LIBRARY_PATH="${INSTALL_PREFIX}/lib:${LD_LIBRARY_PATH:-}"
    export CPPFLAGS="-I${INSTALL_PREFIX}/include"
    export LDFLAGS="-L${INSTALL_PREFIX}/lib"

    # Create directories
    mkdir -p "${INSTALL_PREFIX}"/{bin,lib,include,share}
    mkdir -p "${BUILD_DIR}"

    log_info "Build environment configured"
    log_info "  CC=$CC, FC=$FC"
    log_info "  MPICC=${MPICC}"
    log_info "  mpicc location: $(which mpicc)"
    log_info "  Install prefix: ${INSTALL_PREFIX}"
}

# -----------------------------------------------------------------------------
# HDF5 Installation (with Parallel I/O)
# -----------------------------------------------------------------------------

install_hdf5() {
    log_info "Installing HDF5 ${HDF5_VERSION} with parallel I/O support..."

    cd "${BUILD_DIR}"

    # Download HDF5
    local hdf5_url="https://support.hdfgroup.org/ftp/HDF5/releases/hdf5-${HDF5_VERSION%.*}/hdf5-${HDF5_VERSION}/src/hdf5-${HDF5_VERSION}.tar.gz"
    if [ ! -f "hdf5-${HDF5_VERSION}.tar.gz" ]; then
        wget -q "${hdf5_url}" -O "hdf5-${HDF5_VERSION}.tar.gz" || {
            # Fallback URL structure
            wget -q "https://github.com/HDFGroup/hdf5/releases/download/hdf5_${HDF5_VERSION}/hdf5-${HDF5_VERSION}.tar.gz"
        }
    fi

    tar xzf "hdf5-${HDF5_VERSION}.tar.gz"
    cd "hdf5-${HDF5_VERSION}"

    # Configure with parallel I/O support
    ./configure \
        --prefix="${INSTALL_PREFIX}/hdf5" \
        --enable-parallel \
        --enable-shared \
        --enable-fortran \
        --with-zlib \
        CC="${MPICC}" \
        FC="${MPIFC}" \
        CXX="${MPICXX}"

    make -j"${NUM_PROCS}"
    make install

    # Create symlinks in main prefix
    ln -sf "${INSTALL_PREFIX}/hdf5/bin/"* "${INSTALL_PREFIX}/bin/" 2>/dev/null || true
    ln -sf "${INSTALL_PREFIX}/hdf5/lib/"* "${INSTALL_PREFIX}/lib/" 2>/dev/null || true
    ln -sf "${INSTALL_PREFIX}/hdf5/include/"* "${INSTALL_PREFIX}/include/" 2>/dev/null || true

    log_info "HDF5 installation complete"
}

# -----------------------------------------------------------------------------
# NetCDF-C Installation
# -----------------------------------------------------------------------------

install_netcdf_c() {
    log_info "Installing NetCDF-C ${NETCDF_C_VERSION}..."

    cd "${BUILD_DIR}"

    # Download NetCDF-C
    if [ ! -f "netcdf-c-${NETCDF_C_VERSION}.tar.gz" ]; then
        wget -q "https://downloads.unidata.ucar.edu/netcdf-c/${NETCDF_C_VERSION}/netcdf-c-${NETCDF_C_VERSION}.tar.gz"
    fi

    tar xzf "netcdf-c-${NETCDF_C_VERSION}.tar.gz"
    cd "netcdf-c-${NETCDF_C_VERSION}"

    # Set HDF5 paths
    export HDF5_DIR="${INSTALL_PREFIX}/hdf5"
    export CPPFLAGS="-I${HDF5_DIR}/include -I${INSTALL_PREFIX}/include"
    export LDFLAGS="-L${HDF5_DIR}/lib -L${INSTALL_PREFIX}/lib"
    export LD_LIBRARY_PATH="${HDF5_DIR}/lib:${LD_LIBRARY_PATH:-}"

    # Configure NetCDF-C
    ./configure \
        --prefix="${INSTALL_PREFIX}/netcdf" \
        --enable-shared \
        --enable-netcdf-4 \
        --enable-parallel-tests \
        --disable-dap \
        CC="${MPICC}" \
        CPPFLAGS="${CPPFLAGS}" \
        LDFLAGS="${LDFLAGS}"

    make -j"${NUM_PROCS}"
    make install

    log_info "NetCDF-C installation complete"
}

# -----------------------------------------------------------------------------
# NetCDF-Fortran Installation
# -----------------------------------------------------------------------------

install_netcdf_fortran() {
    log_info "Installing NetCDF-Fortran ${NETCDF_FORTRAN_VERSION}..."

    cd "${BUILD_DIR}"

    # Download NetCDF-Fortran
    if [ ! -f "netcdf-fortran-${NETCDF_FORTRAN_VERSION}.tar.gz" ]; then
        wget -q "https://downloads.unidata.ucar.edu/netcdf-fortran/${NETCDF_FORTRAN_VERSION}/netcdf-fortran-${NETCDF_FORTRAN_VERSION}.tar.gz"
    fi

    tar xzf "netcdf-fortran-${NETCDF_FORTRAN_VERSION}.tar.gz"
    cd "netcdf-fortran-${NETCDF_FORTRAN_VERSION}"

    # Set paths for both HDF5 and NetCDF-C
    export NETCDF_C_DIR="${INSTALL_PREFIX}/netcdf"
    export HDF5_DIR="${INSTALL_PREFIX}/hdf5"
    export CPPFLAGS="-I${NETCDF_C_DIR}/include -I${HDF5_DIR}/include"
    export LDFLAGS="-L${NETCDF_C_DIR}/lib -L${HDF5_DIR}/lib"
    export LD_LIBRARY_PATH="${NETCDF_C_DIR}/lib:${HDF5_DIR}/lib:${LD_LIBRARY_PATH:-}"
    export LIBS="-lnetcdf -lhdf5_hl -lhdf5 -lz"

    # Configure NetCDF-Fortran
    ./configure \
        --prefix="${INSTALL_PREFIX}/netcdf" \
        --enable-shared \
        CC="${MPICC}" \
        FC="${MPIFC}" \
        F77="${MPIF77}" \
        CPPFLAGS="${CPPFLAGS}" \
        LDFLAGS="${LDFLAGS}" \
        LIBS="${LIBS}"

    make -j"${NUM_PROCS}"
    make install

    # Create combined symlinks
    ln -sf "${INSTALL_PREFIX}/netcdf/bin/"* "${INSTALL_PREFIX}/bin/" 2>/dev/null || true
    ln -sf "${INSTALL_PREFIX}/netcdf/lib/"* "${INSTALL_PREFIX}/lib/" 2>/dev/null || true
    ln -sf "${INSTALL_PREFIX}/netcdf/include/"* "${INSTALL_PREFIX}/include/" 2>/dev/null || true

    log_info "NetCDF-Fortran installation complete"
}

# -----------------------------------------------------------------------------
# PnetCDF Installation
# -----------------------------------------------------------------------------

install_pnetcdf() {
    log_info "Installing PnetCDF ${PNETCDF_VERSION}..."

    cd "${BUILD_DIR}"

    # Download PnetCDF
    if [ ! -f "pnetcdf-${PNETCDF_VERSION}.tar.gz" ]; then
        wget -q "https://parallel-netcdf.github.io/Release/pnetcdf-${PNETCDF_VERSION}.tar.gz"
    fi

    tar xzf "pnetcdf-${PNETCDF_VERSION}.tar.gz"
    cd "pnetcdf-${PNETCDF_VERSION}"

    # Configure PnetCDF
    ./configure \
        --prefix="${INSTALL_PREFIX}/pnetcdf" \
        --enable-shared \
        --enable-fortran \
        MPICC="${MPICC}" \
        MPICXX="${MPICXX}" \
        MPIF77="${MPIF77}" \
        MPIF90="${MPIFC}"

    make -j"${NUM_PROCS}"
    make install

    # Create symlinks
    ln -sf "${INSTALL_PREFIX}/pnetcdf/bin/"* "${INSTALL_PREFIX}/bin/" 2>/dev/null || true
    ln -sf "${INSTALL_PREFIX}/pnetcdf/lib/"* "${INSTALL_PREFIX}/lib/" 2>/dev/null || true
    ln -sf "${INSTALL_PREFIX}/pnetcdf/include/"* "${INSTALL_PREFIX}/include/" 2>/dev/null || true

    log_info "PnetCDF installation complete"
}

# -----------------------------------------------------------------------------
# Create Configuration Files
# -----------------------------------------------------------------------------

create_config_files() {
    log_info "Creating CESM configuration files..."

    CLOUD_PROVIDER=$(detect_cloud_provider)

    # Create a config file with paths for CESM
    cat > "${INSTALL_PREFIX}/cesm_paths.sh" << CESM_PATHS
#!/bin/bash
# CESM Library Paths (Cloud-Agnostic)
# Generated for: ${CLOUD_PROVIDER}

export CESM_ROOT=/opt/cesm
export CESM_NETCDF=\${CESM_ROOT}/netcdf
export CESM_PNETCDF=\${CESM_ROOT}/pnetcdf
export CESM_HDF5=\${CESM_ROOT}/hdf5

# Standard environment variables expected by CESM
export NETCDF_PATH=\${CESM_NETCDF}
export PNETCDF_PATH=\${CESM_PNETCDF}
export HDF5_PATH=\${CESM_HDF5}

# Add to system paths
export PATH=\${CESM_ROOT}/bin:\${PATH}
export LD_LIBRARY_PATH=\${CESM_ROOT}/lib:\${CESM_NETCDF}/lib:\${CESM_PNETCDF}/lib:\${CESM_HDF5}/lib:\${LD_LIBRARY_PATH}
CESM_PATHS

    # Add cloud-specific MPI settings
    if [ "${CLOUD_PROVIDER}" = "aws" ]; then
        cat >> "${INSTALL_PREFIX}/cesm_paths.sh" << 'AWS_MPI'

# AWS-specific: Include SLURM and OpenMPI
export PATH=/opt/slurm/bin:/opt/amazon/openmpi/bin:${PATH}
export LD_LIBRARY_PATH=/opt/amazon/openmpi/lib:${LD_LIBRARY_PATH}

# MPI settings optimized for EFA on hpc7a instances
export OMPI_MCA_mtl=ofi
export OMPI_MCA_btl=^openib,tcp
export FI_PROVIDER=efa
export FI_EFA_USE_DEVICE_RDMA=1

# Disable UCX warnings
export UCX_LOG_LEVEL=error
AWS_MPI
    else
        cat >> "${INSTALL_PREFIX}/cesm_paths.sh" << 'GCP_MPI'

# GCP-specific: Intel MPI and SLURM
source /opt/intel/mpi/latest/env/vars.sh 2>/dev/null || true
export PATH=/usr/local/bin:/opt/slurm/bin:${PATH}

# Use system libfabric (GCP-tailored with Cloud RDMA support)
export I_MPI_OFI_LIBRARY_INTERNAL=0
GCP_MPI
    fi

    chmod +x "${INSTALL_PREFIX}/cesm_paths.sh"

    log_info "Configuration files created at ${INSTALL_PREFIX}/"
}

# -----------------------------------------------------------------------------
# Cleanup
# -----------------------------------------------------------------------------

cleanup() {
    log_info "Cleaning up build directory..."
    rm -rf "${BUILD_DIR}"
    log_info "Cleanup complete"
}

# -----------------------------------------------------------------------------
# Main
# -----------------------------------------------------------------------------

main() {
    log_info "========================================"
    log_info "CESM Dependencies Installation Script"
    log_info "========================================"

    # Check we're running as root
    if [ "$(id -u)" -ne 0 ]; then
        log_error "This script must be run as root"
        exit 1
    fi

    setup_environment

    # Install libraries in dependency order
    install_hdf5
    install_netcdf_c
    install_netcdf_fortran
    install_pnetcdf

    # Create configuration files
    create_config_files

    # Cleanup
    cleanup

    log_info "========================================"
    log_info "CESM Dependencies Installation Complete"
    log_info "========================================"
    log_info "Libraries installed to: ${INSTALL_PREFIX}"
    log_info "Source the paths: source ${INSTALL_PREFIX}/cesm_paths.sh"
}

main "$@"
