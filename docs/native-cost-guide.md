# Cost Monitoring — User Guide (native billing + per-job)

How to see **cloud spend, per-cluster cost, and per-resource cost** using each cloud's
**native** cost tools, plus **per-job cost** from the cluster's job records. There is no
custom billing pipeline to run.

## The model

| View | Where | How it's attributed |
|---|---|---|
| **Cloud spend** (total) | AWS **Cost Explorer** · GCP **Billing Reports** | — |
| **Per-cluster cost** | same, grouped by the cluster **tag/label** | the `Cluster` tag (AWS) / `cluster` label (GCP) on resources |
| **Per-resource cost** (storage / network / compute) | same, grouped by **Service** | the cloud's own service taxonomy |
| **Budgets / alerts** | AWS **Budgets** · GCP **Billing budgets** | filtered by the same tag/label |
| **Per-job cost** | the cluster's **job records** (Cloud Logging / CloudWatch Logs) | `node_seconds` × the instance type's rate |

**Why native:** Cost Explorer and Billing Reports already compute cloud/cluster/per-resource
spend, always-on and free, so they are the dashboard for a long-running cluster's spend.
The only thing no cloud tool does is per-Slurm-job cost; for that every cluster emits one
job record per job ([observability.md](observability.md#job-records)).

## How attribution is wired (tags/labels)

Cost is grouped per-cluster by a **cost-allocation tag** (AWS) / **label** (GCP) whose value
is the cluster name. The cloud only sees this if the resource **carries** the tag, so
completeness depends on tagging:

| Resource | AWS `Cluster` tag | GCP `cluster` label |
|---|---|---|
| **Compute** (nodes) | ✅ set by ParallelCluster | ✅ set on nodesets in the blueprint |
| **Storage** (S3/GCS buckets, FSx/Lustre) | ❌ not tagged yet | ❌ not labeled yet |
| **Networking** (VPC) | shared across clusters (per-region) | shared across clusters (per-region) |

So today, **compute** attributes cleanly per cluster; **storage** lands in `unattributed`
until the tag/label is added (a Terraform change, see below); **networking** is
genuinely shared infra (one VPC per region), so treat it as regional overhead, not per-cluster.

---

## AWS — viewing cost (Cost Explorer + Budgets)

**One-time:** Billing → **Cost allocation tags** → activate **`Cluster`** (and any others you
tag by). Until activated, you can't group by it. Takes ~24h to start showing.

**Per-cluster cost:**
1. Billing → **Cost Explorer** → set the date range (top right).
2. **Group by → Tag → `Cluster`**. Each cluster is a series; `No Cluster` = untagged (storage today).
3. Switch the chart to **Monthly/Daily** as needed.

**Per-resource cost:**
- **Group by → Service** → EC2, S3, FSx, VPC/Data Transfer, etc. — this is your storage vs
  compute vs network split.
- To see a *single cluster's* resource breakdown: add **Filter → Tag → Cluster = <name>**,
  then **Group by → Service**.

**Budgets/alerts:** Billing → **Budgets** → Create → Cost budget → filter **Tag = Cluster**,
set a monthly amount + alert thresholds (email/SNS). (These are also created by
`aws/cost-monitoring/modules/budget` if you'd rather manage them in Terraform.)

---

## GCP — viewing cost (Billing Reports + Budgets)

**One-time:** labels are already the mechanism — no activation needed, but make sure resources
carry the `cluster` label (compute does; storage doesn't yet).

**Per-cluster cost:**
1. **Billing → Reports**.
2. **Group by → Label → `cluster`**. Set the time range. Each cluster is a series.

**Per-resource cost:**
- **Group by → Service** (Compute Engine, Cloud Storage, Networking, …) — storage vs compute
  vs network. Add **Filter → Label: cluster = <name>** for one cluster's breakdown.
- Drill further with **Group by → SKU** for exact line items.

**Looker Studio (optional):** for a saved/shareable dashboard, link the **Detailed usage cost**
export to a BigQuery dataset (Billing → Billing export) and use the Google-provided **Billing
Report** Looker Studio template. Not required — the Reports console covers day-to-day.

**Budgets/alerts:** Billing → **Budgets & alerts** → Create → scope to the project, filter
**Label: cluster = <name>**, set amount + thresholds → Pub/Sub or email. (Also available as
`gcp/cost-monitoring/modules/budget`.)

---

## Per-job cost

Each cluster writes one JSON record per finished Slurm job (`partition`, `instance_type`,
`user`, `elapsed_s`, `alloc_nodes`, `node_seconds`, `state`, …) to Cloud Logging (log
`climorc-jobs`) or CloudWatch Logs (`/climorc/<cluster>/jobs`). Per-job compute cost is
`node_seconds / 3600 × the instance type's hourly rate`, priced when you query, so nothing
goes stale when prices change. It is an *estimate* (compute only, on-demand rates), always
less than the cluster's billed total. Query examples: [observability.md](observability.md#looking-at-it).

**Requirements:** Slurm accounting (GCP clusters have it; on AWS set `accounting: true` on
the cluster). Records start when `climorc <cloud> cluster configure` installs the writer;
backfill earlier jobs with `sudo climorc-job-records --since <time>` on the controller.

## Making per-cluster attribution complete (optional Terraform)

To pull storage into the per-cluster totals, add the cluster tag/label to the storage
resources in Terraform and re-apply:
- **AWS:** tag the S3 data buckets + FSx with `Cluster = <name>`.
- **GCP:** add the `cluster` label to the GCS buckets (and Lustre if applicable).

Networking stays shared (per-region VPC) — report it as regional overhead rather than forcing
it onto one cluster.
