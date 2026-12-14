# Add a Cluster

Everything you do **once**, per cluster, before `climorc {aws,gcp} cluster deploy
<alias>` can drive it. For the deploy + readiness check itself, see
[cluster-create.md](cluster-create.md).

There are two very different tasks that both get called "adding a cluster", and they
have different costs. Read the first section; you probably only need it.

---

## A. A new cluster of an existing shape — two lines of YAML

If your cluster is the same *architecture* as one climorc already builds — a Slurm
cluster with the usual partitions, Lustre, and an IAP/SSM-reached controller — then
it is not an engineering task, and you should not write the entry by hand. Ask the
cloud what the zone can give you and let climorc compose it:

```bash
climorc clusters add <alias>-dev --zone <zone>            # print the entry
climorc clusters add <alias>-dev --zone <zone> --write    # add it to clusters.yaml
```

Which produces something like:

```yaml
gcp:
  clusters:
    <alias>-dev:
      zone: <zone>
      partitions: {h4d: {default: true}}   # or `shape: multi` / `shape: h4d`
```

It queries the live API, and composes the **largest partition set a blueprint template
can actually wire**. Those are not the same question: a zone may offer h4d and c2d but
no h3, and `{h4d, c2d}` matches no template — so that family is dropped and named,
rather than written down and rejected later (#247). Widening the templates is #224.

Resolution happens once, at this point, and the answer is written into `clusters.yaml`;
rendering never queries, so a blueprint cannot change shape underneath you because a
cloud added a machine family.

A key climorc does not read is rejected by name with a suggestion — so a typo stops you
instead of silently deriving something else. In particular the data bucket is `bucket:`,
**not** `gcs_bucket:`/`s3_bucket:`; those are the *normalized* names climorc produces
(#240). The accepted keys are listed in
[CONFIGURATION.md](CONFIGURATION.md#clustersyaml).

That is the whole thing. `climorc` derives the cluster name, buckets, backend keys,
Slurm labels, node ceilings and tasks-per-node, and **renders** the Terraform root,
the gcluster blueprint and the Ansible inventory into a workspace when a command needs
them. There is no directory to create and nothing to copy.

Conventions worth honoring:

- **alias** — prod carries **no suffix**, dev ends in `-dev` (`<alias>`, `<alias>-dev`).
  Destructive-op gating keys off this.
- **prefix** — your `CLIMORC_PREFIX`; all `{prefix}-*` buckets derive from it.

Prerequisites, same as always: the state bucket (`{prefix}-tfstate`) exists, a machine
image is built for the region (`climorc {aws,gcp} image …`), and `CLIMORC_PREFIX` is
set.

### Check what you're about to get

```bash
climorc clusters show <alias>-dev      # every derived value
climorc clusters render <alias>-dev    # writes the Terraform root + inventory, runs nothing
```

`render` is the review step: it produces exactly what `deploy` would apply, so you can
read the tfvars and the blueprint before anything reaches the cloud.

### When a derived value is wrong for you

Override it in the entry rather than editing anything shared. The full table of
escape hatches — `tfvars:`, `blueprint_vars:`, `extra_files:`, `patches:`, and how to
**eject** a cluster into hand-maintained directories permanently — is in
[CONFIGURATION.md](CONFIGURATION.md#clustersyaml).

The one to know: **`blueprint_vars:`** reaches any variable in the gcluster blueprint
(Lustre size and tier, machine and disk types, the RDMA CIDR). If you catch yourself
about to edit a shape template because one cluster needs a different value, use this
instead — a template is shared by every cluster of that shape.

---

## B. A new *shape* — this one is engineering

You need a new shape only when the **architecture** differs: a partition kind no shape
has, a login node, a different filesystem, a GPU nodeset, a different network fabric.
Not for different sizes, counts, regions or names — those are all section A.

This is genuine infrastructure work and it deserves to be. A shape encodes hard-won,
version-specific detail that no amount of derivation would have produced — the `h4d`
template, for instance, carries a `slurmctld -i` flag and a bounded restart retry that
exist only because Slurm 25.11 fatals on missing state while `topology/tree` switches
are still being generated post-boot. Expect to discover things like that.

1. **Copy the closest template** in `gcp/terraform/cesm-hpc/blueprints/` (`multi.yaml`
   is the fullest) and edit the module wiring — the `deployment_groups` block. Leave
   everything cluster-specific reached through `$(vars.*)`; the `vars:` block is
   replaced wholesale at render time, so values there are illustrative defaults.
2. **Register it** in `GCP_SHAPES` in `climorc/registry.py`, with its partition list
   (first partition is the Slurm default), and add per-partition ceilings to
   `DEFAULT_MAX_NODES`. If the machine family is new, add it to `GCP_FAMILIES` in
   `climorc/machines.py` — cores, RDMA and `-march` all derive from that table.
3. **Render and read the output** (`climorc clusters render <alias>`) before deploying.
4. **Deploy to a dev cluster first**, and follow [cluster-create.md](cluster-create.md)
   through the readiness checks.

AWS has no shape system: its root is a single parameterised Terraform module
(`aws/terraform/cesm-hpc/deployment-main.tf`), so an architectural change there is an
edit to that module plus new variables, reachable per cluster through `tfvars:`.

### If you add a new per-deployment file

`climorc/workspace.py` writes the deployment root, so **anything a root needs must be
taught to the renderer** — and forgetting is silent: the cluster simply comes up
missing it. `tests/test_render.py` snapshots every rendered file and symlink for a
fictional registry; extend `tests/data/clusters-fixture.yaml` so the snapshot records
the new file, refresh it, and review the diff. Prefer
the existing generic hooks (`extra_files:`, `patches:`) over adding a bespoke branch.

---

## 3b. (GCP) Opt into vendored slurm-gcp patches

Patches under `gcp/terraform/cesm-hpc/patches/` are **not** applied automatically — a
cluster names the ones it wants, so a fix can ride dev before prod:

```yaml
<alias>-dev:
  zone: <zone>
  patches: [slurm-gcp-topology-no-restart.patch]
```

`climorc` links them into the rendered deployment root, where `deploy.sh` applies them
to the tree gcluster generates. A name that is not in the patches directory is an
error, not a skip.

A new GCP cluster running production workloads almost certainly wants the current set —
they exist because the stock Toolkit code has a bug that affects CESM workloads. Read **Vendored
slurm-gcp Patches** in [AGENTS.md](../AGENTS.md) first: it explains what each patch
fixes, why the delivery path is what it is, and the rule that patches are upstreamed or
retired. Skip this step only for a cluster you know should run stock.

## 3c. Drain the new cluster's output into the sink

A cluster's data bucket derives from its region, and nothing else connects it to the
sync topology — so a new cluster quietly accumulates run output that nobody ever pulls
into the central sink. That is invisible until someone goes looking for results that
were never copied.

Add a matching job to `bucket-sync.yaml`:

```yaml
jobs:
  gcp-<code><zone-letter>-dev:
    cloud: gcs
    source_bucket: "{prefix}-model-data-<code>-dev"
    dest_prefix: output/runs-gcp-<code><zone-letter>-dev/
    minute: 5        # stagger: the jobs share one interval
```

The test suite enforces this — every cluster's bucket must either *be* the sink or have
a job draining it — so a cluster added without one turns the suite red rather than
losing data silently.

## 4. Deploy

```bash
climorc {aws,gcp} cluster deploy <alias>
```

This runs the base Terraform, then `gcluster create` + `deploy`, then the Ansible config
layer. Then follow [cluster-create.md](cluster-create.md) from **B. Confirm readiness**.

### Input data on a brand-new cluster

A new cluster's data bucket starts **empty**, so `sync-input` has nothing to pull and
reports a 0-file sync. That is expected, not a failure: CESM fetches what a case needs
from NCAR during `case.setup`/`case.build`, and `sync-cesm-data` then caches it back
into the bucket, so subsequent runs and clusters sync from there.

### If a zone is out of capacity

`climorc gcp partitions list` reports **availability, not capacity** — a machine type
offered in a zone can still be stock-constrained when Slurm tries to power up a node.
If a deploy or a job hits `ZONE_RESOURCE_POOL_EXHAUSTED`, prefer retrying in a
**different region**, not a different zone of the same region.

The reason is that the derived names split unevenly. Changing only the zone re-derives
`ident`, `cluster_name` and **both** Terraform backend prefixes, while the data bucket
derives from the *region* and stays the same:

| value | `<region>-a` | `<region>-b` |
| --- | --- | --- |
| base backend prefix | `gcp/cesm-hpc/<code>a-dev` | `gcp/cesm-hpc/<code>b-dev` |
| cluster backend prefix | `gcp/cesm-hpc-gcluster/<code>a-dev` | `gcp/cesm-hpc-gcluster/<code>b-dev` |
| data bucket | `{prefix}-model-data-<code>-dev` | *(same)* |

So a same-region retry starts from an **empty** state file while trying to create a
bucket that already exists — the apply fails, and the first attempt's base infra is
orphaned at the old prefix. A different region re-derives everything cleanly.

If you must reuse the base infrastructure in another zone of the same region — the
cluster layer is gone but the VPC, bucket, service accounts and state should survive —
then pin the identities that would otherwise move, and **read the real plan before
applying**:

```yaml
<alias>-dev:
  zone: <region>-b                                       # the new placement
  region: <region>
  cluster_name: cesm-<code>a-dev                         # keep the existing name
  network: <network>
  bucket: "{prefix}-model-data-<code>-dev"
  backend_prefix: gcp/cesm-hpc/<code>a-dev               # keep the existing state
  gcluster_backend_prefix: gcp/cesm-hpc-gcluster/<code>a-dev
  tfvars:
    workstation_service_account_name: cesm-analysis-ws-<code>a-dev
```

Those names are illustrative — use your own. Retained state paths alone do not
guarantee a no-op: inspect `terraform plan` and confirm it reports no changes to the
base layer before you apply. This is for reuse during a retry, not a migration recipe
for a running cluster, and not for moving between regions.

For a second, *independent* cluster in a region you already use, declare `bucket:` and
`network:` explicitly instead — the derived names assume one cluster per region and
would otherwise collide (#230/#233).
