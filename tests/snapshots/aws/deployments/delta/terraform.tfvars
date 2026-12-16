aws_region                    = "xx-north-1"
environment                   = "prod"
project_name                  = "cesm-hpc"
cluster_name                  = "cesm-xxn1b-prod"
compute_availability_zone     = "xx-north-1b"
compute_queues                = [
  {
    "name" = "production"
    "compute_resource" = "hpc"
    "instance_type" = "hpc7a.96xlarge"
    "min_count" = 0
    "max_count" = 50
  },
  {
    "name" = "hpc7a-48xl"
    "compute_resource" = "hpc7a-48xl"
    "instance_type" = "hpc7a.48xlarge"
    "min_count" = 0
    "max_count" = 50
  },
  {
    "name" = "hpc6a-48xl"
    "compute_resource" = "hpc6a-48xl"
    "instance_type" = "hpc6a.48xlarge"
    "min_count" = 0
    "max_count" = 50
  },
]
key_name                      = "myorg-cesm-parallelcluster"
s3_data_bucket                = "myorg-cesm-data"
scripts_checksums_secret_name = "cesm-xxn1b-prod-scripts-checksums"
pcluster_role_arn             = "arn:aws:iam::<ACCOUNT_ID>:role/PCAPIUserRole-<ID>"
custom_ami_id                 = "ami-xxxxxxxxxxxxxxxxx"
compute_root_volume_size      = 100
enable_guardduty              = true
manage_fsx_externally         = true
deploy_pcluster_ui            = false
secret_names                  = [
  "cesm-github-deploy-key",
  "extra-mods-deploy-key",
]
create_accounting_db          = true
enable_slurm_accounting       = true
