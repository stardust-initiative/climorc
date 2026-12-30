# Cost: how a job's and a cluster's cost is worked out

climorc keeps the data a cost is computed from. It does not store prices. Every
number below is computed when it is read, from three inputs:

| Input | What it is | Where it lives |
|---|---|---|
| **Node time** | how long each job attempt held how many nodes of which type, from Slurm accounting | the job history in the cluster's data bucket, and the job records log ([observability.md](observability.md#job-records)) |
| **Rates** | the on-demand price of each instance type and each fixed resource | the cloud's price list, read when the cost is computed |
| **The bill** | what the cloud charged, by resource | Cost Explorer / Billing Reports, filtered by the cluster's tag or label |

They give three numbers, and every cost question is one of them or the gap between
two of them:

| Number | Formula | Covers | Accuracy |
|---|---|---|---|
| **Job cost** (estimated) | node-seconds ÷ 3600 × the instance type's $/h | the compute nodes while a job held them | exact for the time Slurm records, at list price |
| **Cluster cost** (estimated) | the sum of its job costs + its fixed resources × their rates | everything the cluster runs, at list price | misses node boot and idle time and the small charges (below) |
| **Cluster cost** (billed) | the cloud's bill for resources carrying the cluster's tag/label | what was actually charged, after discounts | complete for what is tagged; a day late |

Prices stay out of the data on purpose. A record never goes stale when a price
changes, and a negotiated rate or a different price list can be applied to the
whole history later.

## Job cost

### The formula

```
job cost = Σ over the job's attempts ( node_seconds ÷ 3600 × usd_per_hour(instance_type) )
node_seconds (one attempt) = elapsed_s × allocated nodes
```

- **Every attempt counts.** A job that Slurm requeues (a node failed, a node never
  booted) gets a new attempt, and the cloud billed the old one too. The job history
  has one row per attempt in `job_attempts`; the job records log has one `end`
  record per attempt.
- **A job that never started costs nothing.** A job cancelled while pending, or
  failed before any node was allocated, has no node time. It is still in the
  history, with no start time and `node_seconds` 0.
- **Cancelled and failed attempts cost what they ran.** Their node time is billed
  like any other.
- **The rate is the one for the job's instance type**, recorded on every job as
  `instance_type`, in the cluster's region.

### Where the rate comes from

| Cloud | Source | How |
|---|---|---|
| AWS | the [Price List API](https://docs.aws.amazon.com/awsaccountbilling/latest/aboutv2/price-changes.html) (`aws pricing get-products`, service `AmazonEC2`) | the on-demand price for `instanceType`, `regionCode`, `operatingSystem=Linux`, `tenancy=Shared`, `preInstalledSw=NA`, `capacitystatus=Used` |
| GCP | the [Cloud Billing Catalog](https://cloud.google.com/billing/docs/how-to/get-pricing-information-api) (Compute Engine SKUs) | GCP prices a machine by its parts: vCPUs × the family's "Instance Core running in &lt;region&gt;" on-demand SKU + GiB × its "Instance Ram" SKU. A machine type is not itself a SKU |

Write the source and the date next to any rate you use: list prices change, and a
number without its rate cannot be checked. If an instance type has no rate, report
its node-hours unpriced rather than guessing.

### A worked example

A CESM `case.run` job on 4 nodes of an instance type listed at **$7.7252/h**. Its
first attempt lost a node 31 seconds in and was requeued; the second ran to the
end.

| Attempt | State | Elapsed | Nodes | Node-seconds | Cost |
|---|---|---|---|---|---|
| 1 | `NODE_FAIL` | 31 s | 4 | 124 | 124 ÷ 3600 × 7.7252 = **$0.27** |
| 2 | `COMPLETED` | 10,940 s (3 h 2 min) | 4 | 43,760 | 43,760 ÷ 3600 × 7.7252 = **$93.90** |
| Job | | | | 43,884 (12.19 node-hours) | **$94.17** |

The 108 seconds between the attempts, while the nodes were replaced, are not in
either attempt. The job's short-term archive job (`st_archive`, one node for a few
seconds) is a separate job with its own cost, here $0.02.

### Cost per simulated year

CESM reports throughput as SYPD, simulated years per wall-clock day. At a constant
node count:

```
cost per simulated year = nodes × usd_per_hour × 24 ÷ SYPD
```

The job above ran at 7.92 SYPD: 4 × 7.7252 × 24 ÷ 7.92 = **$93.64** per simulated
year. It was a one-year segment, so that is close to its $94.17; the difference is
the failed attempt and the start-up and shut-down time SYPD leaves out. A case's
whole cost is the sum over its segments (one job per `RESUBMIT`): the case this job
belongs to ran 8 one-year segments for $753.24, about $94.15 per simulated year.

### A running job

A job still running has its `start` record (nodes, instance type, start time) but
no `end` yet.

```
cost so far  = nodes × usd_per_hour × (now − start) ÷ 3600 + earlier attempts
cost at end  = cost so far + nodes × usd_per_hour × the time left
```

The time left is the model days still to run ÷ the recent speed, from the coupler's
progress lines (`cesm_progress`). A job whose cluster was lost mid-run cost up to
its last progress line: nodes × rate × (last progress line − `start`).

### What a job's cost leaves out

| Not in it | Why | Who pays it |
|---|---|---|
| **Node boot** | Slurm's start time is when the nodes are up. The minutes a cloud node takes to boot before that are billed but not recorded | the cluster |
| **Idle nodes** | a node stays up after its job until Slurm's suspend timeout powers it down, in case another job wants it | the cluster |
| **The controller, storage, network** | shared by every job | the cluster |
| **Discounts** | the rate is list price; savings plans, committed use and credits lower the bill | — |

So a job's cost is the compute it used, at list price. It is the right number for
comparing jobs, cases, users and partitions with each other. It is not what the
cloud charged for that job: for that see [the bill, per job](#next-the-bill-per-job).

### Querying it

The job history is queryable with no cluster running ([observability.md](observability.md#job-history-the-full-slurm-accounting-data-kept-for-good)).
Put the rates in the query, so the same history can be priced again.

**AWS (Athena, workgroup `climorc-job-history`):**

```sql
WITH rates(instance_type, usd_per_hour) AS (
  VALUES ('hpc7a.96xlarge', 7.7252)            -- AWS Price List, on-demand, <region>, <date>
)
SELECT a.job_key, max(a.case_name) AS case_name, max(a.user_name) AS user_name,
       count(*) AS attempts,
       round(sum(a.node_seconds) / 3600.0, 2) AS node_hours,
       round(sum(a.node_seconds / 3600.0 * r.usd_per_hour), 2) AS est_usd
FROM climorc_job_history.job_attempts a
LEFT JOIN rates r ON r.instance_type = a.instance_type
WHERE a.cluster = '<cluster>' AND a.end_time >= TIMESTAMP '2026-08-01 00:00:00'
GROUP BY a.job_key
ORDER BY est_usd DESC
```

**GCP (BigQuery, dataset `climorc_job_history_<location>`):**

```sql
WITH rates AS (
  SELECT * FROM UNNEST([
    STRUCT('h4d-standard-192' AS instance_type, 8.4035 AS usd_per_hour)  -- Billing Catalog, <region>, <date>
  ])
)
SELECT a.job_key, ANY_VALUE(a.case_name) AS case_name, ANY_VALUE(a.user_name) AS user_name,
       COUNT(*) AS attempts,
       ROUND(SUM(a.node_seconds) / 3600, 2) AS node_hours,
       ROUND(SUM(a.node_seconds / 3600 * r.usd_per_hour), 2) AS est_usd
FROM `<project>.climorc_job_history_<location>.job_attempts` a
LEFT JOIN rates r USING (instance_type)
WHERE a.cluster = '<cluster>' AND a.end_time >= TIMESTAMP '2026-08-01'
GROUP BY a.job_key
ORDER BY est_usd DESC
```

Group by `case_name`, `user_name`, `partition` (quote it as `` `partition` `` in
BigQuery, where it is a reserved word) or the month of `end_time` instead of
`job_key` for those breakdowns. A row whose `est_usd` is NULL has no rate: add one.

The job records log answers the same questions for its retention period (400 days),
from the `end` records' `node_seconds` and `instance_type`; the history has no
such limit and also outlives the cluster.

## Cluster cost

### The formula

```
cluster cost = Σ job costs                                   (compute while jobs ran)
             + Σ fixed resources × their rate × time up      (what runs with no jobs)
             + what neither covers                           (boot, idle, small charges)
```

The fixed resources are what climorc deploys for a cluster. Each has a simple rate:

| Resource | AWS | GCP | Rate unit |
|---|---|---|---|
| Controller / head node | EC2 instance (`controller:` in clusters.yaml) | Compute Engine VM | $/h, all the time it is up |
| Its boot disk | EBS gp3 | Persistent Disk | $/GB-month |
| Lustre (`/shared`) | FSx for Lustre, Persistent 2 | Managed Lustre | $/GB-month at its throughput tier |
| Slurm accounting | RDS MySQL `db.t4g.micro` + its storage (`accounting: true`) | none: on the controller | $/h + $/GB-month |
| Outbound network | NAT gateway | Cloud NAT, if enabled | $/h + $/GB processed |
| Public IPv4 addresses | per address | per address in use | $/h |
| Data bucket | S3 Standard | GCS (Coldline after 365 days for `output/runs/`) | $/GB-month of what it holds |
| Logs and metrics | CloudWatch | Cloud Logging and Monitoring | by volume ([observability.md](observability.md#cost)) |

The data bucket is the one fixed cost that grows: model output accumulates in it,
and it stays when the cluster is destroyed. Everything else stops when the cluster
does.

### A worked example

One AWS cluster's fixed resources for a month (730 hours), at list prices in one
region (December 2026):

| Resource | Size | Rate | Month |
|---|---|---|---|
| Head node | c5.2xlarge | $0.364/h × 730 h | $265.72 |
| Head node disk | 200 GB gp3 | $0.0836/GB-mo | $16.72 |
| Lustre | 1,200 GB, Persistent 2, 250 MB/s/TiB | $0.218/GB-mo | $261.60 |
| NAT gateway | under 5 GB a month | $0.046/h × 730 h + $0.046/GB | $33.81 |
| Slurm accounting | db.t4g.micro, 20 GB | $0.016/h × 730 h + $0.12/GB-mo | $14.08 |
| Public IPv4 | 2 addresses | $0.005/h × 730 h each | $7.30 |
| Data bucket | 21 TB | $0.023/GB-mo | $483.00 |
| **Fixed** | | | **$1,082** |

Over five months its jobs used 10,493 node-hours, $81,059 at list price, against
$4,352 of fixed cost in the same period (the bucket grew from 7 to 21 TB over it).
Compute was 95% of the total; the rest was flat whatever the cluster ran. On a
quiet cluster the proportions turn round: the fixed cost is paid whether or not
anyone submits a job.

### What the estimate leaves out

- **Boot and idle node time** (see [above](#what-a-jobs-cost-leaves-out)). It is
  in the bill, and the gap between billed and estimated compute measures it.
- **Small charges**: S3/GCS requests and retrieval, data transfer out, snapshots,
  CloudWatch metrics, DNS. Usually a few percent.
- **Discounts and credits.** The estimate is at list price, so with a discount it
  is an upper bound.

## The bill

The billed cost is the cloud's own number. Nothing in climorc computes it; climorc
labels what it creates so the bill can be filtered by cluster.

### Labels

Every resource climorc creates carries the same set, on both clouds (AWS tags are
capitalised, GCP labels lower-case):

| AWS tag | GCP label | Value | Set on |
|---|---|---|---|
| `Cluster` | `cluster` | the cluster name, e.g. `cesm-euw4b` | everything that belongs to one cluster (GCP's controller: `ghpc_deployment`, below) |
| `Component` | `component` | what it is: `compute`, `controller`, `storage`, `network`, `accounting`, `observability`, `access`, `iam`, `security`, `ui`, `image`, `job-history`, `cost`, `pcluster-api`, `workstation` | every resource that has a component |
| `Environment` | `environment` | `prod` or `dev` | cluster resources |
| `Project` | `project` | `cesm-hpc` (`climorc-job-history`, `workstations` for those roots) | everything |
| `ManagedBy` | `managed-by` | `terraform` (`packer` on images) | everything |

Where each comes from:

- **AWS, Terraform:** the cluster root's provider `default_tags` (`Cluster`,
  `Project`, `Environment`, `ManagedBy`) reach every resource it creates, and each
  module adds its `Component`. The other roots (`job-history`, `pcluster-api`,
  `aws-cost-*`) set their own `default_tags`.
- **AWS, ParallelCluster:** the cluster config's `Tags:` (`Cluster`, `Project`,
  `Environment`, `ManagedBy`) reach the head node, compute nodes, their volumes and
  a ParallelCluster-created FSx. ParallelCluster adds `parallelcluster:node-type`
  (`HeadNode`, `Compute`), which serves as their component. A tag change there needs
  a cluster update, so its set is kept as it is.
- **GCP, Terraform:** the cluster root's provider `default_labels`.
- **GCP, gcluster:** climorc renders the full set, with its `component`, onto every
  nodeset (compute nodes) and the Lustre instance. The **controller** is the
  exception: its labels are part of its instance template, and a new template
  replaces the controller of a running cluster, so climorc leaves them as they
  are. It is named by the labels the Toolkit puts on everything it deploys,
  `ghpc_deployment` (the cluster name) and `ghpc_role`, and by slurm-gcp's
  `slurm_cluster_name` and `slurm_instance_role=controller`. **To group GCP cost by
  cluster, take `cluster`, else `ghpc_deployment`.**
- **Images:** Packer tags the AMI and its snapshots, or labels the GCP image, with
  `Component=image`.

What cannot carry a label is billed unattributed. That is GCP's VPC, router, Cloud
NAT and firewall rules, and AWS's IAM roles, which cost nothing. The shared
per-region network of GCP is regional overhead, not one cluster's cost. On AWS a
cluster's VPC, NAT gateway and addresses are its own and carry its `Cluster` tag.
A resource created before these labels were added gets them at its cluster's next
deploy.

### AWS: Cost Explorer

1. **Once:** Billing → **Cost allocation tags** → activate **`Cluster`**. It takes
   about a day to show, and applies from then on.
2. **Per cluster:** Cost Explorer → **Group by → Tag → `Cluster`**.
3. **One cluster by resource:** **Filter → Tag → Cluster = &lt;name&gt;**, then
   **Group by → Service** (EC2, S3, FSx, …).

From the CLI: `aws ce get-cost-and-usage --metrics UnblendedCost --filter
'{"Tags":{"Key":"Cluster","Values":["<cluster>"]}}' --group-by
Type=DIMENSION,Key=SERVICE` (needs `ce:GetCostAndUsage`, which an organization's
service control policy may deny to member accounts).

### GCP: Billing Reports

1. **Per cluster:** Billing → **Reports** → **Group by → Label → `cluster`**.
2. **One cluster by resource:** **Filter → Label: cluster = &lt;name&gt;**, then
   **Group by → Service**, or **SKU** for line items.

Labels need no activation. For SQL over the bill, export it to BigQuery (Billing →
Billing export): it is the only place GCP exports a resource-level bill.

### Budgets

`climorc tf apply <cloud>-cost-<alias>` deploys a budget on the cluster's tag or
label that emails at its thresholds (`{aws,gcp}/cost-monitoring/deployments/cluster`,
amount and recipients in `terraform/<cloud>-cost/terraform.tfvars`). Because it
filters on the tag/label, it sees everything that carries it (see [Labels](#labels)).

## Reading billed against estimated

Compare the bill's **compute** service (EC2 / Compute Engine) for a window with the
sum of the job costs for the same window:

| Gap | Meaning |
|---|---|
| billed compute > estimated, by a few to 20 percent | node boot and idle time, and the controller. Normal |
| billed compute far above estimated | nodes kept up with no jobs (a long suspend timeout, a stuck node, a workstation tagged with the cluster), or jobs missing from the history |
| billed compute below estimated | a discount, savings plan or credits: the estimate is an upper bound |

The remaining services (storage, network, the database) are the fixed cost, and
can be checked line by line against the fixed-resource table.

## Next: the bill, per job

The estimates above use list prices, and leave boot and idle time with the cluster.
Each cloud can export its bill hour by hour with the resource that incurred each
line, and the job history records which nodes each attempt held and when. Matching
the two gives each job the cost the cloud actually charged for its nodes, with
discounts, and leaves the rest (boot, idle, controller, storage) as the cluster's
measured overhead:

| Cloud | Export | Lands in |
|---|---|---|
| AWS | Data Exports, CUR 2.0, with resource IDs | S3, read with Athena next to the job history |
| GCP | Detailed usage cost export | BigQuery only |

Setting the exports up needs a billing administrator on each cloud. It is tracked in
[#24](https://github.com/stardust-initiative/climorc/issues/24).
