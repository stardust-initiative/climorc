# =============================================================================
# Moved blocks (one-time state migration from root to module)
# =============================================================================
# These blocks tell Terraform that resources previously at the root level
# are now inside the cluster module. The cluster module's own moved.tf
# handles the second hop from flat cluster into sub-modules.
# Remove after first successful apply.
# =============================================================================

# Networking → module.cluster (hop 2 resolves to module.cluster.module.networking)
moved {
  from = aws_vpc.main
  to   = module.cluster.aws_vpc.main
}
moved {
  from = aws_internet_gateway.main
  to   = module.cluster.aws_internet_gateway.main
}
moved {
  from = aws_subnet.public
  to   = module.cluster.aws_subnet.public
}
moved {
  from = aws_route_table.public
  to   = module.cluster.aws_route_table.public
}
moved {
  from = aws_route_table_association.public
  to   = module.cluster.aws_route_table_association.public
}
moved {
  from = aws_subnet.private
  to   = module.cluster.aws_subnet.private
}
moved {
  from = aws_eip.nat
  to   = module.cluster.aws_eip.nat
}
moved {
  from = aws_nat_gateway.main
  to   = module.cluster.aws_nat_gateway.main
}
moved {
  from = aws_route_table.private
  to   = module.cluster.aws_route_table.private
}
moved {
  from = aws_route.private_nat
  to   = module.cluster.aws_route.private_nat
}
moved {
  from = aws_route_table_association.private
  to   = module.cluster.aws_route_table_association.private
}
moved {
  from = aws_vpc_endpoint.s3
  to   = module.cluster.aws_vpc_endpoint.s3
}
moved {
  from = aws_vpc_endpoint.dynamodb
  to   = module.cluster.aws_vpc_endpoint.dynamodb
}

# Security Groups → module.cluster (hop 2 resolves to module.cluster.module.security_groups)
moved {
  from = aws_security_group.head_node
  to   = module.cluster.aws_security_group.head_node
}
moved {
  from = aws_security_group_rule.head_node_dcv
  to   = module.cluster.aws_security_group_rule.head_node_dcv
}
moved {
  from = aws_security_group_rule.head_node_from_compute
  to   = module.cluster.aws_security_group_rule.head_node_from_compute
}
moved {
  from = aws_security_group_rule.head_node_egress
  to   = module.cluster.aws_security_group_rule.head_node_egress
}
moved {
  from = aws_security_group.compute_node
  to   = module.cluster.aws_security_group.compute_node
}
moved {
  from = aws_security_group_rule.compute_node_internal_ingress
  to   = module.cluster.aws_security_group_rule.compute_node_internal_ingress
}
moved {
  from = aws_security_group_rule.compute_node_internal_egress
  to   = module.cluster.aws_security_group_rule.compute_node_internal_egress
}
moved {
  from = aws_security_group_rule.compute_node_from_head
  to   = module.cluster.aws_security_group_rule.compute_node_from_head
}
moved {
  from = aws_security_group_rule.compute_node_egress
  to   = module.cluster.aws_security_group_rule.compute_node_egress
}
moved {
  from = aws_security_group.fsx
  to   = module.cluster.aws_security_group.fsx
}
moved {
  from = aws_security_group_rule.fsx_from_head_988
  to   = module.cluster.aws_security_group_rule.fsx_from_head_988
}
moved {
  from = aws_security_group_rule.fsx_from_head_1021_1023
  to   = module.cluster.aws_security_group_rule.fsx_from_head_1021_1023
}
moved {
  from = aws_security_group_rule.fsx_from_compute_988
  to   = module.cluster.aws_security_group_rule.fsx_from_compute_988
}
moved {
  from = aws_security_group_rule.fsx_from_compute_1021_1023
  to   = module.cluster.aws_security_group_rule.fsx_from_compute_1021_1023
}
moved {
  from = aws_security_group_rule.fsx_internal
  to   = module.cluster.aws_security_group_rule.fsx_internal
}
moved {
  from = aws_security_group_rule.fsx_egress
  to   = module.cluster.aws_security_group_rule.fsx_egress
}

# SSM → module.cluster (hop 2 resolves to module.cluster.module.ssm)
moved {
  from = aws_kms_key.ssm_session
  to   = module.cluster.aws_kms_key.ssm_session
}
moved {
  from = aws_kms_alias.ssm_session
  to   = module.cluster.aws_kms_alias.ssm_session
}
moved {
  from = aws_cloudwatch_log_group.ssm_sessions
  to   = module.cluster.aws_cloudwatch_log_group.ssm_sessions
}
moved {
  from = aws_ssm_document.session_manager_prefs
  to   = module.cluster.aws_ssm_document.session_manager_prefs
}

# IAM → module.cluster (hop 2 resolves to module.cluster.module.iam)
moved {
  from = aws_iam_policy.cesm_s3_access
  to   = module.cluster.aws_iam_policy.cesm_s3_access
}
moved {
  from = aws_iam_policy.fsx_management
  to   = module.cluster.aws_iam_policy.fsx_management
}
moved {
  from = aws_iam_policy.head_node_additional
  to   = module.cluster.aws_iam_policy.head_node_additional
}
moved {
  from = aws_iam_role.analysis_workstation
  to   = module.cluster.aws_iam_role.analysis_workstation
}
moved {
  from = aws_iam_role_policy_attachment.analysis_workstation_s3
  to   = module.cluster.aws_iam_role_policy_attachment.analysis_workstation_s3
}
moved {
  from = aws_iam_role_policy_attachment.analysis_workstation_ssm
  to   = module.cluster.aws_iam_role_policy_attachment.analysis_workstation_ssm
}
moved {
  from = aws_iam_role_policy.analysis_workstation_ssm_session
  to   = module.cluster.aws_iam_role_policy.analysis_workstation_ssm_session
}
moved {
  from = aws_iam_instance_profile.analysis_workstation
  to   = module.cluster.aws_iam_instance_profile.analysis_workstation
}

# Storage → module.cluster (hop 2 resolves to module.cluster.module.storage)
moved {
  from = aws_s3_bucket.cesm_data
  to   = module.cluster.aws_s3_bucket.cesm_data
}
moved {
  from = aws_s3_bucket_versioning.cesm_data
  to   = module.cluster.aws_s3_bucket_versioning.cesm_data
}
moved {
  from = aws_s3_bucket_server_side_encryption_configuration.cesm_data
  to   = module.cluster.aws_s3_bucket_server_side_encryption_configuration.cesm_data
}
moved {
  from = aws_s3_bucket_policy.cesm_data_fsx
  to   = module.cluster.aws_s3_bucket_policy.cesm_data_fsx
}
moved {
  from = aws_s3_object.fsx_backup_folder
  to   = module.cluster.aws_s3_object.fsx_backup_folder
}
moved {
  from = aws_s3_object.cesm_init_script
  to   = module.cluster.aws_s3_object.cesm_init_script
}

# Resources staying in cluster module (hop 1 only, no hop 2)
moved {
  from = aws_key_pair.cesm
  to   = module.cluster.aws_key_pair.cesm
}
moved {
  from = aws_guardduty_detector.main
  to   = module.cluster.aws_guardduty_detector.main
}
moved {
  from = module.pcluster
  to   = module.cluster.module.pcluster
}
moved {
  from = local_file.cluster_config
  to   = module.cluster.local_file.cluster_config
}
moved {
  from = null_resource.create_generated_dir
  to   = module.cluster.null_resource.create_generated_dir
}

# FSx resources
moved {
  from = aws_fsx_lustre_file_system.cesm
  to   = module.cluster.aws_fsx_lustre_file_system.cesm
}
moved {
  from = aws_fsx_data_repository_association.cesm_input
  to   = module.cluster.aws_fsx_data_repository_association.cesm_input
}
moved {
  from = aws_fsx_data_repository_association.cesm_output
  to   = module.cluster.aws_fsx_data_repository_association.cesm_output
}

# ParallelCluster UI
moved {
  from = aws_cloudformation_stack.pcluster_ui
  to   = module.cluster.aws_cloudformation_stack.pcluster_ui
}

# GuardDuty alerts
moved {
  from = aws_sns_topic.guardduty_alerts
  to   = module.cluster.aws_sns_topic.guardduty_alerts
}
moved {
  from = aws_sns_topic_policy.guardduty_alerts
  to   = module.cluster.aws_sns_topic_policy.guardduty_alerts
}
moved {
  from = aws_cloudwatch_event_rule.guardduty_findings
  to   = module.cluster.aws_cloudwatch_event_rule.guardduty_findings
}
moved {
  from = aws_cloudwatch_event_target.guardduty_to_sns
  to   = module.cluster.aws_cloudwatch_event_target.guardduty_to_sns
}
moved {
  from = aws_iam_role.chatbot_guardduty
  to   = module.cluster.aws_iam_role.chatbot_guardduty
}
moved {
  from = aws_iam_role_policy.chatbot_guardduty
  to   = module.cluster.aws_iam_role_policy.chatbot_guardduty
}
moved {
  from = aws_chatbot_slack_channel_configuration.guardduty
  to   = module.cluster.aws_chatbot_slack_channel_configuration.guardduty
}
