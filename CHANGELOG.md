# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.1.0] - 2026-12-03

First public release. climorc grew out of an internal tool that ran CESM production
workloads on AWS and GCP; this release is that tool with every organization-specific
value moved into user configuration. Issue numbers such as `#208` in code comments
refer to that pre-release tracker.

### Added

- `climorc {aws,gcp} cluster` — cluster lifecycle (deploy, configure, status, destroy)
  on AWS ParallelCluster and GCP Cluster Toolkit, with a teardown preflight that refuses
  to destroy a cluster with active jobs or unsynced output.
- `climorc clusters` — a single `clusters.yaml` registry from which climorc renders each
  cluster's Terraform root, gcluster blueprint and Ansible inventory (`list`, `show`,
  `render`, `add`, `discover`, `retired`).
- `climorc {aws,gcp} cesm` — connect to clusters (SSM / IAP), case status, task-count
  suggestions, data upload and download.
- `climorc {aws,gcp} ws` — analysis workstations with object-store mounts.
- `climorc {aws,gcp} image` — Packer image builds; `climorc {aws,gcp} deploy-key` for
  private CESM mods repositories.
- `climorc bucket-sync`, `climorc cost` and `climorc observe` — cross-cloud output
  consolidation, per-job cost attribution, and the ClickHouse + Grafana observability
  stack.
- `climorc doctor` — local environment preflight with `--fix`.
- Ansible configuration layer for CESM 2.1.5 and 2.2.0 side by side, cluster helper
  scripts (`apply-cesm-mods`, `sync-cesm-data`, …), and vendored slurm-gcp patches.
