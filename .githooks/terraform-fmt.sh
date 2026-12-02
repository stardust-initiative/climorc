#!/bin/bash
# terraform fmt check for pre-commit. Receives changed .tf/.tfvars filenames.
#
# Operates only on the passed (staged) files, so it never descends into the
# gitignored gcluster-out/ vendored modules. CI runs the recursive form on a
# fresh checkout (where gcluster-out doesn't exist).
if ! command -v terraform &>/dev/null; then
    echo "WARNING: terraform not installed — skipping fmt check."
    exit 0
fi

# Defensive: never touch vendored gcluster output (gitignored anyway).
mapfile -t FILES < <(printf '%s\n' "$@" | grep -v '/gcluster-out/')
[ "${#FILES[@]}" -eq 0 ] && exit 0

if ! terraform fmt -check -diff "${FILES[@]}"; then
    echo "ERROR: terraform files are not formatted."
    echo "  Fix with: terraform fmt -recursive aws/terraform gcp/terraform bucket-sync"
    exit 1
fi
