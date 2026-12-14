#!/usr/bin/env bats

# Tests for the GCP CESM CIME config invariants introduced for the Rocky 9 /
# slurm-gcp 6.12 toolchain (issue #91). These configs are delivered verbatim
# to the cluster (Ansible cesm-cime-config role), and the ordering of the
# PATH / LD_LIBRARY_PATH entries is load-bearing: a reorder silently
# reintroduces build failures that only surface on a live Rocky 9 cluster.
# Cheap grep-based guards keep those invariants from regressing.

setup() {
    load helpers
    CONFIG_DIR="${REPO_ROOT}/gcp/terraform/cesm-hpc/configs"
    COMPILERS="${CONFIG_DIR}/config_compilers.xml"
    MACHINES_GENERIC="${CONFIG_DIR}/config_machines.xml"
    MACHINES_H4D="${CONFIG_DIR}/config_machines_h4d.xml"
}

@test "config_compilers.xml does NOT bake -ffp-contract=off (FMA on, AWS parity #91)" {
    assert_file_exists "${COMPILERS}"
    # FMA contraction is intentionally left at gfortran's default (fast/on) to
    # match AWS; baking -ffp-contract=off diverged from AWS and caused the CARMA
    # inert-tracer NaN (issue #91). FMA-off is a per-case opt-in, not a baked flag.
    run grep -c -- "<append> -ffp-contract=off </append>" "${COMPILERS}"
    # grep -c exits 1 when count is 0 — assert on the count, not exit status.
    [ "${output}" -eq 0 ]
    # -march=znver3 -mtune=znver3 must be the active flag on both CFLAGS and
    # FFLAGS — the exact AWS-parity target (#91). The earlier x86-64-v3 (generic
    # tuning) NaN-crashed the inert-tracer CARMA case at nstep=1; a znver3 rebuild
    # ran clean, matching AWS. So the active flag is znver3, not x86-64-v3.
    # Two machine blocks now (gcp-cluster-toolkit + the side-by-side cesm22, #159),
    # each with CFLAGS + FFLAGS -> 4 appends. The cesm22 flags MUST match verbatim.
    run grep -c -- "<append> -march=znver3 -mtune=znver3 </append>" "${COMPILERS}"
    [ "${output}" -eq 4 ]
    # The rejected x86-64-v3 flag must not be actively appended (a comment
    # mention of it in the rationale is fine — hence match the <append> line).
    run grep -c -- "<append> -march=x86-64-v3" "${COMPILERS}"
    [ "${output}" -eq 0 ]
}

@test "config_machines LD_LIBRARY_PATH has no gcc-toolset path (base gfortran-11.5, #91)" {
    # gfortran-11.5 parity (#91): base gcc provides libgfortran/libstdc++ from
    # /usr/lib64 (default loader path), so there is no gcc-toolset lib64 prepend
    # and no LIBCTF workaround. Assert no actual toolset path is referenced
    # (explanatory comments may still mention the words "gcc-toolset").
    for f in "${MACHINES_GENERIC}" "${MACHINES_H4D}"; do
        assert_file_exists "$f"
        run grep -F '/opt/rh/gcc-toolset' "$f"
        assert_failure
    done
}

@test "config_machines PATH lists the pinned CMake first (Rocky 9 PIO1 cmake hang)" {
    # /opt/cmake-3.26.4/bin must precede the distro cmake 3.31.x on PATH.
    for f in "${MACHINES_GENERIC}" "${MACHINES_H4D}"; do
        run grep -E '<env name="PATH">/opt/cmake-3\.26\.4/bin' "$f"
        assert_success
    done
}

@test "all GCP deployment blueprints use the Rocky 9 image family" {
    # The Rocky 9 / slurm-gcp 6.12 images live in the cesm-slurm-rocky9 family;
    # every GCP deployment must consume that family (not the legacy cesm-slurm),
    # and none may be left on the bare family.
    local blueprints
    blueprints=$(find "${REPO_ROOT}/tests/snapshots/gcp/deployments" -path "*/blueprints/cesm-slurm.yaml")
    [ -n "${blueprints}" ]
    for bp in ${blueprints}; do
        run grep -E "family: cesm-slurm$" "$bp"
        assert_failure   # no instance_image left on the legacy family
        run grep -cE "family: cesm-slurm-rocky9$" "$bp"
        assert_success
        [ "${output}" -ge 1 ]
    done
}

@test "nodeset network tags match the deployment_name, not generic cesm-cluster" {
    # Firewall rules target instances by network tag, so every nodeset tag must
    # be the deployment-specific name (cesm-usc1b, cesm-euw4b-dev, ...), not the
    # generic cesm-cluster placeholder. (issue #43)
    local blueprints
    blueprints=$(find "${REPO_ROOT}/tests/snapshots/gcp/deployments" -path "*/blueprints/cesm-slurm.yaml")
    [ -n "${blueprints}" ]
    for bp in ${blueprints}; do
        local dn
        dn=$(grep -m1 -E '^  deployment_name:' "$bp" | awk '{print $2}')
        [ -n "${dn}" ]
        # No nodeset may carry the generic placeholder tag.
        run grep -E '^\s*- cesm-cluster$' "$bp"
        assert_failure
        # Every tag must be this deployment's name. A RENDERED blueprint writes
        # `$(vars.deployment_name)`, which gcluster resolves to exactly that, so both
        # spellings are accepted -- matching only the literal would fail a correct
        # generated blueprint for its formatting. Matched line-wise rather than by
        # slicing the tags: block, and bash-only: CI's python3 has no PyYAML.
        local tags
        tags=$(grep -E '^[[:space:]]*- (cesm-|\$\(vars\.deployment_name\))' "$bp" \
               | sed -E 's/^[[:space:]]*-[[:space:]]*//')
        [ -n "${tags}" ]
        while IFS= read -r tag; do
            [ -z "$tag" ] && continue
            [ "$tag" = "${dn}" ] || [ "$tag" = '$(vars.deployment_name)' ]
        done <<< "${tags}"
    done
}

@test "all GCP blueprints store gcluster state in the shared GCS backend" {
    # Cluster-layer state must live in the shared GCS backend, not locally under
    # gcluster-out/ — local state is per-machine and, when lost, makes
    # 'gcluster destroy' orphan the ephemeral startup-scripts/slurm buckets.
    # (issue #92). Each blueprint's gcluster prefix must also stay aligned with
    # its deployment-layer prefix: gcp/cesm-hpc/<code> -> gcp/cesm-hpc-gcluster/<code>.
    for dep in "${REPO_ROOT}"/tests/snapshots/gcp/deployments/*/; do
        local bp="${dep}blueprints/cesm-slurm.yaml"
        local be="${dep}backend.tf"
        assert_file_exists "$bp"
        assert_file_exists "$be"

        # Derive the expected gcluster prefix from the deployment-layer prefix.
        local dep_prefix gcluster_prefix
        dep_prefix=$(grep -oE 'gcp/cesm-hpc/[A-Za-z0-9-]+' "$be")
        [ -n "${dep_prefix}" ]
        gcluster_prefix="${dep_prefix/cesm-hpc/cesm-hpc-gcluster}"

        run grep -E '^terraform_backend_defaults:' "$bp"
        assert_success
        run grep -E '^  type: gcs$' "$bp"
        assert_success
        # The bucket is org-specific, so the blueprint templates it; deploy.sh
        # supplies the value from this deployment's gitignored backend.hcl.
        run grep -F '    bucket: $(vars.tfstate_bucket)' "$bp"
        assert_success
        run grep -E '^  tfstate_bucket: \(required\)' "$bp"
        assert_success

        # The prefix is either inlined (hand-written) or referenced through a var
        # (rendered). Both must resolve to the same value.
        if grep -qF '    prefix: $(vars.gcluster_backend_prefix)' "$bp"; then
            run grep -E "^  gcluster_backend_prefix: ${gcluster_prefix}\$" "$bp"
            assert_success
        else
            run grep -F "    prefix: ${gcluster_prefix}" "$bp"
            assert_success
        fi
    done
}

@test "EU clusters default to h4d, not h3 (znver3 build target)" {
    # The EU batch config and blueprints must default to h4d — h3 (Intel) would
    # SIGILL on the AMD -march=znver3 build (#91). AMD nodes (h4d/c2d) run it.
    local batch="${REPO_ROOT}/gcp/terraform/cesm-hpc/configs/config_batch_euw4.xml"
    run grep -E '<queue[^>]*default="true">h4d</queue>' "$batch"
    assert_success
    run grep -E 'default="true">h3</queue>' "$batch"
    assert_failure
    # A multi-partition blueprint (the default shape) sets h4d as the default
    # Slurm partition. Checked on the rendered snapshot of the fixture clusters.
    for alias in alpha alpha-dev; do
        local bp="${REPO_ROOT}/tests/snapshots/gcp/deployments/${alias}/blueprints/cesm-slurm.yaml"
        # h4d partition block carries is_default: true
        run grep -A3 'partition_name: h4d' "$bp"
        assert_success
        assert_output --partial "is_default: true"
        # h3 partition block does not
        run grep -A3 'partition_name: h3$' "$bp"
        assert_success
        refute_output --partial "is_default: true"
    done
}

@test "pinned CMake version matches between gcp_base.sh and config_machines PATH" {
    # The version installed by the bakery and the version on the build PATH
    # must agree, or the prepended PATH entry points at a non-existent dir.
    local base="${REPO_ROOT}/gcp/bakery/cesm-hpc/provision/gcp_base.sh"
    run grep -oE '/opt/cmake-3\.26\.4/bin' "${MACHINES_GENERIC}"
    assert_success
    run grep -E 'CMAKE_PINNED_VERSION="3\.26\.4"' "${base}"
    assert_success
}

# --- side-by-side CESM 2.2.0 machine (issue #159) ----------------------------

@test "config_machines_h4d.xml is well-formed XML" {
    # A malformed machine file makes create_newcase fail with an opaque parse
    # error on the live cluster; catch it here instead.
    run python3 -c "import xml.dom.minidom,sys; xml.dom.minidom.parse(sys.argv[1])" "${MACHINES_H4D}"
    assert_success
}

@test "h4d defines a side-by-side gcp-cluster-toolkit-cesm22 machine" {
    run grep -E 'MACH="gcp-cluster-toolkit-cesm22"' "${MACHINES_H4D}"
    assert_success
}

@test "cesm22 machine scopes output/archive/baseline/cprnc to the CESM2.2.0 tree" {
    # These four roots are the ONLY paths that differ from the 2.1.5 machine;
    # they must point at the parallel 2.2.0 tree so runs never collide.
    run grep -E '<CIME_OUTPUT_ROOT>/shared/cesm/CESM2\.2\.0/output' "${MACHINES_H4D}"
    assert_success
    run grep -E '<DOUT_S_ROOT>/shared/cesm/CESM2\.2\.0/archive/\$CASE' "${MACHINES_H4D}"
    assert_success
    run grep -E '<BASELINE_ROOT>/shared/cesm/CESM2\.2\.0/baseline' "${MACHINES_H4D}"
    assert_success
    run grep -E '<CCSM_CPRNC>/shared/cesm/CESM2\.2\.0/tools/cprnc/cprnc' "${MACHINES_H4D}"
    assert_success
}

@test "the 2.1.5 machine's output roots are left untouched" {
    # Side-by-side must be purely additive: the existing gcp-cluster-toolkit
    # machine still writes into the CESM2.1.5 tree.
    run grep -E '<CIME_OUTPUT_ROOT>/shared/cesm/CESM2\.1\.5/output' "${MACHINES_H4D}"
    assert_success
    run grep -E '<DOUT_S_ROOT>/shared/cesm/CESM2\.1\.5/archive/\$CASE' "${MACHINES_H4D}"
    assert_success
}

@test "config_compilers defines the cesm22 machine with -lnetcdff (PIO link, #159)" {
    # Without a gcp-cluster-toolkit-cesm22 compiler block, CIME links PIO with no
    # -lnetcdff and the build fails on undefined __netcdf_MOD_nf90_* symbols.
    run python3 -c "import xml.dom.minidom,sys; xml.dom.minidom.parse(sys.argv[1])" "${COMPILERS}"
    assert_success
    run grep -E '<compiler MACH="gcp-cluster-toolkit-cesm22" COMPILER="gnu">' "${COMPILERS}"
    assert_success
    # -lnetcdff must appear for BOTH machines (gcp-cluster-toolkit + cesm22).
    run grep -c -- "-lnetcdff -lnetcdf" "${COMPILERS}"
    [ "${output}" -eq 2 ]
}

@test "both GCP batch configs define queues for the cesm22 machine (#159)" {
    # CIME keys batch config by machine name; without a gcp-cluster-toolkit-cesm22
    # batch_system block, create_newcase --mach gcp-cluster-toolkit-cesm22 fails
    # with "No queues found".
    for f in "${CONFIG_DIR}/config_batch_usc1.xml" "${CONFIG_DIR}/config_batch_euw4.xml"; do
        assert_file_exists "$f"
        run python3 -c "import xml.dom.minidom,sys; xml.dom.minidom.parse(sys.argv[1])" "$f"
        assert_success
        run grep -E '<batch_system MACH="gcp-cluster-toolkit-cesm22" type="slurm">' "$f"
        assert_success
    done
}

@test "cesm22 machine keeps the Cloud RDMA mpirun wrapper and pinned CMake (#91)" {
    # It must inherit the same load-bearing toolchain as the 2.1.5 h4d machine:
    # two machines => two cesm-mpirun wrappers, two pinned-CMake PATH entries.
    run grep -c '<executable>/shared/cesm/scripts/cesm-mpirun</executable>' "${MACHINES_H4D}"
    [ "${output}" -eq 4 ]
    # Match the active PATH env line (not the explanatory comment that also
    # names the cmake dir), so both machines pin CMake first.
    run grep -cE '<env name="PATH">/opt/cmake-3\.26\.4/bin' "${MACHINES_H4D}"
    [ "${output}" -eq 2 ]
}
