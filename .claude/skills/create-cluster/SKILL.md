---
name: create-cluster
description: >-
  Create a climorc cluster in a region or zone the user names ("create a cluster
  in us-central1", "spin up a dev cluster in eu-north-1b"). Leads the climorc CLI
  through it: cloud setup (`climorc <cloud> init`), choosing the zone with the
  user (`climorc clusters zones`), composing the registry entry (`climorc clusters
  add --zone`), and the deploy. Use for a first cluster as
  well as another one. Not for finding capacity across zones or regions, not
  for cost estimates, and not for changing or destroying an existing cluster.
---

# create-cluster

The CLI owns every decision with a sensible default: which partitions, names,
node ceilings, the AMI, whether the cluster becomes the default. The **zone** is
the user's choice: an HPC cluster lives in one zone, and which one decides the
machine types it gets. This skill sequences the commands, asks the user what the
CLI cannot know, and stops when something fails. **Never edit clusters.yaml by
hand**: if the CLI cannot express something, say so.

## Rules

- **One attempt.** If the chosen zone has no room, a deploy hits a stockout, or
  quota is short, report the CLI's error and stop. Do not try other zones or
  regions on your own; that is a capacity hunt, not this skill. The user may
  pick another zone from the list they were shown.
- **No cost analysis.** Don't estimate prices or compare instance types by cost.
- **Authentication:** if a check says a login is needed, ask the user to run
  `climorc <cloud> login` themselves and wait. Never work around it. Never
  print credentials, tokens or credential files.
- **Anything that creates cloud resources needs the user's go-ahead:** the
  state bucket, the ParallelCluster API stack, and the deploy itself. Show the
  exact command first.
- **Sync stays explicit.** Don't add a bucket-sync job unless the user asks
  (`climorc bucket-sync job add <alias>`).

## Steps

1. **What to create.** From the request, take the region or zone, and whether
   it is a **prod** cluster (where jobs run) or a **dev** one (where new images,
   partitions and cluster changes are tested before they reach prod). If the
   user did not say which, ask once, in those words. A zone holds one of each.
   The cloud follows from the name: AWS regions have a hyphen before the number
   (`eu-north-1`, zone `eu-north-1b`), GCP ones do not (`us-central1`, zone
   `us-central1-a`). Ask only if the user named something else.

2. **Cloud setup.** Run `climorc <cloud> init --region <region>` for AWS, or
   `climorc gcp init` for GCP. The first time, it needs a prefix (the org's
   short name; buckets are `<prefix>-*`) and the GCP project or AWS profile.
   Ask the user for whichever is missing; init says so when it errors.
   - A ✗ on credentials: ask the user to log in (see Rules), then rerun init.
   - A ✗ on the state bucket: show the printed command, and run it only once
     the user agrees. Then rerun init.
   - A ✗ on the ParallelCluster API stack (AWS, one per region): it is the
     Terraform root `aws-pcluster-api-<region>`, which exists once clusters.yaml
     has a cluster in the region. Leave it for step 5.
   - A ✗ on the CESM AMI (AWS; AMIs are regional): show
     `climorc aws image copy --to-region <region>` and run it once the user agrees,
     before step 4, so `clusters add` writes the copy into the entry. It waits until
     the AMI is available (often 15–30 min).
   - A ✗ on a deploy key (AWS; secrets are regional): show
     `climorc aws deploy-key replicate --to-region <region>` and run it once the user
     agrees. Without it the cluster deploys, but `apply-cesm-mods` cannot clone.

   AWS checks the region only when given one: once the user has named a region or
   zone, rerun `climorc aws init --region <region>`.

3. **Choose the zone.** If the user named a zone, use it. If they named a
   region, run

   ```bash
   climorc clusters zones <region>
   ```

   and show the user, per zone, the HPC machine families it offers, what climorc
   would build there, and whether the prod or dev slot they want is free (and,
   if taken, by which cluster). Then **ask which zone**. Don't recommend one by
   price, and don't pick for them. If no zone has a free slot of the kind they
   want, say so and stop.

4. **Compose the entry.**

   ```bash
   climorc clusters add --zone <zone> [--dev] --write
   ```

   Pass only what the user asked for: `--default` (make it the default even
   though another cluster exists), `--nodes`, `--lustre-size`, `--controller`,
   `--partitions`, or an explicit alias. Without an alias, the CLI names the
   cluster `<code><zone-letter>[-dev]` (e.g. `usc1a`), which is also the cluster
   name after `cesm-`. The first cluster of a cloud becomes its default. If
   `add` fails (the slot is taken, nothing buildable), report its message,
   which names the clash, and stop. On AWS, `add` turns on Slurm accounting
   (`accounting: true`): job history and per-job cost need it, and it is an RDS
   database of about $15 a month while the cluster exists, nothing once it is
   destroyed. Tell the user that; pass `--no-accounting` only if they ask.
   If it suggests `climorc clusters pin-names`,
   tell the user what it does (pins the existing clusters' names, then names new
   ones by zone) and run it only if they agree.

5. **Show it.** Run `climorc clusters show <alias>` and summarise for the user:
   the zone, the partitions (the default first), the cluster name and the
   bucket. On AWS, if init showed the API stack missing, run
   `climorc tf plan aws-pcluster-api-<region>`, show the plan, and apply it
   (`climorc tf apply aws-pcluster-api-<region>`) only once the user agrees.
   Ask whether to deploy.

   **No SSH key.** Every connection is SSM (`climorc aws cesm ssh`), so a new
   AWS cluster has no key pair, and there is nothing to ask about one. Only if
   the user asks for key-based SSH: they set `key_name:` on the entry and keep
   the public key at `~/.ssh/<key_name>.pub`, which the deploy imports. A key
   cannot be added to or removed from a running cluster.

6. **Deploy**, once the user agrees:

   ```bash
   climorc <cloud> cluster deploy <alias>
   ```

   It runs Terraform, then (GCP) gcluster, then Ansible, and takes a while. If
   it fails, report the step and the error, and stop. Don't destroy anything;
   offer `climorc <cloud> cluster destroy <alias>` only if the user asks to
   clean up.

   A GCP dev cluster boots the test image family (`<family>-test`), where
   `climorc gcp image build` publishes; a prod cluster boots the family itself, which
   gets an image only through `climorc gcp image promote`. If the deploy finds no
   image in the family, say so and stop: building (or promoting) is the user's call.

7. **Done.** Tell the user the alias, and that commands without `--cluster`
   use the cloud's default cluster (`climorc clusters list` marks it). If
   `climorc tf list` shows `<cloud>-job-history`, its tables do not cover the new
   cluster yet: show `climorc tf apply <cloud>-job-history` and run it once the
   user agrees (it creates query tables only; see docs/observability.md).
