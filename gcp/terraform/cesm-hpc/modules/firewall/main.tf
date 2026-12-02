# =============================================================================
# Firewall Rules Configuration
# =============================================================================
# Firewall rules for the CESM HPC cluster.
#
# IMPORTANT: All rules use source_ranges (subnet CIDRs) instead of network
# tags because the Slurm Cluster Toolkit truncates deployment_name to ~10
# characters for instance tags (e.g., "cesm-cluster" becomes "cesmcluste"),
# making tag-based rules unreliable.
# =============================================================================

# -----------------------------------------------------------------------------
# IAP SSH Access
# -----------------------------------------------------------------------------
# Allow SSH from IAP (Identity-Aware Proxy) for secure keyless access

resource "google_compute_firewall" "allow_iap_ssh" {
  name        = "${var.deployment_name}-allow-iap-ssh"
  project     = var.project_id
  network     = var.network_name
  description = "Allow SSH access from IAP for secure keyless connections"

  direction = "INGRESS"
  priority  = 1000

  allow {
    protocol = "tcp"
    ports    = ["22"]
  }

  source_ranges = ["35.235.240.0/20"]
}

# -----------------------------------------------------------------------------
# Internal Cluster Communication
# -----------------------------------------------------------------------------
# Allow all traffic between cluster nodes (controller, compute)

resource "google_compute_firewall" "allow_internal" {
  name        = "${var.deployment_name}-allow-internal"
  project     = var.project_id
  network     = var.network_name
  description = "Allow all internal cluster communication"

  direction = "INGRESS"
  priority  = 1000

  allow {
    protocol = "tcp"
    ports    = ["0-65535"]
  }

  allow {
    protocol = "udp"
    ports    = ["0-65535"]
  }

  allow {
    protocol = "icmp"
  }

  source_ranges = [var.vpc_cidr]
}

# -----------------------------------------------------------------------------
# Slurm Scheduler Ports
# -----------------------------------------------------------------------------

resource "google_compute_firewall" "allow_slurm" {
  name        = "${var.deployment_name}-allow-slurm"
  project     = var.project_id
  network     = var.network_name
  description = "Allow Slurm scheduler communication"

  direction = "INGRESS"
  priority  = 1000

  allow {
    protocol = "tcp"
    ports    = ["6817-6819"]
  }

  source_ranges = [var.vpc_cidr]
}

resource "google_compute_firewall" "allow_slurmctld" {
  name        = "${var.deployment_name}-allow-slurmctld"
  project     = var.project_id
  network     = var.network_name
  description = "Allow slurmctld communication from all cluster nodes"

  direction = "INGRESS"
  priority  = 1000

  allow {
    protocol = "tcp"
    ports    = ["6820-6830"]
  }

  source_ranges = [var.vpc_cidr]
}

# -----------------------------------------------------------------------------
# MPI Traffic
# -----------------------------------------------------------------------------

resource "google_compute_firewall" "allow_mpi" {
  name        = "${var.deployment_name}-allow-mpi"
  project     = var.project_id
  network     = var.network_name
  description = "Allow MPI traffic between compute nodes"

  direction = "INGRESS"
  priority  = 900

  allow {
    protocol = "tcp"
    ports    = ["1024-65535"]
  }

  allow {
    protocol = "udp"
    ports    = ["1024-65535"]
  }

  source_ranges = [var.vpc_cidr]
}

# -----------------------------------------------------------------------------
# Lustre Traffic (for Managed Lustre)
# -----------------------------------------------------------------------------

resource "google_compute_firewall" "allow_lustre" {
  name        = "${var.deployment_name}-allow-lustre"
  project     = var.project_id
  network     = var.network_name
  description = "Allow Lustre filesystem traffic for Managed Lustre (DDN EXAScaler)"

  direction = "INGRESS"
  priority  = 1000

  allow {
    protocol = "tcp"
    ports    = ["988", "1021-1023"]
  }

  source_ranges = [var.vpc_cidr]
}

# -----------------------------------------------------------------------------
# NFS Traffic (for Slurm controller NFS exports)
# -----------------------------------------------------------------------------

resource "google_compute_firewall" "allow_nfs" {
  name        = "${var.deployment_name}-allow-nfs"
  project     = var.project_id
  network     = var.network_name
  description = "Allow NFS traffic for Slurm controller NFS exports"

  direction = "INGRESS"
  priority  = 1000

  allow {
    protocol = "tcp"
    ports    = ["111", "2049", "20048"]
  }

  allow {
    protocol = "udp"
    ports    = ["111", "2049", "20048"]
  }

  source_ranges = [var.vpc_cidr]
}

# -----------------------------------------------------------------------------
# Health Checks
# -----------------------------------------------------------------------------

resource "google_compute_firewall" "allow_health_checks" {
  name        = "${var.deployment_name}-allow-health-checks"
  project     = var.project_id
  network     = var.network_name
  description = "Allow Google Cloud health checks"

  direction = "INGRESS"
  priority  = 1000

  allow {
    protocol = "tcp"
  }

  source_ranges = ["35.191.0.0/16", "130.211.0.0/22"]
}

# -----------------------------------------------------------------------------
# Egress Rules
# -----------------------------------------------------------------------------

resource "google_compute_firewall" "allow_egress" {
  name        = "${var.deployment_name}-allow-egress"
  project     = var.project_id
  network     = var.network_name
  description = "Allow all outbound traffic"

  direction = "EGRESS"
  priority  = 1000

  allow {
    protocol = "all"
  }

  destination_ranges = ["0.0.0.0/0"]
}
