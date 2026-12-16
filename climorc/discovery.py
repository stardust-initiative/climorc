"""Turn a zone into a cluster entry, by asking the cloud what it can give you.

The gap this closes: `climorc gcp partitions list --yaml` tells you what a zone offers,
but you still have to paste the result into `clusters.yaml` and work out the rest of the
entry yourself. For someone standing up their first cluster that is the difference
between "two lines of YAML" and "read the configuration reference first".

Resolution happens ONCE, here, and the answer is written down. Rendering never queries:
a blueprint that changed shape because a cloud added a machine family would produce
surprise `terraform plan` diffs on an unrelated run and break the render
snapshot. This is the lockfile pattern (#224).
"""

from pathlib import Path

from climorc import machines
from climorc.exceptions import ClimorcError
from climorc.registry import GCP_SHAPES
from climorc.utils import yamledit


def gcp_partitions_for_zone(offered: set[str]) -> list[str]:
    """The families climorc can wire that this zone actually offers, default first.

    Ordered by the capability table rather than by what the API returned, so the
    default partition is deterministic: the first family climorc knows about that the
    zone has. h4d before h3 before c2d is a preference (RDMA, then core count), not an
    accident of iteration order.
    """
    return [name for name, fam in machines.GCP_FAMILIES.items() if fam["machine_type"] in offered]


def aws_compute_for_az(offered: set[str]) -> list[str]:
    """One AWS partition per family this AZ offers: its largest known size, largest first.

    The AWS counterpart of ``gcp_partitions_for_zone``: a family is a partition, and the
    biggest node of it is the one CESM wants.
    """
    known = sorted(
        (t for t in machines.AWS_FAMILIES if t in offered),
        key=lambda t: machines.AWS_FAMILIES[t]["cores"],
        reverse=True,
    )
    best: dict[str, str] = {}
    for t in known:
        best.setdefault(t.partition(".")[0], t)
    return list(best.values())


def gcp_buildable_partitions(offered: list[str]) -> tuple[list[str], list[str]]:
    """Narrow what a zone offers to a set some blueprint template can actually wire.

    Offering a family and being able to *build* a partition from it are different
    questions, and only the second one produces a working registry entry. A zone with
    h4d and c2d but no h3 offers two families climorc knows, but ``{h4d, c2d}`` matches
    no template, so writing it down produced an entry that `normalize_gcp` then rejected
    -- from the very command that composed it (#247).

    Returns the largest template-covered subset of what is offered, plus the families
    that had to be dropped so the caller can say so out loud. Widening the templates is
    #224; until then, composing a buildable entry beats composing an accurate-looking one.
    """
    have = set(offered)
    best: list[str] = []
    for _shape, (_blueprint, parts) in GCP_SHAPES.items():
        if set(parts) <= have and len(parts) > len(best):
            best = list(parts)
    dropped = [f for f in offered if f not in best]
    return best, dropped


def gcp_entry(zone: str, partitions: list[str], *, network: str | None = None) -> dict:
    """A ready-to-write `clusters.yaml` entry for a GCP cluster."""
    if not partitions:
        raise ClimorcError(f"no machine family climorc can build is offered in {zone}")
    entry: dict = {"zone": zone}
    if network:
        entry["network"] = network
    entry["partitions"] = {p: ({"default": True} if i == 0 else {}) for i, p in enumerate(partitions)}
    return entry


def aws_entry(az: str, compute: list[str]) -> dict:
    """A ready-to-write `clusters.yaml` entry for an AWS cluster."""
    if not compute:
        raise ClimorcError(f"no compute type climorc knows is offered in {az}")
    return {"zone": az, "partitions": {t: ({"default": True} if i == 0 else {}) for i, t in enumerate(compute)}}


def set_naming(doc, scheme: str) -> None:
    """Set the top-level ``naming:``, next to ``prefix:`` when the file has one."""
    if "naming" in doc:
        doc["naming"] = scheme
        return
    keys = list(doc)
    doc.insert(keys.index("prefix") + 1 if "prefix" in keys else 0, "naming", scheme)


def add_to_registry(path: Path, cloud: str, alias: str, entry: dict, *, naming: str | None = None) -> None:
    """Insert an entry into a registry file, refusing to clobber an existing alias.

    Reads and rewrites rather than appends: a registry is YAML, not a log, and an
    append would produce a duplicate key that the loader silently resolves to the last
    one. Refusing an existing alias is deliberate -- overwriting somebody's cluster
    definition because they reran a discovery command is not a recoverable mistake.
    """
    with yamledit.edit(path) as doc:
        section = yamledit.section(doc, cloud)
        clusters = yamledit.section(section, "clusters")
        if alias in clusters:
            raise ClimorcError(f"cluster '{alias}' already exists in {path}; remove it first or pick another alias")
        clusters[alias] = entry
        if not section.get("default_cluster"):
            section["default_cluster"] = alias
        if naming:
            set_naming(doc, naming)


def apply_pins(path: Path, pins: dict[str, dict[str, dict]]) -> None:
    """Write ``registry.pin_names`` output into the file, then switch it to zonal naming."""
    with yamledit.edit(path) as doc:
        for cloud, by_alias in pins.items():
            clusters = yamledit.section(yamledit.section(doc, cloud), "clusters")
            for alias, keys in by_alias.items():
                for key, value in keys.items():
                    clusters[alias][key] = value
        set_naming(doc, "zonal")


def cloud_of(path: Path, alias: str) -> str:
    """The cloud whose section of the registry has ``alias``."""
    with yamledit.edit(path) as doc:
        found = [c for c in ("gcp", "aws") if alias in ((doc.get(c) or {}).get("clusters") or {})]
    if len(found) != 1:
        where = "both clouds; pass --cloud" if found else "neither cloud"
        raise ClimorcError(f"cluster '{alias}' is in {where} ({path})")
    return found[0]


def set_default(path: Path, cloud: str, alias: str) -> None:
    """Make ``alias`` the cloud's ``default_cluster``."""
    with yamledit.edit(path) as doc:
        section = yamledit.section(doc, cloud)
        if alias not in (section.get("clusters") or {}):
            raise ClimorcError(f"no {cloud} cluster '{alias}' in {path}")
        section["default_cluster"] = alias


def remove_from_registry(path: Path, cloud: str, alias: str) -> str | None:
    """Delete ``alias``; if it was the default, promote the next cluster.

    Returns the new default ("" if none is left), or None when the default did not change.
    """
    with yamledit.edit(path) as doc:
        section = yamledit.section(doc, cloud)
        clusters = section.get("clusters") or {}
        if alias not in clusters:
            raise ClimorcError(f"no {cloud} cluster '{alias}' in {path}")
        del clusters[alias]
        if section.get("default_cluster") != alias:
            return None
        new = next(iter(clusters), "")
        if new:
            section["default_cluster"] = new
        else:
            del section["default_cluster"]
        return new
