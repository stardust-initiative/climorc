# CESM mods repositories (optional)

`climorc` builds and operates the machine CESM runs on; it does not modify the
model. If you need source or case modifications applied reproducibly to every
case, you keep them in a **mods repository** of your own and apply them on the
cluster with `apply-cesm-mods`.

**This is entirely optional.** A cluster is fully functional without one — build
and run stock CESM, or edit `SourceMods/` in a case by hand. Nothing in the
deploy path requires a mods repo. If you never run `apply-cesm-mods`, no mods
repo is ever cloned and no deploy key is ever needed.

There is no public reference mods repo. The contract below is everything you need
to create one, and it is small on purpose.

## The contract

A mods repo is a plain Git repository. `apply-cesm-mods` clones it to
`./.cesm-mods/` inside the current case directory and applies two directories:

| Path in your repo | Applied to | Semantics |
|---|---|---|
| `src/cam/**` | the CAM component tree (`components/cam/`) | Overlay, **path-preserving**. Only files that already exist in CAM are copied — a file with no CAM counterpart is skipped, which avoids preprocessor conflicts from stray sources. |
| `src/case/**` | the CESM case directory | Overlay, **additive**. Copied verbatim, so this is where `SourceMods/src.cam/…`, `user_nl_*`, and `xmlchange` helper scripts go. |
| `src/util/**` | *nothing* | Developer tooling. Present by convention, never applied. |

Both `src/cam` and `src/case` are optional; a missing one is skipped with a note.
Anything outside `src/` is ignored.

Before overlaying, `apply-cesm-mods` restores CAM from the stock snapshot at
`/shared/cesm/cam-stock-snapshot.tar.gz`, so applying mods is idempotent and
re-running after a branch switch does not compound edits.

A minimal repo therefore looks like:

```
your-cesm-mods/
├── src/
│   ├── cam/
│   │   └── src/physics/cam/some_existing_file.F90   # must exist in CAM
│   └── case/
│       ├── SourceMods/src.cam/another_file.F90
│       └── user_nl_cam
└── README.md
```

## Pointing climorc at your repo

Declare it once in `clusters.yaml`, at the top level, for every cluster on both
clouds; `climorc {aws,gcp} cluster configure|deploy` carries it to the cluster, where
Ansible writes `/etc/profile.d/cesm-mods.sh` so `apply-cesm-mods` picks it up for
every user:

```yaml
cesm_mods:
  # Either the org base -- apply-cesm-mods composes "<gh_org>/cesm-mods.git"...
  gh_org: git@github.com:your-org
  # ...or the full URL, when the repo is not named cesm-mods (this wins).
  repo: git@github.com:your-org/your-cesm-mods.git
  # Deploy-key secret for the default repo. Unset = cesm-github-deploy-key.
  secret: your-org-cesm-mods-deploy-key
  # Default branch/tag/SHA when `apply-cesm-mods` is run without -b. Unset = main.
  ref: main
  # Short names for `apply-cesm-mods -r <name>`. `secret` is optional per alias.
  aliases:
    extra: {url: git@github.com:your-org/extra-mods.git, secret: extra-mods-deploy-key}
    main: {url: git@github.com:your-org/your-cesm-mods.git}
```

Every key is optional. A cluster entry may carry its own `cesm_mods:` block, which is
**merged over** the top-level one: scalar keys (`gh_org`, `repo`, `secret`, `ref`)
replace, and `aliases` merge by name with the cluster's entry winning. That is how you
try a mods branch on dev first:

```yaml
gcp:
  clusters:
    <alias>-dev:
      zone: <zone>
      cesm_mods: {ref: my-feature-branch}   # everything else from the top level
```

`climorc clusters show <alias>` prints the cluster's resolved `cesm_mods`. The block
is validated when the registry is read: an unknown key is an error (with a
suggestion), alias names are letters, digits, `.`, `_` and `-`, every alias needs a
`url`, secrets may not contain `#`, and no value may contain whitespace, commas,
quotes, `$`, `` ` `` or `\` (they are serialized into one shell variable). An explicit
empty block, `cesm_mods: {}`, means "no mods repo".

Run `climorc {aws,gcp} cluster configure <cluster>` after changing any of these.
On the cluster they become `CESM_MODS_GH_ORG`, `CESM_MODS_REPO`,
`CESM_MODS_DEFAULT_SECRET`, `CESM_MODS_REF` and `CESM_MODS_ALIASES` in
`/etc/profile.d/cesm-mods.sh` (new login shells pick them up).

### Migrating from `.env` (deprecated)

Before this lived in `clusters.yaml` it was set in `.env` as
`CLIMORC_CESM_MODS_GH_ORG` / `_REPO` / `_SECRET` / `_ALIASES`. Those are still honoured
for **one release**, with a deprecation warning, but only for a cluster whose
`clusters.yaml` declares no `cesm_mods` at all (neither top level nor per cluster).
When `clusters.yaml` does declare one it wins, and differing env values are reported
as ignored. Move them over:

| `.env` (deprecated) | `clusters.yaml` |
| --- | --- |
| `CLIMORC_CESM_MODS_GH_ORG=<org>` | `cesm_mods.gh_org: <org>` |
| `CLIMORC_CESM_MODS_REPO=<url>` | `cesm_mods.repo: <url>` |
| `CLIMORC_CESM_MODS_SECRET=<name>` | `cesm_mods.secret: <name>` |
| `CLIMORC_CESM_MODS_ALIASES="n=<url>#<secret> ..."` | `cesm_mods.aliases: {n: {url: <url>, secret: <secret>}}` |

### Aliases

On the cluster, `CESM_MODS_ALIASES` holds one `name=url[#secret]` entry per alias,
space separated (climorc serializes `cesm_mods.aliases` into it). The name ends at
the first `=` and the secret starts after the last `#`, so the `@` and `:` of a
`git@host:org/repo.git` URL are never ambiguous (secret names cannot contain `#` in
either cloud's secret manager). Names are letters, digits, `.`, `_` and `-`.

- An alias's `secret` is the deploy key for **that** repo. GitHub deploy keys are per-repo,
  so an alias for a repo with its own key must carry it.
- Without a `secret` the alias follows the default precedence below — the cluster
  default secret if the alias points at the default repo, else the built-in name.
- A full URL passed with `-r` that an alias names (`.git` / trailing `/`
  ignored) picks up that alias's secret too.
- `CESM_MODS_REPO` may itself be an alias name.

`apply-cesm-mods --help` lists the aliases configured on the cluster.

### Which deploy key is used

First match wins:

1. `-s <secret>`, or a `CESM_MODS_SECRET` you set yourself — an explicit
   override, used for whatever repo you clone;
2. the alias's own `#secret` (`-r <alias>`, or a URL an alias names);
3. `CESM_MODS_DEFAULT_SECRET` (from `cesm_mods.secret`) — **only** when
   cloning the default repo;
4. the built-in `cesm-github-deploy-key`.

The cluster default is deliberately *not* written as `CESM_MODS_SECRET`: that
variable is the per-run override, and a cluster-wide value there would shadow
every alias's key.

**Every secret named here must be readable by the cluster.** On AWS the head node
may only read the Secrets Manager entries in the cluster's `secret_names`, which
climorc derives from this block (every `secret`, the default's and each alias's), so a
new alias's secret is granted at the next apply. On GCP the cluster service account has project-wide
`roles/secretmanager.secretAccessor`, so any secret in the project works.

### Per-shell / per-invocation

On the cluster the values are plain environment variables, so they can also be
set per-shell or per-invocation:

```bash
export CESM_MODS_REPO="git@github.com:your-org/your-cesm-mods.git"
export CESM_MODS_SECRET="your-deploy-key-secret"   # explicit override, any repo
```

`apply-cesm-mods -r <full-git-url|alias>` overrides the repo for a single
invocation, `-s <secret>` the deploy key, and `-b <branch|tag|sha>` selects a
revision (default: the cluster's `CESM_MODS_REF`, from `cesm_mods.ref`, else
`main`). Run `apply-cesm-mods --help` for the full flag list.

`-r` takes a git URL (`git@host:path`, `ssh://`, `https://`, `git://`,
`file://`), an absolute path, or a configured alias. Anything else — e.g. a bare
name with no matching alias — is rejected **before** any secret is fetched or an
existing `./.cesm-mods/` clone is touched, with the list of aliases. Switching to
a different repo clones it beside the old checkout and only replaces it once the
clone succeeded.

If neither is set, nothing is written to the cluster and `apply-cesm-mods`
falls back to the placeholder `git@github.com:myorg` — it fails to clone rather
than silently pulling someone else's repo.

## Private repos: the deploy key

If your mods repo is private, the cluster authenticates with a GitHub **deploy
key** whose private half is stored in the cloud secret manager (AWS Secrets
Manager / GCP Secret Manager) under the secret name chosen by the precedence above
(`cesm_mods.secret` for the default repo, an alias's `secret` for an aliased one). Store it with:

```bash
climorc aws deploy-key create --file ./cesm-deploy-key
climorc gcp deploy-key create --file ./cesm-deploy-key
```

Full walkthrough, including generating the key and registering the public half on
GitHub, is in [aws/README.md](../aws/README.md) and [gcp/README.md](../gcp/README.md).

A **public** mods repo over HTTPS needs no key at all — set `CESM_MODS_REPO` to
the `https://` URL and skip this section.

## Applying mods

From inside a case directory (the one containing `README.case`):

```bash
apply-cesm-mods                 # clone/pull the default repo at the default ref, apply
apply-cesm-mods -b my-branch    # a specific branch, tag, or commit (wins over cesm_mods.ref)
apply-cesm-mods -r git@github.com:your-org/other-mods.git
apply-cesm-mods -r extra         # a configured alias
```

Re-running pulls the latest revision, restores CAM from the stock snapshot, and
re-applies — so it is safe to run repeatedly and to switch branches with.
