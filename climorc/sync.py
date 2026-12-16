"""Bucket sync commands for cross-cloud data transfer."""

import subprocess
from pathlib import Path

import typer
import yaml

from climorc import config
from climorc.config import settings
from climorc.gcp.auth import check_gcp_authentication
from climorc.utils.console import console

app = typer.Typer(help="Cross-cloud bucket sync commands")
job_app = typer.Typer(help="Add or remove sync jobs in bucket-sync.yaml (apply with `climorc tf apply bucket-sync`)")
app.add_typer(job_app, name="job")


def _has_active_operation(job_name: str, project: str) -> bool:
    """Check if the transfer job has an in-progress or queued operation."""
    result = subprocess.run(
        [
            "gcloud",
            "transfer",
            "operations",
            "list",
            f"--job-names={job_name}",
            "--operation-statuses=in_progress,queued",
            f"--project={project}",
            "--format=value(name)",
            "--limit=1",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    return bool(result.stdout.strip())


def _short_name(job_name: str) -> str:
    """The job id without its ``transferJobs/`` prefix, for comparing names."""
    return job_name.rsplit("/", 1)[-1]


def _live_job_names(project: str) -> list[str] | None:
    """Transfer jobs that actually exist, or ``None`` if the listing itself failed.

    The distinction matters for diagnosing a failed run: if listing works, the
    caller's credentials and project are fine and a missing job is just missing;
    if listing fails too, the problem really is auth/permissions/project.
    """
    result = subprocess.run(
        [
            "gcloud",
            "transfer",
            "jobs",
            "list",
            f"--project={project}",
            "--format=value(name)",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        return None
    return [line.strip() for line in result.stdout.splitlines() if line.strip()]


def _explain_failure(job_name: str, project: str) -> None:
    """Say what actually went wrong when a transfer job command fails.

    A missing job is not always reported as one. gcloud usually returns a clean
    "TransferJob not found", but issue #205 hit a permission-flavoured 403
    (``USER_PROJECT_DENIED``, "grant roles/serviceusage.serviceUsageConsumer")
    for the same situation, and that text sends people to IAM when the job was
    simply absent or recreated under a different name. Either way the useful answer
    is the same, so check whether the job exists and say so plainly.
    """
    live = _live_job_names(project)

    if live is None:
        console.print(
            f"[yellow]Listing transfer jobs in project '{project}' also failed, so this is "
            "most likely credentials, the project, or the Storage Transfer API — not this "
            "job.[/yellow]"
        )
        console.print(f"[dim]Check with: gcloud transfer jobs list --project={project}[/dim]")
        return

    if _short_name(job_name) in {_short_name(n) for n in live}:
        # The job is there, so the failure is about this run, not the reference.
        return

    console.print(f"[yellow]Transfer job '{job_name}' does not exist in project '{project}'.[/yellow]")
    console.print(
        "[yellow]If the error above blamed IAM or serviceusage, it is a red herring: "
        "listing this project's jobs just worked, so credentials and project are fine.[/yellow]"
    )
    if live:
        console.print("\n[bold]Jobs that do exist:[/bold]")
        for name in live:
            console.print(f"  {name}")
    else:
        console.print("\n[dim]No transfer jobs exist in this project at all.[/dim]")
    console.print(
        "\n[dim]The names come from bucket-sync.yaml (alias) and CLIMORC_PREFIX, and are "
        "created by the bucket-sync Terraform. If they disagree with the list above, apply it:\n"
        f"    {_apply_command()}\n"
        "or correct the alias/prefix so the reference matches.[/dim]"
    )


def _apply_command() -> str:
    """The command that creates the transfer jobs.

    ``climorc tf`` renders the root into the workspace with the registry path filled in
    (``climorc.auto.tfvars``), so this is the same wherever climorc and the registry live.
    """
    return "climorc tf apply bucket-sync"


def _trigger_sync(job_name: str, project: str) -> None:
    """Trigger a new sync run."""
    subprocess.run(
        ["gcloud", "transfer", "jobs", "run", job_name, f"--project={project}"],
        check=True,
    )


def _monitor_sync(job_name: str, project: str) -> None:
    """Monitor the latest operation for a transfer job."""
    subprocess.run(
        ["gcloud", "transfer", "jobs", "monitor", job_name, f"--project={project}"],
        check=True,
    )


@app.command("list")
def list_jobs(
    check: bool = typer.Option(False, "--check", help="Also check each job exists in GCP (requires credentials)"),
) -> None:
    """List all configured sync jobs.

    Offline by default — it reads the registry, not GCP. `--check` additionally
    verifies each configured job exists, which is how you catch the registry
    drifting from the live jobs before a run fails with a misleading error.
    """
    sync_jobs = settings.sync.sync_jobs
    project = settings.sync.gcp_project

    live: set[str] | None = None
    if check:
        check_gcp_authentication()
        names = _live_job_names(project) if project else None
        if names is None:
            where = project or "<unset>"
            console.print(
                f"[yellow]Could not list transfer jobs in project '{where}' — "
                "showing the configured jobs without checking them.[/yellow]\n"
            )
        else:
            live = {_short_name(n) for n in names}

    console.print("[bold]Configured sync jobs:[/bold]\n")
    missing = 0
    for alias, job in sync_jobs.items():
        console.print(f"  [cyan]{alias}[/cyan]")
        console.print(f"    {job['description']}")
        if live is None:
            console.print(f"    Job: {job['job_name']}")
        elif _short_name(job["job_name"]) in live:
            console.print(f"    Job: {job['job_name']} [green]✓ exists[/green]")
        else:
            missing += 1
            console.print(f"    Job: {job['job_name']} [red]✗ not in GCP[/red]")
        console.print()

    if missing:
        console.print(
            f"[yellow]{missing} configured job(s) do not exist in project '{project}'. "
            "Running them fails with a permission-flavoured error that does not mention "
            "this.[/yellow]"
        )
        console.print(f"[dim]Create them with: {_apply_command()}[/dim]")


@app.command("run")
def run_job(
    name: str = typer.Argument(..., help="Sync job name (use 'list' to see available jobs)"),
    monitor: bool = typer.Option(
        False, "--monitor", "-m", help="Monitor sync progress (starts a new sync if none is active)"
    ),
) -> None:
    """Trigger (and optionally monitor) a named sync job."""
    # Resolve the job before demanding credentials: a typo in the job name is a
    # local mistake, and answering it with "authenticate first" sends the reader
    # to fix the wrong thing.
    try:
        job = settings.sync.get_sync_job(name)
    except ValueError as e:
        console.print(f"[red]Error: {e}[/red]")
        raise typer.Exit(1)

    check_gcp_authentication()

    job_name = job["job_name"]
    project = settings.sync.gcp_project
    if not project:
        console.print("[red]Error: no GCP project configured for bucket-sync.[/red]")
        console.print("[yellow]Set `project:` in bucket-sync.yaml, or CLIMORC_SYNC_GCP_PROJECT in .env.[/yellow]")
        raise typer.Exit(1)

    try:
        if monitor:
            if _has_active_operation(job_name, project):
                console.print("[blue]Active sync found, monitoring...[/blue]")
            else:
                console.print(f"[blue]No active sync found. Triggering sync '{name}' (job: {job_name})...[/blue]")
                _trigger_sync(job_name, project)
                console.print("[green]Sync triggered.[/green]")
            _monitor_sync(job_name, project)
        else:
            console.print(f"[blue]Triggering sync '{name}' (job: {job_name})...[/blue]")
            _trigger_sync(job_name, project)
            console.print("[green]Sync triggered successfully.[/green]")
            console.print(f"[dim]Monitor progress: climorc bucket-sync run {name} -m[/dim]")
    except subprocess.CalledProcessError:
        console.print("[red]Error: Sync operation failed.[/red]")
        _explain_failure(job_name, project)
        raise typer.Exit(1)
    except FileNotFoundError:
        console.print("[red]Error: gcloud CLI not found. Please install Google Cloud SDK first.[/red]")
        raise typer.Exit(1)


# --- editing bucket-sync.yaml ------------------------------------------------ #
#
# Sync is explicit: a cluster's bucket is synced only once a job names it. These
# commands write that down so nobody has to learn the file's keys. They rewrite the
# YAML, so hand-written comments in it are not kept.


def _read(path: Path) -> dict:
    return (yaml.safe_load(path.read_text()) or {}) if path.is_file() else {}


def _write(path: Path, doc: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(doc, sort_keys=False, width=10_000))
    console.print(f"[green]Wrote {path}[/green]")
    console.print(f"[dim]Create or update the transfer jobs with: {_apply_command()}[/dim]")


@app.command("init")
def init_registry(
    sink: str = typer.Option(
        ..., "--sink", help="Bucket every job drains into unless it names its own (may use {prefix})"
    ),
    project: str = typer.Option(
        "", "--project", help="GCP project that runs the transfer jobs (default: clusters.yaml's)"
    ),
    interval_hours: int = typer.Option(3, "--interval-hours", help="How often every job runs"),
    start_hour: int = typer.Option(2, "--start-hour", min=0, max=23, help="UTC hour the schedule starts from"),
) -> None:
    """Create bucket-sync.yaml, or change its sink, project and schedule (jobs are kept)."""
    path = config.bucket_sync_write_path()
    doc = _read(path)
    project = project or doc.get("project") or settings.gcp.project
    if not project:
        raise typer.BadParameter("no GCP project: pass --project, or set `gcp.project` in clusters.yaml")
    doc = {
        "dest_bucket": sink,
        "project": project,
        "interval_hours": interval_hours,
        "start_hour": start_hour,
        "jobs": doc.get("jobs") or {},
    }
    _write(path, doc)


def _cluster_source(cluster: str) -> tuple[str, str, str]:
    """(job name, cloud, source bucket) for a cluster in clusters.yaml."""
    for cloud, section in (("aws", settings.aws), ("gcp", settings.gcp)):
        configs = section.cluster_configs
        match = configs.get(cluster) or next((c for c in configs.values() if c.get("cluster_name") == cluster), None)
        if match:
            name = match["cluster_name"].removeprefix("cesm-")
            if not name.endswith(("-dev", "-prod")):
                name += "-prod"
            bucket = match["s3_bucket"] if cloud == "aws" else match["gcs_bucket"]
            return f"{cloud}-{name}", "aws" if cloud == "aws" else "gcs", bucket
    raise typer.BadParameter(f"no cluster '{cluster}' in clusters.yaml (`climorc clusters list`)")


@job_app.command("add")
def add_job(
    cluster: str = typer.Argument(None, help="Cluster whose data bucket to sync (alias or cluster name)"),
    name: str = typer.Option("", "--name", help="Job name (default: <cloud>-<cluster>, e.g. gcp-usw2a-prod)"),
    source_bucket: str = typer.Option("", "--source-bucket", help="Sync this bucket instead of a cluster's"),
    cloud: str = typer.Option("", "--cloud", help="aws or gcs; needed with --source-bucket"),
    dest_bucket: str = typer.Option("", "--dest-bucket", help="Drain into this bucket instead of the sink"),
    dest_prefix: str = typer.Option(
        "", "--dest-prefix", help="Path under the destination (default: output/runs-<job>/)"
    ),
    minute: int | None = typer.Option(None, "--minute", min=0, max=59, help="Start minute (default: staggered)"),
) -> None:
    """Sync a cluster's data bucket (or any bucket) into the sink.

    \b
    Examples:
      climorc bucket-sync job add usw2a
      climorc bucket-sync job add usw2a --dest-bucket "{prefix}-team-b"
      climorc bucket-sync job add --source-bucket old-data --cloud aws --name aws-archive
    """
    if bool(cluster) == bool(source_bucket):
        raise typer.BadParameter("name a cluster, or pass --source-bucket (not both)")
    if cluster:
        derived, job_cloud, bucket = _cluster_source(cluster)
        name = name or derived
    else:
        if cloud not in ("aws", "gcs"):
            raise typer.BadParameter("--source-bucket needs --cloud aws or --cloud gcs")
        if not name:
            raise typer.BadParameter("--source-bucket needs --name")
        job_cloud, bucket = cloud, source_bucket

    path = config.bucket_sync_write_path()
    doc = _read(path)
    if not doc.get("dest_bucket") and not dest_bucket:
        raise typer.BadParameter(
            "bucket-sync.yaml has no sink yet: run `climorc bucket-sync init --sink <bucket>` first"
        )
    jobs = doc.setdefault("jobs", {}) or {}
    doc["jobs"] = jobs
    if name in jobs:
        raise typer.BadParameter(f"job '{name}' already exists; remove it first or pass --name")
    job = {"cloud": job_cloud, "source_bucket": bucket, "dest_prefix": dest_prefix or f"output/runs-{name}/"}
    if dest_bucket:
        job["dest_bucket"] = dest_bucket
    if minute is not None:
        job["minute"] = minute
    jobs[name] = job
    _write(path, doc)


@job_app.command("remove")
def remove_job(name: str = typer.Argument(..., help="Job name (`climorc bucket-sync list`)")) -> None:
    """Stop syncing a job. The next `climorc tf apply bucket-sync` deletes its transfer job."""
    path = config.bucket_sync_write_path()
    doc = _read(path)
    if name not in (doc.get("jobs") or {}):
        raise typer.BadParameter(f"no job '{name}' in {path}")
    del doc["jobs"][name]
    _write(path, doc)
