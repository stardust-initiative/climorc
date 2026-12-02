---
name: doctor-fix
description: >-
  Get a local machine's environment ready to run climorc when `climorc doctor`
  (or `climorc doctor --fix`) leaves failures its static installer can't resolve.
  Use when doctor reports ❌ items that persist after `--fix`, when a `--fix`
  install step errors out, or on an environment the static installer doesn't
  cover cleanly (unusual distro, corporate proxy/mirror, no sudo, air-gapped,
  missing package manager). This is the adaptive fallback layer on top of the
  deterministic `climorc doctor` CLI — doctor owns the happy path and stays the
  success gate; this skill reasons through the long tail. Not for cloud-account
  or infra provisioning (quotas, IAM, deploy keys, state buckets) — that's
  QUICKSTART.md.
---

# doctor-fix

Adaptive companion to `climorc doctor`. The CLI command is deterministic and
handles the common case (detect tools/auth/config, print ✅/⚠️/❌, and with
`--fix` run a static, reviewed install recipe). This skill takes over **only for
what that static recipe can't fix** — the messy, environment-specific tail.

**Division of labor — do not blur it:**
- `climorc doctor` is the source of truth and the success gate. You are done when
  a plain `climorc doctor` (no `--fix`) exits 0.
- The static installer in `climorc/doctor.py` (`install_cmds`) is the *preferred*
  way to install anything. Try it before hand-rolling. Only diverge when it has
  already failed or clearly doesn't apply here.
- Never edit `doctor.py` to make a check pass. If a check itself is wrong, say so
  and stop — that's a code change for review, not a fix to apply to a laptop.

## Step 1 — Read the machine's actual state

Always start from structured output, never from the human-rendered report:

```bash
climorc doctor --json
```

The payload is:

```jsonc
{
  "platform": { "os": "linux|macos|windows", "arch": "x86_64|arm64", "wsl": true },
  "checks": {
    "Tooling": [ { "name": "gcluster", "status": "fail",
                   "detail": "not found", "hint": "...",
                   "install": ["<shell cmd>", "..."] }, ... ],
    "Auth":    [ ... ],
    "Config":  [ ... ]
  }
}
```

- `status`: `ok` | `warn` | `fail`. **Only `fail` blocks** — exit code is 1 iff a
  required check fails. `warn` (optional tool, placeholder prefix, missing dev
  group) is advisory; fix it only if asked.
- `install`: the exact static commands the CLI would run under `--fix`. Empty
  means the CLI has no recipe for this item (auth, config) — those are handled by
  their `hint`, not an install.
- Scope to what the user cares about: `climorc doctor --json --aws` /
  `--gcp` to skip the other cloud.

On native Windows the CLI prints an "unsupported" message and exits **instead of
emitting JSON** — so if `climorc doctor --json` gives you that message rather than
a payload, stop: point at WSL2 (`wsl --install`); nothing here applies in a
cmd/PowerShell environment. Inside WSL the payload reports `os: "linux"` with
`wsl: true`, which is fully supported.

## Step 2 — For each `fail`, prefer the static recipe

Work the failures in the order doctor lists them (dependencies come first — e.g.
`uv` before `python`, `node`/`gcloud` before the tools that assume them).

1. If the item has a non-empty `install`, that's what `--fix` runs. Prefer
   letting the CLI do it: `climorc doctor --fix` (add `--aws`/`--gcp` to scope,
   `--yes` only when the user has approved running installs unattended). Re-run
   `climorc doctor --json` and see if it cleared.
2. If `--fix` already ran and the item still fails, read *why* before improvising
   — capture the failing step's output. Common real causes:
   - **Installed but not on PATH** — the single most common false failure.
     `~/.local/bin`, nvm, or gcloud's home dir aren't on `PATH` yet, or need a new
     shell. Check `~/.local/bin` / `~/.nvm` / the gcloud install dir directly
     before concluding the install failed. The fix is usually PATH + a new shell,
     not reinstalling.
   - **Auth**, not tooling — `AWS auth` / `GCP auth` fails have no `install`; run
     the `hint` (`aws configure ...`, `climorc gcp login && gcloud auth
     application-default login`). On WSL, browser auth needs the Windows browser
     or `--no-launch-browser`, and clock skew (`sudo hwclock -s`) breaks tokens.
   - **Config** — `.env` / `clusters.yaml` / `bucket-sync.yaml` warns and the
     `CLIMORC_PREFIX=myorg` placeholder: these are `cp <file>.example <file>` +
     an edit, never an install.

## Step 3 — Only now, adapt

Reach for bespoke steps when the static recipe genuinely can't work here. Base
every decision on `platform` from the JSON and on what you actually observe —
don't guess the OS. Typical divergences:

- **No package manager the recipe assumes** (`brew` on macOS, `apt`/`dpkg` on
  Linux for the SSM plugin). Find the platform's real installer or a direct
  binary/tarball, mirroring what the static recipe does for the *other* platform
  (it already prefers sudo-free `~/.local/bin` drops — keep that model).
- **No sudo** — the SSM plugin and the macOS AWS `.pkg` are the only steps that
  assume it. Look for a user-space equivalent; if there is none, tell the user
  exactly which one command needs sudo and why, and let them run it.
- **Corporate proxy / private mirror / air-gapped** — the recipe's public URLs
  (releases.hashicorp.com, awscli.amazonaws.com, GitHub releases API) may be
  blocked. Substitute the internal mirror or a pre-downloaded artifact; keep the
  same target version floor (see below).
- **Version too old, not missing** — a present-but-below-floor required tool is a
  hard fail by design (a stale `packer` breaks gcluster downstream). Upgrade to at
  least the floor; don't work around it.

**Honor the version floors.** They live in one place — `[tool.climorc.min_tool_versions]`
in `pyproject.toml` (plus the `_SPECIAL_FLOORS` in `doctor.py` for python/aws/
pcluster/ansible). Read them; install at or above the floor. Never invent a
version.

## Step 4 — Confirm with the gate

You are finished when:

```bash
climorc doctor            # scope with --aws/--gcp to match what you fixed
```

exits 0 ("All required checks passed"). Report what you changed, call out
anything that needs a new shell to take effect (PATH-visibility installs), and
list any remaining `warn`s you intentionally left. If a `fail` can't be resolved
without a decision only the user can make (sudo, a corporate mirror URL,
credentials), stop and hand it back with the precise command they need to run.
