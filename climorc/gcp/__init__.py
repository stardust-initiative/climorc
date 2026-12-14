"""GCP constants and defaults."""

from climorc.config import settings

# The default cluster's zone. When the registry cannot supply one, `...` makes every
# `--zone` option that defaults to it required, rather than guessing a zone.
GCP_DEFAULT_ZONE = settings.gcp.default_zone or ...
GCP_DEFAULT_MACHINE_TYPE = settings.gcp.default_machine_type
GCP_DEFAULT_BOOT_DISK_SIZE = settings.gcp.default_boot_disk_size
GCP_DEFAULT_SERVICE_ACCOUNT = settings.gcp.default_service_account
GCP_DEFAULT_SSH_USER = settings.gcp.default_ssh_user

# Per-machine-type constants (not per-cluster)
GCP_H3_TASKS_PER_NODE = settings.gcp.h3_tasks_per_node
GCP_C2D_TASKS_PER_NODE = settings.gcp.c2d_tasks_per_node


def get_cluster_config(alias: str | None = None) -> dict:
    """Get cluster config for an alias (eu, us, etc.)."""
    return settings.gcp.get_cluster_config(alias)
