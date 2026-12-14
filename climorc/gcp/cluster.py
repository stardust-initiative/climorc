"""GCP cluster lifecycle: configure, create, deploy, destroy.

Admin operations. Prod vs dev is just the alias
(``<alias>`` vs ``<alias>-dev``). Infra is Terraform + gcluster (via the per-deployment
``deploy.sh``); config is Ansible over IAP.
"""

import json

import typer

from climorc.common.lifecycle import (
    ansible_dir,
    ansible_inventory,
    ansible_playbook_cmd,
    deployment_dir,
    is_prod,
    terraform_init_cmd,
)
from climorc.config import settings
from climorc.exceptions import ClimorcError
from climorc.gcp.auth import check_gcp_authentication
from climorc.gcp.oslogin import ensure_os_login_key
from climorc.utils.console import console
from climorc.utils.galaxy import ensure_collections
from climorc.utils.run import cesm_mods_env, climorc_env, gcp_project_env, run

app = typer.Typer(help="GCP cluster lifecycle (deploy, destroy, configure)")

# deploy.sh derives the GCP project from the deployment's terraform.tfvars — the
# same source `terraform apply` reads — so both layers always target one project.
# We deliberately do NOT inject PROJECT_ID from CLIMORC_GCP_PROJECT / gcloud
# config here: an operator whose active project differs from the deployment's
# tfvars would otherwise split base infra and the gcluster cluster across two
# projects (and misdirect destroy's ephemeral-bucket sweep). Only FORCE=true is
# passed. The cluster's own project (cfg["project"], the value its tfvars are
# rendered from) does go to every child as CLOUDSDK_CORE_PROJECT / GOOGLE_CLOUD_PROJECT
# / GOOGLE_CLOUD_QUOTA_PROJECT (gcp_project_env), so nothing falls back to the
# operator's gcloud default. (CLIMORC_GCP_PROJECT still drives `image build`.)


def _resolve(alias: str | None) -> tuple[str, dict]:
    """Resolve an alias (or the default cluster) to (alias, config)."""
    resolved = alias or settings.gcp.default_cluster
    return resolved, settings.gcp.get_cluster_config(resolved)


def _cluster_env(cfg: dict) -> dict[str, str]:
    """The env for a command that acts on this cluster: its own GCP project, not the
    global default, so a cluster that lives in another project is never touched
    through the wrong one."""
    return climorc_env(
        {"FORCE": "true", "TFSTATE_BUCKET": settings.terraform.state_bucket, **gcp_project_env(cfg["project"])}
    )


def _run_configure(cfg: dict) -> None:
    """Ansible config layer against a deployed controller (over IAP)."""
    inv = ansible_inventory(cfg)
    console.print(f"[blue]Configuring '{cfg['cluster_name']}' via Ansible...[/blue]")
    # cesm-common reads the apply-cesm-mods defaults from the env -- THIS cluster's.
    ensure_collections()
    key = ensure_os_login_key(cfg["project"])
    command = ansible_playbook_cmd(inv, hosts="controller") + ["--private-key", str(key)]
    if cfg.get("ansible_vars"):
        command += ["--extra-vars", json.dumps(cfg["ansible_vars"])]
    run(command, cwd=ansible_dir("gcp"), env=climorc_env({**cesm_mods_env(cfg), **gcp_project_env(cfg["project"])}))


@app.command("configure")
def gcp_cluster_configure(
    alias: str | None = typer.Argument(None, help="Cluster alias (default: the default cluster)"),
) -> None:
    """Run the Ansible config layer against a deployed controller (idempotent)."""
    check_gcp_authentication()
    _, cfg = _resolve(alias)
    try:
        _run_configure(cfg)
    except ClimorcError as e:
        console.print(f"[red]Configure failed: {e}[/red]")
        raise typer.Exit(1)


@app.command("base")
def gcp_cluster_base(
    alias: str | None = typer.Argument(None, help="Cluster alias"),
    apply: bool = typer.Option(False, "--apply", help="Apply base infrastructure after reviewing its plan"),
) -> None:
    """Plan base infrastructure, or apply it with Terraform's interactive confirmation.

    Creates neither Lustre nor controller; use before a first image build.
    Requires the state bucket to have been created explicitly by the operator.
    """
    check_gcp_authentication()
    _, cfg = _resolve(alias)
    dep = deployment_dir(cfg)
    tf_env = climorc_env(gcp_project_env(cfg["project"]))
    try:
        run(terraform_init_cmd(dep), env=tf_env)
        command = ["terraform", f"-chdir={dep}", "apply" if apply else "plan"]
        if not apply:
            command.append("-input=false")
        run(command, env=tf_env)
    except ClimorcError as e:
        console.print(f"[red]Base infrastructure failed: {e}[/red]")
        raise typer.Exit(1)


@app.command("create")
def gcp_cluster_create(
    alias: str | None = typer.Argument(None, help="Cluster alias (default: the default cluster)"),
) -> None:
    """Generate the cluster Terraform from the blueprint (gcluster create)."""
    check_gcp_authentication()
    _, cfg = _resolve(alias)
    dep = deployment_dir(cfg)
    env = _cluster_env(cfg)
    try:
        run(["./deploy.sh", "create"], cwd=dep, env=env)
    except ClimorcError as e:
        console.print(f"[red]Create failed: {e}[/red]")
        raise typer.Exit(1)


@app.command("deploy")
def gcp_cluster_deploy(
    alias: str | None = typer.Argument(None, help="Cluster alias (default: the default cluster)"),
) -> None:
    """Full bring-up: Terraform (base infra) → gcluster create+deploy → Ansible."""
    check_gcp_authentication()
    resolved, cfg = _resolve(alias)
    dep = deployment_dir(cfg)
    env = _cluster_env(cfg)
    console.print(f"[blue]Deploying GCP cluster '{cfg['cluster_name']}' ({resolved})...[/blue]")
    try:
        tf_env = climorc_env(gcp_project_env(cfg["project"]))
        run(terraform_init_cmd(dep), env=tf_env)
        run(["terraform", f"-chdir={dep}", "apply", "-auto-approve", "-input=false"], env=tf_env)
        run(["./deploy.sh", "create"], cwd=dep, env=env)
        run(["./deploy.sh", "deploy"], cwd=dep, env=env)
        _run_configure(cfg)
    except ClimorcError as e:
        console.print(f"[red]Deploy failed: {e}[/red]")
        raise typer.Exit(1)
    console.print(f"[green]Cluster '{cfg['cluster_name']}' deployed.[/green]")


@app.command("destroy")
def gcp_cluster_destroy(
    alias: str | None = typer.Argument(None, help="Cluster alias (default: the default cluster)"),
    yes: bool = typer.Option(False, "--yes", "-y", help="Skip the prod confirmation prompt"),
) -> None:
    """Destroy a cluster's resources (gcluster destroy). Prod requires confirmation."""
    check_gcp_authentication()
    resolved, cfg = _resolve(alias)
    dep = deployment_dir(cfg)
    if is_prod(resolved) and not yes:
        console.print(f"[red]'{resolved}' ({cfg['cluster_name']}) is a PROD cluster.[/red]")
        typer.confirm(f"This will DESTROY prod cluster '{cfg['cluster_name']}'. Continue?", abort=True)
    env = _cluster_env(cfg)
    try:
        run(["./deploy.sh", "destroy"], cwd=dep, env=env)
    except ClimorcError as e:
        console.print(f"[red]Destroy failed: {e}[/red]")
        raise typer.Exit(1)
    console.print(f"[green]Cluster '{cfg['cluster_name']}' destroyed.[/green]")
