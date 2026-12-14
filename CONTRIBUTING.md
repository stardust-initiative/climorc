# Contributing to climorc

Thanks for your interest in improving `climorc`. This guide covers how to set up
a development environment, the checks your change must pass, and the conventions
we follow.

By participating in this project you agree to abide by our
[Code of Conduct](CODE_OF_CONDUCT.md).

## What climorc is

`climorc` is a CLI + infrastructure toolkit for running CESM (Community Earth
System Model) workloads on cloud HPC — AWS ParallelCluster and GCP Cluster
Toolkit. It spans a Python (Typer) CLI, Terraform, Ansible, Packer, and shell
scripts. Start with the [README](README.md) and the deeper guides it links to.

## Development setup

Prerequisites: Python 3.12+, [uv](https://docs.astral.sh/uv/), and — for infra
work — Terraform, Packer, the AWS/GCP CLIs, and their cluster tooling (see the
per-cloud READMEs).

```bash
git clone https://github.com/stardust-initiative/climorc.git
cd climorc
uv sync              # installs the package + dev tools
uv run pre-commit install
climorc --help
```

Configuration lives in a config root (`~/.config/climorc` by default):

```bash
climorc init --prefix <your-org>        # config root: .env + clusters.yaml
climorc clusters add <alias> -z <zone> --write
```

The test suite needs none of this: it runs against the fictional registries in
`tests/data/`.

See [docs/CONFIGURATION.md](docs/CONFIGURATION.md) for the full variable
reference and where each value belongs (`.env` vs Terraform `*.tfvars` vs
`backend.hcl`).

## Branching & pull requests

- Branch off `main`: `your-username/short-kebab-description`.
- Reference the issue you're addressing (e.g. `Fixes #123`) in the PR.
- Keep PRs focused; a rename or mechanical sweep should be its own commit.
- PRs target `main` and must pass CI (see below).

## Tests are mandatory

When you change any of the following, add or update the matching tests **in the
same PR**:

| Changed files | Required tests | How to run |
|---|---|---|
| Python (`climorc/**/*.py`) | pytest in `tests/` | `uv run pytest tests/ -v` |
| Shell scripts (`**/scripts/*.sh`, `**/bakery/**/*.sh`) | Bats in `tests/shell/` | `./tests/bats/bin/bats tests/shell/ --recursive` |
| Terraform (`{aws,gcp}/terraform/cesm-hpc/*.tf`) | `terraform validate` + tflint | `pre-commit run --all-files` |
| Packer (`**/*.pkr.hcl`) | `packer validate` | `pre-commit run --all-files` |

`pre-commit run --all-files` runs all Terraform + Packer validation (CI validates
on PRs). The pre-commit hooks
(ruff, pytest, bats, terraform/packer validate, ansible-lint, shellcheck,
gitleaks) run automatically on matching staged files once you've run
`pre-commit install`.

Infra/script/config changes should also pass the end-to-end test — deploy a
cluster (or use a running one) and run a CESM job through to object-store sync.
See [docs/aws-e2e-test.md](docs/aws-e2e-test.md) and
[docs/gcp-e2e-test.md](docs/gcp-e2e-test.md).

## Code style

- **Python**: [ruff](https://docs.astral.sh/ruff/) for formatting and linting
  (`uv run ruff format .`, `uv run ruff check .`). Line length 120.
- **CLI**: modular Typer apps — each command module defines `app = typer.Typer()`
  and is wired in `climorc/app.py` with `add_typer()`. Follow the existing module
  layout when adding a command.
- **Terraform / Ansible / Packer / shell**: match the surrounding files. Keep the
  AWS and GCP trees mirrored where the cloud concepts are equivalent — if you
  change one cloud, check whether the same change belongs in the other.

## Cross-environment consistency

Naming (buckets, resources, secrets) follows one pattern across clouds and
environments, driven by the `CLIMORC_PREFIX` / `prefix` variable. Deployment
topology lives in gitignored registries (`clusters.yaml`, `bucket-sync.yaml`)
with tracked `*.example` templates — never hardcode org-specific names, account
IDs, project IDs, or emails in the tracked tree. When in doubt, match the GCP
pattern; it was designed more recently and is cleaner.

## Reporting bugs & requesting features

Use [GitHub Issues](https://github.com/stardust-initiative/climorc/issues). For
security issues, follow [SECURITY.md](SECURITY.md) instead — do not open a public
issue.

Bare `#NNN` references in code comments and docs that predate 0.1.0 refer to the
pre-release issue tracker, not to issues in this repository.

## License

By contributing, you agree that your contributions will be licensed under the
[Apache License 2.0](LICENSE).
