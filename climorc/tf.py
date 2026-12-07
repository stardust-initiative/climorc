"""``climorc tf``: plan and apply the Terraform roots that are not clusters.

Each root is rendered into the workspace first (see :mod:`climorc.roots`), then
``terraform init`` runs with the same backend configuration a cluster deploy uses.
Anything after the root's name is passed to Terraform, e.g.
``climorc tf plan bucket-sync -target=...``.
"""

import typer
from rich.table import Table

from climorc.common.lifecycle import terraform_init_cmd
from climorc.roots import find_inputs, get_root, inputs_dir, render_root, roots, state_file
from climorc.utils.console import console
from climorc.utils.run import run

app = typer.Typer(help="Terraform roots that are not clusters: bucket-sync, cost export, account setup")

_PASSTHROUGH = {"allow_extra_args": True, "ignore_unknown_options": True}


@app.command("list")
def list_roots() -> None:
    """List the roots, where their inputs are read from and where their state lives."""
    table = Table(show_lines=False)
    for column in ("Root", "What it creates", "Inputs", "State"):
        table.add_column(column)
    for root in roots().values():
        where, files = find_inputs(root)
        if not files:
            inputs = f"[dim]none (put them in {inputs_dir(root) or 'terraform/' + root.name})[/dim]"
        elif where == inputs_dir(root):
            inputs = str(where)
        else:
            inputs = f"[yellow]{where} (older location)[/yellow]"
        backend = root.backend()
        state = f"{backend} bucket" if backend else f"[yellow]local: {state_file(root)}[/yellow]"
        table.add_row(root.name, root.summary, inputs, state)
    console.print(table)


@app.command()
def render(name: str = typer.Argument(..., help="Root name (see `climorc tf list`)")) -> None:
    """Render a root into the workspace and print its directory, for plain `terraform`."""
    # typer.echo, not the rich console: rich wraps a long path, and this output is
    # meant for `cd $(climorc tf render ...)`.
    typer.echo(str(render_root(name)))


def _terraform(name: str, *command: str) -> None:
    get_root(name)  # fail on a bad name before printing anything
    dep = render_root(name)
    run(terraform_init_cmd(dep))
    if command:
        run(["terraform", f"-chdir={dep}", *command])


@app.command()
def init(name: str = typer.Argument(..., help="Root name (see `climorc tf list`)")) -> None:
    """Render a root and run `terraform init` with climorc's backend configuration."""
    _terraform(name)


@app.command(context_settings=_PASSTHROUGH)
def plan(ctx: typer.Context, name: str = typer.Argument(..., help="Root name (see `climorc tf list`)")) -> None:
    """Render a root and run `terraform plan`. Extra arguments go to Terraform."""
    _terraform(name, "plan", *ctx.args)


@app.command(context_settings=_PASSTHROUGH)
def apply(ctx: typer.Context, name: str = typer.Argument(..., help="Root name (see `climorc tf list`)")) -> None:
    """Render a root and run `terraform apply` (Terraform asks before changing anything)."""
    _terraform(name, "apply", *ctx.args)


@app.command(context_settings=_PASSTHROUGH)
def destroy(ctx: typer.Context, name: str = typer.Argument(..., help="Root name (see `climorc tf list`)")) -> None:
    """Render a root and run `terraform destroy` (Terraform asks before destroying)."""
    _terraform(name, "destroy", *ctx.args)
