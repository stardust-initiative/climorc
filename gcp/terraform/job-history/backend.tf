# Partial backend configuration. climorc renders this root as `gcp-job-history`
# with `prefix = "gcp/job-history"`; `climorc tf init/plan/apply` adds the state
# bucket from your settings.
terraform {
  backend "gcs" {}
}
