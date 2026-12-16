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
secret_names                   = [
  "clickhouse-credentials",
]
head_node_instance_type        = "t3.xlarge"
custom_ami_id                  = "ami-xxxxxxxxxxxxxxxxx"
analysis_workstation_role_name = "ParallelClusterS3Access-dev"
create_key_pair                = false
create_ssm_document            = false
enable_guardduty               = false
shared_ssm_kms_key_alias       = "alias/cesm-hpc-ssm-session"
shared_ssm_log_group_name      = "/aws/ssm/cesm-hpc"
s3_input_bucket                = "myorg-cesm-data"
