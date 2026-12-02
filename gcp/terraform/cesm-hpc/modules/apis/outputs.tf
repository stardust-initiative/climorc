output "api_services" {
  description = "List of all enabled API service resources (for depends_on)"
  value = flatten([
    google_project_service.compute,
    google_project_service.iam,
    google_project_service.cloudresourcemanager,
    google_project_service.serviceusage,
    google_project_service.storage,
    google_project_service.file,
    google_project_service.lustre,
    google_project_service.secretmanager,
    google_project_service.iap,
    google_project_service.servicenetworking,
    google_project_service.monitoring,
    google_project_service.logging,
  ])
}
