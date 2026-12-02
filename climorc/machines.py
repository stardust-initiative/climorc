"""What climorc knows about a machine family, in one table.

Four things used to hardcode overlapping facts about the same hardware: the registry's
task counts, the machine-type literals in each blueprint template, the CIME machine
definition's ``MAX_TASKS_PER_NODE``, and the compiler flags a partition's CPU can
actually execute. They drifted -- ``c2d`` carried 112 vCPUs where CESM wanted 56 cores
(#223), and the CIME machine file was symlinked at the h4d variant on every deployment
regardless of which partition a job was bound for (#225).

This module is the single source those derive from.

**Capability, not inventory.** What lives here is the small, slow-changing set of facts
about how a family must be *wired* -- whether it needs an RDMA vNIC, whether SMT is on,
which ISA its CPU can run. What deliberately does NOT live here is which zone offers
which type: that is large, changes constantly, and is one API call away
(``gcloud compute machine-types list``). A checked-in copy of inventory is a cache
pretending to be truth, and it fails silently when stale. See issue #224.

Adding a family is a table entry plus whatever wiring its ``rdma`` flag implies -- not a
new blueprint template.
"""

from climorc.exceptions import ClimorcError

#: GCP machine families climorc knows how to build a Slurm partition from.
#:
#: ``cores``  Physical cores, which is one MPI rank each -- NOT vCPUs. h4d and h3 have
#:            SMT disabled so the two coincide; c2d-highcpu-112 is 112 vCPUs over 56
#:            cores, and Slurm reports 56 (#223).
#: ``smt``    Whether the vCPU count is double the core count. This is why ``cores``
#:            cannot be read off the API's ``guestCpus`` alone: GCP exposes vCPUs and
#:            leaves the thread ratio implicit, unlike AWS's ``VCpuInfo.DefaultCores``.
#: ``rdma``   Needs a second vNIC on the Falcon/IRDMA network to get a
#:            /sys/class/infiniband device. Without it MPI silently falls back to TCP
#:            and 2-node runs are slower than 1-node. Also gates the FI_OFI_RXM_*
#:            fabric tuning, which only applies under the verbs;ofi_rxm provider (#216).
#: ``march``  The -march the CESM build must target to be *legal* on this CPU. h3 is
#:            Intel: the znver3 build SIGILLs there, so it needs an AVX2 baseline
#:            instead. Note x86-64-v3 is legal but NOT the AWS-parity build, so results
#:            from an h3 partition are not FP-comparable to h4d/AWS ones (#91, #225).
GCP_FAMILIES: dict[str, dict] = {
    "h4d": {
        "machine_type": "h4d-standard-192",
        "cores": 192,
        "smt": False,
        "rdma": True,
        "disk_type": "hyperdisk-balanced",
        "bandwidth_tier": "gvnic_enabled",
        "vendor": "amd",
        "march": "znver3",
        "mtune": "znver3",
    },
    "h3": {
        "machine_type": "h3-standard-88",
        "cores": 88,
        "smt": False,
        "rdma": False,
        "disk_type": "pd-balanced",
        "bandwidth_tier": "gvnic_enabled",
        "vendor": "intel",
        # Intel: the AMD znver3 build SIGILLs here. x86-64-v3 keeps the AVX2 ISA level
        # (no AVX-512) and is legal on both vendors.
        "march": "x86-64-v3",
        "mtune": "generic",
    },
    "c4d": {
        "machine_type": "c4d-highcpu-384",
        "cores": 192,
        "smt": True,
        "rdma": False,
        "disk_type": "hyperdisk-balanced",
        "bandwidth_tier": "tier_1_enabled",
        "vendor": "amd",
        # Keep the GNU 11-compatible baseline used by the qualified CESM image.
        "march": "znver3",
        "mtune": "znver3",
    },
    "c2d": {
        "machine_type": "c2d-highcpu-112",
        "cores": 56,
        "smt": True,
        "rdma": False,
        "disk_type": "pd-ssd",
        "bandwidth_tier": "tier_1_enabled",
        "vendor": "amd",
        "march": "znver3",
        "mtune": "znver3",
    },
}

#: AWS compute instance types, same shape. AWS exposes physical cores directly
#: (``VCpuInfo.DefaultCores``), and its HPC types ship with SMT disabled, so ``cores``
#: here is the plain core count. hpc7a is Zen 4 and runs the znver3 build, which is the
#: build every other cluster matches for cross-cloud FP reproducibility (#91).
AWS_FAMILIES: dict[str, dict] = {
    "hpc7a.96xlarge": {"cores": 192, "smt": False, "vendor": "amd", "march": "znver3", "mtune": "znver3"},
    "hpc7a.48xlarge": {"cores": 96, "smt": False, "vendor": "amd", "march": "znver3", "mtune": "znver3"},
    "hpc7a.24xlarge": {"cores": 48, "smt": False, "vendor": "amd", "march": "znver3", "mtune": "znver3"},
    "hpc7a.12xlarge": {"cores": 24, "smt": False, "vendor": "amd", "march": "znver3", "mtune": "znver3"},
    "hpc6a.48xlarge": {"cores": 96, "smt": False, "vendor": "amd", "march": "znver3", "mtune": "znver3"},
}


#: The Slurm queues the AWS ParallelCluster template defines, and the instance type each
#: runs. This is the SINGLE SOURCE for "which queues exist on AWS" -- previously the same
#: fact was written down twice and disagreed with itself: `cluster-config.yaml.tftpl`
#: defines three queues, `CostSettings.partition_instance_types` listed three, and the
#: CIME machine file described one (192 cores) for all of them. A job on either 48xl queue
#: was therefore told it had 192 ranks per node on 96-core hardware -- the #223/#225 bug,
#: on AWS (#228).
#:
#: ``production`` runs whatever the registry's ``compute:`` names, so its type is resolved
#: per cluster rather than fixed here; the two fallback queues are hardcoded in the
#: template and fixed here to match. tests/test_machines.py asserts this agrees with the
#: template, so the two cannot drift apart again.
AWS_QUEUES: dict[str, str | None] = {
    "production": None,  # resolved from the cluster's `compute:`
    "hpc7a-48xl": "hpc7a.48xlarge",
    "hpc6a-48xl": "hpc6a.48xlarge",
}


def gcp_family(partition: str) -> dict:
    """Capabilities of a GCP partition's machine family.

    Raises with the known families listed rather than returning a default: a silent
    fallback would place the wrong rank count on a node, which is the #223 failure.
    """
    try:
        return GCP_FAMILIES[partition]
    except KeyError:
        raise ClimorcError(f"unknown GCP machine family '{partition}' (have: {', '.join(GCP_FAMILIES)})") from None


def aws_family(instance_type: str) -> dict:
    """Capabilities of an AWS compute instance type.

    Unlisted types fall back to the hpc7a.96xlarge figures, matching the pre-existing
    ``AWS_TASKS_PER_NODE`` behaviour: an operator naming an untabulated type should give
    an explicit ``tasks_per_node``, and failing the whole render would be worse than
    deriving a documented default.
    """
    return AWS_FAMILIES.get(instance_type, AWS_FAMILIES["hpc7a.96xlarge"])


def cores(partition: str) -> int:
    """Physical cores per node -- what CESM wants for NTASKS."""
    return gcp_family(partition)["cores"]
