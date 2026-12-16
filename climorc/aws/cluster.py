"""AWS cluster lifecycle: configure, deploy, destroy.

Admin operations. Prod vs dev is just the alias (``<alias>`` vs ``<alias>-dev``). Infra is Terraform (ParallelCluster
+ FSx); config is Ansible over SSM.

Notes vs GCP:
- No ``create`` (that is a gcluster/blueprint concept, GCP-only).
- **Prod deploy does not auto-approve** — Terraform prompts so the plan is
  reviewed. Dev auto-approves and reattaches its persistent data bucket first.
- **Prod has no destroy path by design** (shared cluster; the data bucket is
  prevent_destroy-protected). Recreate in a maintenance window via ``deploy``.
"""

import typer

from climorc.aws.auth import check_aws_authentication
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
from climorc.utils.console import console
from climorc.utils.galaxy import ensure_collections
from climorc.utils.paths import tool_root
from climorc.utils.run import cesm_mods_env, climorc_env, run

app = typer.Typer(help="AWS cluster lifecycle (deploy, destroy, configure)")

#: Preserves/restores the dev data bucket across a destroy/apply cycle.
_DEV_STORAGE_SCRIPT = "aws/terraform/cesm-hpc/dev_persistent_storage.sh"


def _resolve(alias: str | None) -> tuple[str, dict]:
    """Resolve an alias (or the default cluster) to (alias, config)."""
    resolved = alias or settings.aws.default_cluster
    return resolved, settings.aws.get_cluster_config(resolved)


def _dev_storage_script() -> str:
    return str(tool_root() / _DEV_STORAGE_SCRIPT)


def _run_configure(cfg: dict) -> None:
    """Ansible config layer against a deployed head node (over SSM)."""
    inv = ansible_inventory(cfg)
    console.print(f"[blue]Configuring '{cfg['cluster_name']}' via Ansible...[/blue]")
    # cesm-common reads the apply-cesm-mods defaults from the env -- THIS cluster's.
    ensure_collections()
    run(ansible_playbook_cmd(inv, hosts="head_node"), cwd=ansible_dir("aws"), env=climorc_env(cesm_mods_env(cfg)))


@app.command("configure")
def aws_cluster_configure(
    alias: str | None = typer.Argument(None, help="Cluster alias (default: the default cluster)"),
) -> None:
    """Run the Ansible config layer against a deployed head node (idempotent)."""
    check_aws_authentication(settings.aws.default_profile)
    _, cfg = _resolve(alias)
    try:
        _run_configure(cfg)
    except ClimorcError as e:
        console.print(f"[red]Configure failed: {e}[/red]")
        raise typer.Exit(1)


@app.command("deploy")
def aws_cluster_deploy(
    alias: str | None = typer.Argument(None, help="Cluster alias (default: the default cluster)"),
) -> None:
    """Deploy/recreate a cluster (Terraform), then run Ansible.

    Prod reviews the Terraform plan interactively; dev reattaches its data bucket
    and auto-approves.
    """
    check_aws_authentication(settings.aws.default_profile)
    resolved, cfg = _resolve(alias)
    dep = deployment_dir(cfg)
    console.print(f"[blue]Deploying AWS cluster '{cfg['cluster_name']}' ({resolved})...[/blue]")
    try:
        run(terraform_init_cmd(dep))
        if is_prod(resolved):
            # No -auto-approve on prod: review the plan before applying.
            run(["terraform", f"-chdir={dep}", "apply", "-input=false"])
        else:
            run([_dev_storage_script(), "reattach", str(dep)], cwd=tool_root())
            run(["terraform", f"-chdir={dep}", "apply", "-auto-approve", "-input=false"])
        _run_configure(cfg)
    except ClimorcError as e:
        console.print(f"[red]Deploy failed: {e}[/red]")
        raise typer.Exit(1)
    console.print(f"[green]Cluster '{cfg['cluster_name']}' deployed.[/green]")


@app.command("destroy")
def aws_cluster_destroy(
    alias: str | None = typer.Argument(None, help="Dev cluster alias (prod has no destroy path)"),
) -> None:
    """Destroy a dev cluster (detach its data bucket first). Prod is not destroyable."""
    check_aws_authentication(settings.aws.default_profile)
    resolved, cfg = _resolve(alias)
    if is_prod(resolved):
        console.print(
            f"[red]'{resolved}' is a PROD cluster — AWS prod has no destroy path by design[/red]\n"
            "(shared cluster; the data bucket is prevent_destroy-protected). To recreate,\n"
            "run `climorc aws cluster deploy` in a maintenance window."
        )
        raise typer.Exit(1)
    dep = deployment_dir(cfg)
    console.print(f"[blue]Destroying dev cluster '{cfg['cluster_name']}' (data bucket preserved)...[/blue]")
    try:
        run(terraform_init_cmd(dep))
        run([_dev_storage_script(), "detach", str(dep)], cwd=tool_root())
        run(["terraform", f"-chdir={dep}", "destroy", "-auto-approve", "-input=false"])
    except ClimorcError as e:
        console.print(f"[red]Destroy failed: {e}[/red]")
        raise typer.Exit(1)
    console.print(f"[green]Cluster '{cfg['cluster_name']}' destroyed.[/green]")
