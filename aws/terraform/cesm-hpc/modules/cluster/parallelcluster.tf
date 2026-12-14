# =============================================================================
# AWS ParallelCluster Configuration
# =============================================================================

# -----------------------------------------------------------------------------
# ParallelCluster API
# -----------------------------------------------------------------------------

module "pcluster" {
  source  = "aws-tf/parallelcluster/aws"
  version = "1.1.0"

  region              = var.aws_region
  api_stack_name      = var.pcluster_api_stack_name
  api_version         = var.pcluster_version
  deploy_pcluster_api = false

  cluster_configs = {
    (var.cluster_name) = {
      configuration          = "${var.cluster_template_dir}/cluster-config.yaml.tftpl"
      rollbackOnFailure      = true
      validationFailureLevel = "ERROR"
      suppressValidators     = local.use_custom_ami ? ["type:CustomAmiTagValidator"] : []
    }
  }

  template_vars = local.cluster_template_vars
}

# -----------------------------------------------------------------------------
# Local Variables
# -----------------------------------------------------------------------------

locals {
  # FSx import/export paths using single bucket with prefixes
  fsx_import_path = "s3://${var.s3_data_bucket}/${var.fsx_import_prefix}"
  fsx_export_path = "s3://${var.s3_data_bucket}/${var.fsx_export_prefix}"

  # Custom AMI or default
  use_custom_ami = var.custom_ami_id != ""

  # FSx file system ID (empty string if managed by ParallelCluster)
  fsx_file_system_id = var.manage_fsx_externally ? aws_fsx_lustre_file_system.cesm[0].id : ""

  # Template variables for cluster configuration
  cluster_template_vars = {
    region                     = var.aws_region
    os                         = var.cluster_os
    custom_ami                 = var.custom_ami_id
    head_node_instance_type    = var.head_node_instance_type
    head_node_subnet_id        = module.networking.public_subnet_id
    head_node_security_group   = module.security_groups.head_node_security_group_id
    head_node_root_volume_size = var.head_node_root_volume_size
    key_name                   = var.key_name
    enable_dcv                 = var.enable_dcv
    dcv_allowed_ips            = var.vpc_cidr
    s3_access_policy_arn       = module.iam.cesm_s3_access_policy_arn
    fsx_management_policy_arn  = module.iam.fsx_management_policy_arn
    head_node_policy_arn       = module.iam.head_node_additional_policy_arn
    s3_data_bucket             = var.s3_data_bucket
    # Vestigial 2nd arg to init_cesm.sh's OnNodeConfigured. The stub init ignores
    # it (the checksum-verify path was removed in #94), but ParallelCluster treats
    # OnNodeConfigured.Args as immutable, so an already-deployed cluster can't drop
    # it without a full recreate. Keep emitting it so terraform matches the live
    # cluster; it falls away naturally on the next cluster recreate.
    scripts_checksums_secret_name = var.scripts_checksums_secret_name
    init_script_s3_url            = module.storage.cesm_init_script_s3_url
    compute_subnet_id             = module.networking.private_subnet_id
    compute_security_group        = module.security_groups.compute_node_security_group_id
    compute_instance_type         = var.compute_instance_type
    # JSON: the pcluster module takes template_vars as map(string).
    fallback_queues          = jsonencode(var.fallback_queues)
    compute_min_count        = var.compute_min_count
    compute_max_count        = var.compute_max_count
    compute_root_volume_size = var.compute_root_volume_size
    fsx_file_system_id       = local.fsx_file_system_id
    fsx_storage_capacity     = var.fsx_storage_capacity
    fsx_deployment_type      = var.fsx_deployment_type
    fsx_per_unit_throughput  = var.fsx_per_unit_throughput
    fsx_import_path          = local.fsx_import_path
    fsx_export_path          = local.fsx_export_path
    project_name             = var.project_name
    environment              = var.environment
    cluster_name             = var.cluster_name
    # Slurm accounting (gated; the Database block is emitted only when enabled, which
    # requires a compute-fleet stop). DB infra is created by module.slurm_accounting.
    enable_slurm_accounting  = var.enable_slurm_accounting
    accounting_db_uri        = var.create_accounting_db ? module.slurm_accounting[0].uri : ""
    accounting_db_username   = var.create_accounting_db ? module.slurm_accounting[0].username : ""
    accounting_db_secret_arn = var.create_accounting_db ? module.slurm_accounting[0].password_secret_arn : ""
  }

  # Rendered config for local file output
  cluster_config = templatefile("${var.cluster_template_dir}/cluster-config.yaml.tftpl", local.cluster_template_vars)
}

# -----------------------------------------------------------------------------
# Generate Cluster Configuration File (for reference)
# -----------------------------------------------------------------------------

resource "local_file" "cluster_config" {
  filename = "${var.cluster_template_dir}/generated/cluster-config.yaml"
  content  = local.cluster_config

  depends_on = [null_resource.create_generated_dir]
}

resource "null_resource" "create_generated_dir" {
  provisioner "local-exec" {
    command = "mkdir -p ${var.cluster_template_dir}/generated"
  }
}

# -----------------------------------------------------------------------------
# ParallelCluster UI
# -----------------------------------------------------------------------------

resource "aws_cloudformation_stack" "pcluster_ui" {
  count = var.deploy_pcluster_ui ? 1 : 0

  name = var.pcluster_ui_stack_name

  template_url = "https://parallelcluster-ui-release-artifacts-us-east-1.s3.us-east-1.amazonaws.com/parallelcluster-ui.yaml"

  parameters = {
    AdminUserEmail = var.pcluster_ui_admin_email
    Version        = var.pcluster_version
  }

  capabilities = ["CAPABILITY_AUTO_EXPAND", "CAPABILITY_IAM", "CAPABILITY_NAMED_IAM"]

  tags = {
    Name        = var.pcluster_ui_stack_name
    Project     = var.project_name
    Environment = var.environment
  }

  timeouts {
    create = "60m"
    update = "60m"
    delete = "30m"
  }
}
