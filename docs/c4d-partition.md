# C4D partition support

C4D is opt-in. Existing `multi` and `h4d` entries render unchanged. The
`multi-c4d` shape extends the existing multi blueprint with a non-RDMA nodeset
and partition; it retains the existing module identifiers and backend prefixes.
A C4D-only shape is not provided.

The supported size is `c4d-highcpu-384`: 192 physical cores, 384 nominal vCPUs,
720 GiB memory. The nodeset explicitly requests one thread per core, Tier1
gVNIC, a 200 GB hyperdisk-balanced boot disk and compact placement with maximum
distance 1. The capability table's `smt: true` describes the nominal hardware
ratio, not the requested guest SMT setting. Verify actual topology after boot.
GNU uses the existing `znver3` compatibility baseline; this is not Zen 5-specific
compiler tuning and does not establish cross-platform bitwise reproducibility.

## Configuration

For an existing multi-family entry, preserve all existing fields and add:

```yaml
partitions:
  h4d: {default: true}
  h3: {}
  c2d: {}
  c4d: {max_nodes: 3}          # illustrative: set to what your quota allows
blueprint_vars:
  c4d_static_nodes: 3          # optional: nodes kept between jobs
```

Alternatively select `shape: multi-c4d` (not together with `partitions`). Without
`max_nodes`, the C4D ceiling defaults to three on a prod cluster and one on a dev
cluster; set it to what your quota allows. Static defaults to zero;
set it explicitly to retain acquired nodes between jobs. Dynamic capacity is
computed as ceiling minus static count, so three static with a ceiling of three
cannot create another three dynamic nodes. Negative, noninteger or over-ceiling
static counts fail rendering. `c4d_dynamic_nodes` is derived, not an independent
capacity override. The SchedMD module generates suspension exclusions for its
static nodes. Confirm them in the live Slurm configuration after deployment.

Optional blueprint overrides include `c4d_resume_timeout` (1800 seconds) and
`c4d_placement_max_distance` (1). Machine-type overrides to a different size are
not qualified: CIME core counts are tied to the catalogue's supported size.
Actual placement and capacity are verified after acquisition, not inferred from
the requested policy or regional quota.

CIME renders `gcp-cluster-toolkit-c4d` when C4D is non-default, with 192 physical
cores per node and its own queue. A candidate hybrid recipe is 48 MPI ranks ×
4 threads per node; verify the decomposition and build-dependent CICE settings
for your case. climorc does not force a libfabric provider
or replace the existing MPI wrapper. Capture actual library/provider and binding
before relying on performance numbers. Rebuild executables for C4D rather than
reusing paths built for another machine.

## Deployment safety and readiness

Adding C4D to a running cluster changes its infrastructure. Render it, inspect
the Terraform state and review a plan before applying. Any hand-made changes on
the live cluster (retained nodes, patch selection, runtime overrides) need to be
reflected in the registry first, or the apply will revert them. Use remote
Terraform backends.

Changing controller bootstrap or running broad configure can disrupt live jobs.
Require a reviewed non-disruptive path or a coordinated maintenance window.
Keep any `patches:` selection (e.g. the topology-no-restart patch) the cluster
already uses. No new IAM grants are required.

Run climorc doctor, the standard cluster creation/configuration workflow and
readiness checks. Check scheduler/retention, mounts, input and archive helpers,
output bucket, CIME, toolchain and multi-node smoke execution. Protect shared
source trees: model source overlays belong in an isolated, pinned tree. Make
archival verification and the shared-storage boundary explicit before production.

## Implementation validation

Registry, render, CIME and discovery tests cover the shape. Cluster Toolkit
v1.109.0 generates Terraform for a three-static-node configuration whose nodeset
carries 384 nominal vCPUs / 737280 MiB machine metadata, SMT1, Tier1, compact
placement and static3/dynamic0 variables. Generation uses the same
`test_deployment_variable_not_used` exception as the per-cluster deploy.sh, because
that upstream validator does not inspect Terraform backend references.

## Preserve an existing retained partition during adoption

A `partitions` entry may supply a string-to-string `partition_conf` map passed to
the SchedMD partition module. For example, to keep selected existing nodes without
converting a sparse cohort into a contiguous static pool:

```yaml
c2d:
  partition_conf:
    Nodes: example-c2dnodeset-[0-2]
    SuspendTime: INFINITE
```

This preserves scheduler membership and disables idle suspension for that
partition; it does not change the nodeset's slot range or automatically recreate
missing sparse nodes. Use actual verified node names. Slurm documents partition
`SuspendTime=INFINITE` at https://slurm.schedmd.com/slurm.conf.html.
These settings are not inherited by the newly added C4D partition. A live
configuration reload still requires the maintenance safeguards above.
