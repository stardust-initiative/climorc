"""Root Typer app and sub-app wiring."""

from importlib.metadata import PackageNotFoundError, version

import typer
from rich.console import Console

from climorc.aws.auth import login as aws_login_cmd
from climorc.aws.cesm import app as aws_cesm_app
from climorc.aws.cluster import app as aws_cluster_app
from climorc.aws.deploy_key import app as aws_deploy_key_app
from climorc.aws.images import app as aws_image_app
from climorc.aws.ws import app as aws_ws_app
from climorc.clusters import app as clusters_app
from climorc.cost import app as cost_app
from climorc.doctor import doctor as doctor_cmd
from climorc.exceptions import ClimorcError
from climorc.gcp.auth import login as gcp_login_cmd
from climorc.gcp.cesm import app as gcp_cesm_app
from climorc.gcp.cluster import app as gcp_cluster_app
from climorc.gcp.deploy_key import app as gcp_deploy_key_app
from climorc.gcp.images import app as gcp_image_app
from climorc.gcp.partitions import app as gcp_partitions_app
from climorc.gcp.ws import app as gcp_ws_app
from climorc.init import aws_init as aws_init_cmd
from climorc.init import gcp_init as gcp_init_cmd
from climorc.init import init as init_cmd
from climorc.observe import app as observe_app
from climorc.sync import app as sync_app
from climorc.tf import app as tf_app

app = typer.Typer(help="Cloud HPC instance management CLI")


def _version() -> str:
    """Installed climorc version, from package metadata."""
    try:
        return version("climorc")
    except PackageNotFoundError:  # running from a source tree that was never installed
        return "unknown"


def _version_callback(value: bool) -> None:
    if value:
        typer.echo(f"climorc {_version()}")
        raise typer.Exit()


@app.callback()
def main(
    _version_flag: bool = typer.Option(
        False,
        "--version",
        "-V",
        help="Show the climorc version and exit.",
        callback=_version_callback,
        is_eager=True,
    ),
) -> None:
    """Manage CESM workloads on cloud HPC infrastructure."""


# GCP apps
gcp_app = typer.Typer(help="GCP instance management commands")

# Wire GCP hierarchy
gcp_app.add_typer(gcp_cesm_app, name="cesm")
gcp_app.add_typer(gcp_cluster_app, name="cluster")
gcp_app.add_typer(gcp_image_app, name="image")
gcp_app.add_typer(gcp_partitions_app, name="partitions")
gcp_app.add_typer(gcp_deploy_key_app, name="deploy-key")
gcp_app.add_typer(gcp_ws_app, name="ws")

# Add GCP login as a direct command on gcp_app
gcp_app.command()(gcp_login_cmd)
gcp_app.command("init")(gcp_init_cmd)

# AWS apps
aws_app = typer.Typer(help="AWS ParallelCluster management commands")

# Wire AWS hierarchy
aws_app.add_typer(aws_cesm_app, name="cesm")
aws_app.add_typer(aws_cluster_app, name="cluster")
aws_app.add_typer(aws_image_app, name="image")
aws_app.add_typer(aws_deploy_key_app, name="deploy-key")
aws_app.add_typer(aws_ws_app, name="ws")

# Add AWS login as a direct command on aws_app
aws_app.command()(aws_login_cmd)
aws_app.command("init")(aws_init_cmd)

# Root app
app.add_typer(clusters_app, name="clusters")
app.add_typer(gcp_app, name="gcp")
app.add_typer(aws_app, name="aws")
app.add_typer(sync_app, name="bucket-sync")
app.add_typer(cost_app, name="cost")
app.add_typer(observe_app, name="observe")
app.add_typer(tf_app, name="tf")
app.command("init")(init_cmd)
app.command("doctor")(doctor_cmd)


def run() -> None:
    """Console-script entry point.

    Commands that can add useful context still catch :class:`ClimorcError`
    themselves; this is the backstop for the ones that cannot — notably config
    resolution, which fails before any command body runs. Without it an
    unconfigured user gets a Python traceback instead of a sentence telling them
    what to set.
    """
    try:
        app()
    except ClimorcError as e:
        Console(stderr=True).print(f"[red]Error:[/red] {e}")
        raise SystemExit(1)


if __name__ == "__main__":
    run()
