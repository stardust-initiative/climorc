"""Tests for climorc.common.lifecycle — shared cluster-lifecycle helpers."""

from pathlib import Path

import pytest


class TestIsProd:
    @pytest.mark.parametrize("alias", ["delta", "alpha", "beta"])
    def test_prod_aliases(self, alias):
        from climorc.common.lifecycle import is_prod

        assert is_prod(alias) is True

    @pytest.mark.parametrize("alias", ["delta-dev", "alpha-dev", "beta-dev"])
    def test_dev_aliases(self, alias):
        from climorc.common.lifecycle import is_prod

        assert is_prod(alias) is False


class TestPathHelpers:
    def test_deployment_dir_is_absolute_and_real(self, tmp_path, monkeypatch):
        """An explicit ``deployment_dir`` resolves against the config root, not the tool."""
        from climorc.common import lifecycle

        (tmp_path / "deployments" / "my-cluster").mkdir(parents=True)
        monkeypatch.setattr(lifecycle, "project_root", lambda: tmp_path)
        p = lifecycle.deployment_dir({"deployment_dir": "deployments/my-cluster"})
        assert p.is_absolute()
        assert p == tmp_path / "deployments" / "my-cluster"
        assert p.is_dir()

    def test_ansible_dir(self):
        from climorc.common.lifecycle import ansible_dir

        for cloud in ("aws", "gcp"):
            d = ansible_dir(cloud)
            assert d.is_absolute()
            assert d.name == "ansible"
            assert str(d).endswith(f"{cloud}/ansible")

    def test_ansible_inventory_is_absolute_and_real(self, tmp_path, monkeypatch):
        """An explicit ``ansible_inventory`` resolves against the config root, as-is."""
        from climorc.common import lifecycle

        inv = tmp_path / "inventories" / "my-cluster" / "gcp_compute.yml"
        inv.parent.mkdir(parents=True)
        inv.write_text("plugin: google.cloud.gcp_compute\n")
        monkeypatch.setattr(lifecycle, "project_root", lambda: tmp_path)
        p = lifecycle.ansible_inventory({"ansible_inventory": "inventories/my-cluster/gcp_compute.yml"})
        assert p.is_absolute()
        assert p == inv

    def test_playbook_cmd(self):
        from climorc.common.lifecycle import ansible_playbook_cmd

        cmd = ansible_playbook_cmd(Path("/x/inv.yml"))
        assert Path(cmd[0]).name == "ansible-playbook"
        assert cmd[1:] == ["-i", "/x/inv.yml", "playbooks/site.yml"]


class TestTerraformInitCmd:
    """Backend blocks cannot interpolate variables, so the tracked backend.tf omits the
    org-specific state bucket and the CLI supplies it at init time."""

    def test_derives_bucket_from_settings(self, tmp_path):
        from climorc.common.lifecycle import terraform_init_cmd

        (tmp_path / "backend.tf").write_text('terraform {\n  backend "gcs" {\n    prefix = "x"\n  }\n}\n')
        cmd = terraform_init_cmd(tmp_path)

        assert cmd[:2] == ["terraform", f"-chdir={tmp_path}"]
        assert "init" in cmd and "-input=false" in cmd
        # The lock is gitignored, so a stale one must not block a constraint bump.
        assert "-upgrade" in cmd
        # {prefix}-tfstate, with no file for the user to create.
        assert "-backend-config=bucket=myorg-tfstate" in cmd
        # gcs takes no credential profile.
        assert not any(c.startswith("-backend-config=profile=") for c in cmd)

    def test_s3_backend_gets_the_aws_profile(self, tmp_path, mocker):
        import climorc.config
        from climorc.common.lifecycle import terraform_init_cmd

        (tmp_path / "backend.tf").write_text('terraform {\n  backend "s3" {\n    key = "x"\n  }\n}\n')
        mocker.patch.object(climorc.config.settings.aws, "default_profile", "acme")
        assert "-backend-config=profile=acme" in terraform_init_cmd(tmp_path)

    def test_s3_state_region_is_the_buckets_not_the_clusters(self, tmp_path, mocker):
        """backend.tf carries the cluster's region; the state bucket may be elsewhere,
        and S3 refuses a request to the wrong region (301), so init overrides it."""
        import climorc.config
        from climorc.common.lifecycle import terraform_init_cmd

        (tmp_path / "backend.tf").write_text(
            'terraform {\n  backend "s3" {\n    key = "x"\n    region = "xx-west-1"\n  }\n}\n'
        )
        mocker.patch.object(climorc.config.settings.aws, "default_region", "xx-north-1")
        mocker.patch.object(climorc.config.settings.terraform, "state_region", None)
        assert "-backend-config=region=xx-north-1" in terraform_init_cmd(tmp_path)

        mocker.patch.object(climorc.config.settings.terraform, "state_region", "xx-south-2")
        cmd = terraform_init_cmd(tmp_path)
        assert "-backend-config=region=xx-south-2" in cmd
        assert "-backend-config=region=xx-north-1" not in cmd

    def test_gcs_backend_gets_no_region(self, tmp_path, mocker):
        import climorc.config
        from climorc.common.lifecycle import terraform_init_cmd

        (tmp_path / "backend.tf").write_text('terraform {\n  backend "gcs" {}\n}\n')
        mocker.patch.object(climorc.config.settings.aws, "default_region", "xx-north-1")
        assert not any(c.startswith("-backend-config=region=") for c in terraform_init_cmd(tmp_path))

    def test_empty_aws_profile_is_omitted(self, tmp_path, mocker):
        """profile="" would make Terraform look for a profile literally named ""."""
        import climorc.config
        from climorc.common.lifecycle import terraform_init_cmd

        (tmp_path / "backend.tf").write_text('terraform {\n  backend "s3" {\n    key = "x"\n  }\n}\n')
        mocker.patch.object(climorc.config.settings.aws, "default_profile", "")
        cmd = terraform_init_cmd(tmp_path)
        assert not any(c.startswith("-backend-config=profile=") for c in cmd)

    def test_state_bucket_override_wins(self, tmp_path, mocker):
        import climorc.config
        from climorc.common.lifecycle import terraform_init_cmd

        (tmp_path / "backend.tf").write_text('terraform {\n  backend "gcs" {}\n}\n')
        mocker.patch.object(climorc.config.settings.terraform, "state_bucket", "legacy-state")
        assert "-backend-config=bucket=legacy-state" in terraform_init_cmd(tmp_path)

    def test_backend_hcl_overrides_the_derived_values(self, tmp_path):
        """The per-root escape hatch: present => it wins outright, nothing derived."""
        from climorc.common.lifecycle import terraform_init_cmd

        (tmp_path / "backend.tf").write_text('terraform {\n  backend "s3" {}\n}\n')
        (tmp_path / "backend.hcl").write_text('bucket = "special-state"\n')
        cmd = terraform_init_cmd(tmp_path)

        # Absolute, so it does not depend on how -chdir resolves relative paths.
        assert f"-backend-config={tmp_path / 'backend.hcl'}" in cmd
        assert not any(c.startswith("-backend-config=bucket=") for c in cmd)

    def test_backend_type_reads_backend_tf(self, tmp_path):
        from climorc.common.lifecycle import backend_type

        assert backend_type(tmp_path) is None  # no backend.tf
        (tmp_path / "backend.tf").write_text('terraform {\n  backend "s3" {}\n}\n')
        assert backend_type(tmp_path) == "s3"

    def test_no_tracked_backend_tf_hardcodes_bucket_or_profile(self):
        """The org identity must not be committed in any backend.tf."""
        from climorc.utils.paths import tool_root

        roots = sorted(tool_root().rglob("backend.tf"))
        roots = [p for p in roots if ".terraform" not in p.parts and "gcluster-out" not in p.parts]
        assert roots, "expected tracked backend.tf files"
        for backend_tf in roots:
            # Match the assignment, not the word: `prefix = "bucket-sync"` is fine.
            assigned = {
                line.split("=")[0].strip()
                for line in backend_tf.read_text().splitlines()
                if "=" in line and not line.lstrip().startswith("#")
            }
            assert "bucket" not in assigned, f"{backend_tf} still hardcodes a bucket"
            assert "profile" not in assigned, f"{backend_tf} still hardcodes a profile"
