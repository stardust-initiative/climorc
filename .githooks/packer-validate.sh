#!/bin/bash
# Packer validation for pre-commit. Receives changed .pkr.hcl filenames as args.
if ! command -v packer &>/dev/null; then
    echo "WARNING: packer not installed — skipping validation."
    exit 0
fi

for template in "$@"; do
    dir=$(dirname "$template")
    file=$(basename "$template")
    echo "Validating $template..."
    (
        cd "$dir"
        packer init "$file" >/dev/null 2>&1
        if grep -q 'project_id' "$file" 2>/dev/null; then
            packer validate -var 'project_id=validation' "$file"
        else
            packer validate "$file"
        fi
    ) || { echo "ERROR: packer validate failed for $template."; exit 1; }
done
