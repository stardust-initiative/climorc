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

Every record carries `job_key` (`<cluster>/<job id>/<first submit, UTC>`), unique for
good: job ids restart when a cluster is recreated. A requeued job gets one `end`
record per attempt. Its CESM logs are named `<job id>.<yymmdd-hhmmss>` (CIME's LID),
so the job id links a record to the job's progress lines.

Job history. With a `bucket` in the config, each run also keeps the job's complete
accounting data in the cluster's data bucket, which outlives the cluster:

    <bucket>/slurm/cluster=<cluster>/jobs/<first submit UTC>_<job id>.json
    <bucket>/slurm/cluster=<cluster>/node-events/<YYYY-MM-DD>.json

A job file is one JSON line: the identity fields, `instance_types` (one per attempt),
then `sacct`, the job's `sacct --json` objects verbatim (every attempt, every step),
so nothing is dropped and the schema follows the cluster's Slurm version. A later attempt rewrites the file. A
node-events file holds one line per `sacctmgr show event` row that started that day
(UTC). Files are written to a local spool first and uploaded with the cloud's CLI; a
failed upload stays in the spool and goes on the next run. `--flush` first does the
regular pass (so a job's newest attempt is in its file), then reconciles the bucket with
all of Slurm's history (it is also the backfill), prints a JSON summary, and exits 1 if
anything is still missing: cluster-teardown-check gates on it.

State is a watermark per event (the newest Start / End written) plus the ids written
at that second, so a run never writes an event twice and a missed run catches up.
To backfill the log records, pass --since. Needs Slurm accounting (slurmdbd):
without it sacct has nothing to say and the script writes nothing. Times are UTC.

Stdlib only, Python 3.6+ (the controller's system python3).
"""

import argparse
import datetime as dt
import fcntl
import glob
import hashlib
import json
import os
import subprocess
import sys
import xml.etree.ElementTree as ET

CONFIG = "/etc/climorc/job-records.json"
OUTPUT = "/var/log/climorc/job-records.jsonl"
STATE = "/var/lib/climorc/job-records.state"
SPOOL = "/var/lib/climorc/job-history"

# Where the CLIs live: ParallelCluster keeps Slurm in /opt/slurm/bin, slurm-gcp in
# /usr/local/bin (as is the AWS CLI); gcloud is in /usr/bin. Set here, not only in the
# cron line, because `sudo` (cluster-teardown-check's --flush) resets PATH.
CLI_PATH = ["/opt/slurm/bin", "/usr/local/bin", "/usr/bin", "/bin"]


def _env():
    """The environment for every CLI: the CLI directories first, and UTC: sacct and
    sacctmgr print times in the process's zone, and every time here is UTC."""
    path = os.environ.get("PATH", "").split(os.pathsep)
    return dict(os.environ, TZ="UTC", PATH=os.pathsep.join(CLI_PATH + [p for p in path if p and p not in CLI_PATH]))


UTC_ENV = _env()
# `sacctmgr show event` fields kept per node event (it has no --json on 24.11/25.11).
EVENT_FIELDS = [
    "Cluster",
    "ClusterNodes",
    "NodeName",
    "TimeStart",
    "TimeEnd",
    "Duration",
    "Event",
    "State",
    "StateRaw",
    "Reason",
    "User",
    "TRES",
]
# "All of history" for sacct/sacctmgr: 1970-01-01T00:00:00 is epoch 0, which Slurm
# reads as unset and replaces with its default window (since midnight).
ALL_TIME = "2000-01-01T00:00:00"
# The event fields' names in the bucket: lower case, since BigQuery and Athena column
# names are case-insensitive and Slurm's `Cluster` would collide with our `cluster`.
EVENT_KEYS = {
    "Cluster": "slurm_cluster",
    "ClusterNodes": "cluster_nodes",
    "NodeName": "node_name",
    "TimeStart": "time_start",
    "TimeEnd": "time_end",
    "Duration": "duration",
    "Event": "event",
    "State": "state",
    "StateRaw": "state_raw",
    "Reason": "reason",
    "User": "user",
    "TRES": "tres",
}
# Job ids per `sacct --json -j` call.
JSON_BATCH = 100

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


def parse_sacct(text, fields=None):
    """`sacct -X -P --noheader` (or `sacctmgr -nP`) output to dicts keyed by fields."""
    fields = fields or FIELDS
    rows = []
    for line in text.splitlines():
        if not line.strip():
            continue
        values = line.split("|")
        if len(values) != len(fields):
            continue
        rows.append(dict(zip(fields, values)))
    return rows


def utc_stamp(value):
    """A UTC time (epoch seconds or sacct's YYYY-MM-DDTHH:MM:SS) as 20261223T101502Z."""
    if isinstance(value, (int, float)):
        return dt.datetime.fromtimestamp(value, dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return value.replace("-", "").replace(":", "") + "Z"


def job_key(cluster, job_id, first_submit):
    return "{}/{}/{}".format(cluster, job_id, utc_stamp(first_submit))


def history_name(job_id, first_submit):
    return "{}_{}.json".format(utc_stamp(first_submit), job_id)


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


def build_start_record(row, cluster, cloud, partitions, first_submit=None):
    """The `start` record of one sacct allocation row."""
    partition = row["Partition"]
    record = {
        "event": "start",
        "job_key": job_key(cluster, row["JobID"], first_submit or row["Submit"]),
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


def build_record(row, cluster, cloud, partitions, first_submit=None):
    """The `end` record of one attempt of a job (one `sacct -X -D` row)."""
    elapsed_s = elapsed_to_seconds(row["Elapsed"])
    nodes = to_int(row["AllocNodes"])
    partition = row["Partition"]
    state = row["State"].split(" ")[0]  # "CANCELLED by 1000" -> "CANCELLED"
    return {
        "event": "end",
        "job_key": job_key(cluster, row["JobID"], first_submit or row["Submit"]),
        "job_id": row["JobID"],
        "case": case_settings(row["WorkDir"]).get("case", ""),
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
    out = {"end": end, "start": start}
    if "history_since" in state:
        out["history"] = (state["history_since"], set(state.get("history_seen", [])))
    for key in ("events_since", "event_digests"):
        if key in state:
            out[key] = state[key]
    return out


def save_state(path, state):
    out = {
        "since": state["end"][0],
        "seen": sorted(state["end"][1]),
        "start_since": state["start"][0],
        "start_seen": sorted(state["start"][1]),
    }
    if "history" in state:
        out["history_since"] = state["history"][0]
        out["history_seen"] = sorted(state["history"][1])
    for key in ("events_since", "event_digests"):
        if key in state:
            out[key] = state[key]
    tmp = path + ".tmp"
    with open(tmp, "w") as fh:
        json.dump(out, fh, sort_keys=True)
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


def _run(cmd):
    """Run a Slurm or cloud CLI command in UTC; its stdout, or RuntimeError."""
    out = subprocess.run(
        cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True, check=False, env=UTC_ENV
    )
    if out.returncode != 0:
        raise RuntimeError("{} failed: {}".format(cmd[0], out.stderr.strip()[:300]))
    return out.stdout


def run_sacct(since, states=END_STATES, fields=None):
    """Allocation rows (-X) of every attempt (-D) in `states` between `since` and now."""
    return _run(
        [
            "sacct",
            "-X",
            "-D",
            "-P",
            "--noheader",
            "--allusers",
            "--state=" + states,
            "--format=" + ",".join(fields or FIELDS),
            "-S",
            since,
            "-E",
            "now",
        ]
    )


def first_submits(job_ids):
    """{job id: earliest Submit over its attempts} (a requeue may move Submit)."""
    out = {}
    ids = sorted(set(job_ids))
    for i in range(0, len(ids), JSON_BATCH):
        batch = ",".join(ids[i : i + JSON_BATCH])
        text = _run(["sacct", "-X", "-D", "-P", "--noheader", "--allusers", "--format=JobID,Submit", "-j", batch])
        for row in parse_sacct(text, ["JobID", "Submit"]):
            if row["JobID"] not in out or row["Submit"] < out[row["JobID"]]:
                out[row["JobID"]] = row["Submit"]
    return out


def sacct_json(job_ids):
    """`sacct --json -D` job objects (one per attempt) for job_ids."""
    jobs = []
    ids = sorted(set(job_ids))
    for i in range(0, len(ids), JSON_BATCH):
        doc = json.loads(_run(["sacct", "--json", "-D", "--allusers", "-j", ",".join(ids[i : i + JSON_BATCH])]))
        jobs += doc.get("jobs", [])
    return jobs


def _submission(attempt):
    return (attempt.get("time") or {}).get("submission") or 0


def history_files(jobs, cluster, cloud, partitions=None):
    """{file name: one JSON line} for sacct --json job objects, one file per job id.

    `instance_types` lines up with `sacct`: the machine type of each attempt's
    partition, so the history alone prices a job after its cluster is gone."""
    partitions = partitions or {}
    by_id = {}
    for attempt in jobs:
        by_id.setdefault(str(attempt.get("job_id")), []).append(attempt)
    files = {}
    for job_id, attempts in by_id.items():
        attempts.sort(key=_submission)
        first = _submission(attempts[0])
        work_dir = attempts[-1].get("working_directory", "")
        line = {
            "job_key": job_key(cluster, job_id, first),
            "cluster": cluster,
            "cloud": cloud,
            "job_id": job_id,
            "submit": dt.datetime.fromtimestamp(first, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "case": case_settings(work_dir).get("case", ""),
            "attempts": len(attempts),
            "instance_types": [partitions.get((a.get("partition") or "").split(",")[0], "unknown") for a in attempts],
            "sacct": attempts,
        }
        files[history_name(job_id, first)] = json.dumps(line, separators=(",", ":"), sort_keys=True)
    return files


def run_events(start, end="now"):
    """`sacctmgr show event` rows overlapping [start, end)."""
    text = _run(
        ["sacctmgr", "-nP", "show", "event", "start=" + start, "end=" + end, "format=" + ",".join(EVENT_FIELDS)]
    )
    return parse_sacct(text, EVENT_FIELDS)


def event_days(rows):
    return sorted({r["TimeStart"][:10] for r in rows if len(r["TimeStart"]) >= 10})


def day_events(day, cluster=""):
    """One JSON line per event that started on `day` (UTC), in start order, keyed by
    EVENT_KEYS plus `cluster`, climorc's name for the cluster."""
    nxt = (dt.datetime.strptime(day, "%Y-%m-%d") + dt.timedelta(days=1)).strftime("%Y-%m-%d")
    rows = [r for r in run_events(day + "T00:00:00", nxt + "T00:00:00") if r["TimeStart"].startswith(day)]
    rows.sort(key=lambda r: (r["TimeStart"], r["NodeName"], r["State"]))
    out = []
    for row in rows:
        line = {EVENT_KEYS[k]: v for k, v in row.items()}
        line["cluster"] = cluster
        out.append(json.dumps(line, separators=(",", ":"), sort_keys=True))
    return "\n".join(out)


class Spool(object):
    """Local files waiting for the bucket: <spool>/jobs/*.json, <spool>/node-events/*.json."""

    def __init__(self, root):
        self.root = root

    def write(self, kind, name, text):
        path = os.path.join(self.root, kind, name)
        if not os.path.isdir(os.path.dirname(path)):
            os.makedirs(os.path.dirname(path))
        tmp = path + ".tmp"
        with open(tmp, "w") as fh:
            fh.write(text + "\n")
        os.replace(tmp, path)

    def pending(self):
        return sorted(p for kind in ("jobs", "node-events") for p in glob.glob(os.path.join(self.root, kind, "*.json")))


def upload(spool, cloud, dest):
    """Copy the spool to dest (<bucket>/slurm/cluster=<c>) and clear what went up."""
    files = spool.pending()
    if not files:
        return 0
    if cloud == "gcp":
        # Only the folders with something in them: gcloud fails the whole copy on an
        # empty one ("matched no objects or files").
        kinds = sorted({os.path.dirname(p) for p in files})
        _run(["gcloud", "storage", "cp", "-r", "--no-user-output-enabled"] + kinds + [dest + "/"])
    else:
        _run(["aws", "s3", "cp", "--recursive", "--only-show-errors", "--exclude", "*.tmp", spool.root, dest + "/"])
    for path in files:
        os.remove(path)
    return len(files)


def bucket_names(cloud, dest, kind):
    """File names under dest/kind/ in the bucket."""
    prefix = "{}/{}/".format(dest, kind)
    if cloud == "gcp":
        try:
            text = _run(["gcloud", "storage", "ls", prefix])
        except RuntimeError as exc:
            if "matched no objects" in str(exc) or "One or more URLs matched no" in str(exc):
                return set()
            raise
        return {line.rsplit("/", 1)[-1] for line in text.splitlines() if line.strip() and not line.endswith("/")}
    try:
        text = _run(["aws", "s3", "ls", prefix])
    except RuntimeError as exc:
        if "failed: " in str(exc) and not str(exc).split("failed: ", 1)[1].strip():
            return set()  # `aws s3 ls` exits 1, silently, when the prefix is empty
        raise
    return {line.split()[-1] for line in text.splitlines() if line.strip() and not line.strip().startswith("PRE")}


def spool_history(state, config, spool, ids):
    """Spool the history files of `ids` and the node-event days that changed."""
    cluster, cloud = config["cluster"], config["cloud"]
    if ids:
        for name, text in history_files(sacct_json(ids), cluster, cloud, config.get("partitions")).items():
            spool.write("jobs", name, text)
    since = state.get("events_since") or dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")
    now = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")
    digests = state.setdefault("event_digests", {})
    for day in event_days(run_events(since)):
        text = day_events(day, cluster)
        digest = hashlib.sha1(text.encode()).hexdigest()
        if text and digests.get(day) != digest:
            spool.write("node-events", day + ".json", text)
            digests[day] = digest
    state["events_since"] = now


def history_increment(state, config, spool):
    """Spool what ended since the history watermark (new jobs, and new attempts of jobs
    already in the bucket) and the node-event days that changed; move the watermark.
    Nothing moves if anything fails before it is spooled."""
    since, seen = state["history"]
    rows = parse_sacct(run_sacct(since, END_STATES), FIELDS)
    fresh, new_since, new_seen = select_new(rows, since, seen, "End")
    spool_history(state, config, spool, [r["JobID"] for r in fresh])
    state["history"] = (new_since, new_seen)


def history_dest(config):
    return "{}/slurm/cluster={}".format(config["bucket"].rstrip("/"), config["cluster"])


def flush(config, spool, state):
    """Reconcile the bucket with all of Slurm's history; the summary dict."""
    cluster, cloud, dest = config["cluster"], config["cloud"], history_dest(config)
    summary = {
        "accounting": True,
        "jobs": 0,
        "jobs_missing": 0,
        "event_days": 0,
        "event_days_missing": 0,
        "uploaded": 0,
        "errors": [],
    }
    try:
        upload(spool, cloud, dest)  # whatever an earlier run left behind
        try:
            text = run_sacct(ALL_TIME, END_STATES, ["JobID", "Submit"])
        except RuntimeError as exc:
            if "accounting storage is disabled" not in str(exc):
                raise
            summary["accounting"] = False  # no slurmdbd: there is no history to keep
            return summary
        # First what ended since the last run: a job already in the bucket may have a
        # newer attempt, which a check of names alone would miss.
        if "history" in state:
            history_increment(state, config, spool)
        rows = parse_sacct(text, ["JobID", "Submit"])
        first = {}
        for row in rows:
            if row["JobID"] not in first or row["Submit"] < first[row["JobID"]]:
                first[row["JobID"]] = row["Submit"]
        want = {history_name(j, s): j for j, s in first.items()}
        have = bucket_names(cloud, dest, "jobs")
        missing = [j for name, j in want.items() if name not in have]
        if missing:
            for name, text in history_files(sacct_json(missing), cluster, cloud, config.get("partitions")).items():
                spool.write("jobs", name, text)
        days = event_days(run_events(ALL_TIME))
        have_days = bucket_names(cloud, dest, "node-events")
        for day in days:
            if day + ".json" not in have_days:
                text = day_events(day, cluster)
                if text:
                    spool.write("node-events", day + ".json", text)
                    state.setdefault("event_digests", {})[day] = hashlib.sha1(text.encode()).hexdigest()
        summary["uploaded"] = upload(spool, cloud, dest)
        have = bucket_names(cloud, dest, "jobs")
        have_days = bucket_names(cloud, dest, "node-events")
        summary["jobs"] = len(want)
        summary["jobs_missing"] = len([n for n in want if n not in have])
        summary["event_days"] = len(days)
        summary["event_days_missing"] = len([d for d in days if d + ".json" not in have_days])
    except (OSError, RuntimeError, ValueError) as exc:
        summary["errors"].append(str(exc))
    return summary


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--config", default=CONFIG)
    parser.add_argument("--output", default=OUTPUT)
    parser.add_argument("--state", default=STATE)
    parser.add_argument("--spool", default=SPOOL)
    parser.add_argument("--since", help="Backfill from this time (YYYY-MM-DDTHH:MM:SS); ignores the watermark")
    parser.add_argument(
        "--flush",
        action="store_true",
        help="Put all of Slurm's history in the bucket now; print a JSON summary, exit 1 if anything is missing",
    )
    args = parser.parse_args(argv)

    with open(args.config) as fh:
        config = json.load(fh)
    # One writer at a time: cron and cluster-teardown-check's --flush share the spool.
    with open(args.state + ".lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        return run(args, config)


def run(args, config):
    state = load_state(args.state)
    spool = Spool(args.spool)

    if args.flush:
        if not config.get("bucket"):
            print(json.dumps({"errors": ["no bucket in " + args.config]}))
            return 1
        summary = flush(config, spool, state)
        save_state(args.state, state)
        print(json.dumps(summary, sort_keys=True))
        return 1 if summary["errors"] or summary["jobs_missing"] or summary["event_days_missing"] else 0

    if args.since:
        state.update({"end": (args.since, set()), "start": (args.since, set())})
    if not state["end"][0]:
        # First run: start now. History before the install is a --since backfill
        # (log records) or --flush (the bucket).
        now = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")
        state.update({"end": (now, set()), "start": (now, set()), "history": (now, set())})
        save_state(args.state, state)
        return 0

    partitions = config.get("partitions", {})
    passes = [
        ("start", START_STATES, "Start", build_start_record),
        ("end", END_STATES, "End", build_record),
    ]
    if "history" not in state:
        state["history"] = (state["end"][0], set())
    lines = []
    status = 0
    try:
        fresh_by = {}
        for event, states, key, _ in passes:
            since, seen = state[event]
            rows = parse_sacct(run_sacct(since, states))
            fresh_by[event] = select_new(rows, since, seen, key)
        ids = [r["JobID"] for fresh, _, _ in fresh_by.values() for r in fresh]
        first = first_submits(ids) if ids else {}
        for event, _, _, build in passes:
            fresh, new_since, new_seen = fresh_by[event]
            lines += [
                json.dumps(build(row, config["cluster"], config["cloud"], partitions, first.get(row["JobID"])))
                for row in fresh
            ]
            state[event] = (new_since, new_seen)
        if config.get("bucket"):
            try:
                history_increment(state, config, spool)
                upload(spool, config["cloud"], history_dest(config))
            except (OSError, RuntimeError, ValueError) as exc:
                # Not spooled: the watermark stays and the next run asks again. Spooled
                # but not uploaded: the spool keeps it and the next run sends it.
                print("climorc-job-records: history: {}".format(exc), file=sys.stderr)
                status = 1
    except (OSError, RuntimeError) as exc:
        print("climorc-job-records: {}".format(exc), file=sys.stderr)
        return 1
    if lines:
        with open(args.output, "a") as fh:
            fh.write("\n".join(lines) + "\n")
    save_state(args.state, state)
    return status


if __name__ == "__main__":
    sys.exit(main())
