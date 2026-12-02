"""Which compute a zone can actually give you, and what to write down for it.

Answers the question that used to be answered by a hand-written comment in a blueprint:
does this zone offer h3? A comment like that cannot be trusted without an API call,
so climorc makes the call.

Resolution happens **once**, here, and the answer is written into ``clusters.yaml``.
Rendering never queries: a blueprint that changed shape because a cloud added a machine
family would produce surprise ``terraform plan`` diffs on an unrelated run and break the
render-matches-repo guarantee. This is the lockfile pattern (#224).
"""

import typer

from climorc import discovery, machines
from climorc.gcp.auth import check_gcp_authentication, get_gcp_project_id
from climorc.gcp.invoke_gcp_cli import gcp_list_machine_types
from climorc.utils.console import console

app = typer.Typer(help="Inspect the HPC compute a zone offers")


@app.command("list")
def gcp_partitions_list(
    zone: str = typer.Option(..., "--zone", "-z", help="GCP zone, e.g. europe-west4-b"),
    yaml_out: bool = typer.Option(False, "--yaml", help="Print a clusters.yaml partitions block"),
) -> None:
    """Show which partitions climorc can build in a zone, and which it cannot.

    \b
      climorc gcp partitions list -z europe-west4-b
      climorc gcp partitions list -z us-central1-b --yaml
    """
    check_gcp_authentication()
    project_id = get_gcp_project_id()
    offered = gcp_list_machine_types(zone, project_id)

    available, missing = [], []
    for name, fam in machines.GCP_FAMILIES.items():
        (available if fam["machine_type"] in offered else missing).append((name, fam))

    if yaml_out:
        if not available:
            console.print(f"[red]No known HPC machine family is offered in {zone}.[/red]")
            raise typer.Exit(1)
        # What a zone offers is not necessarily a set a template can wire. Emitting the
        # raw offered list produced a block the registry then rejected (#247), so narrow
        # it here and say what was dropped.
        buildable, dropped = discovery.gcp_buildable_partitions([n for n, _ in available])
        if not buildable:
            console.print(
                f"[red]No partition set climorc can build is offered in {zone}[/red] "
                f"(offered: {', '.join(n for n, _ in available)}). Every template needs h4d."
            )
            raise typer.Exit(1)
        console.print("partitions:")
        for i, name in enumerate(buildable):
            console.print(f"  {name}: {{default: true}}" if i == 0 else f"  {name}: {{}}")
        if dropped:
            console.print(
                f"# {', '.join(dropped)} offered here but dropped: no blueprint template covers "
                f"{'+'.join(sorted(set(buildable) | set(dropped)))} (#224)."
            )
        return

    console.print(f"\n[bold]HPC compute offered in {zone}[/bold]")
    for name, fam in available:
        rdma = " RDMA" if fam["rdma"] else ""
        console.print(
            f"  [green]{name:<5}[/green] {fam['machine_type']:<20} {fam['cores']:>3} cores  {fam['vendor']}{rdma}"
        )
    for name, fam in missing:
        console.print(f"  [dim]{name:<5} {fam['machine_type']:<20} not offered in this zone[/dim]")

    if not available:
        console.print(f"\n[red]No known HPC machine family is offered in {zone}.[/red]")
        raise typer.Exit(1)
    console.print("\n[dim]Availability is not capacity: a type offered here can still be[/dim]")
    console.print("[dim]stock-constrained at deploy time. Re-run --yaml to write a config block.[/dim]")
