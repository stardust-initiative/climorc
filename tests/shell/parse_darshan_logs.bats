#!/usr/bin/env bats

setup() {
    load helpers
    SCRIPT="${REPO_ROOT}/shared/bakery/parse_darshan_logs.sh"
    export DARSHAN_LOG_PATH="${BATS_TEST_TMPDIR}/darshan"
    export PARSED_DIR="${BATS_TEST_TMPDIR}/parsed"
    # Stub darshan-parser: emit a minimal --total report regardless of args.
    local bin="${BATS_TEST_TMPDIR}/bin"
    mkdir -p "${bin}"
    cat > "${bin}/darshan-parser" << 'STUB'
#!/bin/bash
echo "# jobid: 42"
echo "# exe: /x/cesm.exe"
echo "# nprocs: 88"
echo "# run time: 7.0"
echo "total_POSIX_READS: 10"
echo "total_POSIX_WRITES: 20"
STUB
    chmod +x "${bin}/darshan-parser"
    export PATH="${bin}:${PATH}"
}

@test "parse_darshan_logs: creates today's and tomorrow's dated log dirs" {
    run bash "${SCRIPT}"
    assert_success
    assert [ -d "${DARSHAN_LOG_PATH}/$(date +%Y/%-m/%-d)" ]
    assert [ -d "${DARSHAN_LOG_PATH}/$(date -d tomorrow +%Y/%-m/%-d)" ]
}

@test "parse_darshan_logs: dated dirs are world-writable (compute ranks write logs)" {
    run bash "${SCRIPT}"
    assert_success
    local perms
    perms=$(stat -c '%a' "${DARSHAN_LOG_PATH}/$(date +%Y/%-m/%-d)")
    # sticky + world-writable (1777)
    [[ "$perms" == "1777" ]]
}

@test "parse_darshan_logs: exits cleanly when darshan-parser is absent" {
    PATH="/usr/bin:/bin" run bash "${SCRIPT}"
    assert_success
}

@test "parse_darshan_logs: parses a .darshan in a dated subdir to key=value log" {
    local d="${DARSHAN_LOG_PATH}/2026/6/24"
    mkdir -p "${d}"
    touch "${d}/run.darshan"
    run bash "${SCRIPT}"
    assert_success
    assert [ -f "${PARSED_DIR}/run.log" ]
    run cat "${PARSED_DIR}/run.log"
    assert_output --partial "job_id=42"
    assert_output --partial "posix_reads=10"
}

@test "parse_darshan_logs: skips already-parsed files (marker)" {
    local d="${DARSHAN_LOG_PATH}/2026/6/24"
    mkdir -p "${d}"
    touch "${d}/run.darshan"
    run bash "${SCRIPT}"
    assert_success
    # Second run must not re-parse (marker present) — remove the log and confirm
    # it is not regenerated.
    rm -f "${PARSED_DIR}/run.log"
    run bash "${SCRIPT}"
    assert_success
    assert [ ! -f "${PARSED_DIR}/run.log" ]
}
