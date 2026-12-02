#!/bin/bash
# Guardrail: both cloud bakeries MUST file-provision the canonical
# shared/scripts/{init_cesm.sh,setup_cesm.sh} into the image.
#
# Why: the stub boot installs CESM from the baked setup_cesm.sh — if a bakery
# stops baking it (or re-introduces an inline/heredoc copy that drifts from the
# shared source, as AWS once did), the stub boot silently breaks. packer
# validate only checks HCL syntax, so this asserts the provisioners exist and
# point at the shared source.
set -euo pipefail

fail=0
for pkr in aws/bakery/cesm-hpc/cesm-slurm.pkr.hcl gcp/bakery/cesm-hpc/cesm-slurm.pkr.hcl; do
    for script in init_cesm.sh setup_cesm.sh; do
        if ! grep -Eq "source[[:space:]]*=.*shared/scripts/${script}\"" "$pkr"; then
            echo "ERROR: $pkr must file-provision shared/scripts/${script} (none found)."
            fail=1
        fi
    done
done

if [ "$fail" -eq 0 ]; then
    echo "Bakery bootstrap provisioners OK: init_cesm.sh + setup_cesm.sh baked from shared/scripts (both clouds)."
fi
exit "$fail"
