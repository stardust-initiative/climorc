# =============================================================================
# VPC and Networking Configuration
# =============================================================================
# Creates a VPC with:
#   - Controller subnet (can have public IPs)
#   - Compute subnet (private, uses Cloud NAT for egress)
#   - Storage subnet (for Managed Lustre)
#   - Cloud Router and Cloud NAT for private subnet internet access
#
# When create_vpc = false, looks up an existing VPC and subnets by name.
# =============================================================================

# -----------------------------------------------------------------------------
# Data sources for existing VPC (when create_vpc = false)
# -----------------------------------------------------------------------------

data "google_compute_network" "existing" {
  count   = var.create_vpc ? 0 : 1
  name    = var.existing_network_name
  project = var.project_id
}

data "google_compute_subnetwork" "existing_controller" {
  count   = var.create_vpc ? 0 : 1
  name    = "${var.existing_subnet_prefix}-controller-subnet"
  region  = var.region
  project = var.project_id
}

data "google_compute_subnetwork" "existing_compute" {
  count   = var.create_vpc ? 0 : 1
  name    = "${var.existing_subnet_prefix}-compute-subnet"
  region  = var.region
  project = var.project_id
}

data "google_compute_subnetwork" "existing_storage" {
  count   = var.create_vpc ? 0 : 1
  name    = "${var.existing_subnet_prefix}-storage-subnet"
  region  = var.region
  project = var.project_id
}

# -----------------------------------------------------------------------------
# Locals to abstract between created and existing resources
# -----------------------------------------------------------------------------

locals {
  network_name           = var.create_vpc ? google_compute_network.main[0].name : data.google_compute_network.existing[0].name
  network_id             = var.create_vpc ? google_compute_network.main[0].id : data.google_compute_network.existing[0].id
  network_self_link      = var.create_vpc ? google_compute_network.main[0].self_link : data.google_compute_network.existing[0].self_link
  controller_subnet_name = var.create_vpc ? google_compute_subnetwork.controller[0].name : data.google_compute_subnetwork.existing_controller[0].name
  controller_subnet_id   = var.create_vpc ? google_compute_subnetwork.controller[0].id : data.google_compute_subnetwork.existing_controller[0].id
  compute_subnet_name    = var.create_vpc ? google_compute_subnetwork.compute[0].name : data.google_compute_subnetwork.existing_compute[0].name
  compute_subnet_id      = var.create_vpc ? google_compute_subnetwork.compute[0].id : data.google_compute_subnetwork.existing_compute[0].id
  storage_subnet_name    = var.create_vpc ? google_compute_subnetwork.storage[0].name : data.google_compute_subnetwork.existing_storage[0].name
  storage_subnet_id      = var.create_vpc ? google_compute_subnetwork.storage[0].id : data.google_compute_subnetwork.existing_storage[0].id
}

# -----------------------------------------------------------------------------
# VPC Network
# -----------------------------------------------------------------------------

resource "google_compute_network" "main" {
  count = var.create_vpc ? 1 : 0

  name                    = var.network_name
  project                 = var.project_id
  auto_create_subnetworks = false
  routing_mode            = "REGIONAL"

  depends_on = [var.api_services]
}

# -----------------------------------------------------------------------------
# Subnets
# -----------------------------------------------------------------------------

# Controller Subnet (can have public IPs for SSH access)
resource "google_compute_subnetwork" "controller" {
  count = var.create_vpc ? 1 : 0

  name          = "${var.deployment_name}-controller-subnet"
  project       = var.project_id
  region        = var.region
  network       = google_compute_network.main[0].id
  ip_cidr_range = var.controller_subnet_cidr

  private_ip_google_access = true

  log_config {
    aggregation_interval = "INTERVAL_10_MIN"
    flow_sampling        = 0.5
    metadata             = "INCLUDE_ALL_METADATA"
  }
}

# Compute Subnet (private, no external IPs)
resource "google_compute_subnetwork" "compute" {
  count = var.create_vpc ? 1 : 0

  name          = "${var.deployment_name}-compute-subnet"
  project       = var.project_id
  region        = var.region
  network       = google_compute_network.main[0].id
  ip_cidr_range = var.compute_subnet_cidr

  private_ip_google_access = true

  log_config {
    aggregation_interval = "INTERVAL_10_MIN"
    flow_sampling        = 0.5
    metadata             = "INCLUDE_ALL_METADATA"
  }
}

# Storage Subnet (for Managed Lustre)
resource "google_compute_subnetwork" "storage" {
  count = var.create_vpc ? 1 : 0

  name          = "${var.deployment_name}-storage-subnet"
  project       = var.project_id
  region        = var.region
  network       = google_compute_network.main[0].id
  ip_cidr_range = var.storage_subnet_cidr

  private_ip_google_access = true
}

# -----------------------------------------------------------------------------
# Cloud Router (required for Cloud NAT)
# -----------------------------------------------------------------------------

resource "google_compute_router" "main" {
  count = var.create_vpc && var.enable_cloud_nat ? 1 : 0

  name    = "${var.deployment_name}-router"
  project = var.project_id
  region  = var.region
  network = google_compute_network.main[0].id

  bgp {
    asn = 64514
  }
}

# -----------------------------------------------------------------------------
# Cloud NAT (for private subnet internet access)
# -----------------------------------------------------------------------------
# Allows compute nodes without public IPs to:
#   - Access GCS for data sync
#   - Download packages from external repos
#   - Pull container images

resource "google_compute_router_nat" "main" {
  count = var.create_vpc && var.enable_cloud_nat ? 1 : 0

  name                               = "${var.deployment_name}-nat"
  project                            = var.project_id
  region                             = var.region
  router                             = google_compute_router.main[0].name
  nat_ip_allocate_option             = "AUTO_ONLY"
  source_subnetwork_ip_ranges_to_nat = "ALL_SUBNETWORKS_ALL_IP_RANGES"

  log_config {
    enable = true
    filter = "ERRORS_ONLY"
  }
}

# -----------------------------------------------------------------------------
# Private Service Connection (for managed storage services)
# -----------------------------------------------------------------------------

resource "google_compute_global_address" "private_services" {
  count = var.create_vpc ? 1 : 0

  name          = "${var.deployment_name}-private-services"
  project       = var.project_id
  purpose       = "VPC_PEERING"
  address_type  = "INTERNAL"
  prefix_length = 16
  network       = google_compute_network.main[0].id

  depends_on = [var.api_services]
}

resource "google_service_networking_connection" "private_services" {
  count = var.create_vpc ? 1 : 0

  network                 = google_compute_network.main[0].id
  service                 = "servicenetworking.googleapis.com"
  reserved_peering_ranges = [google_compute_global_address.private_services[0].name]

  depends_on = [var.api_services]
}
