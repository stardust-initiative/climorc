"""Tests for shared/scripts/job_records.py, the controller's job-record writer."""

import importlib.util
import json
import os
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "shared" / "scripts" / "job_records.py"
_spec = importlib.util.spec_from_file_location("job_records", SCRIPT)
jr = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(jr)


def _row(job_id, end, **over):
    row = dict(
        JobID=job_id,
        JobName=f"run.case{job_id}",
        User="alice",
        Account="climate",
        Partition="h4d",
        State="COMPLETED",
        ExitCode="0:0",
        Submit="2026-12-16T09:00:00",
        Start="2026-12-16T09:01:00",
        End=end,
        Elapsed="01:00:00",
        AllocNodes="2",
        AllocCPUS="384",
        NodeList="cesm-h4d-[0-1]",
        Restarts="0",
        Timelimit="1-00:00:00",
        WorkDir="/nonexistent",
    )
    row.update(over)
    return row


def _line(row):
    return "|".join(row[f] for f in jr.FIELDS)


@pytest.mark.parametrize(
    ("value", "seconds"),
    [("01:00:00", 3600), ("00:01:30", 90), ("2-01:01:01", 2 * 86400 + 3661), ("05:07", 307), ("", 0), ("junk", 0)],
)
def test_elapsed_to_seconds(value, seconds):
    assert jr.elapsed_to_seconds(value) == seconds


def test_parse_sacct_skips_malformed_lines():
    text = _line(_row("1", "2026-12-16T10:00:00")) + "\n\nshort|line\n"
    rows = jr.parse_sacct(text)
    assert [r["JobID"] for r in rows] == ["1"]


def test_build_record_maps_partition_and_computes_node_seconds():
    rec = jr.build_record(
        _row("7", "2026-12-16T10:01:00", State="CANCELLED by 1000"), "cesm-x", "gcp", {"h4d": "h4d-standard-192"}
    )
    assert rec["instance_type"] == "h4d-standard-192"
    assert rec["state"] == "CANCELLED"
    assert rec["elapsed_s"] == 3600
    assert rec["node_seconds"] == 7200
    assert rec["cluster"] == "cesm-x" and rec["cloud"] == "gcp"
    # No price: pricing is the consumer's, so nothing here goes stale.
    assert not any("price" in k or "cost" in k for k in rec)


def test_build_record_unknown_partition_is_unknown_not_a_guess():
    rec = jr.build_record(_row("7", "2026-12-16T10:01:00", Partition="other"), "c", "aws", {"h4d": "x"})
    assert rec["instance_type"] == "unknown"


def test_select_new_skips_running_and_already_written():
    since = "2026-12-16T10:00:00"
    rows = [
        _row("1", since),  # already written at the watermark second
        _row("2", since),  # same second, not yet written
        _row("3", "2026-12-16T09:59:59"),  # before the watermark
        _row("4", "Unknown"),  # still running
        _row("5", "2026-12-16T10:05:00"),
    ]
    fresh, new_since, seen = jr.select_new(rows, since, {"1"})
    assert [r["JobID"] for r in fresh] == ["2", "5"]
    assert new_since == "2026-12-16T10:05:00"
    assert seen == {"5"}


def test_select_new_nothing_new_keeps_state():
    fresh, since, seen = jr.select_new([_row("1", "2026-12-16T10:00:00")], "2026-12-16T10:00:00", {"1"})
    assert fresh == [] and since == "2026-12-16T10:00:00" and seen == {"1"}


def test_select_new_same_second_carries_seen_ids():
    since = "2026-12-16T10:00:00"
    fresh, new_since, seen = jr.select_new([_row("1", since), _row("2", since)], since, {"1"})
    assert [r["JobID"] for r in fresh] == ["2"]
    assert new_since == since and seen == {"1", "2"}


def _setup(tmp_path, monkeypatch, sacct_out, started=""):
    """sacct_out answers the end query, `started` the start query."""
    config = tmp_path / "config.json"
    config.write_text(json.dumps({"cluster": "cesm-x", "cloud": "aws", "partitions": {"h4d": "hpc7a.96xlarge"}}))
    calls = []

    def fake(since, states=jr.END_STATES, fields=None):
        calls.append((since, states))
        return started if states == jr.START_STATES else sacct_out

    monkeypatch.setattr(jr, "run_sacct", fake)
    monkeypatch.setattr(jr, "first_submits", lambda ids: {})
    args = ["--config", str(config), "--output", str(tmp_path / "out.jsonl"), "--state", str(tmp_path / "state")]
    return args, calls


def test_first_run_starts_the_watermark_and_writes_nothing(tmp_path, monkeypatch):
    args, calls = _setup(tmp_path, monkeypatch, _line(_row("1", "2026-12-16T10:00:00")))
    assert jr.main(args) == 0
    assert calls == []
    assert not (tmp_path / "out.jsonl").exists()
    state = json.loads((tmp_path / "state").read_text())
    assert state["since"] and state["start_since"] == state["since"]


def test_runs_never_write_a_job_twice(tmp_path, monkeypatch):
    out = _line(_row("1", "2026-12-16T10:00:00")) + "\n" + _line(_row("2", "2026-12-16T10:00:00"))
    args, _ = _setup(tmp_path, monkeypatch, out)
    (tmp_path / "state").write_text(json.dumps({"since": "2026-12-16T09:00:00", "seen": []}))
    assert jr.main(args) == 0
    assert jr.main(args) == 0  # sacct returns the same jobs again
    lines = (tmp_path / "out.jsonl").read_text().splitlines()
    assert [json.loads(x)["job_id"] for x in lines] == ["1", "2"]
    assert json.loads(lines[0])["instance_type"] == "hpc7a.96xlarge"
    assert {json.loads(x)["event"] for x in lines} == {"end"}


def test_since_backfills_regardless_of_watermark(tmp_path, monkeypatch):
    args, calls = _setup(tmp_path, monkeypatch, _line(_row("1", "2026-01-01T00:00:00")))
    (tmp_path / "state").write_text(json.dumps({"since": "2026-12-16T09:00:00", "seen": []}))
    assert jr.main([*args, "--since", "2026-01-01T00:00:00"]) == 0
    assert calls == [("2026-01-01T00:00:00", jr.START_STATES), ("2026-01-01T00:00:00", jr.END_STATES)]
    assert len((tmp_path / "out.jsonl").read_text().splitlines()) == 1


def test_sacct_failure_exits_nonzero_and_keeps_state(tmp_path, monkeypatch):
    args, _ = _setup(tmp_path, monkeypatch, "")
    (tmp_path / "state").write_text(json.dumps({"since": "2026-12-16T09:00:00", "seen": ["9"]}))

    def boom(since, states=None, fields=None):
        raise RuntimeError("sacct failed: accounting storage is disabled")

    monkeypatch.setattr(jr, "run_sacct", boom)
    assert jr.main(args) == 1
    assert json.loads((tmp_path / "state").read_text()) == {"since": "2026-12-16T09:00:00", "seen": ["9"]}


CASE_XML = {
    "env_case.xml": """<?xml version="1.0"?>
<file id="env_case.xml" version="2.0">
  <group id="case_desc">
    <entry id="CASE" value="b1850.f09"><type>char</type></entry>
    <entry id="COMPSET" value="1850_CAM60_CLM50%BGC-CROP_CICE_POP2_MOSART_CISM2%NOEVOLVE_WW3_BGC%BDRD"/>
    <entry id="MACH" value="gcp-cluster-toolkit"/>
  </group>
</file>""",
    "env_build.xml": """<?xml version="1.0"?>
<file id="env_build.xml" version="2.0">
  <group id="build_grid">
    <entry id="GRID" value="a%0.9x1.25_l%0.9x1.25_oi%gx1v7"/>
  </group>
</file>""",
    "env_run.xml": """<?xml version="1.0"?>
<file id="env_run.xml" version="2.0">
  <group id="run_begin_stop_restart">
    <entry id="STOP_OPTION" value="nyears"/>
    <entry id="STOP_N" value="5"/>
    <entry id="RESUBMIT" value="3"/>
    <entry id="CONTINUE_RUN" value="FALSE"/>
    <entry id="RUN_STARTDATE" value="0001-01-01"/>
  </group>
</file>""",
}


def test_start_record_reads_the_case_it_ran(tmp_path):
    for name, text in CASE_XML.items():
        (tmp_path / name).write_text(text)
    rec = jr.build_start_record(
        _row("8", "Unknown", State="RUNNING", WorkDir=str(tmp_path)), "cesm-x", "gcp", {"h4d": "h4d-standard-192"}
    )
    assert rec["event"] == "start"
    assert rec["instance_type"] == "h4d-standard-192" and rec["alloc_nodes"] == 2
    assert rec["timelimit_s"] == 86400
    assert rec["case"] == "b1850.f09" and rec["grid"].startswith("a%0.9x1.25")
    assert (rec["stop_option"], rec["stop_n"], rec["resubmit"]) == ("nyears", "5", "3")
    # Nothing the job has not done yet: no state, end or node_seconds.
    assert not {"state", "end", "node_seconds", "elapsed_s"} & set(rec)


def test_start_record_outside_a_case_has_no_case_fields(tmp_path):
    (tmp_path / "env_run.xml").write_text("<not xml")
    rec = jr.build_start_record(_row("8", "Unknown", WorkDir=str(tmp_path)), "c", "gcp", {})
    assert "case" not in rec and "stop_n" not in rec
    assert jr.build_start_record(_row("9", "Unknown", WorkDir=""), "c", "gcp", {})["work_dir"] == ""


def test_a_job_gets_one_start_and_one_end(tmp_path, monkeypatch):
    running = _line(_row("5", "Unknown", State="RUNNING", Start="2026-12-16T10:00:00"))
    args, _ = _setup(tmp_path, monkeypatch, "", started=running)
    (tmp_path / "state").write_text(json.dumps({"since": "2026-12-16T09:00:00", "seen": []}))
    assert jr.main(args) == 0
    assert jr.main(args) == 0  # still running: no second start
    ended = _line(_row("5", "2026-12-16T11:00:00", Start="2026-12-16T10:00:00"))
    args, _ = _setup(tmp_path, monkeypatch, ended, started=ended)
    assert jr.main(args) == 0
    events = [(r["job_id"], r["event"]) for r in map(json.loads, (tmp_path / "out.jsonl").read_text().splitlines())]
    assert events == [("5", "start"), ("5", "end")]


def test_old_state_file_starts_the_start_watermark_at_the_end_one(tmp_path):
    path = tmp_path / "state"
    path.write_text(json.dumps({"since": "2026-12-16T09:00:00", "seen": ["1"]}))
    state = jr.load_state(str(path))
    assert state["end"] == ("2026-12-16T09:00:00", {"1"})
    assert state["start"] == ("2026-12-16T09:00:00", set())


# --- job history in the bucket ---------------------------------------------------


def _attempt(job_id, submission, **over):
    """A `sacct --json` job object, trimmed to what the writer reads."""
    obj = {
        "job_id": job_id,
        "time": {"submission": submission, "start": submission + 60, "end": submission + 3660},
        "working_directory": "/nonexistent",
        "steps": [{"step": {"id": f"{job_id}.batch"}}],
    }
    obj.update(over)
    return obj


def test_job_key_and_file_name_are_utc_and_unique_per_submit():
    assert jr.job_key("cesm-x", "154", 1797837590) == "cesm-x/154/20261221T071950Z"
    assert jr.job_key("cesm-x", "154", "2026-12-21T07:19:50") == "cesm-x/154/20261221T071950Z"
    assert jr.history_name("154", 1797837590) == "20261221T071950Z_154.json"


def test_history_files_keep_every_attempt_under_the_first_submit(tmp_path):
    case = tmp_path / "case"
    case.mkdir()
    (case / "env_case.xml").write_text(CASE_XML["env_case.xml"])
    jobs = [
        _attempt(7, 2000, working_directory=str(case), partition="h4d"),
        _attempt(7, 1000, partition="c2d,h4d"),
        _attempt(8, 3000),
    ]
    files = jr.history_files(jobs, "cesm-x", "gcp", {"h4d": "h4d-standard-192", "c2d": "c2d-standard-112"})
    assert sorted(files) == [jr.history_name("7", 1000), jr.history_name("8", 3000)]
    line = json.loads(files[jr.history_name("7", 1000)])
    assert "\n" not in files[jr.history_name("7", 1000)]
    assert line["job_key"] == jr.job_key("cesm-x", "7", 1000)
    assert line["attempts"] == 2
    assert [a["time"]["submission"] for a in line["sacct"]] == [1000, 2000]  # verbatim, in order
    assert line["case"] == "b1850.f09"
    assert line["instance_types"] == ["c2d-standard-112", "h4d-standard-192"]  # per attempt, in order
    assert json.loads(files[jr.history_name("8", 3000)])["instance_types"] == ["unknown"]
    assert line["submit"] == "1970-01-01T00:16:40Z"


def test_records_carry_the_job_key_of_the_first_submit():
    row = _row("7", "2026-12-16T10:00:00", Submit="2026-12-16T09:30:00")
    assert jr.build_record(row, "cesm-x", "gcp", {})["job_key"] == "cesm-x/7/20261216T093000Z"
    rec = jr.build_record(row, "cesm-x", "gcp", {}, first_submit="2026-12-16T09:00:00")
    assert rec["job_key"] == "cesm-x/7/20261216T090000Z"
    assert jr.build_start_record(row, "cesm-x", "gcp", {}, "2026-12-16T09:00:00")["job_key"] == rec["job_key"]


def _bucket_setup(tmp_path, monkeypatch, cloud="gcp", ended=None, events=None, upload_fails=False):
    config = tmp_path / "config.json"
    bucket = "gs://data" if cloud == "gcp" else "s3://data"
    config.write_text(json.dumps({"cluster": "cesm-x", "cloud": cloud, "partitions": {}, "bucket": bucket}))
    ended = ended if ended is not None else _line(_row("7", "2026-12-16T10:00:00"))
    monkeypatch.setattr(
        jr, "run_sacct", lambda since, states=jr.END_STATES, fields=None: ended if states == jr.END_STATES else ""
    )
    monkeypatch.setattr(jr, "first_submits", lambda ids: {})
    monkeypatch.setattr(jr, "sacct_json", lambda ids: [_attempt(int(i), 1000 + int(i)) for i in ids])
    ev = (
        events
        if events is not None
        else [
            {
                **dict.fromkeys(jr.EVENT_FIELDS, ""),
                "NodeName": "n-1",
                "TimeStart": "2026-12-16T09:00:00",
                "State": "DOWN",
            }
        ]
    )
    monkeypatch.setattr(jr, "run_events", lambda start, end="now": ev)
    cmds = []

    def fake_run(cmd):
        cmds.append(cmd)
        if upload_fails and cmd[:3] in (["gcloud", "storage", "cp"], ["aws", "s3", "cp"]):
            raise RuntimeError(cmd[0] + " failed: denied")
        return ""

    monkeypatch.setattr(jr, "_run", fake_run)
    state = tmp_path / "state"
    state.write_text(json.dumps({"since": "2026-12-16T09:00:00", "seen": []}))
    spool = tmp_path / "spool"
    args = [
        "--config",
        str(config),
        "--output",
        str(tmp_path / "out.jsonl"),
        "--state",
        str(state),
        "--spool",
        str(spool),
    ]
    return args, cmds, spool, state


@pytest.mark.parametrize("cloud", ["gcp", "aws"])
def test_ended_job_goes_to_the_bucket_and_leaves_the_spool(tmp_path, monkeypatch, cloud):
    args, cmds, spool, _ = _bucket_setup(tmp_path, monkeypatch, cloud)
    assert jr.main(args) == 0
    dest = ("gs" if cloud == "gcp" else "s3") + "://data/slurm/cluster=cesm-x/"
    (upload,) = [c for c in cmds if "cp" in c]
    assert upload[-1] == dest
    if cloud == "gcp":
        assert upload[:4] == ["gcloud", "storage", "cp", "-r"]
        assert [Path(p).name for p in upload[5:-1]] == ["jobs", "node-events"]
    else:
        assert upload[:4] == ["aws", "s3", "cp", "--recursive"]
    assert jr.Spool(str(spool)).pending() == []


def test_a_failed_upload_stays_spooled_and_goes_next_run(tmp_path, monkeypatch):
    args, _, spool, state = _bucket_setup(tmp_path, monkeypatch, upload_fails=True)
    assert jr.main(args) == 1
    names = sorted(Path(p).name for p in jr.Spool(str(spool)).pending())
    assert names == sorted(["2026-12-16.json", jr.history_name("7", 1007)])
    assert json.loads(state.read_text())["history_since"] == "2026-12-16T10:00:00"  # spooled, so moved on
    monkeypatch.setattr(jr, "_run", lambda cmd: "")
    monkeypatch.setattr(jr, "run_sacct", lambda since, states=jr.END_STATES, fields=None: "")
    assert jr.main(args) == 0
    assert jr.Spool(str(spool)).pending() == []


def test_history_watermark_holds_when_sacct_json_fails(tmp_path, monkeypatch):
    args, _, _, state = _bucket_setup(tmp_path, monkeypatch)

    def boom(ids):
        raise RuntimeError("sacct failed: timeout")

    monkeypatch.setattr(jr, "sacct_json", boom)
    assert jr.main(args) == 1
    saved = json.loads(state.read_text())
    assert saved["history_since"] == "2026-12-16T09:00:00"
    assert saved["since"] == "2026-12-16T10:00:00"  # the log records still went out
    assert len((tmp_path / "out.jsonl").read_text().splitlines()) == 1


def test_an_unchanged_event_day_is_not_uploaded_again(tmp_path, monkeypatch):
    args, cmds, _, _ = _bucket_setup(tmp_path, monkeypatch, ended="")
    assert jr.main(args) == 0
    assert jr.main(args) == 0
    assert len([c for c in cmds if "cp" in c]) == 1


def test_no_bucket_means_no_history_pass(tmp_path, monkeypatch):
    args, cmds, spool, _ = _bucket_setup(tmp_path, monkeypatch)
    config = Path(args[1])
    config.write_text(json.dumps({"cluster": "cesm-x", "cloud": "gcp", "partitions": {}}))
    assert jr.main(args) == 0
    assert cmds == [] and not spool.exists()


def _epoch(utc):
    import calendar
    import datetime as dt

    return calendar.timegm(dt.datetime.strptime(utc, "%Y-%m-%dT%H:%M:%S").timetuple())


def _flush_setup(tmp_path, monkeypatch, have_jobs, have_days, uploads_land=True):
    args, cmds, spool, _ = _bucket_setup(tmp_path, monkeypatch)
    jobs = "7|2026-12-16T09:00:00\n7|2026-12-16T08:00:00\n8|2026-12-16T09:30:00\n"
    monkeypatch.setattr(jr, "run_sacct", lambda since, states=jr.END_STATES, fields=None: jobs)
    listed = {"jobs": set(have_jobs), "node-events": set(have_days)}

    def fake_names(cloud, dest, kind):
        return set(listed[kind])

    def fake_upload(spool_obj, cloud, dest):
        files = spool_obj.pending()
        for p in files:
            if uploads_land:
                listed[Path(p).parent.name].add(Path(p).name)
            os.remove(p)
        return len(files)

    monkeypatch.setattr(jr, "bucket_names", fake_names)
    monkeypatch.setattr(jr, "upload", fake_upload)
    asked = []
    epoch = {"7": _epoch("2026-12-16T08:00:00"), "8": _epoch("2026-12-16T09:30:00")}
    monkeypatch.setattr(jr, "sacct_json", lambda ids: asked.extend(ids) or [_attempt(int(i), epoch[i]) for i in ids])
    return args, asked


def test_flush_uploads_only_what_the_bucket_lacks_and_reports(tmp_path, monkeypatch, capsys):
    have = {"20261216T080000Z_7.json"}  # job 7 keyed by its first (requeued) submit
    args, asked = _flush_setup(tmp_path, monkeypatch, have, set())
    assert jr.main([*args, "--flush"]) == 0
    assert asked == ["8"]
    summary = json.loads(capsys.readouterr().out)
    assert summary["jobs"] == 2 and summary["jobs_missing"] == 0 and summary["event_days_missing"] == 0
    assert summary["errors"] == []


def test_flush_fails_while_anything_is_missing(tmp_path, monkeypatch, capsys):
    args, _ = _flush_setup(tmp_path, monkeypatch, set(), set(), uploads_land=False)
    assert jr.main([*args, "--flush"]) == 1
    summary = json.loads(capsys.readouterr().out)
    assert summary["jobs_missing"] == 2 and summary["event_days_missing"] == 1


def test_flush_without_a_bucket_fails(tmp_path, monkeypatch, capsys):
    args, _, _, _ = _bucket_setup(tmp_path, monkeypatch)
    Path(args[1]).write_text(json.dumps({"cluster": "cesm-x", "cloud": "gcp"}))
    assert jr.main([*args, "--flush"]) == 1


def test_bucket_names_parse_each_cli(monkeypatch):
    gcs = "gs://d/slurm/cluster=c/jobs/20261216T080000Z_7.json\ngs://d/slurm/cluster=c/jobs/x/\n"
    monkeypatch.setattr(jr, "_run", lambda cmd: gcs)
    assert jr.bucket_names("gcp", "gs://d/slurm/cluster=c", "jobs") == {"20261216T080000Z_7.json"}
    s3 = "                           PRE x/\n2026-12-16 10:00:00       1234 20261216T080000Z_7.json\n"
    monkeypatch.setattr(jr, "_run", lambda cmd: s3)
    assert jr.bucket_names("aws", "s3://d/slurm/cluster=c", "jobs") == {"20261216T080000Z_7.json"}


@pytest.mark.parametrize(
    ("cloud", "error"),
    [
        ("gcp", "gcloud failed: ERROR: (gcloud.storage.ls) One or more URLs matched no objects."),
        ("aws", "aws failed: "),
    ],
)
def test_an_empty_prefix_lists_as_nothing(monkeypatch, cloud, error):
    def boom(cmd):
        raise RuntimeError(error)

    monkeypatch.setattr(jr, "_run", boom)
    assert jr.bucket_names(cloud, "x://d/p", "jobs") == set()


def test_day_events_keep_only_that_days_starts(monkeypatch):
    rows = [
        {**dict.fromkeys(jr.EVENT_FIELDS, ""), "NodeName": "b", "TimeStart": "2026-12-16T10:00:00"},
        {**dict.fromkeys(jr.EVENT_FIELDS, ""), "NodeName": "a", "TimeStart": "2026-12-16T09:00:00"},
        {**dict.fromkeys(jr.EVENT_FIELDS, ""), "NodeName": "old", "TimeStart": "2026-12-01T00:00:00"},
    ]
    monkeypatch.setattr(jr, "run_events", lambda start, end="now": rows)
    lines = [json.loads(x) for x in jr.day_events("2026-12-16", "cesm-x").splitlines()]
    assert [x["node_name"] for x in lines] == ["a", "b"]
    assert sorted(lines[0]) == sorted([*jr.EVENT_KEYS.values(), "cluster"])
    assert lines[0]["cluster"] == "cesm-x"


def test_flush_on_a_cluster_without_accounting_has_nothing_to_keep(tmp_path, monkeypatch, capsys):
    args, _, _, _ = _bucket_setup(tmp_path, monkeypatch)

    def disabled(since, states=None, fields=None):
        raise RuntimeError("sacct failed: Slurm accounting storage is disabled")

    monkeypatch.setattr(jr, "run_sacct", disabled)
    assert jr.main([*args, "--flush"]) == 0
    summary = json.loads(capsys.readouterr().out)
    assert summary["accounting"] is False and summary["jobs"] == 0


def test_gcp_upload_names_only_folders_with_files(tmp_path, monkeypatch):
    """gcloud storage cp fails the whole copy when one source folder is empty."""
    spool = jr.Spool(str(tmp_path / "spool"))
    spool.write("node-events", "2026-12-16.json", "{}")
    (tmp_path / "spool" / "jobs").mkdir()  # emptied by an earlier upload
    cmds = []
    monkeypatch.setattr(jr, "_run", lambda cmd: cmds.append(cmd) or "")
    assert jr.upload(spool, "gcp", "gs://d/slurm/cluster=c") == 1
    assert [Path(p).name for p in cmds[0][5:-1]] == ["node-events"]


def test_the_clis_are_found_under_sudos_reset_path(monkeypatch):
    """sudo resets PATH to secure_path, which has neither /opt/slurm/bin nor (always)
    /usr/local/bin: the writer must find sacct, aws and gcloud by itself."""
    monkeypatch.setenv("PATH", "/usr/sbin:/usr/bin")
    path = jr._env()["PATH"].split(":")
    assert path[:2] == ["/opt/slurm/bin", "/usr/local/bin"]
    assert "/usr/sbin" in path and jr._env()["TZ"] == "UTC"


def test_flush_rewrites_a_job_whose_newest_attempt_ended_after_the_last_run(tmp_path, monkeypatch, capsys):
    """Job 7's first attempt is in the bucket; its second ended after the last 5-minute
    run. The name is there, so only the regular pass can bring the file up to date."""
    args, asked = _flush_setup(
        tmp_path, monkeypatch, {"20261216T080000Z_7.json", "20261216T093000Z_8.json"}, {"2026-12-16.json"}
    )
    state = Path(args[args.index("--state") + 1])
    state.write_text(json.dumps({"since": "2026-12-16T09:00:00", "seen": [], "history_since": "2026-12-16T09:00:00"}))
    ended = _line(_row("7", "2026-12-16T10:00:00", Start="2026-12-16T09:40:00"))
    plain = "7|2026-12-16T09:00:00\n7|2026-12-16T08:00:00\n8|2026-12-16T09:30:00\n"
    monkeypatch.setattr(jr, "run_sacct", lambda since, states=jr.END_STATES, fields=None: plain if fields else ended)
    assert jr.main([*args, "--flush"]) == 0
    assert asked == ["7"]  # rewritten with every attempt, though its name was listed
    assert json.loads(state.read_text())["history_since"] == "2026-12-16T10:00:00"
    assert json.loads(capsys.readouterr().out)["jobs_missing"] == 0
