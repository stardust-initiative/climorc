# =============================================================================
# CESM HPC Cluster — Composition Module
# =============================================================================
# Composes sub-modules: networking → security_groups, ssm → iam, storage
# Also contains directly: EC2 key pair, FSx, ParallelCluster, GuardDuty
# =============================================================================

# -----------------------------------------------------------------------------
# Networking
# -----------------------------------------------------------------------------

module "networking" {
  source = "../networking"

  create_vpc                = var.create_vpc
  existing_vpc_name         = var.existing_vpc_name
  project_name              = var.project_name
  aws_region                = var.aws_region
  vpc_cidr                  = var.vpc_cidr
  public_subnet_cidrs       = var.public_subnet_cidrs
  private_subnet_cidrs      = var.private_subnet_cidrs
  enable_nat_gateway        = var.enable_nat_gateway
  single_nat_gateway        = var.single_nat_gateway
  compute_availability_zone = var.compute_availability_zone
  availability_zone_names   = var.availability_zone_names
  additional_tags           = merge(var.additional_tags, { Component = "network" })
}

# -----------------------------------------------------------------------------
# Security Groups (depends on networking)
# -----------------------------------------------------------------------------

module "security_groups" {
  source = "../security_groups"

  project_name    = var.project_name
  vpc_id          = module.networking.vpc_id
  vpc_cidr        = var.vpc_cidr
  enable_dcv      = var.enable_dcv
  additional_tags = merge(var.additional_tags, { Component = "network" })
}

# -----------------------------------------------------------------------------
# SSM
# -----------------------------------------------------------------------------

module "ssm" {
  source = "../ssm"

  project_name        = var.project_name
  aws_region          = var.aws_region
  account_id          = var.account_id
  create_ssm_document = var.create_ssm_document
  additional_tags     = merge(var.additional_tags, { Component = "access" })
}

# -----------------------------------------------------------------------------
# Shared SSM resources (looked up when this deployment shares the account-wide
# SSM document with another deployment, e.g., dev sharing with prod)
# -----------------------------------------------------------------------------

data "aws_kms_alias" "shared_ssm" {
  count = var.shared_ssm_kms_key_alias != "" ? 1 : 0
  name  = var.shared_ssm_kms_key_alias
}

data "aws_cloudwatch_log_group" "shared_ssm" {
  count = var.shared_ssm_log_group_name != "" ? 1 : 0
  name  = var.shared_ssm_log_group_name
}

# -----------------------------------------------------------------------------
# IAM (depends on SSM for KMS key and log group)
# -----------------------------------------------------------------------------

module "iam" {
  source = "../iam"

  project_name                   = var.project_name
  aws_region                     = var.aws_region
  account_id                     = var.account_id
  s3_data_bucket                 = var.s3_data_bucket
  s3_input_bucket                = var.s3_input_bucket
  secret_names                   = var.secret_names
  ssm_kms_key_arn                = module.ssm.kms_key_arn
  ssm_log_group_arn              = module.ssm.log_group_arn
  analysis_workstation_role_name = var.analysis_workstation_role_name

  # When sharing the account-wide SSM document with another deployment,
  # grant access to that deployment's KMS key and log group too
  additional_ssm_kms_key_arns = var.shared_ssm_kms_key_alias != "" ? [
    data.aws_kms_alias.shared_ssm[0].target_key_arn
  ] : []
  additional_ssm_log_group_arns = var.shared_ssm_log_group_name != "" ? [
    data.aws_cloudwatch_log_group.shared_ssm[0].arn
  ] : []

  additional_tags = merge(var.additional_tags, { Component = "iam" })
}

# -----------------------------------------------------------------------------
# Observability (Managed Prometheus + CloudWatch log groups for the collector)
# -----------------------------------------------------------------------------

module "observability" {
  source = "../observability"

  cluster_name = var.cluster_name
  tags         = merge(var.additional_tags, { Cluster = var.cluster_name, Component = "observability" })
}

# -----------------------------------------------------------------------------
# Storage
# -----------------------------------------------------------------------------

# Slurm accounting DB (external MySQL for slurmdbd). Created non-disruptively when
# create_accounting_db=true; the cluster is wired to it only when
# enable_slurm_accounting=true (that config change requires a compute-fleet stop).
module "slurm_accounting" {
  count  = var.create_accounting_db ? 1 : 0
  source = "../slurm-accounting"

  name_prefix            = var.cluster_name
  vpc_id                 = module.networking.vpc_id
  private_subnet_ids     = module.networking.private_subnet_ids
  private_route_table_id = module.networking.private_route_table_ids[0]
  allowed_cidr           = var.vpc_cidr
  tags                   = merge(var.additional_tags, { Cluster = var.cluster_name, Component = "accounting" })
}

module "storage" {
  source = "../storage"

  project_name   = var.project_name
  aws_region     = var.aws_region
  account_id     = var.account_id
  s3_data_bucket = var.s3_data_bucket
  create_storage = var.create_storage
  # `Cluster` tag = the ParallelCluster compute tag, so native Cost Explorer attributes
  # bucket (storage) spend to the cluster instead of leaving it "No Cluster".
  additional_tags = merge(var.additional_tags, { Cluster = var.cluster_name, Component = "storage" })

  repo_shared_scripts_dir = var.repo_shared_scripts_dir
}
