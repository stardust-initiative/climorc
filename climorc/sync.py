"""Bucket sync commands for cross-cloud data transfer."""

import subprocess

import typer

from climorc.config import bucket_sync_file, settings
from climorc.gcp.auth import check_gcp_authentication
from climorc.utils.console import console
from climorc.utils.paths import tool_root

app = typer.Typer(help="Cross-cloud bucket sync commands")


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
    """The terraform invocation that creates the transfer jobs.

    The root ships with climorc while the registry belongs to the user, so the two are
    only in the same directory in a single-checkout install; the file is passed
    explicitly for every other case.
    """
    root = tool_root() / "bucket-sync"
    registry_file = bucket_sync_file()
    if registry_file and registry_file.parent != tool_root():
        return f"terraform -chdir={root} apply -var bucket_sync_file={registry_file}"
    return f"terraform -chdir={root} apply"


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
