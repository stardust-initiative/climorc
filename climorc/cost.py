"""Cost monitoring — manual per-job backfill (native stores).

Production cost is native and needs no CLI: cloud billing is queried in place
(BigQuery / Athena) and the Slurm epilog
(shared/cost-monitoring/adapters/slurm/cost_epilog.sh) writes per-job rows. This
command backfills per-job cost for periods *before* the epilog was installed,
writing the same raw job records the epilog does:

  GCP -> BigQuery   (bq insert into <project>:<dataset>.job_costs)
  AWS -> S3 objects (one per job under a prefix; read by the Athena job_costs table)

Rows are unpriced; the ``v_job_costs`` view prices them via ``instance_prices``.
The parsing/record-building logic is pure so it is unit-tested without cloud access.
"""

from __future__ import annotations

import datetime
import json
import subprocess
import tempfile
from dataclasses import asdict, dataclass

import typer

from climorc.config import settings
from climorc.exceptions import ClimorcError
from climorc.utils.console import console

app = typer.Typer(help="Cost — manual per-job backfill into the native store (BigQuery / S3)")


@dataclass
class JobRecord:
    """A raw per-job fact (unpriced) — the job_costs schema the epilog also writes."""

    job_id: str
    cluster: str
    cloud: str
    partition: str
    instance_type: str
    user: str
    job_name: str
    state: str
    start: str
    end: str
    elapsed_s: int
    alloc_nodes: int
    alloc_cpus: int
    node_seconds: int
    inserted_at: str


# ---------------------------------------------------------------------------
# Pure helpers
# ---------------------------------------------------------------------------


def _to_int(value: str | int | None) -> int:
    try:
        return int(float(value)) if value not in (None, "") else 0
    except (TypeError, ValueError):
        return 0


def parse_elapsed(elapsed: str) -> int:
    """Slurm elapsed ([DD-]HH:MM:SS or bare seconds) -> seconds."""
    elapsed = (elapsed or "").strip()
    if not elapsed:
        return 0
    days = 0
    if "-" in elapsed:
        d, elapsed = elapsed.split("-", 1)
        days = _to_int(d)
    parts = [_to_int(p) for p in elapsed.split(":")]
    while len(parts) < 3:
        parts.insert(0, 0)
    hh, mm, ss = parts[-3:]
    return days * 86400 + hh * 3600 + mm * 60 + ss


def parse_sacct(output: str) -> list[dict]:
    """Parse `sacct -X -P` (pipe-separated, allocations only) into row dicts."""
    fields = ["jobid", "jobname", "partition", "allocnodes", "alloccpus", "elapsed", "state", "start", "end", "user"]
    rows: list[dict] = []
    for line in output.strip().splitlines():
        line = line.strip()
        if not line or "|" not in line:
            continue
        parts = line.split("|")
        if len(parts) < len(fields):
            continue
        row = dict(zip(fields, parts, strict=False))
        if "." in row["jobid"]:  # drop .batch/.extern steps
            continue
        rows.append(row)
    return rows


def _aws_production_type(cluster: str) -> str:
    """The instance type AWS cluster ``cluster`` (its cluster_name) runs `production` on."""
    try:
        configs = settings.aws.cluster_configs.values()
    except Exception:  # noqa: BLE001 -- no or broken registry: price it as unknown
        return ""
    return next((c.get("compute_instance_type", "") for c in configs if c.get("cluster_name") == cluster), "")


def instance_for_partition(cloud: str, partition: str, cluster: str = "") -> str:
    """Map a Slurm partition to an instance type, or ``unknown``.

    AWS's `production` queue runs the cluster's own `compute:`, so it needs the cluster.
    """
    if cloud == "aws" and partition == "production":
        return _aws_production_type(cluster) or "unknown"
    return settings.cost.partition_instance_types.get(cloud, {}).get(partition, "unknown")


def partition_map(cloud: str, cluster: str = "") -> dict[str, str]:
    """Every partition of a cluster and the type it runs, for the epilog's env."""
    out = dict(settings.cost.partition_instance_types.get(cloud, {}))
    if cloud == "aws":
        production = _aws_production_type(cluster)
        if production:
            out = {"production": production, **out}
    return out


def build_records(rows: list[dict], *, cloud: str, cluster: str, inserted_at: str | None = None) -> list[JobRecord]:
    """Turn parsed sacct rows into JobRecords (node_seconds computed; unpriced)."""
    stamp = inserted_at or datetime.datetime.now(datetime.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    out: list[JobRecord] = []
    for row in rows:
        alloc_nodes = _to_int(row.get("allocnodes"))
        elapsed_s = parse_elapsed(row.get("elapsed", ""))
        out.append(
            JobRecord(
                job_id=row.get("jobid", ""),
                cluster=cluster,
                cloud=cloud,
                partition=row.get("partition", ""),
                instance_type=instance_for_partition(cloud, row.get("partition", ""), cluster),
                user=row.get("user", ""),
                job_name=row.get("jobname", ""),
                state=row.get("state", ""),
                start=row.get("start", ""),
                end=row.get("end", ""),
                elapsed_s=elapsed_s,
                alloc_nodes=alloc_nodes,
                alloc_cpus=_to_int(row.get("alloccpus")),
                node_seconds=alloc_nodes * elapsed_s,
                inserted_at=stamp,
            )
        )
    return out


def records_to_jsonl(records: list[JobRecord]) -> str:
    """Newline-delimited JSON (bq insert / S3 object body format)."""
    return "\n".join(json.dumps(asdict(r)) for r in records)


# ---------------------------------------------------------------------------
# Native sinks (shell out, mirroring the rest of climorc)
# ---------------------------------------------------------------------------


def bq_insert(table: str, jsonl: str) -> None:
    """Stream JSON rows into a BigQuery table (project:dataset.table)."""
    if not jsonl:
        return
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=True) as f:
        f.write(jsonl + "\n")
        f.flush()
        subprocess.run(["bq", "insert", "--ignore_unknown_values", table, f.name], check=True)


def s3_put(s3_uri: str, records: list[JobRecord]) -> None:
    """Write one JSON object per job under <s3_uri>/dt=<date>/<job>.json."""
    for rec in records:
        dt = (rec.start or "1970-01-01")[:10]
        key = f"{s3_uri.rstrip('/')}/dt={dt}/{rec.job_id}-{rec.node_seconds}.json"
        subprocess.run(
            ["aws", "s3", "cp", "-", key],
            input=json.dumps(asdict(rec)),
            text=True,
            check=True,
        )


def _read_sacct(path: str) -> str:
    if path == "-":
        import sys

        return sys.stdin.read()
    with open(path) as f:
        return f.read()


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


@app.command("list")
def list_config() -> None:
    """Show clusters and partition→instance maps used for backfill."""
    cost = settings.cost
    console.print("[bold]Cost backfill configuration[/bold]\n")
    console.print("[cyan]Clusters[/cyan]")
    for name, meta in cost.clusters.items():
        console.print(f"  [green]{name}[/green] ({meta['cloud']}, {meta['region']})")
    console.print("\n[cyan]Partition → instance[/cyan]")
    for cloud, m in cost.partition_instance_types.items():
        console.print(f"  {cloud}: {m}")
    console.print("  aws production: each cluster's `compute:`")
    console.print(
        "\n[dim]GCP target: bq insert <project>:cost_monitoring.job_costs · "
        "AWS target: s3://<bucket>/per-job/ (Athena job_costs)[/dim]"
    )


@app.command("epilog-env")
def epilog_env(
    cluster: str = typer.Option(..., "--cluster", help="Cluster name, as `climorc cost list` shows it"),
) -> None:
    """Print the partition settings for the controller's /etc/default/cost-epilog.

    The epilog has no built-in partition map: without COST_PARTITION_INSTANCE every job
    prices as `unknown`. Add COST_BQ_TABLE (GCP) or COST_S3_URI (AWS) beside these.
    """
    meta = settings.cost.clusters.get(cluster)
    if meta is None:
        raise ClimorcError(f"no cluster named '{cluster}'. Known: {', '.join(settings.cost.clusters)}")
    cloud = meta["cloud"]
    pairs = ",".join(f"{p}={t}" for p, t in partition_map(cloud, cluster).items())
    print(f"COST_CLOUD={cloud}\nCOST_CLUSTER={cluster}\nCOST_PARTITION_INSTANCE={pairs}")


@app.command("backfill")
def backfill(
    cluster: str = typer.Option(..., "--cluster", help="Cluster name, as `climorc cost list` shows it"),
    cloud: str = typer.Option("", "--cloud", help="aws | gcp (default: inferred from cluster)"),
    sacct_file: str = typer.Option("-", "--sacct-file", help="sacct -X -P output, or '-' for stdin"),
    gcp_table: str = typer.Option("", "--gcp-table", help="BigQuery target project:dataset.job_costs"),
    s3_uri: str = typer.Option("", "--s3-uri", help="AWS target s3://bucket/per-job"),
    dry_run: bool = typer.Option(False, "--dry-run", help="Build records but do not write"),
) -> None:
    """Backfill per-job cost from sacct into the native store (pre-epilog periods).

    Once the epilog is live this would double-count, so scope it to a historical
    window. Rows are written unpriced; ``v_job_costs`` prices them. Example:
      sacct -a -X -P --noheader \\
        --format=JobID,JobName,Partition,AllocNodes,AllocCPUS,Elapsed,State,Start,End,User \\
        | climorc cost backfill --cluster <cluster>
    """
    resolved = cloud or settings.cost.clusters.get(cluster, {}).get("cloud", "")
    if resolved not in ("aws", "gcp"):
        raise typer.BadParameter(f"Cannot infer cloud for '{cluster}'; pass --cloud aws|gcp")

    records = build_records(parse_sacct(_read_sacct(sacct_file)), cloud=resolved, cluster=cluster)
    console.print(f"[blue]{cluster}[/blue] ({resolved}): {len(records)} jobs")
    if dry_run:
        for r in records[:10]:
            console.print(f"  [dim]{r.job_id:>10} {r.instance_type:18} {r.node_seconds:>8}s[/dim]")
        console.print("[yellow]Dry run — nothing written.[/yellow]")
        return

    if resolved == "gcp":
        if not gcp_table and not settings.cost.gcp_project:
            raise typer.BadParameter("GCP backfill needs a target: pass --gcp-table or set CLIMORC_COST_GCP_PROJECT")
        table = gcp_table or f"{settings.cost.gcp_project}:{settings.cost.gcp_cost_dataset}.job_costs"
        bq_insert(table, records_to_jsonl(records))
        console.print(f"[green]Inserted {len(records)} rows into {table}.[/green]")
    else:
        if not s3_uri:
            raise typer.BadParameter("AWS backfill needs --s3-uri s3://bucket/per-job")
        s3_put(s3_uri, records)
        console.print(f"[green]Wrote {len(records)} objects under {s3_uri}.[/green]")
