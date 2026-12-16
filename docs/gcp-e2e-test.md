# GCP End-to-End Test

Run this test after any change to infrastructure, blueprints, provisioning scripts, CESM
configs, or storage. It verifies the stack from a deployed cluster through CESM job
completion and object-store sync. Referenced from the test mandate in
[AGENTS.md](../AGENTS.md).

It has two parts:

1. **Smoke test** — X compset (dead components) on f19_g17: builds in about 45 s and runs in
   under a minute. It proves the plumbing, but almost none of the model.
2. **Real-compset test** — QPC6 (CAM6 aqua-planet) for one model day. **Required** after a
   fresh image or cluster; see [below](#real-compset-validation-required-for-a-fresh-imagecluster--issue-144).

Commands below use `<alias>` for the cluster's `clusters.yaml` alias and `<partition>`
for the partition under test.

## Prerequisites

```bash
climorc gcp login        # refreshes BOTH gcloud and ADC credentials
climorc doctor           # every line green
```

The cluster must already be deployed and ready: `climorc gcp cluster deploy <alias>`, then
the readiness checks in [cluster-create.md](cluster-create.md).

Every remote command runs on the controller over IAP:

```bash
climorc gcp cesm ssh -c <alias>                  # interactive shell
climorc gcp cesm ssh -c <alias> -- sinfo -s      # one command; -- passes remote flags
```

To run a script, copy it up first: `climorc gcp cesm upload -c <alias> ./e2e.sh /tmp/e2e.sh`.

## Choose the partition (and its CIME machine)

Each partition has its **own CIME machine**, which carries that partition's queue, tasks per
node and `-march`. Choosing the machine at `create_newcase` is the whole partition choice:
**no `xmlchange` of `JOB_QUEUE`/`MAX_TASKS_PER_NODE`, no `--batch-args`, no `Macros.make`
edit** (#229). The naming rule:

- the cluster's **default** partition (marked `*` in `sinfo`) is the bare `gcp-cluster-toolkit`;
- every other partition is `gcp-cluster-toolkit-<partition>`.
- CESM 2.2.0 machines insert `-cesm22`: `gcp-cluster-toolkit-cesm22[-<partition>]`.

Each family's cores/node, `-march` and RDMA flag come from `GCP_FAMILIES` in
`climorc/machines.py`; read them there rather than from a copy that can drift.

| Partition | CPU | Fabric | Notes |
|---|---|---|---|
| h4d | AMD | Cloud RDMA (irdma) | Often stocked out; check quota (see Known Issues) |
| h3  | Intel | TCP | Not offered in every zone (see Known Issues) |
| c2d | AMD | TCP | In-zone fallback for h4d; same build arch |

On a cluster whose default is h4d, the machines are therefore
`gcp-cluster-toolkit` (h4d), `gcp-cluster-toolkit-h3` and `gcp-cluster-toolkit-c2d`.
Confirm with `sinfo`; a machine that does not exist fails at `create_newcase`.

> **Never switch an existing case to another partition.** The machine (and its `-march`) is
> baked into the case and its build. To test another partition, create a new case with that
> partition's machine. An AMD (`znver3`) binary dies with `SIGILL` on Intel h3.

## Step 1: Verify the cluster

On the controller:

```bash
df -h /shared                     # ~8.7T lustre, not the root disk
mount | grep -c lustre            # 1
sinfo                             # every partition from clusters.yaml; default marked *

test ! -e /shared/cesm/CESM_INSTALL_FAILED && echo "install complete"      # #138/#141 guard
ls /shared/cesm/CESM2.1.5/CESM2.1.5/cime/scripts/create_newcase
ls /shared/cesm/CESM2.1.5/CESM2.1.5/components/cam/src/physics/clubb/constants_clubb.F90

which sync-input sync-cesm-data apply-cesm-mods cluster-teardown-check view-sync-logs
echo "$CESM_OUTPUT_BUCKET"        # this cluster's own bucket, e.g. gs://<prefix>-model-data-<alias>

# Mods defaults from clusters.yaml `cesm_mods:` (written by `cluster configure`)
grep '^export' /etc/profile.d/cesm-mods.sh
apply-cesm-mods --help | sed -n '/Configured aliases/,/^$/p'

# Vendored slurm-gcp patches, if the cluster opts into any (clusters.yaml `patches:`)
sudo grep -c 'restart=False' /slurm/scripts/slurmsync.py   # 1 when the #208 patch is live

# Teardown preflight runs, and its mandatory checks work
cluster-teardown-check --json     # "error":null; exit 0 on an idle cluster with no cases

for d in /shared/cesm/cases /shared/cesm/inputdata /shared/cesm/CESM2.1.5/bld_cases; do
  touch "$d/.w" && rm "$d/.w" && echo "writable $d"; done
```

## Step 2: Sync input data

```bash
sync-input
```

**Expected**: exit 0 and "Sync Complete". It copies whatever input this cluster's bucket
already caches; a fresh bucket may hold only a few GB, and CESM fetches anything missing
from NCAR at `case.submit` (slower, but it works). A skipped directory placeholder in the
summary is expected (see Known Issues).

## Step 3: Create, apply mods, build and submit

```bash
CIME=/shared/cesm/CESM2.1.5/CESM2.1.5/cime/scripts
MACH=gcp-cluster-toolkit-h3        # the partition's machine; see the table above
NTASKS=176                         # 2 nodes x the partition's cores/node (climorc/machines.py)
CASE=e2e_test

$CIME/create_newcase --case /shared/cesm/cases/$CASE --compset X --res f19_g17 \
    --machine $MACH --run-unsupported
cd /shared/cesm/cases/$CASE

# set_case_env.sh is NOT safe to source under `set -e`/pipefail (see Known Issues).
set +euo pipefail; source /shared/cesm/scripts/set_case_env.sh; set -uo pipefail

./xmlchange NTASKS=$NTASKS
apply-cesm-mods                    # default mods repo; prints "Mods repo: ... (deploy key secret: ...)"
./case.setup

# The machine did the partition wiring -- confirm it:
./xmlquery JOB_QUEUE --subgroup case.run     # the partition
./xmlquery MAX_MPITASKS_PER_NODE             # its cores/node
grep -o -- '-march=[^ ]*' Macros.make | sort -u   # the partition's march (climorc/machines.py)

./case.build                       # expect "MODEL BUILD HAS FINISHED SUCCESSFULLY"
./case.submit                      # submits case.run, then case.st_archive (dependency)
```

`apply-cesm-mods` always restores CAM from the stock snapshot before overlaying, so
re-running it (or switching repos with `-r <alias>`) never loses anything. The CAM tree is
**shared**, though: run `apply-cesm-mods` right before every build, so you never compile
another user's last overlay.

## Step 4: Wait for completion

Node boot takes about 2 minutes on h3/c2d; the X run itself takes under 30 s.

```bash
squeue
sacct -X -o JobID,JobName%20,Partition,State,ExitCode,Elapsed,NodeList%30 -j <run>,<archive>
```

**Expected**: `case.run` and `case.st_archive` both `COMPLETED 0:0`.

**If the job flips to PENDING or `NODE_FAIL`**, read why GCP refused the nodes:

```bash
scontrol show job <run> | grep -o 'AdminComment=.*'
sudo grep -E 'ERROR' /var/log/slurm/resume.log | tail -5
```

| AdminComment | Meaning | Action |
|---|---|---|
| `ZONE_RESOURCE_POOL_EXHAUSTED[_WITH_DETAILS]` | GCP has no stock of that type in the zone | Try another partition (new case, new machine), or later |
| `INVALID_USAGE: The network '...-rdma-net' can only provide connectivity in cluster '...'` | h4d RDMA network is pinned to one physical cluster in the zone, which is out of h4d capacity | Same as a stockout: capacity, not configuration |
| `Quota 'CPUS_PER_VM_FAMILY' exceeded` | The request exceeds the project's per-family quota | Fewer nodes, or a quota increase |

Then `scancel` the job and resume the downed nodes, or they stay `down#`:
`sudo $(which scontrol) update nodename=<nodes> state=resume`.

## Step 5: Verify the output

```bash
cd /shared/cesm/cases/$CASE
grep -c success CaseStatus                    # build, submit, run and st_archive successes
ls timing/                                    # cesm_timing.<case>.* and cesm_timing_stats.*
RUNDIR=$(./xmlquery -v RUNDIR); ARCH=$(./xmlquery -v DOUT_S_ROOT)
zgrep -h -m1 'SUCCESSFUL TERMINATION' $RUNDIR/cpl.log* $ARCH/logs/cpl.log* 2>/dev/null
ls $ARCH/rest/*/                              # restart set (absent if REST_OPTION=never)
```

`case.st_archive` moves logs and restarts from `RUNDIR` into `DOUT_S_ROOT`, so look in both.

## Step 6: Sync to GCS and verify

The teardown preflight should now flag the case as unsynced; syncing clears it.

```bash
cluster-teardown-check --json        # "safe":false, "unsynced_cases":["e2e_test"], exit 1
sync-cesm-data -c $CASE -d "E2E test"
cluster-teardown-check --json        # "safe":true, "error":null, exit 0 (if nothing else is unsynced)
```

`sync-cesm-data` prints `Data uploaded to: $CESM_OUTPUT_BUCKET/output/runs/<TIMESTAMP>-<ID>-cesm-<desc>/`.
Each sync gets its own folder; earlier runs are never overwritten.

```bash
RUN=<the "Data uploaded to" path>
gcloud storage ls "$RUN"                  # metadata.json  archive/  case/  logs/  output/
gcloud storage cat "${RUN}metadata.json"  # case_name, description, timestamp, cloud_provider
```

## Step 7: Nothing left behind

```bash
squeue -h | wc -l                 # 0
sinfo | grep -v 'idle~'           # header only once nodes power down (a few minutes)
```

### Signals reached the cloud

From your workstation, after the job finished (job records are written every 5
minutes). Read-only; `<cluster>` is the entry's `cluster_name`, `<project>` its project:

```bash
# On the controller: the collector is up and the writer has run without error
systemctl is-active otelcol-contrib slurm-exporter
sudo tail -3 /var/log/climorc/job-records.jsonl; sudo cat /var/log/climorc/job-records.err 2>/dev/null

# CaseStatus events and the job record, in Cloud Logging
gcloud logging read --project <project> --freshness 2h --limit 5 \
  'logName="projects/<project>/logs/climorc" labels.cluster="<cluster>" labels.stream="cesm_casestatus"'
gcloud logging read --project <project> --freshness 2h --limit 5 \
  'logName="projects/<project>/logs/climorc-jobs" labels.cluster="<cluster>"'
```

Slurm metrics: Metrics Explorer → PromQL, `slurm_cpus_total{cluster="<cluster>"}` returns a series.

## Step 8: Clean up

```bash
rm -rf /shared/cesm/cases/$CASE \
       /shared/cesm/CESM2.1.5/bld_cases/$CASE \
       /shared/cesm/CESM2.1.5/output/$CASE /shared/cesm/CESM2.1.5/archive/$CASE
gcloud storage rm -r "$RUN"       # optional: the synced test run
```

## Summary checklist

| # | Check | Pass criteria |
|---|-------|---------------|
| 1 | Cluster ready | Lustre ~8.7 TB; all partitions in `sinfo`; install complete, CLUBB present |
| 2 | Helpers and config | helper scripts in PATH; `CESM_OUTPUT_BUCKET` is this cluster's; mods aliases listed; patches live |
| 3 | Teardown preflight | `"error":null`, exit 0 on an idle, clean cluster |
| 4 | Input sync | `sync-input` exit 0 |
| 5 | Case on the chosen partition | `JOB_QUEUE`, tasks/node and `-march` match the partition table |
| 6 | Mods | `apply-cesm-mods` exit 0 with the expected repo and secret |
| 7 | Build | "MODEL BUILD HAS FINISHED SUCCESSFULLY" |
| 8 | Run | `case.run` and `case.st_archive` `COMPLETED 0:0`; SUCCESSFUL TERMINATION |
| 9 | Sync | preflight flags the case, `sync-cesm-data` uploads it, preflight then safe |
| 10 | Bucket | `metadata.json`, `case/`, `archive/`, `logs/`, `output/` under the run folder |
| 11 | Idle | `squeue` empty; no node stuck allocated or down |
| 12 | Signals | CaseStatus events + the test job's record in Cloud Logging; `slurm_cpus_total` in PromQL ([observability.md](observability.md)) |

## Real-compset validation (REQUIRED for a fresh image/cluster) — issue #144

The X compset leaves out CAM physics, barely touches input data and never fetches from
NCAR, so it stays green on a cluster that cannot run any real case. This is how the
incomplete boot checkout (#138/#141) and the wrong machine config (#143) went unnoticed.
After a fresh image or cluster, also run QPC6 (aqua-planet CAM6) for one model day. It
exercises the full CAM6 build (CLUBB and externals), a real `check_input_data` fetch, and
multi-node MPI.

Same flow as Steps 3–6, with:

```bash
CASE=real_e2e
# f19_f19_mg17 is all-ocean; f19_g17 has a land mask and aborts with
# "TPHYSAC error: grid contains non-ocean point".
$CIME/create_newcase --case /shared/cesm/cases/$CASE --compset QPC6 --res f19_f19_mg17 \
    --machine $MACH --run-unsupported
cd /shared/cesm/cases/$CASE
set +euo pipefail; source /shared/cesm/scripts/set_case_env.sh; set -uo pipefail
./xmlchange NTASKS=$NTASKS,STOP_OPTION=ndays,STOP_N=1,REST_OPTION=never
restore-cam && ./case.setup && ./case.build         # full CAM6 build, roughly 10-20 min
./case.submit
```

Build this case on **stock** CAM: `restore-cam` puts the CAM tree back to the stock snapshot.
Do not run `apply-cesm-mods` here. This test checks the cluster, not a mods repo, and a mods
repo whose CAM overlays add new physics or chemistry often needs its own compset or
`CAM_CONFIG_OPTS`, so stock QPC6 with those overlays can fail to compile (for example on a
module variable the stock chemistry package does not define). Step 6 already checks that
`apply-cesm-mods` fetches and applies the mods. To validate the mods themselves, build the
compset they were written for.

**Pass**: build succeeds, `case.run` `COMPLETED 0:0`, `SUCCESSFUL TERMINATION`, and no NaN
in the atmosphere log (`zcat -f $ARCH/logs/atm.log* | grep -ci '\bnan\b'` → `0`). A
one-day run writes no monthly history file; that is expected.

**h4d only — confirm the RDMA fabric was used:**

```bash
zgrep -h 'libfabric provider' $RUNDIR/cesm.log* $ARCH/logs/cesm.log* 2>/dev/null
# Expect "verbs;ofi_rxm" and NIC pinning to irdma0. h3 and c2d run over TCP.
```

## Known Issues

- **Do not let the machine running climorc sleep mid-run.** climorc holds a sleep
  inhibitor while Terraform, gcluster and Ansible run, but closing the lid still
  suspends a laptop. A suspended deploy or destroy fails on wake with cloud resources
  half-done. Re-run the same command, since all three steps are idempotent.
- **h4d capacity and quota.** h4d-standard-192 is often stocked out. Check your project's
  H4D quota (`CPUS_PER_VM_FAMILY`, per region) and the zone's stock before a multi-node
  job: a job asking for more nodes than the quota allows can never start. To test whether a zone has stock
  without a cluster, `gcloud compute instances bulk create --count=N --min-count=N` a few
  bare VMs and delete them.
- **A node powers up for 30 minutes, then `NODE_FAIL` (#4).** On images built before
  the #4 fix, a node can boot under the Packer build hostname and slurm-gcp's setup
  aborts with `node name packer-... does not start with cluster name ...`. Slurm
  requeues the job, which usually lands on a healthy node. To confirm, search the
  node's Cloud Logging entries for that message. The fix is an image rebuilt from the
  current template.
- **h3 is not in every zone.** Zones differ in which machine families they offer, and
  offerings change. `climorc gcp partitions list -z <zone>` shows what a zone offers.
- **`SIGILL` (illegal instruction)** means the binary's `-march` does not match the node CPU:
  the case was built for another partition. Create a new case with the right machine.
- **`set_case_env.sh` under `set -e`/pipefail.** Its `grep -- '--mpilib' README.case | sed`
  pipeline exits 1 for compsets without that flag (X does), which silently kills a sourcing
  script one line before its own openmpi fallback. Source it with `set +euo pipefail`.
- **`sync-input` and directory placeholders.** The zero-byte placeholder object at the
  bucket prefix root cannot be written locally, so gsutil counts a failed copy; `sync-input`
  reconciles that and still exits 0 ("Skipped N directory placeholder object(s)"). A
  non-zero exit means something real failed.
- **`cluster-teardown-check` exit 2** means a mandatory check could not run (scheduler down,
  sync tool missing or broken). It is never "safe"; read `error` in the JSON (#266).
