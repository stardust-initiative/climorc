# extras/

Terraform files a cluster can opt into by name, without changing the shared
templates every cluster uses. A `clusters.yaml` entry lists them under
`extra_files:`, and the renderer links each one into that cluster's root:

```yaml
my-cluster:
  zone: <zone>
  extra_files: [moved.tf]
```

The typical use is a one-time state migration: a `moved` block telling Terraform
that a resource was renamed rather than replaced. Naming a file that is not here is
an error, never a skip, because a root rendered without a needed `moved` block plans
destroy + create. Delete such a file, and the entries naming it, once every cluster
that needed it has applied it.

Every file in this directory ships in the wheel (pyproject `force-include`).
