"""Tests for shared/scripts/job_records.py, the controller's job-record writer."""

import importlib.util
import json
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

    def fake(since, states=jr.END_STATES):
        calls.append((since, states))
        return started if states == jr.START_STATES else sacct_out

    monkeypatch.setattr(jr, "run_sacct", fake)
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

    def boom(since, states=None):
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
