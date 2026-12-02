#!/bin/bash
# Terraform validation for pre-commit. Receives changed .tf filenames as args.
#
# Pre-commit may invoke this script multiple times in parallel (file batching).
# Module directories (under modules/) don't have their own lock files — they
# inherit providers from the root module that calls them. We use a marker file
# to skip directories already validated by a concurrent invocation.
if ! command -v terraform &>/dev/null; then
    echo "WARNING: terraform not installed — skipping validation."
    exit 0
fi

# Marker directory for tracking validated dirs across concurrent invocations
MARKER_DIR="/tmp/.tf-validate-markers-$(git rev-parse --short HEAD 2>/dev/null || echo $$)"
mkdir -p "$MARKER_DIR"

# Filter out shared tf files that are only valid when accessed via symlinks
# from deployment directories (e.g. deployment-main.tf)
FILTERED_FILES=$(printf '%s\n' "$@" | grep -v 'deployment-main\.tf$')
[ -z "$FILTERED_FILES" ] && exit 0
DIRS=$(printf '%s\n' $FILTERED_FILES | xargs -I{} dirname {} | sort -u)
for dir in $DIRS; do
    # Skip if another invocation is already handling this dir
    marker="$MARKER_DIR/$(echo "$dir" | tr '/' '_')"
    if [ -f "$marker" ]; then
        continue
    fi
    touch "$marker"

    echo "Validating $dir..."

    # Module directories: clean stale provider caches to prevent checksum conflicts
    if [[ "$dir" == */modules/* ]]; then
        rm -rf "$dir/.terraform" "$dir/.terraform.lock.hcl" 2>/dev/null
    fi

    terraform -chdir="$dir" init -backend=false -input=false >/dev/null 2>&1 || { echo "ERROR: terraform init failed in $dir."; exit 1; }
    terraform -chdir="$dir" validate || { echo "ERROR: terraform validate failed in $dir."; exit 1; }

    # Clean up module dirs after validation
    if [[ "$dir" == */modules/* ]]; then
        rm -rf "$dir/.terraform" "$dir/.terraform.lock.hcl" 2>/dev/null
    fi
done
