# Ansible config-management layer

Ansible is the **configuration layer** for CESM cluster controllers — it installs
the operator-facing helper scripts, CIME XML configs, the shell environment, and
the observability agents onto a running controller. It replaced the per-boot logic
that the baked image's `init_cesm.sh` used to do.

This README is the entry point for the whole Ansible tree (`shared/ansible/` plus
the per-cloud `aws/ansible/` and `gcp/ansible/`).

## What it is *not*

- **Not Packer.** Distro packages and the heavy CESM build toolchain stay baked
  into the image (`{aws,gcp}/bakery/`, `shared/bakery/`). Ansible only manages
  config and lightweight overlays.
- **Not invoked by Terraform.** Neither `terraform` nor `gcluster` runs Ansible
  via a provisioner. **The climorc CLI is the contract** (see *Running it* below).
- **Not the boot path.** The baked image's stub `init_cesm.sh` still runs first at
  boot (it creates `/shared/cesm` and installs CESM); the Ansible roles configure
  everything else on top, idempotently.

## Layout

```
shared/ansible/                 # cloud-agnostic — the bulk of the logic
├── ansible.cfg                 # roles_path, collections_path, SSM/IAP connection
├── group_vars/all.yml          # cesm_data_root, cesm_user_bin_dir
├── collections/requirements.yml
├── roles/
│   ├── cesm-common             # cluster-wide CESM shell environment
│   ├── cesm-helpers            # install /usr/local/bin/ scripts (from shared/scripts/)
│   ├── cesm-cime-config        # CIME XML configs, system-wide + per user
│   ├── observability-base      # observability files, scripts, crons, systemd units
│   ├── observability-config    # render the collector's config + env for this cloud
│   └── job-records             # one JSON record per finished Slurm job (cron, sacct)
└── molecule/{aws,gcp}/         # per-role smoke tests (CI)

aws/ansible/                    # AWS specifics
├── ansible.cfg
├── playbooks/site.yml          # the controller play (role list below)
└── roles/
    └── aws-packages            # install observability packages (.deb, Ubuntu)

gcp/ansible/                    # GCP specifics — same shape, distro-flipped
├── playbooks/site.yml
└── roles/
    └── gcp-packages            # install observability packages (.rpm, Rocky)
```

Inventories are not in the repo: each cluster's dynamic inventory (`aws_ec2.yml` /
`gcp_compute.yml`) and `group_vars/all.yml` are rendered from its `clusters.yaml`
entry into the workspace (`climorc clusters render <alias>` prints where).

The shared roles are cloud-agnostic; the cloud split is packaging
(`{aws,gcp}-packages`) and the `otel_cloud` each `site.yml` passes to the
observability roles, which picks the collector's exporters (docs/observability.md).
Once a role sees `package: name=otelcol-contrib`, the Debian/RedHat difference is
already encapsulated. The collector authenticates as the node: no secrets are fetched.

## What `site.yml` does

Both clouds' `playbooks/site.yml` target `hosts: controller`, wait for the
controller to be SSH-reachable and for the stub-boot CESM install to finish, then
apply the roles in order:

```
cesm-common → {aws,gcp}-packages → observability-base → observability-config
            → job-records → cesm-helpers → cesm-cime-config → cesm-install
```

## Installing controller-side dependencies

Ansible core is installed with ClimOrc, but Galaxy collections are separate.
From the matching source checkout, install the declared collections for the current
operator account (no cloud resources or credentials are needed):

```bash
uv sync
uv run ansible-galaxy collection install -r shared/ansible/collections/requirements.yml -p "$HOME/.ansible/collections"
```

The cloud configurations search the checkout's collection directory first, then
`~/.ansible/collections` and `/usr/share/ansible/collections`. This also supports
collections installed by CI into the checkout and normal user-level installations;
no custom collections path or `ANSIBLE_COLLECTIONS_PATH` override is needed. Run setup
and configuration as the same OS user. An explicitly set Ansible environment
variable still overrides its configuration; remove stale local overrides when
verifying a clean installation. The built-in `default` stdout callback requires no
optional callback collection (older `yaml` callbacks are not consistently available
across the allowed collection versions).

For an installed wheel, use the collection requirements from its matching source
revision; collections remain user-level dependencies, not vendored in the wheel.
Record `uv run ansible-galaxy collection list` alongside the source and Python lock
revision for reproducibility; the requirements declare compatibility ranges, not
an immutable Galaxy dependency lock.

Offline discovery checks, after downloading the collections, from the source root:

```bash
cd gcp/ansible
uv run ansible-config dump --only-changed
uv run ansible-doc -t inventory google.cloud.gcp_compute
uv run ansible-doc -t callback ansible.builtin.default
```

These checks resolve local configuration and plugin documentation; they do not query
GCP or prove controller access. `doctor` checks Ansible core, not every collection.
Use the configured playbook's normal syntax check before deployment where needed.

## Running it

Use the climorc CLI (the supported entry point):

```bash
climorc gcp cluster configure <alias>       # a GCP cluster's controller
climorc gcp cluster configure <alias>-dev   # a dev cluster
climorc aws cluster configure <alias>       # an AWS cluster's head node
# `climorc clusters list` shows your aliases
```

The combined deploy commands (e.g. `climorc aws cluster deploy <alias>`) run
`terraform`/`gcluster` and then chain the matching `cluster configure` step.

To run a play directly (equivalent to what climorc does):

```bash
climorc clusters render <alias>     # prints the rendered inventory's path
cd gcp/ansible
uv run ansible-playbook -i <that inventory> playbooks/site.yml
```

## Adding a new cluster

Add an entry to `clusters.yaml` (`climorc clusters add <alias> -z <zone> --write`).
Its inventory and `group_vars/all.yml` are rendered from that entry into the
workspace; there is nothing to create under `ansible/`.

## Status

The roles do **real work** (not scaffolds): clusters on both clouds are configured via
Ansible end to end. `init_cesm.sh` is a pure stub and Ansible is the sole config layer;
a head-node rebuild must be followed by a `climorc {aws,gcp} cluster configure <alias>` run.

## Testing

- **Molecule** (`shared/ansible/molecule/{aws,gcp}/`) — per-role smoke tests; run
  in CI.
- **ansible-lint** — runs via pre-commit on changed `*/ansible/**/*.yml` files
  (`uv run pre-commit run ansible-lint`). The `.ansible-lint` config still skips a
  couple of rules pending per-role `meta/main.yml`.
- Shell scripts the roles install are tested separately by **bats**
  (`tests/shell/`) — see the test mandate in [`AGENTS.md`](../../AGENTS.md).
