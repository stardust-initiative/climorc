#!/usr/bin/env bats
# Tests for the Slurm cost epilog's pure helpers (sourced; main() is not run).

setup() {
    source "${BATS_TEST_DIRNAME}/../../shared/cost-monitoring/adapters/slurm/cost_epilog.sh"
}

@test "elapsed_to_seconds: HH:MM:SS" {
    [ "$(elapsed_to_seconds 01:00:00)" -eq 3600 ]
    [ "$(elapsed_to_seconds 00:01:30)" -eq 90 ]
}

@test "elapsed_to_seconds: with days" {
    [ "$(elapsed_to_seconds 2-01:01:01)" -eq $((2 * 86400 + 3661)) ]
}

@test "instance_for_partition: built-in default map" {
    [ "$(instance_for_partition h4d)" = "h4d-standard-192" ]
    [ "$(instance_for_partition compute)" = "hpc7a.96xlarge" ]
    [ "$(instance_for_partition nope)" = "unknown" ]
}

@test "instance_for_partition: env override wins" {
    # read by the sourced function, not locally — silence the false "unused"
    # shellcheck disable=SC2034
    export COST_PARTITION_INSTANCE="h4d=custom-192,gpu=a3-highgpu-8g"
    [ "$(instance_for_partition h4d)" = "custom-192" ]
    [ "$(instance_for_partition gpu)" = "a3-highgpu-8g" ]
}

@test "build_job_json: valid JSON with numeric fields unquoted" {
    run build_job_json 1 cesm-euw4b gcp h4d h4d-standard-192 alice run RUNNING s e 3600 2 384 7200 2026-07-28T00:00:00Z
    [ "$status" -eq 0 ]
    echo "$output" | python3 -c "import sys,json; d=json.load(sys.stdin); assert d['node_seconds']==7200 and d['cluster']=='cesm-euw4b'"
}

@test "write_record: no sink configured is a safe no-op" {
    COST_CLOUD="" run write_record '{"x":1}' job1
    [ "$status" -eq 0 ]
}
