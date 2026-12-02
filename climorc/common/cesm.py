"""Shared CESM PE layout recommendations and helpers."""

from climorc.utils.console import console

# CESM PE Layout recommendations based on resolution and compset type
CESM_PE_RECOMMENDATIONS = {
    # Format: (atm_res, ocn_res): {compset_type: (min_nodes, recommended_nodes, max_nodes, notes)}
    ("f45", "g37"): {
        "B": (1, 1, 2, "Low resolution coupled - good for testing"),
        "F": (1, 1, 1, "Atmosphere-only with data ocean"),
        "I": (1, 1, 1, "Land/ice-only"),
    },
    ("f19", "g17"): {
        "B": (2, 4, 8, "Standard resolution coupled - production runs"),
        "F": (1, 2, 4, "Atmosphere-only with data ocean"),
        "I": (1, 1, 2, "Land/ice-only"),
    },
    ("f09", "g17"): {
        "B": (4, 8, 16, "High resolution coupled - computationally expensive"),
        "F": (2, 4, 8, "High-res atmosphere with data ocean"),
        "I": (1, 2, 4, "High-res land/ice-only"),
    },
    ("f09", "g16"): {
        "B": (8, 12, 20, "High resolution coupled with fine ocean"),
        "F": (2, 4, 8, "High-res atmosphere with data ocean"),
    },
}

COMPSET_TYPES = {
    "B": "Fully coupled (all components active)",
    "F": "Atmosphere-only (data ocean/ice)",
    "I": "Land/ice-only (data atmosphere)",
    "G": "Ocean/ice-only (data atmosphere)",
    "C": "Ocean-only (data atmosphere/ice)",
    "S": "Stub components (for testing)",
}


def parse_resolution(resolution: str) -> tuple[str, str]:
    """Parse a CESM resolution string into atmosphere and ocean components.

    Examples:
        f19_g17 -> (f19, g17)
        f09_g17 -> (f09, g17)
        f45_g37 -> (f45, g37)
    """
    parts = resolution.lower().replace("_", " ").split()
    if len(parts) == 2:
        return parts[0], parts[1]
    elif len(parts) == 1:
        for sep in ["_g", "_t"]:
            if sep in resolution.lower():
                idx = resolution.lower().index(sep)
                return resolution[:idx].lower(), resolution[idx + 1 :].lower()
    return resolution.lower(), "g17"


def get_compset_type(compset: str) -> str:
    """Extract the compset type (first letter) from a compset name.

    Examples:
        B1850 -> B
        FHIST -> F
        I2000Clm50Sp -> I
    """
    if not compset:
        return "B"
    return compset[0].upper()


def print_suggest_tasks(
    compset: str,
    resolution: str,
    nodes: int | None,
    tasks_per_node: int,
    show_xmlchange: bool,
    platform_label: str,
    machine_label: str | None = None,
) -> None:
    """Print CESM task configuration suggestions (shared between AWS and GCP)."""
    compset_type = get_compset_type(compset)
    atm_res, ocn_res = parse_resolution(resolution)

    console.print(f"\n[bold]CESM Task Configuration Suggestions ({platform_label})[/bold]")
    console.print(f"  Compset: {compset} (Type: {compset_type} - {COMPSET_TYPES.get(compset_type, 'Unknown')})")
    console.print(f"  Resolution: {resolution} (Atmosphere: {atm_res}, Ocean: {ocn_res})")
    if machine_label:
        console.print(f"  Machine: {machine_label} ({tasks_per_node} cores per node)")
    else:
        console.print(f"  Tasks per node: {tasks_per_node}")

    key = (atm_res, ocn_res)
    if key in CESM_PE_RECOMMENDATIONS and compset_type in CESM_PE_RECOMMENDATIONS[key]:
        min_nodes, rec_nodes, max_nodes, notes = CESM_PE_RECOMMENDATIONS[key][compset_type]
        console.print("\n[bold]Recommendations:[/bold]")
        console.print(f"  Minimum nodes: {min_nodes}")
        console.print(f"  Recommended nodes: {rec_nodes}")
        console.print(f"  Maximum useful nodes: {max_nodes}")
        console.print(f"  Notes: {notes}")

        use_nodes = nodes if nodes else rec_nodes
    else:
        console.print(
            f"\n[yellow]No specific recommendation found for"
            f" {atm_res}_{ocn_res} with compset type {compset_type}[/yellow]"
        )
        console.print("[yellow]Using default estimates based on compset type[/yellow]")
        if compset_type == "B":
            use_nodes = nodes if nodes else 4
        elif compset_type == "F":
            use_nodes = nodes if nodes else 2
        else:
            use_nodes = nodes if nodes else 1

    total_tasks = use_nodes * tasks_per_node

    console.print(f"\n[bold]Configuration for {use_nodes} node(s):[/bold]")
    console.print(f"  Total MPI tasks: {total_tasks}")

    if compset_type == "B":
        ntasks_atm = int(total_tasks * 0.5)
        ntasks_ocn = int(total_tasks * 0.25)
        ntasks_lnd = int(total_tasks * 0.125)
        ntasks_ice = int(total_tasks * 0.125)

        ntasks_atm = max(tasks_per_node, (ntasks_atm // tasks_per_node) * tasks_per_node)
        ntasks_ocn = max(tasks_per_node // 2, ntasks_ocn)
        ntasks_lnd = max(tasks_per_node // 4, ntasks_lnd)
        ntasks_ice = max(tasks_per_node // 4, ntasks_ice)

        rootpe_atm = 0
        rootpe_lnd = 0
        rootpe_ice = ntasks_lnd
        rootpe_ocn = ntasks_atm
        rootpe_cpl = 0
        rootpe_rof = 0
        rootpe_glc = 0
        rootpe_wav = 0

        ntasks_cpl = ntasks_atm
        ntasks_rof = ntasks_lnd
        ntasks_glc = ntasks_lnd
        ntasks_wav = ntasks_ice

        console.print("\n[bold]Component Layout (Coupled):[/bold]")
        console.print(f"  ATM: NTASKS={ntasks_atm}, ROOTPE={rootpe_atm}")
        console.print(f"  LND: NTASKS={ntasks_lnd}, ROOTPE={rootpe_lnd}")
        console.print(f"  ICE: NTASKS={ntasks_ice}, ROOTPE={rootpe_ice}")
        console.print(f"  OCN: NTASKS={ntasks_ocn}, ROOTPE={rootpe_ocn}")
        console.print(f"  CPL: NTASKS={ntasks_cpl}, ROOTPE={rootpe_cpl}")
        console.print(f"  ROF: NTASKS={ntasks_rof}, ROOTPE={rootpe_rof}")
        console.print(f"  GLC: NTASKS={ntasks_glc}, ROOTPE={rootpe_glc}")
        console.print(f"  WAV: NTASKS={ntasks_wav}, ROOTPE={rootpe_wav}")

        if show_xmlchange:
            console.print("\n[bold]xmlchange commands:[/bold]")
            console.print("[dim]# Run these in your case directory[/dim]")
            ntasks_cmd1 = (
                f"./xmlchange NTASKS_ATM={ntasks_atm},NTASKS_LND={ntasks_lnd},"
                f"NTASKS_ICE={ntasks_ice},NTASKS_OCN={ntasks_ocn}"
            )
            ntasks_cmd2 = (
                f"./xmlchange NTASKS_CPL={ntasks_cpl},NTASKS_ROF={ntasks_rof},"
                f"NTASKS_GLC={ntasks_glc},NTASKS_WAV={ntasks_wav}"
            )
            rootpe_cmd1 = (
                f"./xmlchange ROOTPE_ATM={rootpe_atm},ROOTPE_LND={rootpe_lnd},"
                f"ROOTPE_ICE={rootpe_ice},ROOTPE_OCN={rootpe_ocn}"
            )
            rootpe_cmd2 = (
                f"./xmlchange ROOTPE_CPL={rootpe_cpl},ROOTPE_ROF={rootpe_rof},"
                f"ROOTPE_GLC={rootpe_glc},ROOTPE_WAV={rootpe_wav}"
            )
            console.print(ntasks_cmd1)
            console.print(ntasks_cmd2)
            console.print(rootpe_cmd1)
            console.print(rootpe_cmd2)
            console.print(f"./xmlchange MAX_TASKS_PER_NODE={tasks_per_node}")

    elif compset_type in ("F", "I", "G", "C", "S"):
        console.print("\n[bold]Component Layout (Non-Coupled):[/bold]")
        console.print(f"  All components: NTASKS={total_tasks}, ROOTPE=0")

        if show_xmlchange:
            console.print("\n[bold]xmlchange commands:[/bold]")
            console.print("[dim]# Run these in your case directory[/dim]")
            console.print(f"./xmlchange NTASKS={total_tasks},NTHRDS=1,ROOTPE=0")
            console.print(f"./xmlchange MAX_TASKS_PER_NODE={tasks_per_node}")

    # CIME writes the batch script and submits it, picking up the NTASKS above.
    # This used to point at /shared/cesm/scripts/submit_cesm.sh, which exists on
    # no cluster (the only submit_cesm.sh in the repo is an AWS-side helper that
    # is not installed there) — following the printed command just failed.
    console.print("\n[bold]Submit:[/bold]")
    console.print("[dim]# From the case directory, after case.setup + case.build[/dim]")
    console.print("./case.submit")
    console.print(
        f"[dim]# Uses {use_nodes} node(s) from the NTASKS above; "
        "add --batch-args '-p <partition>' to override the partition[/dim]"
    )

    console.print("\n[bold]Alternative (negative NTASKS for proportional allocation):[/bold]")
    console.print("[dim]# CESM will automatically calculate tasks based on available nodes[/dim]")
    if compset_type == "B":
        neg_ocn = max(1, use_nodes // 2)
        neg_lnd = max(1, use_nodes // 4)
        neg_ice = max(1, use_nodes // 4)
        console.print(
            f"./xmlchange NTASKS_ATM=-{use_nodes},NTASKS_OCN=-{neg_ocn},NTASKS_LND=-{neg_lnd},NTASKS_ICE=-{neg_ice}"
        )
    else:
        console.print(f"./xmlchange NTASKS=-{use_nodes}")
