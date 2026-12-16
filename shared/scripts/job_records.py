#!/usr/bin/env python3
"""Append one JSON record when a Slurm job starts and one when it ends.

Runs from cron on the controller / head node (installed by the job-records Ansible
role as /usr/local/sbin/climorc-job-records). Each run asks Slurm accounting for the
jobs that started and the jobs that ended since the last run and appends one line
per event to /var/log/climorc/job-records.jsonl, which the OpenTelemetry collector
ships to the cloud's logging service (Cloud Logging log `climorc-jobs`, CloudWatch
group `/climorc/<cluster>/jobs`).

The `start` record is what survives a cluster lost mid-run: who ran which case, on
how many nodes of which instance type, from when, with the case's compset, grid and
run length (read from the case's env_*.xml in the job's working directory). The
`end` record adds how it ended, the elapsed time and node_seconds. Neither carries
a price: pricing is the consumer's (node-hours x the instance type's rate), so
nothing here goes stale when prices change.

State is a watermark per event (the newest Start / End written) plus the ids written
at that second, so a run never writes an event twice and a missed run catches up.
To backfill, pass --since. Needs Slurm accounting (slurmdbd): without it sacct has
nothing to say and the script writes nothing.

Stdlib only, Python 3.6+ (the controller's system python3).
"""

import argparse
import datetime as dt
import json
import os
import subprocess
import sys
import xml.etree.ElementTree as ET

CONFIG = "/etc/climorc/job-records.json"
OUTPUT = "/var/log/climorc/job-records.jsonl"
STATE = "/var/lib/climorc/job-records.state"

FIELDS = [
    "JobID",
    "JobName",
    "User",
    "Account",
    "Partition",
    "State",
    "ExitCode",
    "Submit",
    "Start",
    "End",
    "Elapsed",
    "AllocNodes",
    "AllocCPUS",
    "NodeList",
    "Restarts",
    "Timelimit",
    "WorkDir",
]

# Every state a job can end in.
END_STATES = "CA,CD,DL,F,NF,OOM,PR,TO,BF,RQ"
# A job that started in the window was running in it, whatever it did next.
START_STATES = "R"

# Case settings worth knowing about a run that never finishes: what it is and how
# far it was meant to go. Read from the case directory the job ran in.
CASE_XML = {
    "env_case.xml": ["CASE", "COMPSET", "MACH"],
    "env_build.xml": ["GRID"],
    "env_run.xml": ["STOP_OPTION", "STOP_N", "RESUBMIT", "CONTINUE_RUN", "RUN_STARTDATE"],
}


def elapsed_to_seconds(value):
    """Slurm [DD-]HH:MM:SS (or MM:SS) to seconds; anything unparseable is 0."""
    value = (value or "").strip()
    days = 0
    if "-" in value:
        head, value = value.split("-", 1)
        days = int(head) if head.isdigit() else 0
    parts = value.split(":")
    try:
        nums = [int(float(p)) for p in parts]
    except ValueError:
        return 0
    while len(nums) < 3:
        nums.insert(0, 0)
    hours, minutes, seconds = nums[-3:]
    return days * 86400 + hours * 3600 + minutes * 60 + seconds


def to_int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def parse_sacct(text):
    """`sacct -X -P --noheader` output to dicts keyed by FIELDS."""
    rows = []
    for line in text.splitlines():
        if not line.strip():
            continue
        values = line.split("|")
        if len(values) != len(FIELDS):
            continue
        rows.append(dict(zip(FIELDS, values)))
    return rows


def case_settings(work_dir):
    """The CASE_XML entries of the CESM case in work_dir, lower-cased; {} if none."""
    out = {}
    for name, keys in CASE_XML.items():
        path = os.path.join(work_dir or "", name)
        if not work_dir or not os.path.isfile(path):
            continue
        try:
            root = ET.parse(path).getroot()
        except (ET.ParseError, OSError):
            continue
        for entry in root.iter("entry"):
            key = entry.get("id")
            # Batch settings repeat per job type; the first value is the case's own.
            if key in keys and key.lower() not in out:
                out[key.lower()] = entry.get("value", "")
    return out


def build_start_record(row, cluster, cloud, partitions):
    """The `start` record of one sacct allocation row."""
    partition = row["Partition"]
    record = {
        "event": "start",
        "job_id": row["JobID"],
        "cluster": cluster,
        "cloud": cloud,
        "partition": partition,
        "instance_type": partitions.get(partition.split(",")[0], "unknown"),
        "user": row["User"],
        "account": row["Account"],
        "job_name": row["JobName"],
        "submit": row["Submit"],
        "start": row["Start"],
        "alloc_nodes": to_int(row["AllocNodes"]),
        "alloc_cpus": to_int(row["AllocCPUS"]),
        "node_list": row["NodeList"],
        "timelimit_s": elapsed_to_seconds(row["Timelimit"]),
        "work_dir": row["WorkDir"],
        "restarts": to_int(row["Restarts"]),
    }
    record.update(case_settings(row["WorkDir"]))
    return record


def build_record(row, cluster, cloud, partitions):
    """The `end` record of one sacct allocation row."""
    elapsed_s = elapsed_to_seconds(row["Elapsed"])
    nodes = to_int(row["AllocNodes"])
    partition = row["Partition"]
    state = row["State"].split(" ")[0]  # "CANCELLED by 1000" -> "CANCELLED"
    return {
        "event": "end",
        "job_id": row["JobID"],
        "cluster": cluster,
        "cloud": cloud,
        "partition": partition,
        # A job can name several partitions; it ran on the first that took it,
        # which sacct reports alone once the job started.
        "instance_type": partitions.get(partition.split(",")[0], "unknown"),
        "user": row["User"],
        "account": row["Account"],
        "job_name": row["JobName"],
        "state": state,
        "exit_code": row["ExitCode"],
        "submit": row["Submit"],
        "start": row["Start"],
        "end": row["End"],
        "elapsed_s": elapsed_s,
        "alloc_nodes": nodes,
        "alloc_cpus": to_int(row["AllocCPUS"]),
        "node_seconds": nodes * elapsed_s,
        "node_list": row["NodeList"],
        "restarts": to_int(row["Restarts"]),
    }


def load_state(path):
    """{"end": (since, seen), "start": (since, seen)}. A pre-start-record state file
    (keys since/seen) is the end watermark; starts then begin at that same time."""
    try:
        with open(path) as fh:
            state = json.load(fh)
    except (OSError, ValueError):
        state = {}
    end = (state.get("since", ""), set(state.get("seen", [])))
    start = (state.get("start_since", end[0]), set(state.get("start_seen", [])))
    return {"end": end, "start": start}


def save_state(path, state):
    tmp = path + ".tmp"
    with open(tmp, "w") as fh:
        json.dump(
            {
                "since": state["end"][0],
                "seen": sorted(state["end"][1]),
                "start_since": state["start"][0],
                "start_seen": sorted(state["start"][1]),
            },
            fh,
        )
    os.replace(tmp, path)


def select_new(rows, since, seen, key="End"):
    """Rows whose `key` time is at or after `since` and were not written yet.

    Returns (rows, new_since, new_seen). `seen` holds only the ids at exactly
    `new_since`, the one second a later query returns again.
    """
    fresh = []
    for row in rows:
        when = row[key]
        if not when or when in ("Unknown", "None"):
            continue
        if since and when < since:
            continue
        if when == since and row["JobID"] in seen:
            continue
        fresh.append(row)
    if not fresh:
        return [], since, seen
    fresh.sort(key=lambda r: (r[key], r["JobID"]))
    newest = fresh[-1][key]
    carried = seen if newest == since else set()
    return fresh, newest, carried | {r["JobID"] for r in fresh if r[key] == newest}


def run_sacct(since, states=END_STATES):
    cmd = [
        "sacct",
        "-X",
        "-P",
        "--noheader",
        "--allusers",
        "--state=" + states,
        "--format=" + ",".join(FIELDS),
        "-S",
        since,
        "-E",
        "now",
    ]
    out = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True, check=False)
    if out.returncode != 0:
        raise RuntimeError("sacct failed: " + out.stderr.strip()[:300])
    return out.stdout


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--config", default=CONFIG)
    parser.add_argument("--output", default=OUTPUT)
    parser.add_argument("--state", default=STATE)
    parser.add_argument("--since", help="Backfill from this time (YYYY-MM-DDTHH:MM:SS); ignores the watermark")
    args = parser.parse_args(argv)

    with open(args.config) as fh:
        config = json.load(fh)
    state = load_state(args.state)
    if args.since:
        state = {"end": (args.since, set()), "start": (args.since, set())}
    if not state["end"][0]:
        # First run: start now. History before the install is a --since backfill.
        now = dt.datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
        save_state(args.state, {"end": (now, set()), "start": (now, set())})
        return 0

    partitions = config.get("partitions", {})
    passes = [
        ("start", START_STATES, "Start", build_start_record),
        ("end", END_STATES, "End", build_record),
    ]
    lines = []
    for event, states, key, build in passes:
        since, seen = state[event]
        try:
            rows = parse_sacct(run_sacct(since, states))
        except (OSError, RuntimeError) as exc:
            print("climorc-job-records: {}".format(exc), file=sys.stderr)
            return 1
        fresh, new_since, new_seen = select_new(rows, since, seen, key)
        lines += [json.dumps(build(row, config["cluster"], config["cloud"], partitions)) for row in fresh]
        state[event] = (new_since, new_seen)
    if lines:
        with open(args.output, "a") as fh:
            fh.write("\n".join(lines) + "\n")
    save_state(args.state, state)
    return 0


if __name__ == "__main__":
    sys.exit(main())
