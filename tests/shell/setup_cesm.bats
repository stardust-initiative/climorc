#!/usr/bin/env bats

# Guardrails for shared/scripts/setup_cesm.sh — the CESM installer run at first
# boot by init_cesm.sh. Like init_cesm, it can't be run in bats (git clone +
# checkout_externals + NCAR network), so these assert the structural invariants
# of the #138/#141 fix: the boot checkout must trust the NCAR svn cert
# (rotation-proof) and must verify completeness so a partial checkout fails loud.

setup() {
    load helpers
    SCRIPT="${REPO_ROOT}/shared/scripts/setup_cesm.sh"
}

@test "setup_cesm: parses (bash -n)" {
    run bash -n "${SCRIPT}"
    assert_success
}

@test "setup_cesm: checkout_externals runs under an svn cert-trust wrapper (#138)" {
    # The wrapper injects --trust-server-cert-failures so manage_externals' svn
    # calls survive NCAR's CN-mismatch cert (and its rotations).
    run grep -E "trust-server-cert-failures=.*cn-mismatch" "${SCRIPT}"
    assert_success
    # It must actually wrap the checkout (PATH-scoped), not just define a flag.
    run grep -E "PATH=.*checkout_externals" "${SCRIPT}"
    assert_success
}

@test "setup_cesm: wrapper only trusts server-contacting subcommands" {
    # A blanket 'exec svn "$@" --trust...' would break e.g. `svn --version`.
    run grep -E "checkout\|co\|export" "${SCRIPT}"
    assert_success
}

@test "setup_cesm: verifies checkout completeness and fails on partial tree (#141)" {
    # A partial checkout (a single external failing) must fail the install here,
    # not silently succeed and blow up at case.build.
    run grep -E "constants_clubb.F90" "${SCRIPT}"
    assert_success
    run grep -E "carma_globaer.h" "${SCRIPT}"
    assert_success
    run grep -E "checkout incomplete" "${SCRIPT}"
    assert_success
}

@test "setup_cesm: still uses set -e (a failed step aborts the install)" {
    run grep -Ex "set -e" "${SCRIPT}"
    assert_success
}

# --- side-by-side version parameterization (issue #159) ----------------------

@test "setup_cesm: version is parameterized and defaults to 2.1.5" {
    # Defaults must preserve the historical single-version (2.1.5) behavior.
    run grep -E 'CESM_VERSION="\$\{CESM_VERSION:-2\.1\.5\}"' "${SCRIPT}"
    assert_success
    run grep -E 'CESM_VER_DIR="CESM\$\{CESM_VERSION\}"' "${SCRIPT}"
    assert_success
    # The clone tag derives from the version and drives the git clone.
    run grep -E 'git clone -b "\$\{CESM_GIT_TAG\}"' "${SCRIPT}"
    assert_success
}

@test "setup_cesm: no CESM2.1.5 path literal survives in code (all via CESM_VER_DIR)" {
    # A stray hardcoded CESM2.1.5/ path would send a 2.2.0 install into the
    # 2.1.5 tree. Comments may still use CESM2.1.5 as an example — exclude them.
    run bash -c "grep -nE 'CESM2\\.1\\.5/' '${SCRIPT}' | grep -vE '^\\s*[0-9]+:\\s*#|# e\\.g\\.'"
    assert_failure
}

@test "setup_cesm: repairs cosp2 from the v2.1.4cesm git tag (GitHub svn retired, #159)" {
    # CESM 2.2.0 pulls cosp2 over GitHub's svn bridge (removed 2024-01-08); the
    # installer must repopulate it from the git tag. Guarded on the cosp.F90
    # sentinel so 2.1.5 (cosp2 already via git) is a no-op.
    run grep -E 'COSPv2\.0' "${SCRIPT}"
    assert_success
    run grep -E 'branch v2\.1\.4cesm' "${SCRIPT}"
    assert_success
    run grep -E 'cosp2/src/cosp\.F90|_COSP2_DIR.*cosp\.F90' "${SCRIPT}"
    assert_success
}

@test "setup_cesm: tolerates the cosp2 checkout failure and re-runs to finish (#159)" {
    # checkout_externals aborts the CAM sub-checkout at the (dead) cosp2 svn
    # external, skipping every external ordered after it (clubb/silhs/pumas/
    # atmos_phys/fv3). set -e must NOT kill the script there — the run is wrapped
    # so the cosp2 repair + a second pass can complete those.
    run grep -E 'set \+e' "${SCRIPT}"
    assert_success
    # A reusable checkout function (called for both passes).
    run grep -E '_run_checkout_externals\(\)' "${SCRIPT}"
    assert_success
    # The dead [cosp2] stanza is dropped before the second pass so it's ignored.
    run grep -E '\[cosp2\]' "${SCRIPT}"
    assert_success
    run grep -E 'Externals_CAM\.cfg' "${SCRIPT}"
    assert_success
    # The cfg edit must be hidden from git (assume-unchanged) so manage_externals
    # sees CAM as clean and still processes its externals (an 'M' dirty repo is
    # skipped entirely). Verified against a live 2.2.0 checkout.
    run grep -E 'update-index --assume-unchanged' "${SCRIPT}"
    assert_success
}

@test "setup_cesm: 2.2.x verify also covers cosp2 + the new required externals" {
    # 2.2.0 (CAM6.3) adds required externals a real build needs; a partial
    # checkout of any must fail here, not at case.build.
    run grep -E 'case "\$\{CESM_VERSION\}" in' "${SCRIPT}"
    assert_success
    run grep -E '2\.2\.\*\)' "${SCRIPT}"
    assert_success
    for ext in pumas silhs atmos_phys atmos_cubed_sphere; do
        run grep -E "components/cam/.*${ext}" "${SCRIPT}"
        assert_success
    done
}

@test "setup_cesm: re-clones over an incomplete previous clone (#159)" {
    # A pre-cosp2-fix install leaves a partial CESM<ver>/CESM<ver>; git clone
    # then refuses to write into it. The installer must clear an incomplete clone
    # (guarded by the clubb sentinel) so a re-run recovers instead of failing.
    run grep -E "Removing incomplete existing clone" "${SCRIPT}"
    assert_success
    run grep -E "rm -rf \"\\\$\{CESM_CLONE_DIR\}\"" "${SCRIPT}"
    assert_success
    # The re-clone is gated on completeness (clubb present -> skip), so a good
    # tree is never wiped.
    run grep -E "already checked out.*skipping clone" "${SCRIPT}"
    assert_success
}

@test "setup_cesm: a secondary version does not clobber the default ~/.bashrc CESM env" {
    # Only the 2.1.5 install writes CESM_ROOT/PATH to ~/.bashrc; a 2.2.0 install
    # defaults CESM_WRITE_BASHRC=false so it can't overwrite the 2.1.5 default.
    run grep -E 'CESM_WRITE_BASHRC' "${SCRIPT}"
    assert_success
}

@test "the final chown is fatal only as root; as the CESM user a foreign file only warns" {
    local script="${REPO_ROOT}/shared/scripts/setup_cesm.sh"
    run grep -E '^if \[ "\$\(id -u\)" -eq 0 \]; then' "${script}"
    assert_success
    run grep -E '^elif ! chown -R "\$\{CESM_USER\}:\$\{CESM_USER\}" "\$\{CESM_DATA_ROOT\}" 2>/dev/null; then' "${script}"
    assert_success
}
