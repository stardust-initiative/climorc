# =============================================================================
# Cloud NAT for workstations on the default network
# =============================================================================
# Workstations are created on the default VPC without public IPs (--no-address).
# Cloud NAT provides outbound internet access (apt-get, gcsfuse, etc.) while
# keeping instances unreachable from the internet. SSH access is via IAP tunnel.
# =============================================================================

data "google_compute_network" "default" {
  name    = "default"
  project = var.project_id
}

# -----------------------------------------------------------------------------
# Cloud Router + NAT per region
# -----------------------------------------------------------------------------

resource "google_compute_router" "ws" {
  for_each = toset(var.regions)

  name    = "workstation-router-${each.key}"
  project = var.project_id
  region  = each.key
  network = data.google_compute_network.default.id

  bgp {
    asn = 64514
  }
}

resource "google_compute_router_nat" "ws" {
  for_each = toset(var.regions)

  name                               = "workstation-nat-${each.key}"
  project                            = var.project_id
  region                             = each.key
  router                             = google_compute_router.ws[each.key].name
  nat_ip_allocate_option             = "AUTO_ONLY"
  source_subnetwork_ip_ranges_to_nat = "ALL_SUBNETWORKS_ALL_IP_RANGES"

  log_config {
    enable = true
    filter = "ERRORS_ONLY"
  }
}
