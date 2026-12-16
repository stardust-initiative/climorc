# AWS End-to-End Test

Run this test after any change to infrastructure, AMI provisioning, runtime scripts, CESM
configs, or storage. It verifies the entire stack from a running ParallelCluster head node
through CESM job completion and S3 sync. Referenced from the test mandate in
[AGENTS.md](../AGENTS.md). The GCP equivalent is [gcp-e2e-test.md](gcp-e2e-test.md).

**Test case**: X compset (dead components) on f19_g17 grid — builds in ~5 min (full build),
runs in ~20s once a compute node is up.

**Partitions**: the cluster's `partitions:` in clusters.yaml, one Slurm queue each, the
default first (`climorc clusters show <alias>` lists them); each type's cores are
`AWS_FAMILIES` in `climorc/machines.py`. Use the default queue: each queue has its own
node pool, so a test there won't interfere with jobs on the others.

> **No `-march` trap here (unlike GCP).** `config_compilers.xml` builds with `-march=znver3`.
> All three partitions are AMD (hpc6a = Zen 3, hpc7a = Zen 4, forward-compatible), so the
> binary runs on any of them — there is no SIGILL risk and no rebuild needed to switch
> partitions. (Contrast GCP, where the znver3 build SIGILLs on Intel h3.)

> **`sacct` needs Slurm accounting.** It works only if the cluster enables it (`slurmdbd`,
> via `enable_slurm_accounting`); otherwise it answers "Slurm accounting storage is
> disabled". The checks below use `squeue` and `CaseStatus`, which work either way.

> ⚠️ **A shared cluster may be running real jobs.** Before submitting, run `squeue`/`sinfo`
> and confirm your test won't compete with active work; pick an idle partition if
> `production` is busy.

## Prerequisites

```
aws sts get-caller-identity --profile acme   # confirm credentials
session-manager-plugin --version                 # SSM plugin installed
```

## Connecting

Interactive (SSM, keyless):

```bash
climorc aws cesm ssh        # then: sudo su - ubuntu
```

Non-interactive (for scripting checks) — run a command on the head node as `ubuntu` via SSM
`send-command` and poll `get-command-invocation`:

```bash
CID=$(aws ssm send-command --profile acme --region <region> \
  --instance-ids <HEADNODE_INSTANCE_ID> \
  --document-name AWS-RunShellScript \
  --parameters commands='["su - ubuntu -c '\''<COMMAND>'\''"]' \
  --query Command.CommandId --output text)
aws ssm get-command-invocation --profile acme --region <region> \
  --command-id "$CID" --instance-id <HEADNODE_INSTANCE_ID> \
  --query StandardOutputContent --output text
```

Find the head node:

```bash
aws ec2 describe-instances --profile acme --region <region> \
  --filters "Name=tag:parallelcluster:node-type,Values=HeadNode" \
            "Name=instance-state-name,Values=running" \
  --query "Reservations[].Instances[].InstanceId" --output text
```

## Step 1: Verify Infrastructure

On the head node (as `ubuntu`):

```bash
# FSx Lustre mount
df -h /shared                     # Expect: ~1.2T lustre filesystem
mount | grep lustre               # Expect: type lustre

# Slurm partitions
sinfo                             # Expect: production* (default), hpc7a-48xl, hpc6a-48xl

# CESM directories + installation
ls /shared/cesm/                  # Expect: CESM2.1.5 cases cime_config inputdata logs output scripts ...
ls /shared/cesm/CESM2.1.5/CESM2.1.5/cime/scripts/create_newcase  # Must exist

# Helper scripts
which sync-input sync-cesm-data apply-cesm-mods view-sync-logs snapshot-cam  # All resolve

# Batch config default queue (note: ~/.cime/config_batch.xml is a SYMLINK to the shared
# system config on AWS, so changing the system config affects all users automatically)
grep 'default="true"' ~/.cime/config_batch.xml   # Expect: production

# CAM stock snapshot present (apply-cesm-mods restores from this)
ls -lh /shared/cesm/cam-stock-snapshot.tar.gz    # Expect: ~163M

# User-writable directories
touch /shared/cesm/cases/.wtest && rm /shared/cesm/cases/.wtest        # Must succeed
touch /shared/cesm/inputdata/.wtest && rm /shared/cesm/inputdata/.wtest
```

**Expected**: Lustre at `/shared` (~1.2 TB); 3 partitions with `production` default; CESM
dirs + `create_newcase` present; all 5 helper scripts in PATH; default queue `production`;
CAM snapshot present; cases/inputdata writable.

## Step 2: Sync Input Data

```bash
sync-input
```

**Expected**: incremental `aws s3 sync` from `s3://acme-cesm-data/cesm-input` →
`/shared/cesm/inputdata`. With data already cached it prints "Input data directory already
contains data. Use --force to re-sync." (the X compset needs essentially no input anyway).

## Step 3: Create, Build, and Submit Test Case

```bash
# Create case
cd /shared/cesm/CESM2.1.5/CESM2.1.5/cime/scripts
./create_newcase --case /shared/cesm/cases/aws_e2e_test \
    --compset X --res f19_g17 \
    --mach aws-pcluster --run-unsupported
# Compset resolves to: 2000_XATM_XLND_XICE_XOCN_XROF_XGLC_XWAV

# Setup
cd /shared/cesm/cases/aws_e2e_test
apply-cesm-mods                                   # clones acme-cesm-mods, restores CAM
                                                  # from snapshot, applies overlays
source /shared/cesm/scripts/set_case_env.sh

# Configure a short test run (default PE layout for X@f19_g17 is NTASKS=192; 96 fits one node)
./xmlchange STOP_OPTION=ndays,STOP_N=1,REST_OPTION=never
# 192 = cores/node of the production queue's type (hpc7a.96xlarge; see climorc/machines.py)
./xmlchange NTASKS=96,NTHRDS=1,MAX_TASKS_PER_NODE=192,MAX_MPITASKS_PER_NODE=192

# Build (~5 min full build) and submit
./case.setup
./case.build       # Expect: "MODEL BUILD HAS FINISHED SUCCESSFULLY"
./case.submit      # submits case.run on production + case.st_archive (afterok dependency)
```

`case.submit` runs `sbatch --time 48:00:00 -p production .case.run` plus a dependent
`case.st_archive`. To use a different partition: `./case.submit --batch-args '-p hpc6a-48xl'`
(no rebuild needed — all partitions are AMD/znver3-compatible).

## Step 4: Wait for Completion

Poll `squeue` (works on every cluster). A powered-down node takes ~3 min to boot
(`CONFIGURING`), then the X compset runs in ~20s.

```bash
squeue -j <JOBID> -o "%T %M %R"   # CONFIGURING → RUNNING → (gone when done)
```

## Step 5: Verify Output

```bash
# CaseStatus is the source of truth (with Slurm accounting, `sacct -j <JOBID>` also shows COMPLETED)
tail -15 /shared/cesm/cases/aws_e2e_test/CaseStatus
# Expect: "model execution success", "case.run success", "st_archive success"

# Timing files generated
ls /shared/cesm/cases/aws_e2e_test/timing/
# Expect: cesm_timing.aws_e2e_test.<jobid>.* and cesm_timing_stats.*

# st_archive moved logs/history out of the run dir into the archive:
#   RUNDIR       = /shared/cesm/CESM2.1.5/output/aws_e2e_test/run   (namelists only)
#   DOUT_S_ROOT  = /shared/cesm/CESM2.1.5/archive/aws_e2e_test      (logs/, cpl/hist, ...)
ls /shared/cesm/CESM2.1.5/archive/aws_e2e_test/logs/   # gzipped component + cesm/cpl logs
```

> With `REST_OPTION=never` the X compset writes no restart/history `.nc` files — success is
> confirmed by `CaseStatus` + timing files + archived logs. To exercise the `.nc` output
> path, drop `REST_OPTION=never` so a restart is written into the archive.

## Step 6: Sync to S3 and Verify

```bash
sync-cesm-data -c aws_e2e_test -d "AWS E2E test"
```

**Expected**: uploads `case/`, `logs/`, and `archive/` to
`s3://acme-cesm-data/output/runs/<TIMESTAMP>-<shortid>-cesm-<DESCRIPTION>/`, writes
sibling `<run>.description.txt` and `<run>.cesm.log`, then **auto-caches inputdata back to
S3** (`sync-input --upload`, ~2–3 min). The script prints the exact run folder.

```bash
# From your workstation (or head node)
aws s3 ls --profile acme --recursive \
  s3://acme-cesm-data/output/runs/<RUN_FOLDER>/
# Expect: case/ (incl. timing/), logs/, archive/logs/
```

## Step 7: Verify No Jobs Left Running

```bash
squeue -u ubuntu                  # no aws_e2e jobs
sinfo -p production               # your node returns to idle, then idle~ (powered down)
```

### Signals reached the cloud

After the job finished (job records are written every 5 minutes; they need Slurm
accounting). Read-only; `<cluster>` is the entry's `cluster_name`:

```bash
# On the head node: the collector is up and the writer has run without error
systemctl is-active otelcol-contrib slurm-exporter
sudo tail -3 /var/log/climorc/job-records.jsonl; sudo cat /var/log/climorc/job-records.err 2>/dev/null

# From your workstation: the job record and CESM events in CloudWatch Logs
aws logs tail /climorc/<cluster>/jobs --since 2h
aws logs tail /climorc/<cluster>/cesm --since 2h | head
```

Slurm metrics: query the workspace (Terraform output `observability.prometheus_query_url`)
for `slurm_cpus_total{cluster="<cluster>"}`, e.g. with `awscurl --service aps`.

## Step 8: Clean Up

```bash
# On the head node — local dirs
rm -rf /shared/cesm/cases/aws_e2e_test \
       /shared/cesm/bld_cases/aws_e2e_test \
       /shared/cesm/CESM2.1.5/output/aws_e2e_test \
       /shared/cesm/CESM2.1.5/archive/aws_e2e_test

# From your workstation — S3 artifacts (folder + 2 sibling marker files)
aws s3 rm --profile acme --recursive \
  s3://acme-cesm-data/output/runs/<RUN_FOLDER>/
aws s3 rm --profile acme s3://acme-cesm-data/output/runs/<RUN_FOLDER>.description.txt
aws s3 rm --profile acme s3://acme-cesm-data/output/runs/<RUN_FOLDER>.cesm.log
```

## Summary Checklist

| # | Check | Pass Criteria |
|---|-------|---------------|
| 1 | FSx mounted | `/shared` type lustre, ~1.2 TB |
| 2 | Slurm partitions | production* (default), hpc7a-48xl, hpc6a-48xl |
| 3 | CESM install | `create_newcase` present, all `/shared/cesm/` dirs exist |
| 4 | Helper scripts in PATH | sync-input, sync-cesm-data, apply-cesm-mods, view-sync-logs, snapshot-cam |
| 5 | Batch config | Default queue `production` (config is a symlink to shared) |
| 6 | Dirs writable | touch test in cases/, inputdata/ succeeds |
| 7 | Input sync | incremental sync from S3 (or "already contains data") |
| 8 | apply-cesm-mods | clones repo, restores CAM, applies overlays |
| 9 | Build | "MODEL BUILD HAS FINISHED SUCCESSFULLY" (~5 min) |
| 10 | Job runs | CaseStatus `model execution success` (node boot ~3 min + run ~20s) |
| 11 | Archive | logs/ + hist dirs under DOUT_S_ROOT; timing files in case |
| 12 | S3 sync | run folder with case/, logs/, archive/ + input re-cached |
| 13 | No jobs left | squeue empty, node returns to idle~ |
| 13b | Signals | job record in `/climorc/<cluster>/jobs`; CESM events in `/climorc/<cluster>/cesm`; `slurm_cpus_total` in the workspace ([observability.md](observability.md)) |
| 14 | Cleanup | local dirs + S3 folder/markers removed |

## Known Issues / Notes

- **`sacct` only with Slurm accounting** (#111): clusters without it rely on `squeue` +
  `CaseStatus`, which the steps above use.
- **No arch/SIGILL concern**: all partitions are AMD and the build is `-march=znver3`;
  switching partitions needs no rebuild (unlike GCP).
- **Node spin-up delay**: first job waits ~3 min for a compute node to boot from powered-down.
- **`xmllint not found` warnings**: cosmetic — `xmllint` isn't installed, CESM skips XML
  validation and proceeds normally.
- **`env_mach_specific.xml already exists`** during `case.setup`: harmless; setup still
  writes the batch scripts.
- **sync-cesm-data uploads the whole case dir**, including `.cesm-mods/.git/` — expect many
  small git objects in `case/` on S3.
