#!/bin/bash
#SBATCH --job-name=cesm-run
#SBATCH --partition=production
#SBATCH --output=/shared/cesm/logs/%x_%j.out
#SBATCH --error=/shared/cesm/logs/%x_%j.err
#SBATCH --time=24:00:00
#=============================================================================
# CESM Job Submission Script for AWS ParallelCluster
#=============================================================================
# This script demonstrates how to submit a CESM job to Slurm on an hpc6a
# cluster with EFA networking.
#
# Usage:
#   sbatch submit_cesm.sh [CASE_NAME]
#
# Or customize the SBATCH directives:
#   sbatch --nodes=4 --time=48:00:00 submit_cesm.sh my_cesm_case
#
# The hpc6a.48xlarge has:
#   - 96 physical cores (no hyperthreading)
#   - 384 GB RAM
#   - EFA networking (100 Gbps)
#=============================================================================

#-----------------------------------------------------------------------------
# SLURM Configuration
# Adjust these based on your simulation requirements
#-----------------------------------------------------------------------------

# Number of nodes (uncomment and modify as needed)
#SBATCH --nodes=2

# Tasks per node: 96 for hpc6a.48xlarge (all physical cores)
#SBATCH --ntasks-per-node=96

# Memory per node (hpc6a has 384GB, leave some for OS)
#SBATCH --mem=370G

# Constraint for EFA-enabled instances
#SBATCH --constraint=hpc6a

#-----------------------------------------------------------------------------
# Environment Setup
#-----------------------------------------------------------------------------

# Exit on error
set -e

# Load CESM environment
source /etc/profile.d/modules.sh
module purge
module load openmpi
module load cesm/2.2 2>/dev/null || source /opt/cesm/cesm_paths.sh

# Print job info
echo "=========================================="
echo "CESM Job Started: $(date)"
echo "=========================================="
echo "Job ID:          ${SLURM_JOB_ID}"
echo "Job Name:        ${SLURM_JOB_NAME}"
echo "Nodes:           ${SLURM_NNODES}"
echo "Tasks per Node:  ${SLURM_NTASKS_PER_NODE}"
echo "Total Tasks:     ${SLURM_NTASKS}"
echo "Node List:       ${SLURM_JOB_NODELIST}"
echo "Working Dir:     ${SLURM_SUBMIT_DIR}"
echo "=========================================="

#-----------------------------------------------------------------------------
# MPI Settings for EFA
#-----------------------------------------------------------------------------

# Force OpenMPI to use EFA/OFI
export OMPI_MCA_mtl=ofi
export OMPI_MCA_btl=^openib,tcp

# EFA provider settings
export FI_PROVIDER=efa
export FI_EFA_USE_DEVICE_RDMA=1

# Reduce verbosity
export OMPI_MCA_mpi_show_mca_params=0
export UCX_LOG_LEVEL=error

# Memory settings for large models
export OMP_STACKSIZE=256M
ulimit -s unlimited

#-----------------------------------------------------------------------------
# CESM Case Configuration
#-----------------------------------------------------------------------------

# Case name (passed as argument or use default)
CASE_NAME="${1:-cesm_test_case}"

# Directories
CESM_ROOT="/shared/cesm"
CASE_DIR="${CESM_ROOT}/cases/${CASE_NAME}"
RUN_DIR="${CESM_ROOT}/scratch/${CASE_NAME}/run"
ARCHIVE_DIR="${CESM_ROOT}/archive/${CASE_NAME}"
LOG_DIR="${CESM_ROOT}/logs"

# Create directories
mkdir -p "${LOG_DIR}"
mkdir -p "${ARCHIVE_DIR}"

#-----------------------------------------------------------------------------
# Verify Case Exists
#-----------------------------------------------------------------------------

if [ ! -d "${CASE_DIR}" ]; then
    echo "ERROR: Case directory not found: ${CASE_DIR}"
    echo ""
    echo "To create a new case, run on the head node:"
    echo "  cd /shared/cesm/cesm2/cime/scripts"
    echo "  ./create_newcase --case ${CASE_DIR} \\"
    echo "    --compset FHIST --res f09_f09_mg17 \\"
    echo "    --mach aws-pcluster --run-unsupported"
    echo ""
    exit 1
fi

#-----------------------------------------------------------------------------
# Run CESM
#-----------------------------------------------------------------------------

cd "${CASE_DIR}"

echo ""
echo "Starting CESM execution..."
echo "Case: ${CASE_NAME}"
echo "Run directory: ${RUN_DIR}"
echo ""

# Submit the CESM run
# The case.submit script handles the actual MPI execution
./case.submit --no-batch

# Check exit status
CESM_EXIT_CODE=$?

if [ ${CESM_EXIT_CODE} -eq 0 ]; then
    echo ""
    echo "=========================================="
    echo "CESM completed successfully!"
    echo "=========================================="
else
    echo ""
    echo "=========================================="
    echo "ERROR: CESM failed with exit code ${CESM_EXIT_CODE}"
    echo "=========================================="
    exit ${CESM_EXIT_CODE}
fi

#-----------------------------------------------------------------------------
# Archive Output to S3 via FSx
#-----------------------------------------------------------------------------

echo ""
echo "Archiving output to S3..."

# FSx HSM archive command - exports data to the associated S3 bucket
# This triggers the FSx Data Repository Task

ARCHIVE_PATH="/shared/cesm/archive/${CASE_NAME}"
# shellcheck disable=SC2034  # documents the scratch path paired with ARCHIVE_PATH
OUTPUT_PATH="/shared/cesm/scratch/${CASE_NAME}"

if [ -d "${ARCHIVE_PATH}" ]; then
    echo "Archiving case archive: ${ARCHIVE_PATH}"

    # Release files to S3 (keeps them on FSx but exports to S3)
    # Use lfs hsm_archive for immediate export
    find "${ARCHIVE_PATH}" -type f -print0 | xargs -0 -P 8 lfs hsm_archive 2>/dev/null || {
        echo "Note: HSM archive command not available or failed"
        echo "Files will be synced to S3 based on FSx auto-export policy"
    }
fi

# Alternative: Direct S3 sync for critical outputs
# Uncomment if you prefer direct S3 sync instead of FSx HSM

# if command -v aws &> /dev/null; then
#     echo "Syncing to S3 directly..."
#     aws s3 sync "${ARCHIVE_PATH}" "s3://my-cesm-output-bucket/archive/${CASE_NAME}/" \
#         --exclude "*.tmp" \
#         --exclude "*.log"
# fi

#-----------------------------------------------------------------------------
# Cleanup (Optional)
#-----------------------------------------------------------------------------

# Uncomment to clean up run directory after successful completion
# This saves FSx storage space

# if [ ${CESM_EXIT_CODE} -eq 0 ]; then
#     echo "Cleaning up run directory..."
#     rm -rf "${RUN_DIR}/rpointer.*"
#     # Keep restart files for continuation runs
#     # rm -rf "${RUN_DIR}/*.nc"
# fi

#-----------------------------------------------------------------------------
# Job Summary
#-----------------------------------------------------------------------------

echo ""
echo "=========================================="
echo "Job Summary"
echo "=========================================="
echo "End Time:     $(date)"
echo "Case:         ${CASE_NAME}"
echo "Archive:      ${ARCHIVE_PATH}"
echo "Exit Code:    ${CESM_EXIT_CODE}"
echo ""
echo "Check FSx export status:"
echo "  aws fsx describe-data-repository-tasks --filters Name=file-system-id,Values=<fsx-id>"
echo ""
echo "View archived data:"
echo "  aws s3 ls s3://my-cesm-output-bucket/archive/${CASE_NAME}/"
echo "=========================================="

exit ${CESM_EXIT_CODE}
