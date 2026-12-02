mock_provider "google" {}
variables { project_id = "test-project" }
run "pre_enabled" {
  command = plan
  variables { manage_project_apis = false }
  assert {
    condition     = length(output.api_services) == 0
    error_message = "Pre-enabled mode must manage no project API resources."
  }
}
run "default" {
  command = plan
  assert {
    condition     = length(output.api_services) == 12
    error_message = "Default must preserve all twelve API resources."
  }
}
