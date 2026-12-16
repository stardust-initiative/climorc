"""AWS settings that used to be `tfvars:`, now registry keys or derived (and `clusters` edits)."""

import pytest

from climorc import discovery, registry, workspace


def _aws(alias="a", **entry):
    return registry.normalize_aws(
        alias, {"zone": "xx-north-1b", "compute": "hpc7a.96xlarge", **entry}, prefix="p", profile="prof"
    )


def test_keys_map_to_terraform_inputs():
    cfg = _aws(controller="t3.xlarge", lustre_size=2400, image="ami-1", accounting=True, secrets=["extra"])
    values = workspace.aws_tfvars(cfg, prefix="p")
    assert values["head_node_instance_type"] == "t3.xlarge"
    assert values["fsx_storage_capacity"] == 2400
    assert values["custom_ami_id"] == "ami-1"
    assert values["create_accounting_db"] is values["enable_slurm_accounting"] is True
    assert values["secret_names"] == ["clickhouse-credentials", "extra"]


def test_unset_keys_leave_terraform_defaults_alone():
    values = workspace.aws_tfvars(_aws(), prefix="p")
    for tf in ("head_node_instance_type", "fsx_storage_capacity", "custom_ami_id", "create_accounting_db"):
        assert tf not in values
    assert "pcluster_role_arn" not in values  # Terraform reads it from the API stack


def test_secret_names_start_with_the_cesm_mods_deploy_keys():
    mods = {
        "gh_org": "o",
        "repo": "r",
        "secret": "deploy",
        "aliases": {"x": {"url": "u", "secret": "x-key"}, "y": {"url": "v"}},
    }
    cfg = registry.normalize_aws(
        "a",
        {"zone": "xx-north-1b", "compute": "hpc7a.96xlarge", "secrets": ["deploy"]},
        prefix="p",
        profile="",
        cesm_mods=mods,
    )
    assert cfg["secret_names"] == ["deploy", "x-key", "clickhouse-credentials"]


def test_a_second_cluster_in_the_account_reuses_the_first_ones_resources():
    configs = registry.share_account_resources(
        {"dev": _aws("dev", dev=True), "prod": _aws("prod"), "far": _aws("far", zone="xx-west1-a")}
    )
    owner, guest, far = configs["prod"], configs["dev"], configs["far"]
    # Prod owns the region even though dev comes first; IAM is account-wide.
    assert "account_owner" not in owner and owner["workstation_role"] == "ParallelClusterS3Access"
    assert guest["account_owner"]["alias"] == "prod"
    assert guest["ssm_bucket"] == owner["s3_bucket"]
    assert "account_owner" not in far and far["workstation_role"] == f"ParallelClusterS3Access-{far['ident']}"
    values = workspace.aws_tfvars(guest, prefix="p")
    assert values["create_key_pair"] is values["create_ssm_document"] is values["enable_guardduty"] is False
    assert values["shared_ssm_kms_key_alias"] == "alias/cesm-hpc-ssm-session"
    assert values["shared_ssm_log_group_name"] == "/aws/ssm/cesm-hpc"
    assert values["s3_input_bucket"] == owner["s3_bucket"]
    assert values["analysis_workstation_role_name"] == f"ParallelClusterS3Access-{guest['ident']}"
    # tfvars still win, so an older name can be pinned.
    pinned = registry.share_account_resources(
        {"prod": _aws("prod"), "dev": _aws("dev", dev=True, tfvars={"analysis_workstation_role_name": "old"})}
    )
    assert workspace.aws_tfvars(pinned["dev"], prefix="p")["analysis_workstation_role_name"] == "old"


def test_different_profiles_share_nothing():
    configs = registry.share_account_resources({"a": _aws("a"), "b": _aws("b", profile="other", dev=True)})
    assert "account_owner" not in configs["b"]


def test_gcp_lustre_size_feeds_the_blueprint_and_blueprint_vars_still_win():
    cfg = registry.normalize_gcp("g", {"zone": "xx-west1-b", "lustre_size": 18000}, prefix="p", project="proj")
    assert cfg["blueprint_vars"]["lustre_size_gib"] == 18000
    cfg = registry.normalize_gcp(
        "g",
        {"zone": "xx-west1-b", "lustre_size": 18000, "blueprint_vars": {"lustre_size_gib": 9000}},
        prefix="p",
        project="proj",
    )
    assert cfg["blueprint_vars"]["lustre_size_gib"] == 9000


REGISTRY = """\
# my clusters
gcp:
  default_cluster: one   # the usual one
  clusters:
    one: {zone: xx-west1-b}   # keep this comment
    two: {zone: xx-east1-b}
"""


def test_remove_promotes_the_next_default_and_keeps_comments(tmp_path):
    path = tmp_path / "clusters.yaml"
    path.write_text(REGISTRY)
    assert discovery.cloud_of(path, "one") == "gcp"
    assert discovery.remove_from_registry(path, "gcp", "one") == "two"
    text = path.read_text()
    assert "# my clusters" in text and "    one:" not in text and "default_cluster: two" in text
    assert discovery.remove_from_registry(path, "gcp", "two") == ""
    assert "default_cluster" not in path.read_text()


def test_default_and_add_keep_comments(tmp_path):
    path = tmp_path / "clusters.yaml"
    path.write_text(REGISTRY)
    discovery.set_default(path, "gcp", "two")
    discovery.add_to_registry(
        path, "aws", "a", {"zone": "xx-north-1b", "partitions": {"hpc7a.96xlarge": {"default": True}}}
    )
    text = path.read_text()
    assert "# keep this comment" in text and "default_cluster: two" in text
    assert "default_cluster: a" in text  # the first AWS cluster becomes AWS's default
    with pytest.raises(Exception, match="no gcp cluster"):
        discovery.set_default(path, "gcp", "nope")
