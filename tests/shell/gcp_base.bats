#!/usr/bin/env bats

# Tests for gcp/bakery/cesm-hpc/provision/gcp_base.sh
#
# gcp_base.sh runs at image-build time (dnf installs, Intel MPI, Ops Agent)
# and cannot be executed in CI, so these are content-verification checks in
# the same spirit as install_observability.bats. They focus on the pieces
# most prone to silent regression — in particular the pinned CMake install
# added for CESM 2.1.5 / PIO1 compatibility on Rocky 9 (issue #91).

setup() {
    load helpers
    SCRIPT="${REPO_ROOT}/gcp/bakery/cesm-hpc/provision/gcp_base.sh"
}

@test "gcp_base.sh exists and is valid bash" {
    assert_file_exists "${SCRIPT}"
    run bash -n "${SCRIPT}"
    assert_success
}

@test "installs base-system gcc/gfortran, not a gcc-toolset (gfortran-11.5 parity, #91)" {
    # Build CESM with the Rocky-9 base gcc/gfortran 11.5 (AWS parity), not an SCL
    # toolset — see issue #91. The install block must pull the base packages...
    run grep -E "^[[:space:]]*gcc-c\+\+" "${SCRIPT}"
    assert_success
    run grep -E "^[[:space:]]*gcc-gfortran" "${SCRIPT}"
    assert_success
    # ...and no gcc-toolset *compiler package* is installed (comments may name it).
    run grep -E "gcc-toolset-[0-9]+-gcc" "${SCRIPT}"
    assert_failure
}

@test "installs tcsh (CESM csh scripts, AWS parity)" {
    # CESM's CIME emits .csh mach-specific + case scripts; the interpreter must
    # exist on ALL nodes (head + ephemeral compute all boot this one image).
    # AWS bakes "csh tcsh"; on Rocky 9 the tcsh package provides /bin/csh too,
    # so tcsh alone gives parity.
    run grep -E "^[[:space:]]*tcsh" "${SCRIPT}"
    assert_success
}

@test "installs pinned CMake 3.26.4 (Rocky 9 / PIO1 compatibility)" {
    # Rocky 9's distro CMake (3.31.x) infinite-loops on CESM 2.1.5's PIO1
    # CMake modules; the build must use the pinned 3.26.4 instead.
    run grep 'CMAKE_PINNED_VERSION="3.26.4"' "${SCRIPT}"
    assert_success
}

@test "pinned CMake is downloaded from the matching Kitware release" {
    run grep -E 'CMake/releases/download/v\$\{CMAKE_PINNED_VERSION\}/cmake-\$\{CMAKE_PINNED_VERSION\}-linux-x86_64\.tar\.gz' "${SCRIPT}"
    assert_success
}

@test "pinned CMake install is idempotent and lands under /opt" {
    run grep 'CMAKE_PINNED_DIR="/opt/cmake-' "${SCRIPT}"
    assert_success
    # Guarded so re-running the provisioner does not re-download.
    run grep -E 'if \[ ! -x "\$\{CMAKE_PINNED_DIR\}/bin/cmake" \]' "${SCRIPT}"
    assert_success
}

# --- Boot-kernel pin moved to its own provisioner (#239) ---

@test "kernel upgrades stay excluded from dnf (the pin itself is pin_boot_kernel.sh)" {
    run grep -E "^printf 'exclude=kernel kernel-core" "${SCRIPT}"
    assert_success
    # The pin, DKMS build and lustre.ko check live in pin_boot_kernel.sh (tested
    # behaviourally in pin_boot_kernel.bats); a second copy here would drift.
    run grep -E 'grubby|dkms install' "${SCRIPT}"
    assert_failure
}

# --- No automatic package updates on any node ---

@test "every dnf auto-update timer is masked, and the build fails if one is not" {
    for timer in dnf-makecache.timer dnf-automatic.timer dnf-automatic-install.timer \
                 dnf-automatic-download.timer dnf-automatic-notifyonly.timer; do
        run grep -E "^AUTO_UPDATE_TIMERS=\".*${timer}" "${SCRIPT}"
        assert_success
    done
    run grep -E 'systemctl mask "\$\{timer\}"' "${SCRIPT}"
    assert_success
    # Masked, not merely disabled: a dnf-automatic install or update re-enables a
    # disabled timer through its preset.
    run grep -E '"\$\{state\}" != "masked"' "${SCRIPT}"
    assert_success
}

@test "the image does not enable sackd (login-only; slurm-gcp enables it there)" {
    local pkr="${REPO_ROOT}/gcp/bakery/cesm-hpc/cesm-slurm.pkr.hcl"
    run grep -E 'systemctl enable( --now)? sackd' "${pkr}"
    # The only enable left is inside login_slurm_fixup.sh, which exits on any
    # host that is not a login node.
    assert_output --partial 'enable --now sackd'
    run grep -cE '"sudo systemctl enable sackd' "${pkr}"
    assert_output "0"
    run grep -E '"sudo systemctl disable sackd' "${pkr}"
    assert_success
}
