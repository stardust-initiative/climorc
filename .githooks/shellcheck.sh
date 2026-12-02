#!/bin/bash
# Shellcheck for pre-commit / CI. Receives changed shell-script filenames as
# args. Uses shellcheck via uvx so no system install is required (uv is already
# a project dependency). Severity=warning catches real bugs (unquoted vars,
# bad redirections, dash-incompatible constructs) without style noise.
[ "$#" -eq 0 ] && exit 0

if ! command -v uvx &>/dev/null; then
    echo "WARNING: uvx not available — skipping shellcheck."
    exit 0
fi

if ! uvx --from shellcheck-py shellcheck --severity=warning "$@"; then
    echo "ERROR: shellcheck found issues (severity >= warning). Fix them or add a"
    echo "       targeted '# shellcheck disable=SCxxxx' with a reason."
    exit 1
fi
