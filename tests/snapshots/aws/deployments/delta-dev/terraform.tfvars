aws_region                     = "xx-north-1"
environment                    = "dev"
project_name                   = "cesm-hpc-dev"
cluster_name                   = "cesm-xxn1b-dev"
compute_availability_zone      = "xx-north-1b"
compute_queues                 = [
  {
    "name" = "hpc7a-96xl"
    "compute_resource" = "hpc7a-96xl"
    "instance_type" = "hpc7a.96xlarge"
    "min_count" = 0
    "max_count" = 5
  },
  {
    "name" = "hpc6a-48xl"
    "compute_resource" = "hpc6a-48xl"
    "instance_type" = "hpc6a.48xlarge"
    "min_count" = 0
    "max_count" = 5
  },
]
key_name                       = "myorg-cesm-parallelcluster"
s3_data_bucket                 = "myorg-model-data-xxn1-dev"
scripts_checksums_secret_name  = "cesm-xxn1b-dev-scripts-checksums"
pcluster_role_arn              = "arn:aws:iam::<ACCOUNT_ID>:role/PCAPIUserRole-<ID>"
custom_ami_id                  = "ami-xxxxxxxxxxxxxxxxx"
compute_root_volume_size       = 100
s3_input_bucket                = "myorg-cesm-data"
manage_fsx_externally          = true
fsx_storage_capacity           = 1200
head_node_instance_type        = "t3.xlarge"
create_vpc                     = true
create_key_pair                = false
create_ssm_document            = false
analysis_workstation_role_name = "ParallelClusterS3Access-dev"
secret_names                   = [
  "cesm-github-deploy-key",
]
enable_guardduty               = false
deploy_pcluster_ui             = false
