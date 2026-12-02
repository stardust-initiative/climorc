# =============================================================================
# Moved blocks (state migration from flat cluster module to sub-modules)
# =============================================================================
# These blocks tell Terraform that resources previously in the flat cluster
# module are now inside sub-modules. Remove after first successful apply.
# =============================================================================

# Networking → module.networking
moved {
  from = aws_vpc.main
  to   = module.networking.aws_vpc.main
}
moved {
  from = aws_internet_gateway.main
  to   = module.networking.aws_internet_gateway.main
}
moved {
  from = aws_subnet.public
  to   = module.networking.aws_subnet.public
}
moved {
  from = aws_route_table.public
  to   = module.networking.aws_route_table.public
}
moved {
  from = aws_route_table_association.public
  to   = module.networking.aws_route_table_association.public
}
moved {
  from = aws_subnet.private
  to   = module.networking.aws_subnet.private
}
moved {
  from = aws_eip.nat
  to   = module.networking.aws_eip.nat
}
moved {
  from = aws_nat_gateway.main
  to   = module.networking.aws_nat_gateway.main
}
moved {
  from = aws_route_table.private
  to   = module.networking.aws_route_table.private
}
moved {
  from = aws_route.private_nat
  to   = module.networking.aws_route.private_nat
}
moved {
  from = aws_route_table_association.private
  to   = module.networking.aws_route_table_association.private
}
moved {
  from = aws_vpc_endpoint.s3
  to   = module.networking.aws_vpc_endpoint.s3
}
moved {
  from = aws_vpc_endpoint.dynamodb
  to   = module.networking.aws_vpc_endpoint.dynamodb
}

# Security Groups → module.security_groups
moved {
  from = aws_security_group.head_node
  to   = module.security_groups.aws_security_group.head_node
}
moved {
  from = aws_security_group_rule.head_node_dcv
  to   = module.security_groups.aws_security_group_rule.head_node_dcv
}
moved {
  from = aws_security_group_rule.head_node_from_compute
  to   = module.security_groups.aws_security_group_rule.head_node_from_compute
}
moved {
  from = aws_security_group_rule.head_node_egress
  to   = module.security_groups.aws_security_group_rule.head_node_egress
}
moved {
  from = aws_security_group.compute_node
  to   = module.security_groups.aws_security_group.compute_node
}
moved {
  from = aws_security_group_rule.compute_node_internal_ingress
  to   = module.security_groups.aws_security_group_rule.compute_node_internal_ingress
}
moved {
  from = aws_security_group_rule.compute_node_internal_egress
  to   = module.security_groups.aws_security_group_rule.compute_node_internal_egress
}
moved {
  from = aws_security_group_rule.compute_node_from_head
  to   = module.security_groups.aws_security_group_rule.compute_node_from_head
}
moved {
  from = aws_security_group_rule.compute_node_egress
  to   = module.security_groups.aws_security_group_rule.compute_node_egress
}
moved {
  from = aws_security_group.fsx
  to   = module.security_groups.aws_security_group.fsx
}
moved {
  from = aws_security_group_rule.fsx_from_head_988
  to   = module.security_groups.aws_security_group_rule.fsx_from_head_988
}
moved {
  from = aws_security_group_rule.fsx_from_head_1021_1023
  to   = module.security_groups.aws_security_group_rule.fsx_from_head_1021_1023
}
moved {
  from = aws_security_group_rule.fsx_from_compute_988
  to   = module.security_groups.aws_security_group_rule.fsx_from_compute_988
}
moved {
  from = aws_security_group_rule.fsx_from_compute_1021_1023
  to   = module.security_groups.aws_security_group_rule.fsx_from_compute_1021_1023
}
moved {
  from = aws_security_group_rule.fsx_internal
  to   = module.security_groups.aws_security_group_rule.fsx_internal
}
moved {
  from = aws_security_group_rule.fsx_egress
  to   = module.security_groups.aws_security_group_rule.fsx_egress
}

# SSM → module.ssm
moved {
  from = aws_kms_key.ssm_session
  to   = module.ssm.aws_kms_key.ssm_session
}
moved {
  from = aws_kms_alias.ssm_session
  to   = module.ssm.aws_kms_alias.ssm_session
}
moved {
  from = aws_cloudwatch_log_group.ssm_sessions
  to   = module.ssm.aws_cloudwatch_log_group.ssm_sessions
}
moved {
  from = aws_ssm_document.session_manager_prefs
  to   = module.ssm.aws_ssm_document.session_manager_prefs
}

# IAM → module.iam
moved {
  from = aws_iam_policy.cesm_s3_access
  to   = module.iam.aws_iam_policy.cesm_s3_access
}
moved {
  from = aws_iam_policy.fsx_management
  to   = module.iam.aws_iam_policy.fsx_management
}
moved {
  from = aws_iam_policy.head_node_additional
  to   = module.iam.aws_iam_policy.head_node_additional
}
moved {
  from = aws_iam_role.analysis_workstation
  to   = module.iam.aws_iam_role.analysis_workstation
}
moved {
  from = aws_iam_role_policy_attachment.analysis_workstation_s3
  to   = module.iam.aws_iam_role_policy_attachment.analysis_workstation_s3
}
moved {
  from = aws_iam_role_policy_attachment.analysis_workstation_ssm
  to   = module.iam.aws_iam_role_policy_attachment.analysis_workstation_ssm
}
moved {
  from = aws_iam_role_policy.analysis_workstation_ssm_session
  to   = module.iam.aws_iam_role_policy.analysis_workstation_ssm_session
}
moved {
  from = aws_iam_instance_profile.analysis_workstation
  to   = module.iam.aws_iam_instance_profile.analysis_workstation
}

# EC2 key pair (adding count)
moved {
  from = aws_key_pair.cesm
  to   = aws_key_pair.cesm[0]
}

# Storage → module.storage
moved {
  from = aws_s3_bucket.cesm_data
  to   = module.storage.aws_s3_bucket.cesm_data
}
moved {
  from = aws_s3_bucket_versioning.cesm_data
  to   = module.storage.aws_s3_bucket_versioning.cesm_data
}
moved {
  from = aws_s3_bucket_server_side_encryption_configuration.cesm_data
  to   = module.storage.aws_s3_bucket_server_side_encryption_configuration.cesm_data
}
moved {
  from = aws_s3_bucket_policy.cesm_data_fsx
  to   = module.storage.aws_s3_bucket_policy.cesm_data_fsx
}
moved {
  from = aws_s3_object.fsx_backup_folder
  to   = module.storage.aws_s3_object.fsx_backup_folder
}
moved {
  from = aws_s3_object.cesm_init_script
  to   = module.storage.aws_s3_object.cesm_init_script
}
