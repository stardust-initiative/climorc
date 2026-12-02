mock_provider "google" {
  mock_data "google_compute_default_service_account" {
    defaults = { email = "123456789-compute@developer.gserviceaccount.com" }
  }
  mock_resource "google_service_account" {
    defaults = {
      name  = "projects/test-project/serviceAccounts/test-cluster@test-project.iam.gserviceaccount.com"
      email = "test-cluster@test-project.iam.gserviceaccount.com"
    }
  }
}
variables {
  project_id                       = "test-project"
  service_account_name             = "test-cluster"
  workstation_service_account_name = "test-workstation"
  api_services                     = []
}
run "legacy_defaults" {
  command = plan
  assert {
    condition     = length(google_project_iam_member.cluster_service_account_user) == 1 && length(google_project_iam_member.cluster_secret_accessor) == 1 && length(google_service_account_iam_member.workstation_act_as_controller_sa) == 1
    error_message = "Existing default grants must remain enabled."
  }
}
run "isolated_readiness" {
  command = plan
  variables { isolated_readiness = true }
  assert {
    condition     = length(google_project_iam_member.cluster_service_account_user) == 0 && length(google_project_iam_member.cluster_storage_admin) == 0 && length(google_project_iam_member.cluster_lustre_admin) == 0 && length(google_project_iam_member.cluster_secret_accessor) == 0 && length(google_project_iam_member.cluster_os_login) == 0
    error_message = "Readiness must omit broad optional cluster grants."
  }
  assert {
    condition     = length(google_service_account_iam_member.cluster_service_account_user) == 1 && length(google_service_account_iam_member.workstation_act_as_controller_sa) == 0 && length(data.google_compute_default_service_account.default) == 0
    error_message = "Readiness must use self act-as, never the default Compute identity."
  }
  assert {
    condition     = google_project_iam_member.cluster_compute_admin.role == "roles/compute.instanceAdmin.v1" && google_project_iam_member.cluster_log_writer.role == "roles/logging.logWriter" && google_project_iam_member.cluster_metric_writer.role == "roles/monitoring.metricWriter"
    error_message = "Required autoscaling/logging roles must remain."
  }
}
