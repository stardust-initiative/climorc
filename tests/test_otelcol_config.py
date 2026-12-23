"""The collector config each cloud's controller gets (shared/observability/otelcol).

Renders the template the way the observability-config role does, then checks the
contract docs/observability.md describes: what is shipped, with which labels, to
which service, and the guards that keep cost flat as jobs accumulate. When an
`otelcol-contrib` binary is available (OTELCOL_CONTRIB or PATH), each render is also
checked by the collector itself.
"""

import os
import re
import shutil
import subprocess
from pathlib import Path

import jinja2
import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = ROOT / "shared" / "observability" / "otelcol" / "collector.yaml.j2"


def render(cloud: str) -> str:
    env = jinja2.Environment(trim_blocks=True, undefined=jinja2.StrictUndefined)
    return env.from_string(TEMPLATE.read_text()).render(otel_cloud=cloud)


@pytest.fixture(params=["gcp", "aws"])
def cloud(request):
    return request.param


@pytest.fixture
def config(cloud):
    return yaml.safe_load(render(cloud))


def _exporters(config):
    return {e for p in config["service"]["pipelines"].values() for e in p["exporters"]}


def test_every_component_is_used_and_defined(config):
    pipelines = config["service"]["pipelines"]
    used = {kind: set() for kind in ("receivers", "processors", "exporters")}
    for p in pipelines.values():
        for kind in used:
            used[kind] |= set(p.get(kind, []))
    for kind, names in used.items():
        assert names == set(config[kind]), f"{kind}: defined and used differ"
    assert set(config["service"]["extensions"]) == set(config["extensions"])


def test_exports_only_to_the_clusters_own_cloud(cloud, config):
    exporters = _exporters(config)
    if cloud == "gcp":
        assert exporters == {"googlecloud/logs", "googlecloud/jobs", "googlemanagedprometheus"}
    else:
        assert exporters == {"awscloudwatchlogs/logs", "awscloudwatchlogs/jobs", "prometheusremotewrite"}
    text = render(cloud).lower()
    assert "clickhouse" not in text
    assert "password" not in text


def test_job_records_have_their_own_stream(cloud, config):
    jobs = config["service"]["pipelines"]["logs/jobs"]
    assert jobs["receivers"] == ["filelog/job_records"]
    if cloud == "gcp":
        assert config["exporters"]["googlecloud/jobs"]["log"]["default_log_name"] == "climorc-jobs"
    else:
        assert config["exporters"]["awscloudwatchlogs/jobs"]["log_group_name"] == "/climorc/${env:CLUSTER_NAME}/jobs"
        assert config["exporters"]["awscloudwatchlogs/jobs"]["raw_log"] is True


def test_every_file_receiver_remembers_its_offset(config):
    """Without it a restart re-reads from the beginning: a duplicate job record is
    double-counted cost."""
    for name, receiver in config["receivers"].items():
        if name.startswith("filelog/"):
            assert receiver.get("storage") == "file_storage", name


def test_error_events_are_deduplicated(config):
    """A NaN storm is thousands of lines; it must stay one event per minute."""
    errors = config["service"]["pipelines"]["logs/errors"]
    assert errors["receivers"] == ["filelog/cesm_errors", "filelog/cesm_errors_final"]
    assert errors["processors"][:2] == ["filter/too_old", "logdedup"]


def test_nothing_older_than_cloudwatch_accepts_is_exported(config):
    """CloudWatch refuses entries over 14 days old, and the exporter then drops the
    whole batch with them: every logs pipeline filters them first, and every file
    receiver skips files untouched for a week (a cluster's history on first run)."""
    too_old = config["processors"]["filter/too_old"]["logs"]["log_record"]
    assert too_old == ["time_unix_nano > 0 and time_unix_nano < UnixNano(Now()) - 1123200000000000"]
    assert 1123200000000000 == 13 * 24 * 3600 * 10**9
    for name, pipeline in config["service"]["pipelines"].items():
        if name.startswith("logs"):
            assert pipeline["processors"][0] == "filter/too_old", name
    for name, receiver in config["receivers"].items():
        if name.startswith("filelog/"):
            assert receiver.get("exclude_older_than") == "168h", name


def test_raw_run_logs_are_not_shipped(config):
    """Run logs are large and already on Lustre and in the object store."""
    for name, receiver in config["receivers"].items():
        if name in ("filelog/cesm_errors", "filelog/cesm_progress") or not name.startswith("filelog/"):
            continue
        for path in receiver["include"]:
            if "/detailed/runs/" in path:
                assert receiver["operators"][0]["type"] == "filter", f"{name} ships raw run-log lines"


def test_no_metric_carries_a_job_id(config):
    """The Slurm exporter's per-job series would grow with every job ever run."""
    (scrape,) = config["receivers"]["prometheus/slurm"]["config"]["scrape_configs"]
    (drop,) = [r for r in scrape["metric_relabel_configs"] if r["action"] == "drop"]
    assert drop["source_labels"] == ["__name__"]
    for name in ("slurm_job_alloc_cpus", "slurm_job_alloc_mem"):
        assert re.fullmatch(drop["regex"], name)
    for name in ("slurm_partition_job_state_total", "slurm_user_state_total", "slurm_node_count_per_state"):
        assert not re.fullmatch(drop["regex"], name)


def test_progress_is_parsed_from_the_live_coupler_log(config):
    """Progress survives a lost cluster: shipped as it is written, two lines per model day."""
    rec = config["receivers"]["filelog/cesm_progress"]
    assert rec["include"][0] == "/shared/cesm/CESM2.*/output/*/run/cpl.log.*"
    assert "filelog/cesm_progress" in config["service"]["pipelines"]["logs"]["receivers"]
    ops = {o.get("id"): o for o in rec["operators"]}
    tstamp = (
        " tStamp_write: model date =   00010102       0 wall clock = 2026-12-16 10:01:00"
        " avg dt =    23.45 dt =    22.10"
    )
    memory = (
        " memory_write: model date =   00010102       0 memory =    1234.56 MB (highwater)"
        "        567.89 MB (usage)  (pe=    0 comps= cpl ATM)"
    )
    # Go RE2 and Python agree on this subset: named groups are (?P<name>...) in both.
    t = re.search(ops["tstamp"]["regex"], tstamp).groupdict()
    m = re.search(ops["memory"]["regex"], memory).groupdict()
    assert (t["model_date"], t["dt"], t["wall_clock"]) == ("00010102", "22.10", "2026-12-16 10:01:00")
    assert (m["highwater_mb"], m["usage_mb"]) == ("1234.56", "567.89")
    # What CESM 2.1.5 prints on both clouds' images: no highwater, as a negative zero.
    m = re.search(ops["memory"]["regex"], memory.replace("   1234.56", "     -0.00")).groupdict()
    assert (m["highwater_mb"], m["usage_mb"]) == ("-0.00", "567.89")
    path = re.search(
        ops["progress_case_from_path"]["regex"], "/shared/cesm/CESM2.2.0/output/b1850.f09/run/cpl.log.261216-100000"
    ).groupdict()
    assert path == {"cesm_version": "CESM2.2.0", "case_name": "b1850.f09", "lid": "261216-100000"}


def test_generic_logs_are_left_to_the_clouds_agent(config):
    """Syslog and the Slurm daemons' logs come from the Ops Agent / ParallelCluster."""
    paths = [p for r in config["receivers"].values() for p in r.get("include", [])]
    assert not any(p.startswith("/var/log/slurm") or p in ("/var/log/syslog", "/var/log/messages") for p in paths)


def test_signals_carry_the_cluster_cloud_and_role(cloud, config):
    keys = {a["key"]: a["value"] for a in config["processors"]["resource"]["attributes"]}
    assert keys["cluster"] == "${env:CLUSTER_NAME}"
    assert keys["cloud"] == "${env:CLOUD}"
    assert keys["role"] == "controller"
    statements = config["processors"]["transform/metric_labels"]["metric_statements"][0]["statements"]
    assert 'set(attributes["role"], resource.attributes["role"])' in statements
    if cloud == "aws":
        assert 'set(attributes["cluster"], resource.attributes["cluster"])' in statements
    else:
        # Managed Prometheus reserves `cluster` for its target; it comes from here.
        gmp = {a["key"]: a["value"] for a in config["processors"]["resource/gmp_target"]["attributes"]}
        assert gmp["k8s.cluster.name"] == "${env:CLUSTER_NAME}"


def test_host_metrics_only_where_no_agent_sends_them(cloud, config):
    receivers = config["service"]["pipelines"]["metrics"]["receivers"]
    if cloud == "gcp":
        assert receivers == ["prometheus/slurm"]  # the Ops Agent ships host metrics
    else:
        assert "hostmetrics" in receivers
        # Per-core CPU series would be ~1.5k per node: averaged to one per state.
        assert "metricstransform/cpu" in config["service"]["pipelines"]["metrics"]["processors"]
        assert config["receivers"]["hostmetrics"]["scrapers"]["cpu"]["metrics"]["system.cpu.time"]["enabled"] is False


def _otelcol():
    return os.environ.get("OTELCOL_CONTRIB") or shutil.which("otelcol-contrib")


@pytest.mark.skipif(not _otelcol(), reason="no otelcol-contrib binary (set OTELCOL_CONTRIB)")
def test_the_collector_accepts_it(cloud, tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text(render(cloud).replace("/var/lib/otelcol/storage", str(tmp_path / "storage")))
    env = {
        "PATH": os.environ.get("PATH", ""),
        "HOME": str(tmp_path),
        "CLUSTER_NAME": "c",
        "CLOUD": cloud,
        "NODE_NAME": "n",
        "AWS_REGION": "xx-north-1",
        "AWS_ACCESS_KEY_ID": "AKIAEXAMPLE",
        "AWS_SECRET_ACCESS_KEY": "example",
        "AMP_REMOTE_WRITE_URL": "https://example.invalid/api/v1/remote_write",
    }
    result = subprocess.run(
        [_otelcol(), "validate", "--config", str(path)], env=env, capture_output=True, text=True, timeout=120
    )
    assert result.returncode == 0, result.stderr[-2000:]


def test_build_logs_ship_only_their_error_lines(config):
    """A build log is ~700 KB of compile commands; only the lines that explain a failure
    are sent (lines from an AWS dev cluster's build logs, 2026-12-16)."""
    (op,) = [
        o for o in config["receivers"]["filelog/cesm_build"]["operators"] if o.get("id") == "keep_build_errors_only"
    ]
    pattern = re.search(r'body matches "(.+)"\)$', op["expr"]).group(1).encode().decode("unicode_escape")
    shipped = [
        "/usr/bin/ld: gptl.o: undefined reference to symbol 'ompi_mpi_byte'",
        "/usr/bin/ld: warning: libmpi.so.40, needed by libpnetcdf.so, may conflict with libmpi.so.12",
        "ERROR: BUILD FAIL: buildexe failed, cat cesm.bldlog.261216-191318",
        "shr_mpi_mod.F90:12:5: Error: Symbol 'x' at (1) has no IMPLICIT type",
        "foo.c:3:1: error: expected ';' before '}' token",
    ]
    dropped = [
        "a - wrf_error_fatal.o",
        "a - error_messages.o",
        "      call MPI_BCAST(q, isize, mp_r4, 0, comm, ierror)",
        "mpif90  -c -I. -I/opt/cesm/netcdf/include -O shr_sys_mod.F90",
        "xmllint not found, could not validate file env_case.xml",
    ]
    assert all(re.search(pattern, line) for line in shipped)
    assert not any(re.search(pattern, line) for line in dropped)


@pytest.mark.parametrize("live", ["filelog/cesm_progress", "filelog/cesm_errors"])
def test_each_finished_run_log_is_read_in_full_from_its_gz(live, config):
    """case.run gzips every RUNDIR log the moment the model ends (success or failure),
    so lines written after the last poll exist only in the .gz. A second receiver reads
    each .gz in full; the live one leaves .gz alone, since filelog cannot resume a
    plain file's offset inside a compressed one (tried: nothing was read)."""
    final = config["receivers"][f"{live}_final"]
    assert config["receivers"][live].get("exclude") == ["**/*.gz"]
    assert final["compression"] == "gzip"
    assert final["include"] and all(p.endswith(".gz") for p in final["include"])
    # Same parsing, so a reader cannot tell the lines apart except by log.file.name.
    assert final["operators"] == config["receivers"][live]["operators"]
    pipelines = config["service"]["pipelines"]
    assert [n for n, p in pipelines.items() if live in p["receivers"]] == [
        n for n, p in pipelines.items() if f"{live}_final" in p["receivers"]
    ]


def test_the_archived_coupler_log_is_read_wherever_st_archive_puts_it(config):
    """st_archive moves the .gz out of RUNDIR within seconds, and may run hours after the
    model: read it in the archive too, and know it there as the file read in RUNDIR."""
    rec = config["receivers"]["filelog/cesm_progress_final"]
    assert "/shared/cesm/CESM2.*/archive/*/logs/cpl.log.*.gz" in rec["include"]
    assert rec["polls_to_archive"] * int(rec["poll_interval"].rstrip("s")) >= 7 * 24 * 3600
    assert rec["storage"] == "file_storage"


def test_the_case_and_run_id_come_from_the_live_or_the_archived_path(config):
    ops = {o.get("id"): o for o in config["receivers"]["filelog/cesm_progress"]["operators"]}
    regex = ops["progress_case_from_path"]["regex"]
    for path in (
        "/shared/cesm/CESM2.1.5/output/c/run/cpl.log.261216-100000",
        "/shared/cesm/CESM2.1.5/output/c/run/cpl.log.261216-100000.gz",
        "/shared/cesm/CESM2.1.5/archive/c/logs/cpl.log.261216-100000.gz",
    ):
        got = re.search(regex, path).groupdict()
        assert got == {"cesm_version": "CESM2.1.5", "case_name": "c", "lid": "261216-100000"}, path


@pytest.mark.parametrize(
    "receiver",
    ["filelog/cesm_progress", "filelog/cesm_progress_final", "filelog/cesm_errors", "filelog/cesm_errors_final"],
)
def test_a_resubmitted_run_is_not_mistaken_for_the_last_one(receiver, config):
    """Two runs of a case share their first ~6 KB; the run's DATE/TIME line comes at
    5.5-6.4 KB. The fingerprint must reach past it, or a new run looks already read."""
    size = config["receivers"][receiver]["fingerprint_size"]
    assert size.endswith("KiB") and int(size[:-3]) * 1024 >= 2 * 6400
