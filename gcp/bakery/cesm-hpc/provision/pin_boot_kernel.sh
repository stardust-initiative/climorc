#!/bin/bash
# =============================================================================
# Pin the boot kernel to a release series and prove Lustre works on it (#91, #145, #239)
# =============================================================================
# The base image's lustre-client DKMS module only builds for its own kernel
# series (today: Rocky 9.8 + lustre-client 2.14.0_ddn256 -> el9_8). gcp_base.sh
# excludes kernel upgrades from dnf; this script guards against a newer kernel
# pre-staged in the base image by making the highest installed kernel of the
# series the default boot entry, building the lustre-client DKMS module for
# exactly that kernel, and verifying lustre.ko landed. If lustre.ko is missing
# for the booted kernel, /shared fails to mount on EVERY node (controller +
# compute) and the cluster is silently useless.
#
# The series is the Packer variable `boot_kernel_series` (cesm-slurm.pkr.hcl),
# which changes together with the base image; this script has no default of its
# own so the two cannot drift. There is no fallback kernel: a base image without
# that series is not one this bakery has validated, so the build stops (#239).
#
# Usage: sudo env BOOT_KERNEL_SERIES=el9_8 ./pin_boot_kernel.sh
#   BOOT_DIR / MODULES_DIR override /boot and /lib/modules (tests only).
# =============================================================================

set -euo pipefail

BOOT_DIR="${BOOT_DIR:-/boot}"
MODULES_DIR="${MODULES_DIR:-/lib/modules}"
KERNEL_SERIES="${BOOT_KERNEL_SERIES:-}"

die() {
    local line
    for line in "$@"; do
        echo "ERROR: ${line}" >&2
    done
    exit 1
}

# Highest installed kernel of the series, by version (sort -V, so 611.100 beats
# 611.99). Prints nothing when there is none; never fails under `set -e`.
select_kernel() {
    local kernels=()
    local k
    for k in "${BOOT_DIR}"/vmlinuz-*"${KERNEL_SERIES}"*; do
        [ -e "$k" ] && kernels+=("$k")
    done
    if [ "${#kernels[@]}" -gt 0 ]; then
        printf '%s\n' "${kernels[@]}" | sort -V | tail -1
    fi
}

main() {
    # Validated here too, not only in Packer: the value becomes part of a glob.
    if [[ ! "${KERNEL_SERIES}" =~ ^el[0-9]+_[0-9]+$ ]]; then
        die "BOOT_KERNEL_SERIES must look like el<major>_<minor> (e.g. el9_7), got '${KERNEL_SERIES}'." \
            "It comes from the boot_kernel_series Packer variable in cesm-slurm.pkr.hcl."
    fi
    echo "Pinning the default boot kernel to ${KERNEL_SERIES}..."

    local kernel
    kernel="$(select_kernel)"
    if [ -z "${kernel}" ]; then
        local installed
        installed="$(cd "${BOOT_DIR}" 2>/dev/null && compgen -G 'vmlinuz-*' | tr '\n' ' ' || true)"
        die "no ${KERNEL_SERIES} kernel found under ${BOOT_DIR} (installed: ${installed:-none})." \
            "The base image's lustre-client DKMS module is expected to build for ${KERNEL_SERIES}," \
            "so without it this image could not mount /shared on any node. The base image" \
            "(slurm_image_family) has likely moved on: pin it to an image with a ${KERNEL_SERIES} kernel," \
            "or validate lustre-client on the new kernel and set boot_kernel_series to match." \
            "Aborting image build."
    fi
    local kver="${kernel#"${BOOT_DIR}"/vmlinuz-}"

    grubby --set-default "${kernel}" || die "grubby --set-default ${kernel} failed. Aborting image build."
    local default
    default="$(grubby --default-kernel)"
    if [ "${default}" != "${kernel}" ]; then
        die "grubby reports default kernel '${default}' after pinning '${kernel}'. Aborting image build."
    fi
    echo "Default boot kernel pinned to: ${default}"

    # Build ONLY the lustre-client DKMS module for the pinned kernel. `dkms
    # autoinstall` would also (re)build every other DKMS module (e.g. the nvidia
    # driver), which is slow and drops packer's SSH mid-provision ("Script
    # disconnected unexpectedly"). The base image's module may have been built for
    # an older kernel of the series than the highest one pinned here, hence -k.
    # Match just "lustre-client/<version>" — stop at the first ':' ',' or space.
    # On a fresh image dkms status reads "lustre-client/2.15.8: added" (no commas),
    # so a "[^,]*" capture would greedily swallow ": added" and break dkms install.
    local lustre_dkms
    lustre_dkms="$(dkms status 2>/dev/null | grep -oE 'lustre-client/[^,: ]+' | head -1 || true)"
    if [ -n "${lustre_dkms}" ]; then
        echo "Building lustre DKMS (${lustre_dkms}) for pinned kernel ${kver}..."
        dkms install "${lustre_dkms}" -k "${kver}" \
            || echo "WARNING: dkms install ${lustre_dkms} reported errors for ${kver}" >&2
    else
        echo "WARNING: no lustre-client DKMS module found in dkms status" >&2
    fi

    # The check that matters, whichever way the module got there.
    # Process substitution, not a pipe: under pipefail an early-exiting grep -q can
    # SIGPIPE find and report a module that exists as missing (SC2337).
    if ! grep -q . < <(find "${MODULES_DIR}/${kver}" -name 'lustre.ko*' 2>/dev/null); then
        die "lustre.ko was not built for pinned kernel ${kver};" \
            "/shared Lustre mount would fail on every node. Aborting image build."
    fi
    echo "Verified: lustre.ko present for pinned kernel ${kver}"
    echo "Boot kernel: ${kver} (${KERNEL_SERIES}, default entry and lustre.ko verified)"
}

if [ "${BASH_SOURCE[0]}" = "$0" ]; then
    main "$@"
fi
