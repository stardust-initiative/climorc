# =============================================================================
# Moved blocks (adding count to existing resources)
# =============================================================================
# Resources moved from non-indexed to indexed [0] after adding create_vpc flag.
# Remove after first successful apply.
# =============================================================================

moved {
  from = google_compute_network.main
  to   = google_compute_network.main[0]
}
moved {
  from = google_compute_subnetwork.controller
  to   = google_compute_subnetwork.controller[0]
}
moved {
  from = google_compute_subnetwork.compute
  to   = google_compute_subnetwork.compute[0]
}
moved {
  from = google_compute_subnetwork.storage
  to   = google_compute_subnetwork.storage[0]
}
moved {
  from = google_compute_global_address.private_services
  to   = google_compute_global_address.private_services[0]
}
moved {
  from = google_service_networking_connection.private_services
  to   = google_service_networking_connection.private_services[0]
}
