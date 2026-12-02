output "firewall_rules" {
  description = "List of firewall rule names"
  value = [
    google_compute_firewall.allow_iap_ssh.name,
    google_compute_firewall.allow_internal.name,
    google_compute_firewall.allow_slurm.name,
    google_compute_firewall.allow_slurmctld.name,
    google_compute_firewall.allow_mpi.name,
    google_compute_firewall.allow_lustre.name,
    google_compute_firewall.allow_nfs.name,
    google_compute_firewall.allow_health_checks.name,
    google_compute_firewall.allow_egress.name,
  ]
}
