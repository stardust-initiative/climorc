# Where your configuration lives

climorc is the tool; your clusters, buckets, prefix and project are **your
configuration**, and they live outside it. The configuration is a directory (the
**config root**) holding up to three files:

| File | Holds | Commit it? |
|---|---|---|
| `clusters.yaml` | your clusters, your `prefix:`, your `gcp.project` | yes |
| `.env` | `CLIMORC_*` overrides (every one is documented in [`.env.example`](../.env.example)) | yes, if it holds no secrets |
| `.env.local` | secrets, such as the ClickHouse API key for `climorc observe`; overrides `.env` | **never** |
| `bucket-sync.yaml` | cross-cloud sync jobs (optional) | yes |

That directory can be in one of two places. Both use the same files.

- **A home folder**, `~/.config/climorc`. Use it if you work alone or only run
  jobs on clusters somebody else built. climorc finds it from any directory, and
  you don't need a repository.
- **A config repository**: the same files in a git repo, plus a `pyproject.toml`
  that pins the climorc version. Use it when a team shares clusters. Everyone
  reads the same registry, upgrades of the tool go through review, and the
  Terraform roots you apply by hand have somewhere to live.

`climorc init` creates either one.

## A home folder

```bash
uv tool install git+https://github.com/stardust-initiative/climorc.git
climorc init --prefix acme --gcp-project acme-cloud   # writes ~/.config/climorc
climorc clusters discover --save                      # import clusters that are running
climorc doctor
```

Use `climorc clusters add <alias> --zone <zone> --write` instead of `discover` to
define a new cluster. Both commands write into the config root climorc is
using, and never into climorc's own install directory. `$CLIMORC_CONFIG_DIR` moves
the home folder somewhere else.

## A config repository

```bash
uv tool install git+https://github.com/stardust-initiative/climorc.git   # just to run init
climorc init ./acme-climorc --repo --prefix acme --gcp-project acme-cloud
cd acme-climorc
git init && uv sync
uv run climorc doctor
```

`--repo` adds two files to the ones above:

- **`pyproject.toml`**. This makes the repo an environment, not a package
  (`package = false`), with climorc pinned to the tag you ran `init` from:

  ```toml
  [project]
  name = "acme-climorc"
  version = "0"
  requires-python = ">=3.12"
  dependencies = ["climorc"]

  [tool.uv]
  package = false

  [tool.uv.sources]
  climorc = { git = "https://github.com/stardust-initiative/climorc", tag = "v0.1.1" }
  ```

  `uv sync` installs that climorc into `.venv`, and `uv.lock` records the exact
  commit. Commit both files.
- **`.gitignore`**. It ignores `.env.local`, `.venv/`, Terraform state and
  `.terraform/`. Nothing in the repo should be secret. If `.env` would need a
  secret, put that secret in `.env.local` or a secret manager.

Run climorc as `uv run climorc ...` from anywhere inside the repo: climorc uses the
nearest directory above you that holds one of the config files. To run it from
somewhere else, point at the repo with `CLIMORC_HOME=/path/to/acme-climorc`.

A repo you are standing in takes precedence over `~/.config/climorc`. The full lookup
order is in [CONFIGURATION.md](CONFIGURATION.md#where-the-config-root-is).

### Upgrading climorc

1. Change the `tag` in `pyproject.toml`, then run `uv lock && uv sync`.
2. Check what changed for your clusters before you deploy anything. Compare
   `climorc clusters render <alias>` (and `climorc clusters show <alias>`) for
   each cluster against the previous version.
   [Pinning what your clusters render](#pinning-what-your-clusters-render) turns
   that check into a test.
3. Read the [CHANGELOG](../CHANGELOG.md) for anything that needs a manual step.

### Terraform you apply by hand

Most of climorc's Terraform is rendered from `clusters.yaml` into a workspace when a
command needs it, so it does not belong in your repo. A few roots are not clusters
and are applied on their own with `climorc tf`. Their `.tf` files ship with climorc;
their inputs are yours:

| Root (`climorc tf list`) | What it creates |
|---|---|
| `bucket-sync` | cross-cloud transfer jobs ([bucket-sync/README.md](../bucket-sync/README.md)) |
| `aws-cost-*`, `gcp-cost-*` | cost export ([native-cost-guide.md](native-cost-guide.md)) |
| `gcp-workstations` | analysis workstations |
| `aws-account` | one-time AWS account access |

Put each root's `terraform.tfvars` (and a `backend.hcl`, only if it must diverge from
`{prefix}-tfstate`) in `terraform/<root>/` in your config root, then:

```bash
climorc tf plan bucket-sync
climorc tf apply bucket-sync      # Terraform shows the plan and asks first
```

climorc renders the root into the workspace, links your inputs and its own `.tf`
files in, and runs `terraform init` with the same backend settings a cluster deploy
uses. Anything after the root's name goes to Terraform (`-target=...`). For plain
`terraform`, `climorc tf render <root>` prints the directory.

There is nothing to vendor and nothing to keep in step on upgrade: the `.tf` files
always come from the climorc you have pinned.

`aws-account` has no remote backend. Its state lives in
`~/.local/state/climorc/terraform/aws-account/` (`$CLIMORC_STATE_DIR` moves it),
never in the disposable workspace.

**Coming from vendored copies.** If your repo has the older layout (the `.tf` files
copied in, with `terraform.tfvars` beside them), climorc still reads those inputs and
prints where to move them. Move them to `terraform/<root>/`, then delete the copied
`.tf` files and any drift check that compared them. A local `terraform.tfstate` found
in an old location is copied (never moved) to the state directory the first time.

### Your own CESM templates

To override climorc's CIME machine, compiler or batch templates, put your versions
in `cesm-configs/` in the config root. See
[Whose config is it](CONFIGURATION.md#whose-config-is-it--climorcs-or-yours).

### Pinning what your clusters render

An upgrade that changes what Terraform, gcluster or Ansible would apply to a live
cluster should be a reviewed diff, not a surprise during the next deploy. Commit the
current render of every cluster, then fail CI when it changes:

```python
# tests/test_rendered_clusters.py
import os
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
# Create it: CLIMORC_WORKSPACE=tests/data/rendered climorc clusters render <alias> ...
SNAPSHOT = ROOT / "tests/data/rendered"


def aliases():
    reg = yaml.safe_load((ROOT / "clusters.yaml").read_text())
    return [(c, a) for c in ("aws", "gcp") for a in (reg.get(c, {}).get("clusters") or {})]


@pytest.fixture(scope="module")
def rendered(tmp_path_factory):
    ws = tmp_path_factory.mktemp("ws")
    env = {**os.environ, "CLIMORC_WORKSPACE": str(ws), "CLIMORC_HOME": str(ROOT)}
    for cloud, alias in aliases():
        subprocess.run(["climorc", "clusters", "render", alias, "--cloud", cloud], env=env, check=True)
    return ws


def files(root):
    return {str(p.relative_to(root)) for p in root.rglob("*") if p.is_file() and not p.is_symlink()}


def test_renders_are_unchanged(rendered):
    assert files(rendered) == files(SNAPSHOT)
    for rel in files(SNAPSHOT):
        assert (rendered / rel).read_text() == (SNAPSHOT / rel).read_text(), rel
```

To accept an intended change, render again into `tests/data/rendered` and commit
the new files in the same PR as the tag bump.

A minimal CI job:

```yaml
- uses: actions/checkout@v4
- uses: astral-sh/setup-uv@v6
- run: uv sync --locked
- run: uv run pytest -q
```

## Moving between the two

Both forms use the same files, so you can switch by copying them. Run
`git init` in `~/.config/climorc` (or copy its files into a new repo) to turn the
home folder into a repo. Copying a repo's `clusters.yaml`, `.env` and
`.env.local` into `~/.config/climorc` turns it back.
