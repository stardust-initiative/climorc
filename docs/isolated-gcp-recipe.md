# GCP setup, release and reuse with explicit configuration

Use this recipe to build a CESM environment in an existing GCP project, release
its costly cluster resources, and later relaunch in the same or another zone
within the region. It uses ordinary ClimOrc commands, without generated-file edits.

## Configure

Copy [the example](examples/isolated-gcp-clusters.yaml) into your private config
directory, replace all REPLACE values, and select it with `CLIMORC_HOME`. Keep
state/data outside the checkout and set `CLIMORC_WORKSPACE` to a writable directory.
Set `CLIMORC_TF_STATE_BUCKET` and `CLIMORC_GCP_PROJECT` explicitly. Install the
[declared Ansible dependencies](../shared/ansible/README.md) and run
`climorc doctor --gcp`. The operator authenticates gcloud CLI and ADC privately;
never put credentials in configuration, command arguments or chat.

Options are opt-in; omitting them preserves existing behavior:

- `dedicated_identity: true` attaches the configured cluster service account to
  the controller/nodesets and gives it access to generated startup buckets.
- `image: exact-image-name` selects an existing image by name instead of resolving
  the image family. It is a name, not the numeric image ID; verify the ID when needed.
- `tfvars.manage_project_apis: false` leaves already enabled project APIs outside
  this deployment's state. Enable required APIs first; this option does not do so.
- `tfvars.isolated_readiness: true` requires dedicated identity and omits optional
  broad permissions. It retains project-wide Compute Instance Admin, logging and
  metrics, self act-as and data-bucket access. It is not a complete project security
  boundary or a validated permission set for all jobs, workstations or private mods.
- `ansible_vars.climorc_enable_observability: false` omits monitoring installation
  and its internal secret retrieval. `climorc_install_cesm22: false` omits the
  additional CESM 2.2 tree; the CESM 2.1.5 configuration and helpers still run.
- The [Ansible connection settings](CONFIGURATION.md#gcp-ansible-connection-settings)
  select the verified OS Login username, key path and gcloud executable. Record
  only paths/identifiers, never key contents. Project and zone are derived for IAP.

Review plans before changing any existing deployment's IAM/API profile: switching
options can remove managed resources or permissions. Keep upstream `cesm_mods`
configuration for deployments that need private modifications; do not assume the
reduced IAM profile enables secret access.

## First setup

1. Explicitly bootstrap the versioned state bucket using the documented project
   setup procedure. `climorc gcp cluster base ALIAS` renders and plans the base;
   `climorc gcp cluster base ALIAS --apply` applies with Terraform confirmation.
   Base setup creates the network/identity needed by the image builder, not Lustre
   or a controller. Review permissions and costs before applying.
2. Build using reviewed values:

   ```bash
   climorc gcp image build --zone ZONE --family IMAGE_FAMILY \
     --image-name-prefix IMAGE_PREFIX --network VPC --subnetwork SUBNET \
     --service-account ACCOUNT_EMAIL --no-observability
   ```

   Omit `--no-observability` if monitoring is wanted. Record the resulting image
   name; set the cluster's `image` to that name for future reuse. Verify temporary
   builder cleanup. Builder options omitted from the command retain old defaults.
3. `climorc gcp cluster create ALIAS` generates the cluster configuration. Review
   the base and generated cluster plans before `climorc gcp cluster deploy ALIAS`:
   the deployment command applies noninteractively and then runs Ansible.
4. Complete any required OS Login registration privately; rerun
   `climorc gcp cluster configure ALIAS` if needed. Verify Slurm, the expected
   image, shared filesystem write/read, and required software. Controller readiness
   alone does not validate compute-node startup, compilation or scientific jobs.

## Release and relaunch

Use the [teardown runbook](cluster-teardown.md), preserve data and review the exact
cluster-only destruction plan before `climorc gcp cluster destroy ALIAS`. Retain
image, configuration, protected data/state buckets, tools and reusable base. Base
network/NAT and retained storage may continue billing. Do not detach protected
buckets from state to make a destroy succeed.

To relaunch, use the saved configuration and ordinary create/deploy/configure path.
Review a no-change base plan and a cluster creation plan. Reusing a ready image
avoids rebuilding it.

For a same-region zone adjustment, change `zone` while preserving compatible
regional resources, explicit names, alias, backend prefixes and image. The renderer
updates the cluster and IAP inventory. Review that base resources stay unchanged
and new zonal resources target the selected zone. An explicitly supplied
`ansible_ssh_common_args` must be updated by its owner. Allocation capacity remains
unknown until the provider accepts it. Region changes require separate planning.
