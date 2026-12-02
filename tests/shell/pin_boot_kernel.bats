#!/usr/bin/env bats

# Tests for gcp/bakery/cesm-hpc/provision/pin_boot_kernel.sh (issues #145, #239)
#
# Runs the REAL script against a fake /boot and /lib/modules (BOOT_DIR,
# MODULES_DIR) with grubby and dkms stubbed on PATH, so each outcome of the
# image build's kernel pin is exercised rather than grepped for.

load helpers

setup() {
    SCRIPT="${REPO_ROOT}/gcp/bakery/cesm-hpc/provision/pin_boot_kernel.sh"
    export BOOT_KERNEL_SERIES="el9_7"
    export BOOT_DIR="${BATS_TEST_TMPDIR}/boot"
    export MODULES_DIR="${BATS_TEST_TMPDIR}/modules"
    export STUB_STATE="${BATS_TEST_TMPDIR}/state"
    local bin="${BATS_TEST_TMPDIR}/bin"
    mkdir -p "${BOOT_DIR}" "${MODULES_DIR}" "${STUB_STATE}" "${bin}"

    # grubby: remembers --set-default and reports it back from --default-kernel.
    cat > "${bin}/grubby" <<'STUB'
#!/bin/bash
echo "grubby $*" >> "${STUB_STATE}/calls.log"
case "$1" in
    --set-default)
        [ -n "${GRUBBY_SET_FAILS:-}" ] && exit 1
        [ -n "${GRUBBY_IGNORES_SET:-}" ] || echo "$2" > "${STUB_STATE}/default" ;;
    --default-kernel) cat "${STUB_STATE}/default" 2>/dev/null || echo "/boot/vmlinuz-other" ;;
esac
STUB

    # dkms: `status` prints $DKMS_STATUS; `install ... -k KVER` drops lustre.ko
    # for KVER unless DKMS_BUILD_FAILS is set (then it installs nothing, exit 10).
    cat > "${bin}/dkms" <<'STUB'
#!/bin/bash
echo "dkms $*" >> "${STUB_STATE}/calls.log"
case "$1" in
    status) printf '%s\n' "${DKMS_STATUS-lustre-client/2.15.8: added}" ;;
    install)
        [ -n "${DKMS_BUILD_FAILS:-}" ] && exit 10
        mkdir -p "${MODULES_DIR}/$4/extra/lustre" && touch "${MODULES_DIR}/$4/extra/lustre/lustre.ko.xz" ;;
esac
STUB
    chmod +x "${bin}/grubby" "${bin}/dkms"
    export PATH="${bin}:${PATH}"
}

kernels() {
    local k
    for k in "$@"; do touch "${BOOT_DIR}/vmlinuz-${k}"; done
}

@test "pin_boot_kernel.sh is valid bash" {
    run bash -n "${SCRIPT}"
    assert_success
}

@test "no el9_7 kernel: fails with guidance, before touching the boot entry (#239)" {
    kernels 5.14.0-687.1.1.el9_8.x86_64
    run "${SCRIPT}"
    assert_failure 1
    assert_output --partial "no el9_7 kernel found under ${BOOT_DIR}"
    assert_output --partial "installed: vmlinuz-5.14.0-687.1.1.el9_8.x86_64"
    assert_output --partial "set boot_kernel_series to match"
    assert_output --partial "Aborting image build"
    refute_output --partial "Verified"
    assert_file_not_exists "${STUB_STATE}/calls.log"
}

@test "the series is not hardcoded: a different one pins that series' kernel" {
    kernels 5.14.0-611.100.1.el9_7.x86_64 5.14.0-687.1.1.el9_8.x86_64 5.14.0-687.3.1.el9_8.x86_64
    BOOT_KERNEL_SERIES=el9_8 run "${SCRIPT}"
    assert_success
    run cat "${STUB_STATE}/calls.log"
    assert_line "grubby --set-default ${BOOT_DIR}/vmlinuz-5.14.0-687.3.1.el9_8.x86_64"
}

@test "missing or malformed series: refuses before touching anything" {
    kernels 5.14.0-611.5.1.el9_7.x86_64
    local bad
    for bad in "" "el9" "9_7" "el9_7*" "el9_7 el9_8"; do
        BOOT_KERNEL_SERIES="${bad}" run "${SCRIPT}"
        assert_failure 1
        assert_output --partial "BOOT_KERNEL_SERIES must look like el<major>_<minor>"
    done
    assert_file_not_exists "${STUB_STATE}/calls.log"
}

@test "packer owns the default and passes it through sudo" {
    local pkr="${REPO_ROOT}/gcp/bakery/cesm-hpc/cesm-slurm.pkr.hcl"
    # The one place the default lives, next to the base image it depends on...
    run grep -A3 'variable "boot_kernel_series"' "${pkr}"
    assert_output --partial 'default     = "el9_8"'
    # ...and `sudo env`, because plain sudo would drop an exported variable.
    run grep -F 'sudo env BOOT_KERNEL_SERIES=${var.boot_kernel_series} /tmp/pin_boot_kernel.sh' "${pkr}"
    assert_success
}

@test "empty /boot: fails with guidance, not a bare exit 2 (#239)" {
    run "${SCRIPT}"
    assert_failure 1
    assert_output --partial "no el9_7 kernel found"
    assert_output --partial "installed: none"
}

@test "multiple versions: pins the highest el9_7 by version, not by glob order" {
    # Lexically 611.100 < 611.99 < 611.9; by version it is the highest. The el9_8
    # kernel is newer still and must be ignored.
    kernels 5.14.0-611.9.1.el9_7.x86_64 5.14.0-611.99.1.el9_7.x86_64 \
        5.14.0-611.100.1.el9_7.x86_64 5.14.0-687.1.1.el9_8.x86_64
    run "${SCRIPT}"
    assert_success
    run cat "${STUB_STATE}/calls.log"
    assert_line "grubby --set-default ${BOOT_DIR}/vmlinuz-5.14.0-611.100.1.el9_7.x86_64"
    assert_line "dkms install lustre-client/2.15.8 -k 5.14.0-611.100.1.el9_7.x86_64"
}

@test "success: summary names the kernel and the checks that passed" {
    kernels 5.14.0-611.5.1.el9_7.x86_64
    run "${SCRIPT}"
    assert_success
    assert_output --partial "Default boot kernel pinned to: ${BOOT_DIR}/vmlinuz-5.14.0-611.5.1.el9_7.x86_64"
    assert_output --partial "Verified: lustre.ko present for pinned kernel 5.14.0-611.5.1.el9_7.x86_64"
    assert_output --partial "default entry and lustre.ko verified"
}

@test "missing module: dkms build fails and lustre.ko is absent -> abort" {
    kernels 5.14.0-611.5.1.el9_7.x86_64
    DKMS_BUILD_FAILS=1 run "${SCRIPT}"
    assert_failure 1
    assert_output --partial "dkms install lustre-client/2.15.8 reported errors"
    assert_output --partial "lustre.ko was not built for pinned kernel 5.14.0-611.5.1.el9_7.x86_64"
    refute_output --partial "Verified"
}

@test "missing module: lustre.ko exists only for another kernel -> abort" {
    # The base image built it for an older el9_7; the pin picked a newer one.
    kernels 5.14.0-611.3.1.el9_7.x86_64 5.14.0-611.5.1.el9_7.x86_64
    mkdir -p "${MODULES_DIR}/5.14.0-611.3.1.el9_7.x86_64/extra" \
        && touch "${MODULES_DIR}/5.14.0-611.3.1.el9_7.x86_64/extra/lustre.ko.xz"
    DKMS_BUILD_FAILS=1 run "${SCRIPT}"
    assert_failure 1
    assert_output --partial "lustre.ko was not built for pinned kernel 5.14.0-611.5.1.el9_7.x86_64"
}

@test "no lustre-client in dkms status: warns, and passes only if lustre.ko is already there" {
    kernels 5.14.0-611.5.1.el9_7.x86_64
    DKMS_STATUS="" run "${SCRIPT}"
    assert_failure 1
    assert_output --partial "no lustre-client DKMS module found"

    mkdir -p "${MODULES_DIR}/5.14.0-611.5.1.el9_7.x86_64/extra" \
        && touch "${MODULES_DIR}/5.14.0-611.5.1.el9_7.x86_64/extra/lustre.ko"
    DKMS_STATUS="" run "${SCRIPT}"
    assert_success
    assert_output --partial "Verified: lustre.ko present"
}

@test "grubby not taking the pin is an error, not a success message" {
    kernels 5.14.0-611.5.1.el9_7.x86_64
    GRUBBY_IGNORES_SET=1 run "${SCRIPT}"
    assert_failure 1
    assert_output --partial "grubby reports default kernel"
}

@test "grubby --set-default failing is reported, not a silent exit" {
    kernels 5.14.0-611.5.1.el9_7.x86_64
    GRUBBY_SET_FAILS=1 run "${SCRIPT}"
    assert_failure 1
    assert_output --partial "grubby --set-default ${BOOT_DIR}/vmlinuz-5.14.0-611.5.1.el9_7.x86_64 failed"
}
