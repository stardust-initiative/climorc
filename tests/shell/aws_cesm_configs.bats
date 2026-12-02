#!/usr/bin/env bats

# Guards for the AWS CIME configs, focused on the side-by-side CESM 2.2.0
# machine (issue #159). CIME keys machine/batch/compiler config by machine name,
# so aws-pcluster-cesm22 must be defined in all three files or a 2.2.0 case
# fails (no machine / "No queues found" / PIO link error). These mirror the GCP
# guards in gcp_cesm_configs.bats. AWS side-by-side is not yet live-tested.

setup() {
    load helpers
    CONFIG_DIR="${REPO_ROOT}/aws/terraform/cesm-hpc/configs"
    MACHINES="${CONFIG_DIR}/config_machines.xml"
    BATCH="${CONFIG_DIR}/config_batch.xml"
    COMPILERS="${CONFIG_DIR}/config_compilers.xml"
}

@test "all AWS CIME configs are well-formed XML" {
    for f in "${MACHINES}" "${BATCH}" "${COMPILERS}"; do
        assert_file_exists "$f"
        run python3 -c "import xml.dom.minidom,sys; xml.dom.minidom.parse(sys.argv[1])" "$f"
        assert_success
    done
}

@test "config_machines defines aws-pcluster-cesm22 scoped to the CESM2.2.0 tree" {
    run grep -E '<machine MACH="aws-pcluster-cesm22">' "${MACHINES}"
    assert_success
    run grep -E '<CIME_OUTPUT_ROOT>/shared/cesm/CESM2\.2\.0/output' "${MACHINES}"
    assert_success
    run grep -E '<DOUT_S_ROOT>/shared/cesm/CESM2\.2\.0/archive/\$CASE' "${MACHINES}"
    assert_success
    # 2.1.5 machine untouched (still writes to the CESM2.1.5 tree).
    run grep -E '<CIME_OUTPUT_ROOT>/shared/cesm/CESM2\.1\.5/output' "${MACHINES}"
    assert_success
}

@test "config_batch defines queues for aws-pcluster-cesm22" {
    run grep -E '<batch_system MACH="aws-pcluster-cesm22" type="slurm">' "${BATCH}"
    assert_success
}

@test "config_compilers defines aws-pcluster-cesm22 with -lnetcdff (PIO link)" {
    run grep -E '<compiler MACH="aws-pcluster-cesm22" COMPILER="gnu">' "${COMPILERS}"
    assert_success
    # -lnetcdff for both machines (aws-pcluster + cesm22).
    run grep -c -- "-lnetcdff -lnetcdf" "${COMPILERS}"
    [ "${output}" -eq 2 ]
    # AWS-parity znver3 preserved on both machines (CFLAGS+FFLAGS x 2 = 4).
    run grep -c -- "<append> -march=znver3 -mtune=znver3 </append>" "${COMPILERS}"
    [ "${output}" -eq 4 ]
}
