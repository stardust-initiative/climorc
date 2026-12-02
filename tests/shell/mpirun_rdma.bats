#!/usr/bin/env bats

setup() {
    load helpers
    SCRIPT="${REPO_ROOT}/shared/scripts/mpirun_rdma.sh"

    # Stub mpirun on PATH: records the FI_/I_MPI env it inherits + its args.
    BIN="${BATS_TEST_TMPDIR}/bin"
    mkdir -p "${BIN}"
    OUT="${BATS_TEST_TMPDIR}/mpirun.out"
    export OUT
    cat > "${BIN}/mpirun" << 'STUB'
#!/bin/bash
{
  echo "ARGS: $*"
  echo "FI_PROVIDER=${FI_PROVIDER:-UNSET}"
  echo "I_MPI_FABRICS=${I_MPI_FABRICS:-UNSET}"
  echo "FI_VERBS_INLINE_SIZE=${FI_VERBS_INLINE_SIZE:-UNSET}"
} > "${OUT}"
STUB
    chmod +x "${BIN}/mpirun"
    PATH="${BIN}:${PATH}"

    # Fake IB sysfs dir the wrapper inspects (overridable hook).
    export CESM_MPIRUN_IB_DIR="${BATS_TEST_TMPDIR}/ib"
    mkdir -p "${CESM_MPIRUN_IB_DIR}"
}

@test "binds verbs provider when an IRDMA device is present" {
    mkdir -p "${CESM_MPIRUN_IB_DIR}/irdma0"

    run bash "${SCRIPT}" -np 384 ./cesm.exe
    assert_success

    run cat "${OUT}"
    assert_line "FI_PROVIDER=verbs;ofi_rxm"
    assert_line "I_MPI_FABRICS=shm:ofi"
    assert_line "FI_VERBS_INLINE_SIZE=39"
    # Args are passed through untouched.
    assert_line "ARGS: -np 384 ./cesm.exe"
}

@test "passes through to mpirun with no RDMA env when no IRDMA device" {
    # CESM_MPIRUN_IB_DIR exists but contains no irdma* entry.
    run bash "${SCRIPT}" -np 88 ./cesm.exe
    assert_success

    run cat "${OUT}"
    assert_line "FI_PROVIDER=UNSET"
    assert_line "I_MPI_FABRICS=UNSET"
    assert_line "ARGS: -np 88 ./cesm.exe"
}
