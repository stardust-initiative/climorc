---
name: create-cluster
description: >-
  Create a climorc cluster in a region the user names ("create a cluster in
  us-central1", "spin up a dev cluster in eu-north-1"). Leads the climorc CLI
  through it: cloud setup (`climorc <cloud> init`), composing the registry entry
  (`climorc clusters add --region`), and the deploy. Use for a first cluster as
  well as another one. Not for finding capacity across zones or regions, not
  for cost estimates, and not for changing or destroying an existing cluster.
---

# create-cluster

The CLI owns every decision with a sensible default: which zone of the region,
which partitions, names, node ceilings, the AMI, whether the cluster becomes the
default. This skill only sequences the commands, asks the user what the CLI
cannot know, and stops when something fails. **Never edit clusters.yaml by
hand**: if the CLI cannot express something, say so.

## Rules

- **One attempt.** If the region has no free zone, a deploy hits a stockout, or
  quota is short, report the CLI's error and stop. Do not try other zones or
  regions; that is a capacity hunt, not this skill.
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

1. **What to create.** From the request, take the region and whether it is a
   dev or a prod cluster. If the user did not say which, ask once. The cloud
   follows from the region name: AWS regions have a hyphen before the number
   (`eu-north-1`), GCP ones do not (`us-central1`). Ask only if the user
   named something else.

2. **Cloud setup.** Run `climorc <cloud> init --region <region>` for AWS, or
   `climorc gcp init` for GCP. The first time, it needs a prefix (the org's
   short name; buckets are `<prefix>-*`) and the GCP project or AWS profile.
   Ask the user for whichever is missing; init says so when it errors.
   - A ✗ on credentials: ask the user to log in (see Rules), then rerun init.
   - A ✗ on the state bucket or the API stack: show the printed command, and
     run it only once the user agrees. Then rerun init until every check is ✓.

3. **Compose the entry.**

   ```bash
   climorc clusters add --region <region> [--dev] --write
   ```

   Pass only what the user asked for: `--default` (make it the default even
   though another cluster exists), `--nodes`, `--lustre-size`, `--controller`,
   `--partitions`, or an explicit alias. Without an alias, the CLI names the
   cluster `<code><zone-letter>[-dev]` (e.g. `usc1a`), which is also the cluster
   name after `cesm-`. The first cluster of a cloud becomes its default. If
   `add` fails (no free zone, nothing buildable), report it and stop.

4. **Show it.** Run `climorc clusters show <alias>` and summarise for the user:
   the zone, the partitions (the default first), the cluster name and the
   bucket. Ask whether to deploy.

5. **Deploy**, once the user agrees:

   ```bash
   climorc <cloud> cluster deploy <alias>
   ```

   It runs Terraform, then (GCP) gcluster, then Ansible, and takes a while. If
   it fails, report the step and the error, and stop. Don't destroy anything;
   offer `climorc <cloud> cluster destroy <alias>` only if the user asks to
   clean up.

6. **Done.** Tell the user the alias, and that commands without `--cluster`
   use the cloud's default cluster (`climorc clusters list` marks it).
