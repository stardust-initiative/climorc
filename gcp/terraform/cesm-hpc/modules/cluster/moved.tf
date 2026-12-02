# =============================================================================
# Moved blocks (state migration from flat cluster module to sub-modules)
# =============================================================================
# These blocks tell Terraform that resources previously in the flat cluster
# module are now inside sub-modules. Remove after first successful apply.
# =============================================================================

# APIs → module.apis
moved {
  from = google_project_service.compute
  to   = module.apis.google_project_service.compute
}
moved {
  from = google_project_service.iam
  to   = module.apis.google_project_service.iam
}
moved {
  from = google_project_service.cloudresourcemanager
  to   = module.apis.google_project_service.cloudresourcemanager
}
moved {
  from = google_project_service.serviceusage
  to   = module.apis.google_project_service.serviceusage
}
moved {
  from = google_project_service.storage
  to   = module.apis.google_project_service.storage
}
moved {
  from = google_project_service.file
  to   = module.apis.google_project_service.file
}
moved {
  from = google_project_service.lustre
  to   = module.apis.google_project_service.lustre
}
moved {
  from = google_project_service.secretmanager
  to   = module.apis.google_project_service.secretmanager
}
moved {
  from = google_project_service.iap
  to   = module.apis.google_project_service.iap
}
moved {
  from = google_project_service.servicenetworking
  to   = module.apis.google_project_service.servicenetworking
}
moved {
  from = google_project_service.monitoring
  to   = module.apis.google_project_service.monitoring
}
moved {
  from = google_project_service.logging
  to   = module.apis.google_project_service.logging
}

# VPC → module.networking
moved {
  from = google_compute_network.main
  to   = module.networking.google_compute_network.main
}
moved {
  from = google_compute_subnetwork.controller
  to   = module.networking.google_compute_subnetwork.controller
}
moved {
  from = google_compute_subnetwork.compute
  to   = module.networking.google_compute_subnetwork.compute
}
moved {
  from = google_compute_subnetwork.storage
  to   = module.networking.google_compute_subnetwork.storage
}
moved {
  from = google_compute_router.main
  to   = module.networking.google_compute_router.main
}
moved {
  from = google_compute_router_nat.main
  to   = module.networking.google_compute_router_nat.main
}
moved {
  from = google_compute_global_address.private_services
  to   = module.networking.google_compute_global_address.private_services
}
moved {
  from = google_service_networking_connection.private_services
  to   = module.networking.google_service_networking_connection.private_services
}

# Firewall → module.firewall
moved {
  from = google_compute_firewall.allow_iap_ssh
  to   = module.firewall.google_compute_firewall.allow_iap_ssh
}
moved {
  from = google_compute_firewall.allow_internal
  to   = module.firewall.google_compute_firewall.allow_internal
}
moved {
  from = google_compute_firewall.allow_slurm
  to   = module.firewall.google_compute_firewall.allow_slurm
}
moved {
  from = google_compute_firewall.allow_slurmctld
  to   = module.firewall.google_compute_firewall.allow_slurmctld
}
moved {
  from = google_compute_firewall.allow_mpi
  to   = module.firewall.google_compute_firewall.allow_mpi
}
moved {
  from = google_compute_firewall.allow_lustre
  to   = module.firewall.google_compute_firewall.allow_lustre
}
moved {
  from = google_compute_firewall.allow_nfs
  to   = module.firewall.google_compute_firewall.allow_nfs
}
moved {
  from = google_compute_firewall.allow_health_checks
  to   = module.firewall.google_compute_firewall.allow_health_checks
}
moved {
  from = google_compute_firewall.allow_egress
  to   = module.firewall.google_compute_firewall.allow_egress
}

# Storage → module.storage
moved {
  from = google_storage_bucket.cesm_data
  to   = module.storage.google_storage_bucket.cesm_data
}
moved {
  from = google_storage_bucket_object.input_folder
  to   = module.storage.google_storage_bucket_object.input_folder
}
moved {
  from = google_storage_bucket_object.output_runs_folder
  to   = module.storage.google_storage_bucket_object.output_runs_folder
}
moved {
  from = google_storage_bucket_iam_member.cesm_data_cluster_admin
  to   = module.storage.google_storage_bucket_iam_member.cesm_data_cluster_admin
}
moved {
  from = google_storage_bucket_iam_member.cesm_data_workstation_viewer
  to   = module.storage.google_storage_bucket_iam_member.cesm_data_workstation_viewer
}
# IAM → module.iam
moved {
  from = google_service_account.cluster
  to   = module.iam.google_service_account.cluster
}
moved {
  from = google_project_iam_member.cluster_compute_admin
  to   = module.iam.google_project_iam_member.cluster_compute_admin
}
moved {
  from = google_project_iam_member.cluster_service_account_user
  to   = module.iam.google_project_iam_member.cluster_service_account_user
}
moved {
  from = google_project_iam_member.cluster_storage_admin
  to   = module.iam.google_project_iam_member.cluster_storage_admin
}
moved {
  from = google_project_iam_member.cluster_lustre_admin
  to   = module.iam.google_project_iam_member.cluster_lustre_admin
}
moved {
  from = google_project_iam_member.cluster_secret_accessor
  to   = module.iam.google_project_iam_member.cluster_secret_accessor
}
moved {
  from = google_project_iam_member.cluster_log_writer
  to   = module.iam.google_project_iam_member.cluster_log_writer
}
moved {
  from = google_project_iam_member.cluster_metric_writer
  to   = module.iam.google_project_iam_member.cluster_metric_writer
}
moved {
  from = google_project_iam_member.cluster_os_login
  to   = module.iam.google_project_iam_member.cluster_os_login
}
moved {
  from = google_service_account.analysis_workstation
  to   = module.iam.google_service_account.analysis_workstation
}
moved {
  from = google_project_iam_member.workstation_storage
  to   = module.iam.google_project_iam_member.workstation_storage
}
moved {
  from = google_project_iam_member.workstation_logging
  to   = module.iam.google_project_iam_member.workstation_logging
}
