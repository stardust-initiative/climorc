"""Climorc-specific GCP CLI subprocess invocations."""

import subprocess

from climorc.config import settings
from climorc.exceptions import ClimorcError


def gcp_create_workstation_instance(
    machine_name: str,
    zone: str,
    machine_type: str,
    service_account: str,
    startup_script_path: str,
    project_id: str,
) -> None:
    """Create a workstation GCP instance."""
    try:
        subprocess.run(
            [
                "gcloud",
                "compute",
                "instances",
                "create",
                machine_name,
                f"--zone={zone}",
                f"--machine-type={machine_type}",
                "--image-family=ubuntu-2204-lts",
                "--image-project=ubuntu-os-cloud",
                f"--boot-disk-size={settings.gcp.ws_boot_disk_size}",
                "--boot-disk-type=pd-balanced",
                "--scopes=https://www.googleapis.com/auth/cloud-platform",
                "--tags=workstation,allow-ssh",
                "--labels=domain=workstation",
                f"--service-account={service_account}",
                "--no-address",
                f"--metadata-from-file=startup-script={startup_script_path}",
                f"--project={project_id}",
            ],
            check=True,
            capture_output=True,
            text=True,
        )
    except subprocess.CalledProcessError as e:
        raise ClimorcError(f"Failed to create workstation '{machine_name}': {e}") from e


def gcp_list_workstation_instances(project_id: str) -> str:
    """List workstation instances. Returns formatted output string."""
    try:
        result = subprocess.run(
            [
                "gcloud",
                "compute",
                "instances",
                "list",
                f"--project={project_id}",
                "--filter=labels.domain=workstation",
                "--format=table(name,zone.basename(),status,machineType.basename(),creationTimestamp.date())",
            ],
            capture_output=True,
            text=True,
            check=True,
        )
        return result.stdout
    except subprocess.CalledProcessError as e:
        raise ClimorcError(f"Failed to list workstation instances: {e}") from e


def gcp_list_machine_types(zone: str, project_id: str) -> set[str]:
    """Machine types actually offered in a zone.

    This is deliberately a live query rather than a checked-in table. Which zone offers
    which type is large, changes constantly, and cannot express a stockout at all -- a
    committed copy is a cache pretending to be truth and fails silently when stale (#224).
    """
    try:
        result = subprocess.run(
            [
                "gcloud",
                "compute",
                "machine-types",
                "list",
                f"--project={project_id}",
                f"--filter=zone:{zone}",
                "--format=value(name)",
            ],
            capture_output=True,
            text=True,
            check=True,
        )
    except subprocess.CalledProcessError as e:
        raise ClimorcError(f"Failed to list machine types in {zone}: {e.stderr or e}") from e
    return {line.strip() for line in result.stdout.splitlines() if line.strip()}


def gcp_start_instance(machine_name: str, zone: str, project_id: str) -> None:
    """Start a stopped GCP instance."""
    try:
        subprocess.run(
            [
                "gcloud",
                "compute",
                "instances",
                "start",
                machine_name,
                f"--zone={zone}",
                f"--project={project_id}",
            ],
            check=True,
        )
    except subprocess.CalledProcessError as e:
        raise ClimorcError(f"Failed to start instance '{machine_name}': {e}") from e


def gcp_stop_instance(machine_name: str, zone: str, project_id: str) -> None:
    """Stop a GCP instance."""
    try:
        subprocess.run(
            [
                "gcloud",
                "compute",
                "instances",
                "stop",
                machine_name,
                f"--zone={zone}",
                f"--project={project_id}",
            ],
            check=True,
        )
    except subprocess.CalledProcessError as e:
        raise ClimorcError(f"Failed to stop instance '{machine_name}': {e}") from e


def gcp_delete_instance(machine_name: str, zone: str, project_id: str) -> None:
    """Delete a GCP instance."""
    try:
        subprocess.run(
            [
                "gcloud",
                "compute",
                "instances",
                "delete",
                machine_name,
                f"--zone={zone}",
                "--quiet",
                f"--project={project_id}",
            ],
            check=True,
        )
    except subprocess.CalledProcessError as e:
        raise ClimorcError(f"Failed to delete instance '{machine_name}': {e}") from e


def gcp_get_instance_status(machine_name: str, zone: str, project_id: str) -> str:
    """Get the status of a GCP instance (e.g. RUNNING, TERMINATED, STOPPED)."""
    try:
        result = subprocess.run(
            [
                "gcloud",
                "compute",
                "instances",
                "describe",
                machine_name,
                f"--zone={zone}",
                f"--project={project_id}",
                "--format=value(status)",
            ],
            capture_output=True,
            text=True,
            check=True,
        )
        return result.stdout.strip()
    except subprocess.CalledProcessError as e:
        raise ClimorcError(f"Failed to get status for instance '{machine_name}': {e}") from e


def gcp_set_machine_type(machine_name: str, zone: str, machine_type: str, project_id: str) -> None:
    """Change the machine type of a stopped GCP instance."""
    try:
        subprocess.run(
            [
                "gcloud",
                "compute",
                "instances",
                "set-machine-type",
                machine_name,
                f"--zone={zone}",
                f"--machine-type={machine_type}",
                f"--project={project_id}",
            ],
            check=True,
        )
    except subprocess.CalledProcessError as e:
        raise ClimorcError(f"Failed to set machine type for instance '{machine_name}': {e}") from e


def gcp_get_instance_internal_ip(machine_name: str, zone: str, project_id: str) -> str:
    """Get the internal IP address of a GCP instance."""
    try:
        result = subprocess.run(
            [
                "gcloud",
                "compute",
                "instances",
                "describe",
                machine_name,
                f"--zone={zone}",
                f"--project={project_id}",
                "--format=value(networkInterfaces[0].networkIP)",
            ],
            capture_output=True,
            text=True,
            check=True,
        )
        return result.stdout.strip()
    except subprocess.CalledProcessError as e:
        raise ClimorcError(f"Failed to get internal IP for instance '{machine_name}': {e}") from e


def gcp_list_cluster_instances(name: str, project_id: str) -> str:
    """List instances belonging to a cluster deployment. Returns formatted output."""
    result = subprocess.run(
        [
            "gcloud",
            "compute",
            "instances",
            "list",
            f"--filter=labels.ghpc_deployment={name}",
            "--format=table(name,zone,machineType.basename(),status,networkInterfaces[0].networkIP)",
            f"--project={project_id}",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    return result.stdout if result.returncode == 0 else ""


def gcp_find_cluster_controller(name: str, project_id: str) -> tuple[str, str] | None:
    """Find cluster controller instance. Returns (name, zone) or None."""
    result = subprocess.run(
        [
            "gcloud",
            "compute",
            "instances",
            "list",
            f"--filter=labels.ghpc_deployment={name} AND name~controller",
            "--format=value(name,zone)",
            f"--project={project_id}",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0 or not result.stdout.strip():
        return None
    lines = result.stdout.strip().split("\n")
    parts = lines[0].split()
    if len(parts) >= 2:
        return (parts[0], parts[1])
    return None


def gcp_list_lustre_instances(zone: str, project_id: str, deployment: str = "") -> str:
    """List a cluster's Managed Lustre instances. Returns formatted output.

    Scoped by the ``ghpc_deployment`` label gcluster stamps on the filesystem it
    creates, which equals the cluster's ``deployment_name``. Listing by location
    alone showed every cluster in the zone, so a dev cluster reported prod's
    filesystem as its own shared storage. An empty ``deployment`` keeps the
    unscoped listing (callers that genuinely want the whole zone).
    """
    cmd = [
        "gcloud",
        "lustre",
        "instances",
        "list",
        f"--location={zone}",
        f"--project={project_id}",
        "--format=table(name,state,capacityGib,network)",
    ]
    if deployment:
        cmd.append(f"--filter=labels.ghpc_deployment={deployment}")
    result = subprocess.run(cmd, capture_output=True, text=True, check=False)
    return result.stdout if result.returncode == 0 else ""


def gcp_list_images(project_id: str, family: str, limit: int) -> str:
    """List CESM images. Returns formatted output string."""
    try:
        result = subprocess.run(
            [
                "gcloud",
                "compute",
                "images",
                "list",
                f"--project={project_id}",
                f"--filter=family:{family}",
                f"--limit={limit}",
                "--format=table(name,family,status,creationTimestamp.date('%Y-%m-%d'),diskSizeGb)",
                "--sort-by=~creationTimestamp",
            ],
            capture_output=True,
            text=True,
            check=True,
        )
        return result.stdout
    except subprocess.CalledProcessError as e:
        raise ClimorcError(f"Failed to list images for family '{family}': {e}") from e


def gcp_newest_image(project_id: str, family: str) -> str:
    """Name of the newest READY image in ``family``, or ``""``."""
    try:
        result = subprocess.run(
            [
                "gcloud",
                "compute",
                "images",
                "describe-from-family",
                family,
                f"--project={project_id}",
                "--format=value(name,status)",
            ],
            capture_output=True,
            text=True,
            check=True,
        )
    except subprocess.CalledProcessError:
        return ""
    fields = result.stdout.split()
    return fields[0] if len(fields) == 2 and fields[1] == "READY" else ""


def gcp_copy_image_to_family(project_id: str, source: str, name: str, family: str) -> None:
    """Create image ``name`` in ``family`` from image ``source`` (same project)."""
    try:
        subprocess.run(
            [
                "gcloud",
                "compute",
                "images",
                "create",
                name,
                f"--project={project_id}",
                f"--source-image={source}",
                f"--source-image-project={project_id}",
                f"--family={family}",
                f"--description=Promoted from {source} after testing (climorc gcp image promote)",
            ],
            capture_output=True,
            text=True,
            check=True,
        )
    except subprocess.CalledProcessError as e:
        raise ClimorcError(f"Failed to create image '{name}' in family '{family}': {e.stderr or e}") from e


def gcp_list_slurm_base_images() -> tuple[str, str]:
    """List available Slurm HPC base images. Returns ``(output, error)``.

    ``gcloud`` exits 0 for a partial failure here — an account without
    ``compute.images.list`` on the public SchedMD project gets rc=0, an empty
    table, and only a warning on stderr. Checking the return code alone therefore
    turned a permission problem into a blank "could not list" message, so the
    caller gets stderr back and can say what actually went wrong.
    """
    result = subprocess.run(
        [
            "gcloud",
            "compute",
            "images",
            "list",
            "--project=schedmd-slurm-public",
            "--filter=family~slurm.*hpc.*rocky",
            "--limit=5",
            "--format=table(name,family,creationTimestamp.date('%Y-%m-%d'))",
            "--sort-by=~creationTimestamp",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0 or not result.stdout.strip():
        return "", (result.stderr or "").strip()
    return result.stdout, ""


def gcp_list_zones(region: str, project_id: str) -> list[str]:
    """The zones of a region that are up."""
    try:
        result = subprocess.run(
            [
                "gcloud",
                "compute",
                "zones",
                "list",
                f"--project={project_id}",
                f"--filter=region:{region} AND status=UP",
                "--format=value(name)",
            ],
            capture_output=True,
            text=True,
            check=True,
        )
    except subprocess.CalledProcessError as e:
        raise ClimorcError(f"Failed to list zones in {region}: {e.stderr or e}") from e
    return sorted(line.strip() for line in result.stdout.splitlines() if line.strip())
