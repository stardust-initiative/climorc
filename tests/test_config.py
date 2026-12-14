"""Tests for climorc.config settings module."""

import pytest
from pydantic import ValidationError

from climorc.exceptions import ClimorcError


class TestBuiltInDefaults:
    """Verify built-in defaults (without .env file) are generic, not org-specific."""

    def test_aws_defaults(self):
        from climorc.config import AWSSettings

        s = AWSSettings(_env_file=None)
        assert s.default_region == "xx-north-1"  # the default cluster's
        # Org-specific: no built-in default (empty = default credential chain).
        assert s.default_profile == ""
        assert s.default_ssh_user == "ubuntu"
        assert s.default_key_name == "myorg-cesm-parallelcluster"
        assert s.default_cluster_name == "cesm-xxn1b-prod"
        assert s.ws_instance_type == "t3.xlarge"
        assert s.ws_tag_key == "Domain"
        assert s.ws_tag_value == "Workstation"
        assert s.ws_ebs_volume_size == 500
        assert s.iam_instance_profile == "ParallelClusterS3Access"
        assert s.s3_bucket == "myorg-cesm-data"
        assert s.tasks_per_node == 192
        assert s.default_cluster == "delta"

    def test_aws_cluster_config_eun1(self):
        from climorc.config import AWSSettings

        s = AWSSettings(_env_file=None)
        cfg = s.get_cluster_config("delta")
        assert cfg["region"] == "xx-north-1"
        assert cfg["cluster_name"] == "cesm-xxn1b-prod"
        assert cfg["s3_bucket"] == "myorg-cesm-data"
        assert cfg["tasks_per_node"] == 192
        assert cfg["compute_az"] == "xx-north-1b"

    def test_aws_cluster_config_default(self):
        from climorc.config import AWSSettings

        s = AWSSettings(_env_file=None)
        cfg = s.get_cluster_config()  # no arg = default_cluster = "delta"
        assert cfg["cluster_name"] == "cesm-xxn1b-prod"

    def test_aws_cluster_config_unknown_alias(self):
        from climorc.config import AWSSettings

        s = AWSSettings(_env_file=None)
        with pytest.raises(ClimorcError, match="Unknown cluster 'nonexistent'"):
            s.get_cluster_config("nonexistent")

    def test_gcp_defaults(self):
        from climorc.config import GCPSettings

        s = GCPSettings(_env_file=None)
        assert s.default_zone == "xx-west1-b"  # the default cluster's
        assert s.default_machine_type == "n2-standard-32"
        assert s.default_boot_disk_size == 2000
        # Account-specific: no built-in default (set via CLIMORC_GCP_DEFAULT_SERVICE_ACCOUNT).
        assert s.default_service_account == ""
        # GCP project for admin ops: the registry's `gcp.project` (no built-in default;
        # with none, get_gcp_project_id falls back to `gcloud config`).
        assert s.project == "my-gcp-project"
        # No built-in workstation SA: it is derived from the registry's clusters.
        assert s.ws_service_accounts == {}
        assert s.ws_service_account_id == ""
        assert s.default_ssh_user == "ubuntu"
        assert s.ws_boot_disk_size == "100GB"
        assert s.image_family == "cesm-slurm-rocky9"
        assert s.ws_default_bucket == "myorg-model-data-xxw1"  # the default cluster's
        assert s.h3_tasks_per_node == 88
        assert s.c2d_tasks_per_node == 112
        assert s.default_cluster == "alpha"

    def test_gcp_cluster_config_euw4(self):
        from climorc.config import GCPSettings

        s = GCPSettings(_env_file=None)
        cfg = s.get_cluster_config("alpha")
        assert cfg["zone"] == "xx-west1-b"
        assert cfg["region"] == "xx-west1"
        assert cfg["cluster_name"] == "cesm-xxw1b"
        assert cfg["tasks_per_node"] == 192
        assert cfg["gcs_bucket"] == "myorg-model-data-xxw1"
        assert cfg["default_partition"] == "h4d"

    def test_gcp_cluster_config_usc1(self):
        from climorc.config import GCPSettings

        s = GCPSettings(_env_file=None)
        cfg = s.get_cluster_config("beta")
        assert cfg["zone"] == "xx-east1-b"
        assert cfg["region"] == "xx-east1"
        assert cfg["cluster_name"] == "cesm-xxe1b"
        assert cfg["tasks_per_node"] == 192
        assert cfg["gcs_bucket"] == "myorg-model-data-xxe1"
        assert cfg["default_partition"] == "h4d"

    def test_gcp_cluster_config_default(self):
        from climorc.config import GCPSettings

        s = GCPSettings(_env_file=None)
        cfg = s.get_cluster_config()  # no arg = default_cluster = "alpha"
        assert cfg["cluster_name"] == "cesm-xxw1b"

    def test_gcp_cluster_config_unknown_alias(self):
        from climorc.config import GCPSettings

        s = GCPSettings(_env_file=None)
        with pytest.raises(ClimorcError, match="Unknown cluster 'nonexistent'"):
            s.get_cluster_config("nonexistent")

    def test_path_defaults(self):
        from climorc.config import PathSettings

        s = PathSettings(_env_file=None)
        assert s.ws_upload_dir == "ws-uploads"
        assert s.ws_output_dir == "model-data"
        assert s.cesm_install_path == "/shared/cesm/CESM2.1.5/CESM2.1.5/cime/scripts"
        assert s.shared_cesm_dir == "/shared/cesm"

    def test_sync_defaults(self):
        from climorc.config import SyncSettings

        s = SyncSettings(_env_file=None)
        # gcp_project falls back to `project` in the bucket-sync registry.
        assert s.gcp_project == "my-gcp-project"

    def test_sync_jobs_property(self):
        from climorc.config import SyncSettings

        s = SyncSettings(_env_file=None, prefix="myorg")
        jobs = s.sync_jobs
        assert "aws-eun1b-prod" in jobs
        assert "aws-eun1b-dev" in jobs
        assert "gcp-usc1b-prod" in jobs
        assert "gcp-usc1b-dev" in jobs
        assert "gcp-euw4b-dev" in jobs
        assert len(jobs) == 5
        for job in jobs.values():
            assert "job_name" in job
            assert "description" in job
        # Job name is derived from the alias (stable custom name), no GCP IDs.
        assert jobs["aws-eun1b-prod"]["job_name"] == "transferJobs/myorg-aws-eun1b-prod"

    def test_get_sync_job(self):
        from climorc.config import SyncSettings

        s = SyncSettings(_env_file=None)
        job = s.get_sync_job("aws-eun1b-prod")
        assert "job_name" in job
        assert "description" in job

    def test_get_sync_job_unknown_alias(self):
        from climorc.config import SyncSettings

        s = SyncSettings(_env_file=None)
        with pytest.raises(ValueError, match="Unknown sync job 'nonexistent'"):
            s.get_sync_job("nonexistent")


class TestEnvVarOverride:
    """Test that env vars override defaults."""

    def test_aws_region_override(self, monkeypatch):
        monkeypatch.setenv("CLIMORC_AWS_DEFAULT_REGION", "us-west-2")

        from climorc.config import AWSSettings

        s = AWSSettings()
        assert s.default_region == "us-west-2"

    def test_gcp_zone_override(self, monkeypatch):
        monkeypatch.setenv("CLIMORC_GCP_DEFAULT_ZONE", "us-east1-b")

        from climorc.config import GCPSettings

        s = GCPSettings()
        assert s.default_zone == "us-east1-b"

    def test_path_override(self, monkeypatch):
        monkeypatch.setenv("CLIMORC_PATH_WS_UPLOAD_DIR", "my-uploads")

        from climorc.config import PathSettings

        s = PathSettings()
        assert s.ws_upload_dir == "my-uploads"

    def test_sync_project_override(self, monkeypatch):
        monkeypatch.setenv("CLIMORC_SYNC_GCP_PROJECT", "my-project")

        from climorc.config import SyncSettings

        s = SyncSettings()
        assert s.gcp_project == "my-project"

    def test_gcp_project_override(self, monkeypatch):
        monkeypatch.setenv("CLIMORC_GCP_PROJECT", "my-cesm-proj")

        from climorc.config import GCPSettings

        s = GCPSettings()
        assert s.project == "my-cesm-proj"

    def test_gcp_image_family_env_override(self, monkeypatch):
        # Env var still wins over the registry-sourced default.
        monkeypatch.setenv("CLIMORC_GCP_IMAGE_FAMILY", "my-env-family")

        from climorc.config import GCPSettings

        assert GCPSettings().image_family == "my-env-family"

    def test_multiple_overrides(self, monkeypatch):
        monkeypatch.setenv("CLIMORC_AWS_DEFAULT_REGION", "ap-southeast-1")
        monkeypatch.setenv("CLIMORC_AWS_DEFAULT_PROFILE", "custom-profile")

        from climorc.config import AWSSettings

        s = AWSSettings()
        assert s.default_region == "ap-southeast-1"
        assert s.default_profile == "custom-profile"


class TestTypeValidation:
    """Test that pydantic validates types correctly."""

    def test_invalid_int_raises_error(self, monkeypatch):
        monkeypatch.setenv("CLIMORC_AWS_WS_EBS_VOLUME_SIZE", "not-a-number")

        from climorc.config import AWSSettings

        with pytest.raises(ValidationError):
            AWSSettings()

    def test_int_coercion_from_string(self, monkeypatch):
        monkeypatch.setenv("CLIMORC_GCP_H3_TASKS_PER_NODE", "100")

        from climorc.config import GCPSettings

        s = GCPSettings()
        assert s.h3_tasks_per_node == 100
        assert isinstance(s.h3_tasks_per_node, int)


class TestDefaultsFromTheRegistry:
    """Region, zone, workstation SA and bucket defaults come from clusters.yaml (none built in)."""

    def test_workstation_sa_follows_the_launch_region(self):
        from climorc.config import GCPSettings

        s = GCPSettings(_env_file=None)
        # The default cluster's region: its SA.
        assert s.ws_service_account_for_zone("xx-west1-c") == "cesm-analysis-ws-xxw1b"
        # Another region: its prod cluster in the same zone, over dev and other zones.
        assert s.ws_service_account_for_zone("xx-east1-b") == "cesm-analysis-ws-xxe1b"
        assert s.ws_service_account_for_zone("xx-east1-a") == "cesm-analysis-ws-xxe1a"
        # A region with no cluster: the default cluster's (an SA is project-wide).
        assert s.ws_service_account_for_zone("yy-south9-a") == "cesm-analysis-ws-xxw1b"

    def test_workstation_sa_overrides_win(self):
        from climorc.config import GCPSettings

        s = GCPSettings(_env_file=None, ws_service_accounts={"xx-east1": "mapped"})
        assert s.ws_service_account_for_zone("xx-east1-b") == "mapped"
        s = GCPSettings(_env_file=None, ws_service_account_id="everywhere")
        assert s.ws_service_account_for_zone("xx-east1-b") == "everywhere"

    def test_a_cluster_tfvars_override_of_the_sa_name_is_honoured(self, monkeypatch):
        import climorc.config as config

        reg = {"gcp": {"default_cluster": "a", "clusters": {"a": {"zone": "xx-west1-b"}}}}
        reg["gcp"]["clusters"]["a"]["tfvars"] = {"workstation_service_account_name": "custom-ws"}
        monkeypatch.setattr(config, "_CLUSTERS", reg)
        assert config.GCPSettings(_env_file=None).ws_service_account_for_zone("xx-west1-b") == "custom-ws"

    def test_no_registry_means_no_defaults_and_a_clear_error(self, monkeypatch):
        import climorc.config as config

        monkeypatch.setattr(config, "_CLUSTERS", {})
        a, g = config.AWSSettings(_env_file=None), config.GCPSettings(_env_file=None)
        assert (a.default_region, a.ws_default_bucket) == ("", "")
        assert (g.default_zone, g.ws_default_bucket) == ("", "")
        with pytest.raises(ClimorcError, match="CLIMORC_GCP_WS_SERVICE_ACCOUNT_ID"):
            g.ws_service_account_for_zone("xx-west1-b")

    def test_a_single_cluster_is_the_default_without_naming_it(self, monkeypatch):
        import climorc.config as config

        monkeypatch.setattr(config, "_CLUSTERS", {"aws": {"clusters": {"only": {"zone": "xx-north-1c"}}}})
        # default_cluster's field default is bound at import; this registry names none.
        assert config.AWSSettings(_env_file=None, default_cluster="").default_region == "xx-north-1"

    def test_env_overrides_the_derived_values(self, monkeypatch):
        from climorc.config import AWSSettings, GCPSettings

        monkeypatch.setenv("CLIMORC_AWS_DEFAULT_REGION", "zz-east-1")
        monkeypatch.setenv("CLIMORC_GCP_DEFAULT_ZONE", "zz-east1-b")
        monkeypatch.setenv("CLIMORC_GCP_WS_DEFAULT_BUCKET", "my-bucket")
        assert AWSSettings(_env_file=None).default_region == "zz-east-1"
        g = GCPSettings(_env_file=None)
        assert (g.default_zone, g.ws_default_bucket) == ("zz-east1-b", "my-bucket")


class TestDotEnvFile:
    """Test .env file loading."""

    def test_env_file_loading(self, tmp_path, monkeypatch):
        env_file = tmp_path / ".env"
        env_file.write_text("CLIMORC_AWS_DEFAULT_REGION=eu-west-1\n")

        from climorc.config import AWSSettings

        s = AWSSettings(_env_file=env_file)
        assert s.default_region == "eu-west-1"

    def test_env_file_overrides_generic_defaults(self, tmp_path):
        env_file = tmp_path / ".env"
        env_file.write_text("CLIMORC_AWS_DEFAULT_PROFILE=my-org\nCLIMORC_AWS_S3_BUCKET=my-org-cesm-data\n")

        from climorc.config import AWSSettings

        s = AWSSettings(_env_file=env_file)
        assert s.default_profile == "my-org"
        assert s.s3_bucket == "my-org-cesm-data"
        # Non-overridden fields keep their derived defaults
        assert s.default_region == "xx-north-1"

    def test_env_var_takes_precedence_over_file(self, tmp_path, monkeypatch):
        env_file = tmp_path / ".env"
        env_file.write_text("CLIMORC_AWS_DEFAULT_REGION=eu-west-1\n")
        monkeypatch.setenv("CLIMORC_AWS_DEFAULT_REGION", "us-east-1")

        from climorc.config import AWSSettings

        s = AWSSettings(_env_file=env_file)
        assert s.default_region == "us-east-1"


class TestBridgeBackwardCompatibility:
    """Test that bridge modules export all expected constants with correct types."""

    def test_aws_bridge_constants(self):
        from climorc.aws import (
            AWS_DEFAULT_KEY_NAME,
            AWS_DEFAULT_PROFILE,
            AWS_DEFAULT_REGION,
            AWS_DEFAULT_SSH_USER,
            AWS_WS_INSTANCE_TYPE,
            AWS_WS_TAG_KEY,
            AWS_WS_TAG_VALUE,
            get_cluster_config,
        )

        assert isinstance(AWS_DEFAULT_REGION, str) and AWS_DEFAULT_REGION
        # Profile is org-specific with an empty default (default credential chain).
        assert isinstance(AWS_DEFAULT_PROFILE, str)
        assert isinstance(AWS_DEFAULT_SSH_USER, str) and AWS_DEFAULT_SSH_USER
        assert isinstance(AWS_DEFAULT_KEY_NAME, str) and AWS_DEFAULT_KEY_NAME
        assert isinstance(AWS_WS_INSTANCE_TYPE, str) and AWS_WS_INSTANCE_TYPE
        assert isinstance(AWS_WS_TAG_KEY, str) and AWS_WS_TAG_KEY
        assert isinstance(AWS_WS_TAG_VALUE, str) and AWS_WS_TAG_VALUE

        # Test cluster config retrieval via bridge
        cfg = get_cluster_config("delta")
        assert cfg["cluster_name"] == "cesm-xxn1b-prod"
        assert cfg["region"] == "xx-north-1"

    def test_gcp_bridge_constants(self):
        from climorc.gcp import (
            GCP_C2D_TASKS_PER_NODE,
            GCP_DEFAULT_BOOT_DISK_SIZE,
            GCP_DEFAULT_MACHINE_TYPE,
            GCP_DEFAULT_SERVICE_ACCOUNT,
            GCP_DEFAULT_SSH_USER,
            GCP_DEFAULT_ZONE,
            GCP_H3_TASKS_PER_NODE,
            get_cluster_config,
        )

        assert isinstance(GCP_DEFAULT_ZONE, str) and GCP_DEFAULT_ZONE
        assert isinstance(GCP_DEFAULT_MACHINE_TYPE, str) and GCP_DEFAULT_MACHINE_TYPE
        assert isinstance(GCP_DEFAULT_BOOT_DISK_SIZE, int) and GCP_DEFAULT_BOOT_DISK_SIZE > 0
        assert isinstance(GCP_DEFAULT_SERVICE_ACCOUNT, str)
        assert isinstance(GCP_DEFAULT_SSH_USER, str) and GCP_DEFAULT_SSH_USER
        assert isinstance(GCP_H3_TASKS_PER_NODE, int) and GCP_H3_TASKS_PER_NODE > 0
        assert isinstance(GCP_C2D_TASKS_PER_NODE, int) and GCP_C2D_TASKS_PER_NODE > 0

        # Test cluster config retrieval via bridge
        cfg = get_cluster_config("alpha")
        assert cfg["cluster_name"] == "cesm-xxw1b"
        assert cfg["zone"] == "xx-west1-b"


class TestPrefixNaming:
    """CLIMORC_PREFIX drives every {prefix}-* resource name (issue #152, Phase 2a)."""

    def test_prefix_default_is_generic_placeholder(self):
        from climorc.config import AWSSettings, GCPSettings

        assert AWSSettings(_env_file=None).prefix == "myorg"
        assert GCPSettings(_env_file=None).prefix == "myorg"

    def test_prefix_drives_aws_and_gcp_names(self):
        from climorc.config import AWSSettings, GCPSettings

        a = AWSSettings(_env_file=None, prefix="acme")
        g = GCPSettings(_env_file=None, prefix="acme")
        assert a.s3_bucket == "acme-cesm-data"
        assert a.default_key_name == "acme-cesm-parallelcluster"
        assert a.get_cluster_config("delta-dev")["s3_bucket"] == "acme-model-data-xxn1-dev"
        assert g.ws_default_bucket == "acme-model-data-xxw1"
        assert g.get_cluster_config("beta")["gcs_bucket"] == "acme-model-data-xxe1"

    def test_prefix_from_env_var(self, monkeypatch):
        monkeypatch.setenv("CLIMORC_PREFIX", "acme")
        from climorc.config import AWSSettings

        assert AWSSettings(_env_file=None).s3_bucket == "acme-cesm-data"

    def test_per_name_override_beats_prefix(self):
        from climorc.config import AWSSettings

        s = AWSSettings(_env_file=None, prefix="acme", s3_bucket="explicit-bucket")
        assert s.s3_bucket == "explicit-bucket"

    def test_prefix_from_env_file(self, tmp_path):
        """CLIMORC_PREFIX in .env (the usual way an org sets it) drives all names."""
        from climorc.config import AWSSettings, GCPSettings

        env = tmp_path / ".env"
        env.write_text("CLIMORC_PREFIX=acme\n")
        assert AWSSettings(_env_file=env).s3_bucket == "acme-cesm-data"
        assert AWSSettings(_env_file=env).default_key_name == "acme-cesm-parallelcluster"
        assert GCPSettings(_env_file=env).ws_default_bucket == "acme-model-data-xxw1"

    def test_prefix_composes_workstation_default_buckets(self):
        from climorc.config import AWSSettings, GCPSettings

        # The default cluster's buckets. The fixture names delta's explicitly.
        assert AWSSettings(_env_file=None, prefix="acme").ws_default_bucket == "myorg-cesm-data"
        assert GCPSettings(_env_file=None, prefix="acme").ws_default_bucket == "acme-model-data-xxw1"

    def test_prefix_composes_sync_job_descriptions(self):
        from climorc.config import SyncSettings

        s = SyncSettings(_env_file=None, prefix="acme")
        assert "acme-cesm-data" in s.get_sync_job("aws-eun1b-prod")["description"]

    def test_default_prefix_leaves_no_org_name(self):
        """With no prefix set, every derived name uses the neutral placeholder."""
        from climorc.config import AWSSettings, GCPSettings

        a = AWSSettings(_env_file=None)
        g = GCPSettings(_env_file=None)
        for name in (a.s3_bucket, a.default_key_name, a.ws_default_bucket, g.ws_default_bucket):
            assert name.startswith("myorg-"), name


class TestClusterRegistry:
    """Cluster topology comes from an external YAML registry, not config.py (#152)."""

    def test_example_registry_is_valid_and_prefix_templated(self):
        from pathlib import Path

        import yaml

        root = Path(__file__).resolve().parents[1]
        reg = yaml.safe_load((root / "clusters.yaml.example").read_text())
        assert set(reg["aws"]["clusters"]) == {"eun1", "eun1-dev"}
        assert set(reg["gcp"]["clusters"]) == {"euw4", "usc1", "euw4-dev", "usc1-dev"}
        # Buckets are {prefix}-templated (no literal org name in the tree). The key is
        # `bucket:` -- `s3_bucket`/`gcs_bucket` are the NORMALIZED names climorc
        # produces, and writing one in a registry is the #240 typo.
        assert reg["aws"]["clusters"]["eun1"]["bucket"] == "{prefix}-cesm-data"
        # GCP image family lives at the cloud level (sibling of default_cluster).
        assert reg["gcp"]["image_family"] == "cesm-slurm-rocky9"
        assert "prefix" not in reg  # an org sets CLIMORC_PREFIX; the example names none

    def test_registry_surfaces_the_lifecycle_paths_the_admin_cli_needs(self):
        """The admin CLI needs a deployment root and an inventory for every cluster.

        These used to be spelled out per entry (`deployment_dir:`,
        `ansible_inventory:`) pointing at committed, repo-relative directories -- which
        is why climorc could not be driven from a config repo outside the checkout
        (#234). They are derived now and rendered into the workspace, so what this
        asserts is that every cluster still resolves to a usable pair.
        """
        from climorc.config import AWSSettings, GCPSettings

        acfg = AWSSettings(_env_file=None).get_cluster_config("delta")
        assert acfg["cluster_name"] == "cesm-xxn1b-prod"
        assert acfg["region"] == "xx-north-1"

        gcfg = GCPSettings(_env_file=None).get_cluster_config("alpha-dev")
        assert gcfg["cluster_name"] == "cesm-xxw1b-dev"
        assert gcfg["zone"] == "xx-west1-b"
        assert gcfg["partitions"]

    def test_every_example_entry_renders_a_deployment_root_and_inventory(self, tmp_path, monkeypatch):
        """The derived replacement for the old "these paths are real" check.

        It used to assert each entry's committed `deployment_dir` existed on disk. The
        equivalent guarantee now is that every entry RENDERS one, which is stronger:
        it exercises the path an adopter actually gets.
        """
        monkeypatch.setenv("CLIMORC_WORKSPACE", str(tmp_path))
        from climorc.config import AWSSettings, GCPSettings
        from climorc.workspace import render_deployment, render_inventory

        for settings_cls in (AWSSettings, GCPSettings):
            for cfg in settings_cls(_env_file=None).cluster_configs.values():
                dep = render_deployment(cfg, prefix="myorg")
                assert (dep / "terraform.tfvars").is_file()
                assert render_inventory(cfg).is_file()

    def test_gcp_image_family_from_registry(self, tmp_path, monkeypatch):
        """gcp.image_family in the registry drives the default (like default_cluster)."""
        import importlib

        reg = tmp_path / "c.yaml"
        reg.write_text(
            "gcp:\n"
            "  default_cluster: alpha\n"
            "  image_family: my-custom-family\n"
            "  clusters:\n"
            "    alpha:\n"
            "      zone: xx-west1-b\n"
            "      region: xx-west1\n"
            "      cluster_name: c\n"
            '      bucket: "{prefix}-b"\n'
            "      tasks_per_node: 1\n"
        )
        monkeypatch.setenv("CLIMORC_CLUSTERS_FILE", str(reg))
        import climorc.config as cfg

        importlib.reload(cfg)
        try:
            settings = cfg.GCPSettings(_env_file=None)
            assert settings.image_family == "my-custom-family"
            # ...and it reaches the clusters, not just `image list` (#238).
            assert settings.cluster_configs["alpha"]["image_family"] == "my-custom-family"
        finally:
            monkeypatch.delenv("CLIMORC_CLUSTERS_FILE", raising=False)
            importlib.reload(cfg)  # restore the default registry for other tests

    def test_gcp_image_family_falls_back_when_absent(self, tmp_path, monkeypatch):
        """No gcp.image_family in the registry -> the code fallback."""
        import importlib

        reg = tmp_path / "c.yaml"
        reg.write_text(
            "gcp:\n  default_cluster: alpha\n  clusters:\n    alpha:\n"
            "      zone: z\n      region: r\n      cluster_name: c\n"
            '      bucket: "{prefix}-b"\n      tasks_per_node: 1\n'
        )
        monkeypatch.setenv("CLIMORC_CLUSTERS_FILE", str(reg))
        import climorc.config as cfg

        importlib.reload(cfg)
        try:
            assert cfg.GCPSettings(_env_file=None).image_family == "cesm-slurm-rocky9"
        finally:
            monkeypatch.delenv("CLIMORC_CLUSTERS_FILE", raising=False)
            importlib.reload(cfg)  # restore the default registry for other tests

    def test_resolve_prefix_only_touches_templates(self):
        from climorc.config import _resolve_prefix

        out = _resolve_prefix({"gcs_bucket": "{prefix}-x", "region": "eu", "tasks_per_node": 4}, "acme")
        assert out == {"gcs_bucket": "acme-x", "region": "eu", "tasks_per_node": 4}

    def test_registry_from_custom_file_overrides_clusters(self, tmp_path, monkeypatch):
        import importlib

        reg = tmp_path / "d.yaml"
        reg.write_text(
            "aws:\n"
            "  default_cluster: x1\n"
            "  clusters:\n"
            "    x1:\n"
            "      region: us-west-2\n"
            "      cluster_name: my-x1\n"
            '      s3_bucket: "{prefix}-data"\n'
            "      tasks_per_node: 4\n"
        )
        monkeypatch.setenv("CLIMORC_CLUSTERS_FILE", str(reg))
        import climorc.config as cfg

        importlib.reload(cfg)
        try:
            a = cfg.AWSSettings(_env_file=None, prefix="acme")
            assert list(a.cluster_configs) == ["x1"]
            assert a.default_cluster == "x1"
            assert a.default_cluster_name == "my-x1"
            assert a.get_cluster_config("x1")["s3_bucket"] == "acme-data"
        finally:
            monkeypatch.delenv("CLIMORC_CLUSTERS_FILE", raising=False)
            importlib.reload(cfg)  # restore the default registry for other tests

    def test_cost_clusters_derived_from_registry(self):
        """cost.clusters is built from the registry (cluster_name -> cloud/region)
        plus retained historical billing aliases."""
        from climorc.config import CostSettings

        clusters = CostSettings(_env_file=None).clusters
        assert clusters["cesm-xxn1b-prod"] == {"cloud": "aws", "region": "xx-north-1"}
        assert clusters["cesm-xxn1b-dev"] == {"cloud": "aws", "region": "xx-north-1"}
        assert clusters["cesm-xxe1b"] == {"cloud": "gcp", "region": "xx-east1"}
        assert clusters["cesm-xxw1b-dev"] == {"cloud": "gcp", "region": "xx-west1"}
        # No historical aliases by default — see TestCostHistoricalClusters for the
        # retained-alias path, which is now opt-in via the environment.
        assert "cesm-cluster" not in clusters

    def test_missing_registry_is_graceful(self, tmp_path, monkeypatch):
        """No registry file -> empty cluster set + a helpful error, not a crash."""
        import importlib

        monkeypatch.setenv("CLIMORC_CLUSTERS_FILE", str(tmp_path / "nope.yaml"))
        import climorc.config as cfg

        importlib.reload(cfg)
        try:
            a = cfg.AWSSettings(_env_file=None)
            assert a.cluster_configs == {}
            assert cfg.CostSettings(_env_file=None).clusters == cfg.CostSettings(_env_file=None).historical_clusters
            with pytest.raises(ClimorcError, match="No clusters are configured"):
                a.get_cluster_config("delta")
        finally:
            monkeypatch.delenv("CLIMORC_CLUSTERS_FILE", raising=False)
            importlib.reload(cfg)  # restore the default registry for other tests

    def test_clusters_yaml_preferred_over_example(self, monkeypatch):
        """Resolution order: an actual clusters.yaml wins over the .example."""
        import importlib
        from pathlib import Path

        import climorc.config as cfg

        root = Path(cfg.__file__).resolve().parents[1]
        real = root / "clusters.yaml"
        if real.exists():  # don't clobber a developer's real registry
            pytest.skip("a local clusters.yaml already exists")
        real.write_text(
            "gcp:\n  default_cluster: only\n  clusters:\n    only:\n"
            "      zone: z\n      region: r\n      cluster_name: c\n"
            '      bucket: "{prefix}-b"\n      tasks_per_node: 1\n'
        )
        try:
            importlib.reload(cfg)
            g = cfg.GCPSettings(_env_file=None)
            assert list(g.cluster_configs) == ["only"]  # from clusters.yaml, not the .example
        finally:
            real.unlink()
            importlib.reload(cfg)  # restore


class TestBucketSyncRegistry:
    """Sync topology comes from an external bucket-sync.yaml registry (#152).

    The SAME file drives the bucket-sync Terraform (job definitions) and the CLI
    (job references, derived from the alias as stable custom transfer-job names).
    """

    def test_example_registry_is_valid_and_prefix_templated(self):
        from pathlib import Path

        import yaml

        root = Path(__file__).resolve().parents[1]
        text = (root / "bucket-sync.yaml.example").read_text()
        reg = yaml.safe_load(text)
        assert set(reg["jobs"]) == {
            "aws-eun1b-prod",
            "aws-eun1b-dev",
            "gcp-usc1b-prod",
            "gcp-usc1b-dev",
            "gcp-euw4b-dev",
        }
        assert reg["dest_bucket"] == "{prefix}-model-data-euw4"
        assert reg["jobs"]["aws-eun1b-prod"]["source_bucket"] == "{prefix}-cesm-data"
        assert reg["jobs"]["aws-eun1b-prod"]["cloud"] == "aws"
        assert reg["jobs"]["gcp-usc1b-prod"]["cloud"] == "gcs"
        # Buckets are templated, never literal.
        assert all("{prefix}" in j["source_bucket"] for j in reg["jobs"].values())

    def test_sync_jobs_from_custom_file(self, tmp_path, monkeypatch):
        import importlib

        reg = tmp_path / "bs.yaml"
        reg.write_text(
            'dest_bucket: "{prefix}-sink"\n'
            "project: proj-x\n"
            "interval_hours: 6\n"
            "jobs:\n"
            "  aws-only:\n"
            "    cloud: aws\n"
            '    source_bucket: "{prefix}-src"\n'
            "    dest_prefix: output/runs-aws-only/\n"
            "    minute: 0\n"
        )
        monkeypatch.setenv("CLIMORC_BUCKET_SYNC_FILE", str(reg))
        import climorc.config as cfg

        importlib.reload(cfg)
        try:
            s = cfg.SyncSettings(_env_file=None, prefix="acme")
            assert list(s.sync_jobs) == ["aws-only"]
            job = s.get_sync_job("aws-only")
            assert job["job_name"] == "transferJobs/acme-aws-only"
            assert "acme-src" in job["description"]
            assert "acme-sink" in job["description"]
            # project falls back to the registry value when unset.
            assert cfg.SyncSettings(_env_file=None).gcp_project == "proj-x"
        finally:
            monkeypatch.delenv("CLIMORC_BUCKET_SYNC_FILE", raising=False)
            importlib.reload(cfg)  # restore the default registry for other tests

    def test_every_cluster_bucket_is_covered(self, monkeypatch):
        """Every cluster's data bucket either IS the sink or has a sync job draining it.

        The two registries describe one topology from two sides, and nothing else
        connects them: adding a cluster to clusters.yaml creates a bucket that quietly
        accumulates run output nobody ever pulls into the sink. That is invisible until
        someone goes looking for results that were never copied -- which is how a
        cluster can ship without a transfer job. Checked through climorc's own derivation, not by
        reading the YAML, because most entries never spell their bucket out.
        """
        import importlib
        from pathlib import Path

        import climorc.config as cfg

        root = Path(__file__).resolve().parents[1]
        # The tracked example pair always; a local real pair too, when one sits beside
        # the checkout.
        pairs = [(root / "clusters.yaml.example", root / "bucket-sync.yaml.example")]
        real = (root / "clusters.yaml", root / "bucket-sync.yaml")
        if all(f.is_file() for f in real):
            pairs.append(real)

        for clusters_file, bsync_file in pairs:
            monkeypatch.setenv("CLIMORC_CLUSTERS_FILE", str(clusters_file))
            monkeypatch.setenv("CLIMORC_BUCKET_SYNC_FILE", str(bsync_file))
            try:
                importlib.reload(cfg)
                prefix = cfg.SyncSettings(_env_file=None).prefix
                registry = cfg._BUCKET_SYNC
                sink = registry["dest_bucket"].replace("{prefix}", prefix)
                sources = {j["source_bucket"].replace("{prefix}", prefix) for j in registry["jobs"].values()}
                buckets = {
                    f"aws/{alias}": c["s3_bucket"]
                    for alias, c in cfg.AWSSettings(_env_file=None).cluster_configs.items()
                }
                buckets |= {
                    f"gcp/{alias}": c["gcs_bucket"]
                    for alias, c in cfg.GCPSettings(_env_file=None).cluster_configs.items()
                }
                uncovered = {k: b for k, b in buckets.items() if b != sink and b not in sources}
                assert not uncovered, f"{clusters_file.name}: no bucket-sync job drains {uncovered}"

                # Retired compute can leave persistent science buckets and ongoing
                # consolidation jobs. Still reject sources absent from both inventories.
                retired_buckets = {
                    record["persistent_bucket"].replace("{prefix}", prefix)
                    for cloud in ("aws", "gcp")
                    for record in cfg.retired_clusters(cloud).values()
                    if record.get("persistent_bucket")
                }
                known_buckets = set(buckets.values()) | retired_buckets
                assert not (sources - known_buckets), (
                    f"{bsync_file.name}: sync sources match no active or retired bucket"
                )
            finally:
                monkeypatch.delenv("CLIMORC_CLUSTERS_FILE", raising=False)
                monkeypatch.delenv("CLIMORC_BUCKET_SYNC_FILE", raising=False)
                importlib.reload(cfg)

    def test_missing_registry_is_graceful(self, tmp_path, monkeypatch):
        import importlib

        monkeypatch.setenv("CLIMORC_BUCKET_SYNC_FILE", str(tmp_path / "nope.yaml"))
        import climorc.config as cfg

        importlib.reload(cfg)
        try:
            s = cfg.SyncSettings(_env_file=None)
            assert s.sync_jobs == {}
            with pytest.raises(ValueError, match="No sync jobs are configured"):
                s.get_sync_job("aws-eun1b-prod")
        finally:
            monkeypatch.delenv("CLIMORC_BUCKET_SYNC_FILE", raising=False)
            importlib.reload(cfg)


class TestDefaultCluster:
    """`default_cluster:` under each cloud, taking an alias or a full cluster_name."""

    BLOCK = """
aws:
  default_cluster: {value}
  clusters:
    delta:
      region: xx-north-1
      cluster_name: cesm-xxn1b-prod
      s3_bucket: "{{prefix}}-cesm-data"
    delta-dev:
      region: xx-north-1
      cluster_name: cesm-xxn1b-dev
      s3_bucket: "{{prefix}}-dev"
"""

    @pytest.fixture
    def registry(self, tmp_path, monkeypatch):
        """Load a throwaway registry, then restore the default one.

        The registry is a module global read at import, so a reload without the
        matching teardown leaks the temporary clusters into every later test.
        """
        import importlib

        import climorc.config as cfg

        def _load(value):
            reg = tmp_path / "clusters.yaml"
            reg.write_text(self.BLOCK.format(value=value))
            monkeypatch.setenv("CLIMORC_CLUSTERS_FILE", str(reg))
            importlib.reload(cfg)
            return cfg

        yield _load
        monkeypatch.delenv("CLIMORC_CLUSTERS_FILE", raising=False)
        importlib.reload(cfg)

    def test_selects_the_cluster_by_alias(self, registry):
        cfg = registry("delta-dev")
        assert cfg.AWSSettings(_env_file=None).get_cluster_config()["cluster_name"] == "cesm-xxn1b-dev"

    def test_accepts_a_full_cluster_name(self, registry):
        cfg = registry("cesm-xxn1b-dev")
        assert cfg.AWSSettings(_env_file=None).get_cluster_config()["cluster_name"] == "cesm-xxn1b-dev"

    def test_lookup_by_alias_or_cluster_name(self, registry):
        aws = registry("delta").AWSSettings(_env_file=None)
        assert aws.get_cluster_config("delta-dev")["cluster_name"] == "cesm-xxn1b-dev"
        assert aws.get_cluster_config("cesm-xxn1b-dev")["cluster_name"] == "cesm-xxn1b-dev"

    def test_unknown_cluster_error_lists_both_spellings(self, registry):
        cfg = registry("delta")
        with pytest.raises(ClimorcError) as exc:
            cfg.AWSSettings(_env_file=None).get_cluster_config("nope")
        assert "delta (cesm-xxn1b-prod)" in str(exc.value)


class TestCostHistoricalClusters:
    """A historical cluster rename is org data, not a tool default."""

    def test_empty_by_default(self):
        import climorc.config as config

        assert config.CostSettings(_env_file=None).historical_clusters == {}

    def test_absent_from_the_cluster_list_by_default(self):
        """A default would list a nonexistent cluster in every fresh org's `cost list`."""
        from climorc.config import settings

        assert "cesm-cluster" not in settings.cost.clusters

    def test_retained_via_env(self, monkeypatch):
        import climorc.config as config

        monkeypatch.setenv(
            "CLIMORC_COST_HISTORICAL_CLUSTERS",
            '{"old-name": {"cloud": "aws", "region": "xx-north-1"}}',
        )
        assert config.CostSettings(_env_file=None).historical_clusters == {
            "old-name": {"cloud": "aws", "region": "xx-north-1"}
        }


class TestCesmSettings:
    """Org-level CESM inputs the cluster shell environment needs."""

    def test_mods_defaults_are_empty(self):
        """No org may be baked in — an unset org must yield no cluster default."""
        import climorc.config as config

        s = config.CesmSettings(_env_file=None)
        assert s.mods_gh_org == ""
        assert s.mods_repo == ""
        assert s.mods_secret == ""
        assert s.mods_aliases == ""

    def test_mods_from_env(self, monkeypatch):
        import climorc.config as config

        monkeypatch.setenv("CLIMORC_CESM_MODS_GH_ORG", "git@github.com:acme")
        assert config.CesmSettings(_env_file=None).mods_gh_org == "git@github.com:acme"

    def test_mods_secret_and_aliases_from_env(self, monkeypatch):
        import climorc.config as config

        aliases = "extra=git@github.com:acme/extra.git#extra-key, main=git@github.com:acme/m.git"
        monkeypatch.setenv("CLIMORC_CESM_MODS_SECRET", "acme-deploy-key")
        monkeypatch.setenv("CLIMORC_CESM_MODS_ALIASES", aliases)
        s = config.CesmSettings(_env_file=None)
        assert s.mods_secret == "acme-deploy-key"
        assert s.mods_aliases == aliases  # passed through verbatim; the cluster script parses it


class TestCesmModsProfileTemplate:
    """The /etc/profile.d/cesm-mods.sh content cesm-common renders (#269).

    Rendered here with plain Jinja (Ansible's template defaults: trim_blocks) so the
    variable names apply-cesm-mods reads are pinned without a container run.
    """

    def _render(self, **vars_):
        import jinja2
        import yaml

        from climorc.utils.paths import tool_root

        tasks = yaml.safe_load((tool_root() / "shared/ansible/roles/cesm-common/tasks/main.yml").read_text())
        task = next(t for t in tasks if t.get("ansible.builtin.copy", {}).get("dest") == "/etc/profile.d/cesm-mods.sh")
        env = jinja2.Environment(trim_blocks=True, undefined=jinja2.StrictUndefined)
        base = {
            "cesm_mods_gh_org": "",
            "cesm_mods_repo": "",
            "cesm_mods_secret": "",
            "cesm_mods_ref": "",
            "cesm_mods_aliases": "",
        }
        return env.from_string(task["ansible.builtin.copy"]["content"]).render(**{**base, **vars_})

    def test_secret_is_written_as_the_default_secret_not_the_override(self):
        out = self._render(cesm_mods_repo="git@github.com:acme/m.git", cesm_mods_secret="acme-key")
        assert 'export CESM_MODS_DEFAULT_SECRET="acme-key"' in out
        # CESM_MODS_SECRET is the user's explicit override; exporting it cluster-wide
        # would shadow every alias's own deploy key.
        assert "export CESM_MODS_SECRET=" not in out

    def test_aliases_are_written(self):
        aliases = "extra=git@github.com:acme/extra.git#extra-key"
        out = self._render(cesm_mods_aliases=aliases)
        assert f'export CESM_MODS_ALIASES="{aliases}"' in out

    def test_ref_is_written(self):
        """clusters.yaml `cesm_mods.ref` -> CESM_MODS_REF, apply-cesm-mods' default -b."""
        out = self._render(cesm_mods_ref="my-branch")
        assert 'export CESM_MODS_REF="my-branch"' in out

    def test_unset_values_are_not_written(self):
        out = self._render(cesm_mods_repo="git@github.com:acme/m.git")
        assert "CESM_MODS_DEFAULT_SECRET" not in out
        assert "CESM_MODS_ALIASES" not in out
        assert "CESM_MODS_REF" not in out

    def test_ref_alone_keeps_the_file(self):
        """The task's `when:` and the removal task's must both count the ref, or a
        ref-only config would write the file and then delete it."""
        import yaml

        from climorc.utils.paths import tool_root

        tasks = yaml.safe_load((tool_root() / "shared/ansible/roles/cesm-common/tasks/main.yml").read_text())
        mods = [t for t in tasks if "cesm-mods.sh" in str(t)]
        assert len(mods) == 2
        for task in mods:
            assert "cesm_mods_ref" in task["when"]


class TestTerraformSettings:
    """The state bucket the CLI passes to `terraform init -backend-config=bucket=`."""

    def test_composed_from_prefix(self):
        from climorc.config import settings

        assert settings.terraform.state_bucket == f"{settings.terraform.prefix}-tfstate"

    def test_prefix_flows_from_the_shared_env_var(self, monkeypatch):
        import climorc.config as config

        monkeypatch.setenv("CLIMORC_PREFIX", "acme")
        assert config.TerraformSettings(_env_file=None).state_bucket == "acme-tfstate"

    def test_explicit_override_wins(self, monkeypatch):
        """Orgs whose state bucket predates the {prefix}-tfstate convention."""
        import climorc.config as config

        monkeypatch.setenv("CLIMORC_PREFIX", "acme")
        monkeypatch.setenv("CLIMORC_TF_STATE_BUCKET", "legacy-terraform-state")
        assert config.TerraformSettings(_env_file=None).state_bucket == "legacy-terraform-state"


def test_env_local_layers_over_env(tmp_path, monkeypatch):
    """A secret kept in .env.local beside a tracked .env reaches the settings."""
    import importlib

    import climorc.config as cfg

    (tmp_path / ".env").write_text("CLIMORC_PREFIX=acme\nCLIMORC_AWS_DEFAULT_PROFILE=shared\n")
    (tmp_path / ".env.local").write_text("CLIMORC_AWS_DEFAULT_PROFILE=mine\n")
    monkeypatch.setenv("CLIMORC_HOME", str(tmp_path))
    try:
        importlib.reload(cfg)
        s = cfg.AWSSettings()
        assert s.prefix == "acme"
        assert s.default_profile == "mine"
    finally:
        monkeypatch.delenv("CLIMORC_HOME")
        importlib.reload(cfg)
