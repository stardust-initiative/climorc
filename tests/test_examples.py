"""The shipped examples are placeholder templates: filled in, they must just work.

climorc never loads them (no registry means no clusters), so nothing else in the suite
parses them, and they could rot onto a stale schema unnoticed, as the cluster example
once did (#240). These tests fill every placeholder with fictional values and run the
result through the same paths a real registry takes.
"""

import re
from pathlib import Path

import pytest
import yaml

from climorc import registry, workspace

ROOT = Path(__file__).resolve().parents[1]

#: Every placeholder an example may use, and a fictional value for it. A new
#: placeholder must be added here; the tests fail until it is.
FILL = {
    "<org>": "acme",
    "<gcp-project-id>": "acme-proj",
    "<aws-profile>": "acme",
    "<alias>": "demo",
    "<zone>": "xx-west1-b",
    "<family>": "h4d",
    "<availability-zone>": "xx-north-1b",
    "<instance-type>": "hpc7a.96xlarge",
    "<another-instance-type>": "hpc6a.48xlarge",
    "<account-id>": "ACCOUNT_ID",
    "<pcluster-api-role>": "pcluster-api-role",
    "<sink-bucket>": "model-data-xxw1",
    "<other-bucket>": "team-b-data",
    "<bucket>": "model-data-xxn1",
    "<job>": "aws-demo",
    "<another-job>": "gcp-demo",
}

_PLACEHOLDER = re.compile(r"<[a-z][a-z0-9-]*>")


def _filled(name: str) -> str:
    """The example with its placeholders filled. Comments keep theirs: they are prose."""
    out = []
    for line in (ROOT / name).read_text().splitlines():
        code, hash_, comment = line.partition(" #") if not line.lstrip().startswith("#") else ("", "", line)
        for key, value in FILL.items():
            code = code.replace(key, value)
        left = _PLACEHOLDER.findall(code)
        assert not left, f"{name}: no FILL value for {left} in: {line.strip()}"
        out.append(code + hash_ + comment)
    return "\n".join(out) + "\n"


@pytest.mark.parametrize("name", ["clusters.yaml.example", "bucket-sync.yaml.example"])
def test_every_placeholder_in_the_example_is_known(name):
    _filled(name)


def test_the_filled_cluster_example_derives_and_renders(tmp_path, monkeypatch):
    monkeypatch.setenv("CLIMORC_WORKSPACE", str(tmp_path))
    data = yaml.safe_load(_filled("clusters.yaml.example"))
    prefix = data["prefix"]

    gcp = data["gcp"]["clusters"]
    aws = data["aws"]["clusters"]
    assert gcp and aws, "the example shows one cluster per cloud"
    for alias, entry in gcp.items():
        assert registry.is_derivable(entry), f"gcp/{alias} is not in the derived form"
        cfg = registry.normalize_gcp(
            alias, entry, prefix=prefix, project=data["gcp"]["project"], naming=registry.naming_of(data)
        )
        dep = workspace.render_deployment(cfg, prefix=prefix)
        assert (dep / "blueprints" / "cesm-slurm.yaml").is_file()
        assert [p for p in dep.rglob("*") if p.is_symlink() and not p.exists()] == []
    for alias, entry in aws.items():
        assert registry.is_derivable(entry), f"aws/{alias} is not in the derived form"
        cfg = registry.normalize_aws(
            alias, entry, prefix=prefix, profile=data["aws"]["profile"], naming=registry.naming_of(data)
        )
        dep = workspace.render_deployment(cfg, prefix=prefix)
        assert (dep / "terraform.tfvars").is_file()


def test_the_filled_cluster_example_loads_as_a_registry(tmp_path, monkeypatch):
    import importlib

    import climorc.config as cfg

    path = tmp_path / "clusters.yaml"
    path.write_text(_filled("clusters.yaml.example"))
    monkeypatch.setenv("CLIMORC_CLUSTERS_FILE", str(path))
    try:
        importlib.reload(cfg)
        assert list(cfg.GCPSettings(_env_file=None).cluster_configs) == ["demo"]
        assert list(cfg.AWSSettings(_env_file=None).cluster_configs) == ["demo"]
    finally:
        monkeypatch.delenv("CLIMORC_CLUSTERS_FILE", raising=False)
        importlib.reload(cfg)


def test_the_filled_bucket_sync_example_loads(tmp_path, monkeypatch):
    import importlib

    import climorc.config as cfg

    path = tmp_path / "bucket-sync.yaml"
    path.write_text(_filled("bucket-sync.yaml.example"))
    monkeypatch.setenv("CLIMORC_BUCKET_SYNC_FILE", str(path))
    try:
        importlib.reload(cfg)
        jobs = cfg.SyncSettings(_env_file=None).sync_jobs
        assert set(jobs) == {"aws-demo", "gcp-demo"}
        assert all("{prefix}" not in j["description"] for j in jobs.values())
    finally:
        monkeypatch.delenv("CLIMORC_BUCKET_SYNC_FILE", raising=False)
        importlib.reload(cfg)


@pytest.mark.parametrize("name", ["clusters.yaml.example", "bucket-sync.yaml.example"])
def test_the_example_is_never_loaded(name, tmp_path, monkeypatch):
    """A placeholder template that climorc fell back to would 'work' with fake zones."""
    import shutil

    from climorc import config

    shutil.copy(ROOT / name, tmp_path / name)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("CLIMORC_HOME", str(tmp_path))
    monkeypatch.delenv("CLIMORC_CLUSTERS_FILE", raising=False)
    monkeypatch.delenv("CLIMORC_BUCKET_SYNC_FILE", raising=False)
    assert config._load_clusters() == {}
    assert config.bucket_sync_file() is None
