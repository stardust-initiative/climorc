#!/bin/bash
# =============================================================================
# CESM Code Setup Script (Cloud-Agnostic)
# =============================================================================
# Downloads a CESM release and configures machine-specific XML files.
# Supports both AWS ParallelCluster and GCP Cluster Toolkit environments.
#
# Environment variables (set by cloud-specific wrapper):
#   CESM_DATA_ROOT - Base path for CESM data (default: /shared/cesm)
#   CESM_MACHINE   - Machine name for config (e.g., aws-pcluster or gcp-cluster-toolkit)
#   CESM_USER      - User to own CESM files (default: ubuntu for AWS, $(whoami) for GCP)
#   CESM_VERSION   - CESM release to install (default: 2.1.5). Set 2.2.0 to install
#                    alongside 2.1.5 under a separate /shared/cesm/CESM<ver>/ tree.
#   CESM_GIT_TAG   - Git tag to clone (default: release-cesm${CESM_VERSION})
#   CESM_WRITE_BASHRC - Append CESM env to ~/.bashrc? (default: true for 2.1.5,
#                    false otherwise, so a 2.2.0 install doesn't clobber the
#                    default CESM_ROOT/PATH that point at 2.1.5)
#
# Usage: sudo ./setup_cesm.sh
#        CESM_VERSION=2.2.0 sudo -E ./setup_cesm.sh   # side-by-side (issue #159)
# =============================================================================

set -e

# -----------------------------------------------------------------------------
# Configuration
# -----------------------------------------------------------------------------

# Detect cloud provider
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

CLOUD_PROVIDER=$(detect_cloud_provider)
echo "Detected cloud provider: ${CLOUD_PROVIDER}"

# Both clouds mount shared storage at /shared
CESM_DATA_ROOT="${CESM_DATA_ROOT:-/shared/cesm}"

# Set cloud-specific defaults
if [ "${CLOUD_PROVIDER}" = "gcp" ]; then
    CESM_MACHINE="${CESM_MACHINE:-gcp-cluster-toolkit}"
    CESM_USER="${CESM_USER:-$(whoami)}"
else
    CESM_MACHINE="${CESM_MACHINE:-aws-pcluster}"
    CESM_USER="${CESM_USER:-ubuntu}"
fi

# -----------------------------------------------------------------------------
# CESM version selection (side-by-side installs, issue #159)
# -----------------------------------------------------------------------------
# Defaults preserve the historical single-version behavior (2.1.5). A 2.2.0
# install lands under its own /shared/cesm/CESM2.2.0/ tree; nothing about an
# existing 2.1.5 install is touched.
CESM_VERSION="${CESM_VERSION:-2.1.5}"
CESM_GIT_TAG="${CESM_GIT_TAG:-release-cesm${CESM_VERSION}}"
CESM_VER_DIR="CESM${CESM_VERSION}"          # e.g. CESM2.1.5 / CESM2.2.0
# Only the primary (2.1.5) install writes the default CESM env to ~/.bashrc; a
# secondary version must not overwrite CESM_ROOT/PATH pointing at 2.1.5.
if [ "${CESM_VERSION}" = "2.1.5" ]; then
    CESM_WRITE_BASHRC="${CESM_WRITE_BASHRC:-true}"
else
    CESM_WRITE_BASHRC="${CESM_WRITE_BASHRC:-false}"
fi

echo "Setting up CESM code..."
echo "  CESM_DATA_ROOT: ${CESM_DATA_ROOT}"
echo "  CESM_MACHINE:   ${CESM_MACHINE}"
echo "  CESM_USER:      ${CESM_USER}"
echo "  CESM_VERSION:   ${CESM_VERSION} (tag ${CESM_GIT_TAG})"

# -----------------------------------------------------------------------------
# Directory Structure
# -----------------------------------------------------------------------------
#
# Directory structure (CESM_VER_DIR = CESM<version>, e.g. CESM2.1.5 / CESM2.2.0):
#   ${CESM_DATA_ROOT}/${CESM_VER_DIR}/
#   ├── ${CESM_VER_DIR}/    # Git clone (nested structure)
#   │   └── cime/scripts/
#   ├── cases/
#   ├── output/
#   ├── archive/
#   └── bld_cases/
#
#   ${CESM_DATA_ROOT}/scripts/       # Helper scripts
#   ${CESM_DATA_ROOT}/inputdata/       # CESM input data

# -----------------------------------------------------------------------------
# Environment Setup
# -----------------------------------------------------------------------------

# Set up environment variables in bashrc
USER_HOME=$(getent passwd "${CESM_USER}" | cut -d: -f6)
if [ -z "${USER_HOME}" ]; then
    USER_HOME="/home/${CESM_USER}"
fi

# Only the primary install writes the default CESM env, and only once (a marker
# guard keeps re-runs from appending duplicate blocks).
if [ "${CESM_WRITE_BASHRC}" = "true" ] \
   && ! grep -q "# CESM Environment Variables (${CLOUD_PROVIDER})" "${USER_HOME}/.bashrc" 2>/dev/null; then
    echo "Adding CESM environment variables to user's bashrc..."
    cat >> "${USER_HOME}/.bashrc" << EOF

# CESM Environment Variables (${CLOUD_PROVIDER})
export CESM_ROOT=${CESM_DATA_ROOT}/${CESM_VER_DIR}
export CESM_INPUT_ROOT=${CESM_DATA_ROOT}/inputdata
export PATH=\$CESM_ROOT/${CESM_VER_DIR}/cime/scripts:\$PATH
EOF
else
    echo "Skipping ~/.bashrc CESM env (CESM_WRITE_BASHRC=${CESM_WRITE_BASHRC})"
fi

# Source the new environment for this script
export CESM_ROOT="${CESM_DATA_ROOT}/${CESM_VER_DIR}"
export CESM_INPUT_ROOT="${CESM_DATA_ROOT}/inputdata"
export PATH="${CESM_ROOT}/${CESM_VER_DIR}/cime/scripts:${PATH}"

# -----------------------------------------------------------------------------
# Create Directories
# -----------------------------------------------------------------------------

echo "Creating CESM directories on shared storage..."
mkdir -p "${CESM_DATA_ROOT}/${CESM_VER_DIR}/cases"
mkdir -p "${CESM_DATA_ROOT}/${CESM_VER_DIR}/output"
mkdir -p "${CESM_DATA_ROOT}/${CESM_VER_DIR}/archive"
mkdir -p "${CESM_DATA_ROOT}/${CESM_VER_DIR}/bld_cases"
mkdir -p "${CESM_DATA_ROOT}/scripts"
mkdir -p "${CESM_DATA_ROOT}/inputdata"
mkdir -p "${CESM_DATA_ROOT}/tmp"

# Also create cases at the root level (common convention)
mkdir -p "${CESM_DATA_ROOT}/cases"

# -----------------------------------------------------------------------------
# Copy Helper Scripts
# -----------------------------------------------------------------------------

echo "Setting up CESM helper scripts..."

# The cloud-specific provisioner should have placed these files in /tmp
if [ -f /tmp/set_case_env.sh ]; then
    cp /tmp/set_case_env.sh "${CESM_DATA_ROOT}/scripts/"
    chmod +x "${CESM_DATA_ROOT}/scripts/set_case_env.sh"
fi

# Note: Helper scripts (sync-input, sync-cesm-data, apply-cesm-mods,
# view-sync-logs) are installed at /usr/local/bin/ by cloud-specific
# provisioners. Do NOT place copies in ${CESM_DATA_ROOT}/scripts/ —
# they would persist on shared storage and could shadow newer versions.

echo "Helper scripts copied to ${CESM_DATA_ROOT}/scripts/"

# -----------------------------------------------------------------------------
# Clone CESM
# -----------------------------------------------------------------------------

CESM_CLONE_DIR="${CESM_DATA_ROOT}/${CESM_VER_DIR}/${CESM_VER_DIR}"
# A previous install that died partway (e.g. a pre-cosp2-fix installer that
# aborted at cosp2) leaves an INCOMPLETE clone, and `git clone` then refuses to
# write into it ("destination path already exists and is not an empty
# directory"). Detect completeness via clubb (checked out only after the cosp2
# repair + second pass) and re-clone if incomplete — mirroring init_cesm.sh's
# incomplete-install cleanup. A complete tree is left as-is (the checkout/verify
# below are idempotent no-ops on it).
if [ -f "${CESM_CLONE_DIR}/components/cam/src/physics/clubb/constants_clubb.F90" ]; then
    echo "CESM ${CESM_VERSION} already checked out at ${CESM_CLONE_DIR}; skipping clone."
else
    if [ -e "${CESM_CLONE_DIR}" ]; then
        echo "Removing incomplete existing clone at ${CESM_CLONE_DIR}..."
        rm -rf "${CESM_CLONE_DIR}"
    fi
    echo "Cloning CESM repository (${CESM_GIT_TAG})..."
    # Clone to nested path (matching both AWS and GCP structure)
    git clone -b "${CESM_GIT_TAG}" https://github.com/ESCOMP/CESM.git "${CESM_CLONE_DIR}"
fi

echo "Checking out external dependencies..."
cd "${CESM_CLONE_DIR}"

# NCAR's svn hosts (svn-ccsm-models / svn-ccsm-inputdata .cgd.ucar.edu) serve a
# cert whose CN (svn.cgd.ucar.edu) doesn't match the hostname, and it rotates
# periodically. manage_externals shells out to `svn` non-interactively for the
# svn externals (chem_proc, carma), which then fails cert verification — a
# 2026-07-06 cert rotation silently broke checkout_externals on every cluster
# created after (only components/cam got checked out). See #138 / #141.
#
# Run checkout_externals through a thin `svn` wrapper that trusts recoverable
# cert failures for the server-contacting subcommands, so the checkout succeeds
# regardless of the current cert (rotation-proof; no baked cert fingerprint to
# go stale). Scoped to the run via PATH and removed after.
_run_checkout_externals() {
    local _w _rc
    _w="$(mktemp -d)"
    cat > "${_w}/svn" <<'SVNWRAP'
#!/bin/bash
case "$1" in
  checkout|co|export|update|up|switch|ls|list|info|cat|import|relocate)
    exec /usr/bin/svn "$@" --non-interactive \
      --trust-server-cert-failures=unknown-ca,cn-mismatch,expired,not-yet-valid,other ;;
  *) exec /usr/bin/svn "$@" ;;
esac
SVNWRAP
    chmod +x "${_w}/svn"
    PATH="${_w}:${PATH}" ./manage_externals/checkout_externals
    _rc=$?
    rm -rf "${_w}"
    return ${_rc}
}

# First pass. Tolerate a non-zero exit: on CESM 2.2.0 the cosp2 external is
# fetched over GitHub's Subversion bridge, which GitHub retired 2024-01-08, so
# checkout_externals dies at cosp2 and — critically — ABORTS every CAM external
# ordered after it (clubb, silhs, pumas, atmos_phys, fv3). The cosp2 repair
# below fixes cosp2 and re-runs to complete those; the completeness verify
# further down is the real gate. (2.1.5 exits 0 here and skips all of this.)
set +e
_run_checkout_externals
set -e

# --- cosp2 checkout repair (issue #159) --------------------------------------
# Repopulate cosp2 from the v2.1.4cesm git tag — the tag's src/ maps to
# cosp2/src, exactly what the (dead) svn external would have produced — then
# drop the svn [cosp2] stanza and re-run checkout_externals so the git externals
# skipped after cosp2 get checked out. 2.1.5 lands cosp.F90 via git already, so
# this whole block is a no-op there.
_CAM_DIR="${CESM_CLONE_DIR}/components/cam"
_COSP2_DIR="${_CAM_DIR}/src/physics/cosp2/src"
_CAM_EXTERNALS="${_CAM_DIR}/Externals_CAM.cfg"
if [ -d "${_CAM_DIR}/src/physics/cosp2" ] && [ ! -f "${_COSP2_DIR}/cosp.F90" ]; then
    echo "cosp2 external missing (GitHub svn retired) — repairing from git tag v2.1.4cesm..."
    _COSP2_TMP="$(mktemp -d)"
    if git clone --depth 1 --branch v2.1.4cesm https://github.com/CFMIP/COSPv2.0 "${_COSP2_TMP}/COSPv2.0"; then
        mkdir -p "${_COSP2_DIR}"
        cp -a "${_COSP2_TMP}/COSPv2.0/src/." "${_COSP2_DIR}/"
        echo "cosp2 repaired into ${_COSP2_DIR}"
    else
        echo "WARNING: cosp2 git repair failed (network?) — verify will catch it." >&2
    fi
    rm -rf "${_COSP2_TMP}"

    # Now complete the git externals the first pass skipped when cosp2 aborted
    # the CAM checkout (clubb, silhs, pumas, atmos_phys, fv3 — plus the other
    # components' nested externals: clm/fates, pop/CVMix, etc.). Drop the dead
    # [cosp2] stanza so checkout_externals won't retry the svn URL. Editing the
    # tracked Externals_CAM.cfg dirties the CAM repo, and manage_externals then
    # REFUSES to touch a component that isn't clean (skips all its externals),
    # so hide the edit with `assume-unchanged`: CAM reads clean AND stays pinned
    # at its tag, while checkout_externals reads the cosp2-free cfg. Verified on
    # a live 2.2.0 checkout (issue #159).
    if [ -f "${_CAM_EXTERNALS}" ] && grep -q '^\[cosp2\]' "${_CAM_EXTERNALS}"; then
        echo "Dropping dead cosp2 stanza (assume-unchanged) and re-running checkout_externals..."
        awk 'BEGIN{s=0} /^\[cosp2\]/{s=1;next} /^\[/{s=0} !s{print}' \
            "${_CAM_EXTERNALS}" > "${_CAM_EXTERNALS}.tmp" && mv "${_CAM_EXTERNALS}.tmp" "${_CAM_EXTERNALS}"
        git -C "${_CAM_DIR}" update-index --assume-unchanged Externals_CAM.cfg 2>/dev/null || true
        set +e
        _run_checkout_externals
        set -e
    fi
fi

# checkout_externals can exit 0 or non-zero yet still leave a PARTIAL tree if a
# single external failed. Verify the components + CAM externals a real (non-X)
# build needs are actually present, so a broken checkout fails loudly here (set
# -e) instead of masquerading as a successful install and blowing up at
# case.build time (#141).
echo "Verifying CESM checkout completeness..."
_cesm_missing=""
for _p in components/cam/src/physics/clubb/constants_clubb.F90 \
          components/cam/src/physics/carma/base/carma_globaer.h \
          components/clm/cime_config/config_component.xml \
          components/cice/cime_config/config_component.xml; do
    [ -e "${CESM_CLONE_DIR}/${_p}" ] || _cesm_missing="${_cesm_missing} ${_p}"
done
# CESM 2.2.0 (CAM6.3) adds the cosp2 driver plus required git externals a real
# build needs; a partial checkout of any of these otherwise only surfaces at
# case.build. Use non-empty-dir checks for the new externals to avoid pinning
# fragile per-file sentinels.
case "${CESM_VERSION}" in
  2.2.*)
    [ -f "${_COSP2_DIR}/cosp.F90" ] || _cesm_missing="${_cesm_missing} components/cam/src/physics/cosp2/src/cosp.F90"
    for _d in components/cam/src/physics/pumas \
              components/cam/src/physics/silhs \
              components/cam/src/atmos_phys \
              components/cam/src/dynamics/fv3/atmos_cubed_sphere; do
        if [ ! -d "${CESM_CLONE_DIR}/${_d}" ] || [ -z "$(ls -A "${CESM_CLONE_DIR}/${_d}" 2>/dev/null)" ]; then
            _cesm_missing="${_cesm_missing} ${_d}(empty)"
        fi
    done
    ;;
esac
if [ -n "${_cesm_missing}" ]; then
    echo "ERROR: CESM checkout incomplete — missing:${_cesm_missing}" >&2
    echo "ERROR: checkout_externals likely failed (network or NCAR svn cert, #138)." >&2
    exit 1
fi
echo "CESM checkout complete and verified."

# -----------------------------------------------------------------------------
# Configure Machine XML Files via ~/.cime/ (CIME-supported approach)
# -----------------------------------------------------------------------------
# CIME natively merges config files from ~/.cime/ with its built-in defaults.
# This avoids modifying CIME's tracked files (which can cause schema errors)
# and allows multi-user access via shared config directory + symlinks.

echo "Setting up custom machine configuration..."

CIME_CONFIG_DIR="${CESM_DATA_ROOT}/cime_config"
mkdir -p "${CIME_CONFIG_DIR}"

# Copy config files to shared location (cloud-specific provisioner places them in /tmp)
if [ -f "/tmp/config_machines.xml" ]; then
    cp "/tmp/config_machines.xml" "${CIME_CONFIG_DIR}/config_machines.xml"
    echo "Installed config_machines.xml for ${CESM_MACHINE}"
fi

if [ -f "/tmp/config_compilers.xml" ]; then
    cp "/tmp/config_compilers.xml" "${CIME_CONFIG_DIR}/config_compilers.xml"
    echo "Installed config_compilers.xml for ${CESM_MACHINE}"
fi

if [ -f "/tmp/config_batch.xml" ]; then
    cp "/tmp/config_batch.xml" "${CIME_CONFIG_DIR}/config_batch.xml"
    echo "Installed config_batch.xml for ${CESM_MACHINE}"
fi

# Set up ~/.cime/ symlinks for the CESM user
echo "Setting up ~/.cime/ for user ${CESM_USER}..."
USER_CIME="${USER_HOME}/.cime"
mkdir -p "${USER_CIME}"
for cfg in config_machines.xml config_compilers.xml config_batch.xml; do
    if [ -f "${CIME_CONFIG_DIR}/${cfg}" ]; then
        ln -sf "${CIME_CONFIG_DIR}/${cfg}" "${USER_CIME}/${cfg}"
    fi
done
chown -R "${CESM_USER}:${CESM_USER}" "${USER_CIME}"

# Set up /etc/skel/.cime/ so future users (e.g., IAP SSH) get it automatically.
# Requires root — skip gracefully if running as non-root (e.g., sudo -u ubuntu on AWS).
if [ "$(id -u)" = "0" ]; then
    mkdir -p /etc/skel/.cime
    for cfg in config_machines.xml config_compilers.xml config_batch.xml; do
        if [ -f "${CIME_CONFIG_DIR}/${cfg}" ]; then
            ln -sf "${CIME_CONFIG_DIR}/${cfg}" "/etc/skel/.cime/${cfg}"
        fi
    done
fi

# Set up ~/.cime/ for all existing home directories (for multi-user clusters).
# Requires root for other users' homes — skip gracefully if non-root.
for home_dir in /home/*/; do
    [ -d "${home_dir}" ] || continue
    user_cime="${home_dir}.cime"
    mkdir -p "${user_cime}" 2>/dev/null || continue
    for cfg in config_machines.xml config_compilers.xml config_batch.xml; do
        if [ -f "${CIME_CONFIG_DIR}/${cfg}" ]; then
            ln -sf "${CIME_CONFIG_DIR}/${cfg}" "${user_cime}/${cfg}" 2>/dev/null || true
        fi
    done
    dir_user=$(stat -c '%U' "${home_dir}" 2>/dev/null || echo "")
    if [ -n "${dir_user}" ]; then
        chown -R "${dir_user}:${dir_user}" "${user_cime}" 2>/dev/null || true
    fi
done

echo "Machine configuration installed to ${CIME_CONFIG_DIR}/ with ~/.cime/ symlinks"

# -----------------------------------------------------------------------------
# Apply Python XML Fix
# -----------------------------------------------------------------------------

echo "Applying Python XML fix..."
export GENERIC_XML_FILE="${CESM_CLONE_DIR}/cime/scripts/lib/CIME/XML/generic_xml.py"

if [ -f "${GENERIC_XML_FILE}" ]; then
    cp "${GENERIC_XML_FILE}" "${GENERIC_XML_FILE}.backup"

    python3 << 'PYFIX'
import re
import os

filepath = os.environ.get('GENERIC_XML_FILE', '')
if not filepath:
    print("GENERIC_XML_FILE not set")
    exit(1)

with open(filepath, 'r') as f:
    content = f.read()

# Find the xmlout.write(xmlstr) line and add the bytes check before it
old_pattern = r'(\s+)(xmlout\.write\(xmlstr\))'
new_code = r'\1if isinstance(xmlstr, bytes): xmlstr = xmlstr.decode("utf-8")\n\1\2'

if 'isinstance(xmlstr, bytes)' not in content:
    content = re.sub(old_pattern, new_code, content)
    with open(filepath, 'w') as f:
        f.write(content)
    print("Applied XML encoding fix")
else:
    print("Fix already applied, skipping")
PYFIX

    echo "Applied XML encoding fix to ${GENERIC_XML_FILE}"
else
    echo "Warning: ${GENERIC_XML_FILE} not found, skipping XML encoding fix"
fi

# -----------------------------------------------------------------------------
# Set Ownership
# -----------------------------------------------------------------------------

echo "Setting ownership for ${CESM_USER}..."
if [ "$(id -u)" -eq 0 ]; then
    chown -R "${CESM_USER}:${CESM_USER}" "${CESM_DATA_ROOT}"
elif ! chown -R "${CESM_USER}:${CESM_USER}" "${CESM_DATA_ROOT}" 2>/dev/null; then
    # Not root (AWS runs this as the CESM user): it cannot take files root owns, such
    # as init_cesm.sh's CESM_INSTALL_FAILED sentinel from an earlier attempt. The
    # checkout itself is done and verified by now, so this must not fail the install.
    echo "Warning: some files under ${CESM_DATA_ROOT} are not ${CESM_USER}'s and could not be changed:"
    find "${CESM_DATA_ROOT}" ! -user "${CESM_USER}" -print 2>/dev/null | head -5
fi

# -----------------------------------------------------------------------------
# Summary
# -----------------------------------------------------------------------------

echo ""
echo "=============================================="
echo "CESM setup completed successfully!"
echo "=============================================="
echo ""
echo "Environment variables added to ${USER_HOME}/.bashrc"
echo "CESM code downloaded to ${CESM_CLONE_DIR}"
echo "Machine and compiler configurations updated for: ${CESM_MACHINE}"
echo ""
echo "Key paths:"
echo "  CESM_ROOT:      ${CESM_DATA_ROOT}/${CESM_VER_DIR}"
echo "  CESM Code:      ${CESM_CLONE_DIR}"
echo "  CIME Scripts:   ${CESM_CLONE_DIR}/cime/scripts"
echo "  Cases:          ${CESM_DATA_ROOT}/cases"
echo "  Input Data:     ${CESM_DATA_ROOT}/inputdata"
echo "  Output:         ${CESM_DATA_ROOT}/${CESM_VER_DIR}/output"
echo "  Archive:        ${CESM_DATA_ROOT}/${CESM_VER_DIR}/archive"
echo "  Build Cases:    ${CESM_DATA_ROOT}/${CESM_VER_DIR}/bld_cases"
echo "  Helper Scripts: ${CESM_DATA_ROOT}/scripts"
echo ""
echo "Example workflow:"
echo "  MODEL=F2000climo"
echo "  CASE_DIR=${CESM_DATA_ROOT}/cases/test_\${MODEL}_f19_f19_mg17"
echo ""
echo "  cd ${CESM_CLONE_DIR}/cime/scripts"
echo "  ./create_newcase --case \$CASE_DIR --compset \$MODEL --res f19_f19_mg17 --mach ${CESM_MACHINE} --run-unsupported"
echo "  cd \$CASE_DIR"
echo "  source ${CESM_DATA_ROOT}/scripts/set_case_env.sh"
echo "  ./case.setup"
echo "  ./case.build"
echo "  ./case.submit"
echo ""
echo "Ready for building a case!"
