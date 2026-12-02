# slurm-gcp script patches

Local patches against Google's slurm-gcp Python (`slurmsync.py`, `util.py`, …) that
ships inside the `gcluster` binary. Applied by
[`../deploy.sh`](../deploy.sh) (`apply_slurm_gcp_patches`) on every `create`.

## How a patch here reaches a cluster

```
gcluster create   →  unpacks slurm-gcp into gcluster-out/<deployment>/_modules/embedded/…/slurm_files/scripts/
deploy.sh         →  applies patches/*.patch to that directory        ← this dir
terraform apply   →  zips it into slurm-gcp-devel{,-controller}.zip in the cluster's GCS bucket
VM boot           →  the instance-template startup script unzips it over /slurm/scripts
```

So a patch here needs **no image rebuild, no Ansible run, and no fork of Google's
repo** — but it does need the controller to boot (or the zip to be unpacked by hand)
before it takes effect. `gcluster create` regenerates `_modules/embedded/` from the
binary every run, which is why these are re-applied each time rather than committed.

## Opt-in is per cluster

A cluster takes a patch by naming it in its `clusters.yaml` entry:

```yaml
gcp:
  clusters:
    usc1-dev:
      zone: us-central1-b
      patches: [slurm-gcp-topology-no-restart.patch]
```

`climorc/workspace.py` links the named patches into the rendered deployment root, where
`deploy.sh` finds them. That is what lets a fix ride a dev cluster before prod. A patch
sitting here that no entry names reaches nothing; a name that does not exist here is a
hard error at render time, not a silent skip.

## Rules

- **Every patch must be upstreamed or retired.** A patch is a fork you have to
  re-verify on every Cluster Toolkit upgrade. Open the upstream PR first, link it
  from the patch header, and delete the patch once the fix lands.
- **A patch that no longer applies fails the deploy, loudly.** That is deliberate:
  a toolkit upgrade that rewrote the target is exactly when silently deploying an
  unpatched cluster would reintroduce the bug. Rebase it or delete it.
- **Pin the upstream text in a test.** `tests/shell/deploy_sh.bats` carries the
  patched functions verbatim, so an upstream rewrite surfaces in CI rather than on
  a cluster.

## Current patches

| patch | issue | upstream | why |
|---|---|---|---|
| `slurm-gcp-topology-no-restart.patch` | #208 (pre-release tracker) | [cluster-toolkit#6236](https://github.com/GoogleCloudPlatform/cluster-toolkit/pull/6236) | Toolkit PR #4609 (2025-09-05) moved an unconditional `systemctl restart slurmctld` into the shared `scontrol_reconfigure()` helper. Its second caller, `update_topology()`, fires on **every node power-up**, so the controller restarts once per autoscale event (dozens of times a day on a busy cluster). A node registering within 300 s of a restart is then falsely flagged `not responding` and its job requeued. Restores the pre-#4609 plain reconfigure for the topology path only. |
