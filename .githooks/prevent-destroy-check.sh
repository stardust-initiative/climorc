#!/bin/bash
# Guardrail: the CESM data/output buckets must keep lifecycle.prevent_destroy
# so `terraform destroy` can never delete run output (policy: destroying a
# cluster must not kill its output bucket). Each storage module has exactly one
# such bucket (cesm_data), so its single prevent_destroy must be present.
set -euo pipefail

fail=0
for f in gcp/terraform/cesm-hpc/modules/storage/main.tf \
         aws/terraform/cesm-hpc/modules/storage/main.tf; do
    if ! grep -q "prevent_destroy = true" "$f"; then
        echo "ERROR: $f is missing 'prevent_destroy = true' — the CESM data/output"
        echo "       bucket must stay protected from terraform destroy."
        fail=1
    fi
done

if [ "$fail" -eq 0 ]; then
    echo "Data/output buckets retain prevent_destroy = true (GCP + AWS)."
fi
exit "$fail"
