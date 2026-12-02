#!/bin/bash
# =============================================================================
# Cluster Teardown Preflight Check
# =============================================================================
# Decides whether a cluster is SAFE TO DESTROY. Installed as
# /usr/local/bin/cluster-teardown-check; runs ON the controller/head node
# (it needs squeue and the shared Lustre filesystem).
#
# This is a teardown-only, opt-in command. It does NOTHING unless you run it,
# and it is not part of the day-to-day CESM run workflow. See the teardown
# runbook: docs/cluster-teardown.md.
#
# The data lost on destroy is whatever sits only on the ephemeral Lustre
# filesystem — CESM output not yet pushed by sync-cesm-data, plus any hand-made
# custom input under custom-data/ (see below). So this gate fails when:
#   - any Slurm job is running/pending/completing (squeue is non-empty), or
#   - any local case has not been synced (sync-cesm-data --verify says so).
#
# It additionally WARNs (does not fail) when custom-data/ is non-empty: those
# files (custom forcing/input .nc files) are NOT re-derivable by
# sync-input and are in no bucket, but the script can't tell if they've been
# preserved elsewhere or are reproducible — so, like other-user activity, it is
# surfaced for the runbook's guardrail to turn into a human decision (step 3b).
#
# Output:
#   - Human-readable PASS:/FAIL:/WARN: lines (suppressed with --json).
#   - A final single-line JSON summary (always last line; the only output
#     with --json) so an agent can `tail -1` it.
#
# Exit codes:
#   0  safe to destroy (no active jobs, no unsynced cases)
#   1  unsafe (active jobs and/or unsynced cases)
#   2  error: squeue unavailable (not a controller), or a mandatory check
#      (squeue / sync-cesm-data --verify --json) failed or gave unreadable
#      output. NEVER safe: an unknown count is reported as null, not 0, and
#      the JSON "error" field says which check failed and why (#266).
#
# WARN lines (other users active, etc.) never change the exit code; they exist
# so the runbook's prod guardrail can require a human ack. See the runbook.
#
# Usage:
#   cluster-teardown-check            # human-readable + JSON summary line
#   cluster-teardown-check --json     # JSON summary line only
# =============================================================================

set -o pipefail

CESM_DATA_ROOT="${CESM_DATA_ROOT:-/shared/cesm}"
CASES_DIR="${CESM_DATA_ROOT}/cases"
# Overridable so tests can point at the repo copies / stubs.
SYNC_CMD="${SYNC_CMD:-sync-cesm-data}"
SQUEUE_CMD="${SQUEUE_CMD:-squeue}"
WHO_CMD="${WHO_CMD:-who}"

JSON_ONLY=false

print_usage() {
    echo "Usage: cluster-teardown-check [--json]"
    echo ""
    echo "Preflight safety gate before destroying a cluster. Checks for active"
    echo "Slurm jobs and unsynced CESM cases. Run on the controller/head node."
    echo ""
    echo "Options:"
    echo "  --json        Print only the JSON summary line (no PASS/FAIL/WARN text)"
    echo "  -h, --help    Show this help message"
    echo ""
    echo "Exit codes: 0 safe to destroy, 1 unsafe, 2 error."
}

while [[ $# -gt 0 ]]; do
    case $1 in
        --json)
            JSON_ONLY=true
            shift
            ;;
        -h|--help)
            print_usage
            exit 0
            ;;
        *)
            echo "Unknown option: $1" >&2
            print_usage >&2
            exit 2
            ;;
    esac
done

# say: print a human-readable line unless --json was requested.
say() { [ "$JSON_ONLY" = true ] || echo "$1"; }

# -----------------------------------------------------------------------------
# 1. Active Slurm jobs. No squeue means we are not on a controller -> error.
# -----------------------------------------------------------------------------
if ! command -v "$SQUEUE_CMD" >/dev/null 2>&1; then
    say "ERROR: squeue not found — run this on the cluster controller/head node."
    echo '{"safe":false,"error":"squeue not found (not a controller)","active_jobs":null,"unsynced":null,"unsynced_cases":[],"custom_data_present":null,"custom_data_files":null,"custom_data_dir":null,"other_users":[],"warnings":[]}'
    exit 2
fi

# A mandatory check that cannot run makes the verdict UNKNOWN, never "safe":
# its count stays empty (null in the JSON) and the script exits 2 (#266). The
# diagnostic keeps the first stderr line so the cause is actionable.
ERRORS=()
ERR_FILE="$(mktemp)"
trap 'rm -f "$ERR_FILE"' EXIT

# first_err_line: the first non-blank line of the last command's stderr, trimmed.
first_err_line() {
    local line
    line="$(grep -m1 -v '^[[:space:]]*$' "$ERR_FILE" 2>/dev/null | cut -c1-200)"
    echo "${line:-no error output}"
}

# last_err_line: the last non-blank stderr line (a Python traceback's message).
last_err_line() {
    local line
    line="$(grep -v '^[[:space:]]*$' "$ERR_FILE" 2>/dev/null | tail -1 | cut -c1-200)"
    echo "${line:-no error output}"
}

ACTIVE_JOBS=""
JOB_LINES=()
if JOB_OUT="$("$SQUEUE_CMD" -h -o '%i|%u|%j|%T' 2>"$ERR_FILE")"; then
    mapfile -t JOB_LINES < <(printf '%s\n' "$JOB_OUT" | grep -v '^[[:space:]]*$')
    ACTIVE_JOBS=${#JOB_LINES[@]}
else
    rc=$?
    ERRORS+=("${SQUEUE_CMD} failed (exit ${rc}): $(first_err_line)")
    say "ERROR: could not list Slurm jobs — ${SQUEUE_CMD} exited ${rc}: $(first_err_line)"
fi

if [ -z "$ACTIVE_JOBS" ]; then
    :   # unknown; reported above
elif [ "$ACTIVE_JOBS" -gt 0 ]; then
    say "FAIL: ${ACTIVE_JOBS} active job(s) — wait for completion or scancel (with the owner's consent):"
    for line in "${JOB_LINES[@]}"; do
        IFS='|' read -r jid juser jname jstate <<< "$line"
        say "  - job ${jid} (${juser}) ${jname} [${jstate}]"
    done
else
    say "PASS: no active Slurm jobs."
fi

# -----------------------------------------------------------------------------
# 2. Unsynced cases. sync-cesm-data --verify --json is the single source of
#    truth for per-case sync status (reads each case's .cesm-sync.json).
# -----------------------------------------------------------------------------
WARNINGS=()
UNSYNCED=""
UNSYNCED_CASES=()
if ! command -v "$SYNC_CMD" >/dev/null 2>&1; then
    ERRORS+=("${SYNC_CMD} not found")
    say "ERROR: cannot check sync status — ${SYNC_CMD} not found."
elif VERIFY_JSON="$("$SYNC_CMD" --verify --json 2>"$ERR_FILE")"; rc=$?; [ "$rc" -ne 0 ]; then
    ERRORS+=("${SYNC_CMD} --verify --json failed (exit ${rc}): $(first_err_line)")
    say "ERROR: cannot check sync status — ${SYNC_CMD} --verify --json exited ${rc}: $(first_err_line)"
# Strict: the output must be a JSON list of {"case": str, "synced": bool}. Empty
# or malformed output means we do not know, so it is an error, not "no cases".
elif UNSYNCED_OUT="$(python3 - "$VERIFY_JSON" <<'PY' 2>"$ERR_FILE"
import json, sys
data = json.loads(sys.argv[1])
if not isinstance(data, list):
    raise SystemExit("expected a JSON list, got %s" % type(data).__name__)
for c in data:
    if not (isinstance(c, dict) and isinstance(c.get("case"), str)
            and c["case"].strip() and "\n" not in c["case"] and "\r" not in c["case"]
            and isinstance(c.get("synced"), bool)):
        raise SystemExit("malformed entry: %r" % (c,))
for c in data:
    if not c["synced"]:
        print(c["case"])
PY
)"; then
    mapfile -t UNSYNCED_CASES < <(printf '%s\n' "$UNSYNCED_OUT" | grep -v '^[[:space:]]*$')
    UNSYNCED=${#UNSYNCED_CASES[@]}
else
    ERRORS+=("${SYNC_CMD} --verify --json gave invalid output: $(last_err_line)")
    say "ERROR: cannot check sync status — ${SYNC_CMD} --verify --json output is not a valid case list."
fi

if [ -z "$UNSYNCED" ]; then
    :   # unknown; reported above
elif [ "$UNSYNCED" -gt 0 ]; then
    say "FAIL: ${UNSYNCED} unsynced case(s) — run: sync-cesm-data -c <case> -d \"...\""
    for c in "${UNSYNCED_CASES[@]}"; do
        say "  - ${c}"
    done
else
    say "PASS: all local cases are synced."
fi

# -----------------------------------------------------------------------------
# 2b. Custom input data (WARN only — never flips the exit code). custom-data/
#     holds hand-made forcing/input .nc files that sync-input
#     cannot re-derive and that live in no bucket; they are lost on destroy
#     unless preserved. We can only see whether the dir is non-empty, not
#     whether it's backed up, so this is a WARN the runbook turns into a human
#     decision (docs/cluster-teardown.md step 3b).
# -----------------------------------------------------------------------------
CUSTOM_DATA_DIR="${CESM_DATA_ROOT}/custom-data"
CUSTOM_DATA_FILES=0
if [ -d "$CUSTOM_DATA_DIR" ]; then
    CUSTOM_DATA_FILES=$(find "$CUSTOM_DATA_DIR" -type f 2>/dev/null | wc -l | tr -d ' ')
fi
if [ "$CUSTOM_DATA_FILES" -gt 0 ]; then
    say "WARN: ${CUSTOM_DATA_FILES} file(s) under ${CUSTOM_DATA_DIR} — custom input NOT"
    say "      re-derivable by sync-input and in no bucket. Preserve them, or confirm each"
    say "      is reproducible, before destroy (teardown runbook step 3b)."
fi

# -----------------------------------------------------------------------------
# 3. Other-user activity (informational WARN only — never flips the exit code).
#    The runbook's prod guardrail requires a human ack of these on shared
#    clusters before destroying.
# -----------------------------------------------------------------------------
ME="$(id -un)"
# Users that are not "other scientists with work in flight": the operator's own
# login, the SSM/IAP session pseudo-user (the agent's own connection shows up in
# `who` as ssm-user), and root (system/admin). Ignoring these avoids a noisy
# WARN about the very session running the check.
IGNORE_USERS=" ${ME} ssm-user root "
_ignored_user() { case "$IGNORE_USERS" in *" $1 "*) return 0 ;; *) return 1 ;; esac; }

OTHER_USERS=()
if [ -d "$CASES_DIR" ]; then
    while IFS= read -r owner; do
        [ -z "$owner" ] && continue
        _ignored_user "$owner" && continue
        OTHER_USERS+=("$owner")
    done < <(find "$CASES_DIR" -mindepth 1 -maxdepth 1 -type d -printf '%u\n' 2>/dev/null | sort -u)
fi
# Add other logged-in users (dedup against the case-owner list below).
if command -v "$WHO_CMD" >/dev/null 2>&1; then
    while IFS= read -r luser; do
        [ -z "$luser" ] && continue
        _ignored_user "$luser" && continue
        OTHER_USERS+=("$luser")
    done < <("$WHO_CMD" 2>/dev/null | awk '{print $1}' | sort -u)
fi
# Dedup.
if [ ${#OTHER_USERS[@]} -gt 0 ]; then
    mapfile -t OTHER_USERS < <(printf '%s\n' "${OTHER_USERS[@]}" | sort -u)
    say "WARN: other users active on this cluster (case owners / logins): ${OTHER_USERS[*]}"
    say "      On a shared (prod) cluster, get their sign-off before destroying."
fi

# -----------------------------------------------------------------------------
# 4. Cost/idle hint (informational). Slurm accounting is not on every cluster
#    (a dev cluster may have none), so controller uptime is the portable hint.
# -----------------------------------------------------------------------------
if [ -r /proc/uptime ]; then
    UP_SECONDS=$(cut -d. -f1 /proc/uptime 2>/dev/null || echo "")
    if [ -n "$UP_SECONDS" ]; then
        say "INFO: controller has been up for ~$((UP_SECONDS / 3600))h $(((UP_SECONDS % 3600) / 60))m."
    fi
fi

# -----------------------------------------------------------------------------
# Verdict + JSON summary.
# -----------------------------------------------------------------------------
SAFE=true
[ ${#ERRORS[@]} -gt 0 ] && SAFE=false
[ -n "$ACTIVE_JOBS" ] && [ "$ACTIVE_JOBS" -gt 0 ] && SAFE=false
[ -n "$UNSYNCED" ] && [ "$UNSYNCED" -gt 0 ] && SAFE=false

if [ ${#ERRORS[@]} -gt 0 ]; then
    say ""
    say "ERROR: NOT safe to destroy — a mandatory check could not run (see ERROR above)."
elif [ "$SAFE" = true ]; then
    say ""
    say "PASS: safe to destroy."
else
    say ""
    say "FAIL: NOT safe to destroy — resolve the FAIL items above first."
fi

# Emit the JSON summary as the final line (robust escaping via python3).
# Counts are null when their check could not run: unknown is not zero.
SAFE="$SAFE" ACTIVE_JOBS="$ACTIVE_JOBS" UNSYNCED="$UNSYNCED" \
CUSTOM_DATA_FILES="$CUSTOM_DATA_FILES" CUSTOM_DATA_DIR="$CUSTOM_DATA_DIR" \
UNSYNCED_LIST="$(printf '%s\n' "${UNSYNCED_CASES[@]+"${UNSYNCED_CASES[@]}"}")" \
OTHER_LIST="$(printf '%s\n' "${OTHER_USERS[@]+"${OTHER_USERS[@]}"}")" \
WARN_LIST="$(printf '%s\n' "${WARNINGS[@]+"${WARNINGS[@]}"}")" \
ERROR_LIST="$(printf '%s\n' "${ERRORS[@]+"${ERRORS[@]}"}")" \
python3 <<'PY'
import json, os

def lines(name):
    raw = os.environ.get(name, "")
    return [x for x in raw.splitlines() if x.strip()]

def count(name):
    raw = os.environ.get(name, "")
    return int(raw) if raw else None

custom_files = int(os.environ.get("CUSTOM_DATA_FILES", "0"))
errors = lines("ERROR_LIST")
print(json.dumps({
    "safe": os.environ["SAFE"] == "true",
    "error": "; ".join(errors) if errors else None,
    "active_jobs": count("ACTIVE_JOBS"),
    "unsynced": count("UNSYNCED"),
    "unsynced_cases": lines("UNSYNCED_LIST"),
    "custom_data_present": custom_files > 0,
    "custom_data_files": custom_files,
    "custom_data_dir": os.environ.get("CUSTOM_DATA_DIR", ""),
    "other_users": lines("OTHER_LIST"),
    "warnings": lines("WARN_LIST"),
}, separators=(",", ":")))
PY

[ ${#ERRORS[@]} -gt 0 ] && exit 2
[ "$SAFE" = true ] && exit 0 || exit 1
