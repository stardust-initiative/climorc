# Cluster Create Runbook (bring a cluster up, ready for jobs)

How to deploy a cluster and confirm it is **ready to receive CESM jobs**. Written so an
agent can execute it deterministically; equally usable by a human.

This is **lifecycle/admin work**. It does **not** cover running CESM jobs — once the
cluster is ready, scientists submit and manage jobs on their own schedule (see
[aws/README.md](../aws/README.md) / [gcp/README.md](../gcp/README.md)). Creating and
destroying a cluster are independent operations with arbitrary job activity in between;
the teardown procedure is a separate runbook: [cluster-teardown.md](cluster-teardown.md).

## When to use

Clusters are expensive to leave running, so a common pattern is ephemeral: bring one up
for a campaign of work, then tear it down afterward. This runbook is the "bring up" half.

## Roles: agent vs human

An agent may run the deploy target for **dev** or **prod** clusters. Deploys are not
destructive, so they need no special human gate (unlike teardown — see the teardown
runbook).

## A. Deploy

> **First time for this cluster?** `deploy` drives a Terraform deployment directory
> and `clusters.yaml` entry that must already exist — it does not scaffold them. If
> the alias below is new (no deployment dir yet), first create it with
> [new-deployment.md](new-deployment.md), then come back here.

Lifecycle is `climorc {aws,gcp} cluster deploy <alias>`. Prod vs dev is just the
alias. Pick the command for your cloud/env:

| Cloud | Dev (ephemeral) | Prod (shared) |
|---|---|---|
| GCP EU | `climorc gcp cluster deploy euw4-dev` | `climorc gcp cluster deploy euw4` |
| GCP US | `climorc gcp cluster deploy usc1-dev` | `climorc gcp cluster deploy usc1` |
| AWS EU | `climorc aws cluster deploy eun1-dev` | `climorc aws cluster deploy eun1` |

Each `deploy` chains the full bring-up: Terraform/`gcluster` for infra, then Ansible
(`cluster configure`) to install the runtime scripts (including
`cluster-teardown-check`), CIME configs, and observability. GCP prod deploy takes
~10–15 min; AWS adds FSx provisioning time (see the DRA note below).

> **AWS FSx data-repository-association (DRA) timeout — known transient.** The initial
> S3↔Lustre metadata import can take a while on a populated bucket. The DRA `create`
> timeout is set to 60m, but if a deploy still errors with *"timeout while waiting for
> state to become 'AVAILABLE'"* on `aws_fsx_data_repository_association`, the import
> usually finishes on its own minutes later. It is safe to **re-run the same deploy
> command** to converge (Terraform is idempotent), or — if only the Ansible step was
> skipped — run just `climorc aws cluster configure eun1-dev` (or the matching prod
> alias) against the already-running head node. Verify the DRA reached `AVAILABLE`:
> `aws fsx describe-data-repository-associations --profile acme --region eu-north-1`.

## B. Confirm readiness

SSH to the head node / controller (`climorc {aws,gcp} cesm ssh --cluster <alias>`)
and confirm the cluster is ready to receive jobs:

```bash
sinfo                              # partitions present; default marked with *
df -h /shared                      # shared Lustre mounted (not the root disk)
mount | grep -i lustre             # type lustre
which sync-cesm-data sync-input apply-cesm-mods cluster-teardown-check   # all resolve
echo "$CESM_OUTPUT_BUCKET"         # the cluster's own object-store bucket is set
ls /shared/cesm/CESM2.1.5/CESM2.1.5/cime/scripts/create_newcase   # CESM present
```

**GCP only — vendored slurm-gcp patches.** If the deployment has a `patches/` dir, assert
each patch is actually live on the controller. `deploy.sh` applies them and Terraform ships
them in the bucket the VM unzips at boot, so the only way this fails is a `gcluster` run
that bypassed `deploy.sh` (which re-uploads a stock zip):

```bash
grep -q 'restart=False' /slurm/scripts/slurmsync.py && echo "OK: #208 topology patch live"
```

A failure here means the cluster is running unpatched Google code — for `usc1-dev` that
reintroduces the #208 flap (slurmctld restarts on every node power-up, and nodes registering
within 300 s get falsely flagged `not responding` and their jobs requeued). Fix it by
re-running `climorc gcp cluster deploy <alias>` and rebooting the controller; do not hand-edit
`/slurm/scripts` as the durable fix (it is overwritten from the bucket on every boot). See
**Vendored slurm-gcp Patches** in [AGENTS.md](../AGENTS.md).

On the **legacy boot path** you can also check `tail -5 /var/log/init_cesm.log` for
`"CESM initialization complete!"`. The detailed first-run/e2e checklist lives in
[docs/aws-e2e-test.md](aws-e2e-test.md) and [docs/gcp-e2e-test.md](gcp-e2e-test.md) — use
those when validating an infra/script/config change, not for a routine bring-up.

**Ready criteria**: shared filesystem mounted; partitions listed with a default;
`create_newcase` present; the helper scripts (incl. `cluster-teardown-check`) in `PATH`;
`CESM_OUTPUT_BUCKET` set to the cluster's own bucket; and on GCP, every vendored slurm-gcp
patch the deployment opts into is live on the controller.

## Next

The cluster is now ready. Scientists create cases, build, submit, and **sync output**
(`sync-cesm-data`) on their own schedule — see the READMEs. When the work is done and the
cluster should come down, follow [cluster-teardown.md](cluster-teardown.md); never destroy
a cluster without its passing preflight.
