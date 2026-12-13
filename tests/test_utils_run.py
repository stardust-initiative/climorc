"""Tests for climorc.utils.run — admin subprocess runner + env injection."""

import pytest

from climorc.exceptions import ClimorcError


class TestClimorcEnv:
    """climorc_env composes the process env for admin subprocesses."""

    def test_gcp_project_reaches_every_gcp_tool(self, mocker):
        import climorc.config
        from climorc.utils.run import climorc_env

        mocker.patch.object(climorc.config.settings.gcp, "project", "proj-a")
        env = climorc_env()
        for var in (
            "CLIMORC_GCP_PROJECT",
            "CLOUDSDK_CORE_PROJECT",
            "GOOGLE_CLOUD_PROJECT",
            "GOOGLE_CLOUD_QUOTA_PROJECT",
        ):
            assert env[var] == "proj-a"

    def test_per_call_project_wins(self, mocker):
        """Two commands for two projects, side by side: each child gets its own."""
        import climorc.config
        from climorc.utils.run import climorc_env, gcp_project_env

        mocker.patch.object(climorc.config.settings.gcp, "project", "proj-a")
        a, b = climorc_env(), climorc_env(gcp_project_env("proj-b"))
        assert a["CLOUDSDK_CORE_PROJECT"] == "proj-a"
        assert b["CLOUDSDK_CORE_PROJECT"] == b["GOOGLE_CLOUD_QUOTA_PROJECT"] == "proj-b"

    def test_injects_prefix(self):
        from climorc.config import settings
        from climorc.utils.run import climorc_env

        assert climorc_env()["CLIMORC_PREFIX"] == settings.aws.prefix

    def test_bridges_the_prefix_to_terraform(self):
        """Terraform reads TF_VAR_* only, so the prefix must cross over — otherwise
        every terraform.tfvars has to restate the org name."""
        from climorc.config import settings
        from climorc.utils.run import climorc_env

        env = climorc_env()
        assert env["TF_VAR_prefix"] == settings.aws.prefix
        assert env["TF_VAR_prefix"] == env["CLIMORC_PREFIX"]

    def test_mods_are_not_exported_globally(self, mocker):
        """The mods defaults are per cluster now (clusters.yaml `cesm_mods`), so the
        generic admin env must not carry them: `cluster configure` adds the cluster's
        own via cesm_mods_env(cfg). A global export is how one cluster's override
        would leak into another's profile.d."""
        import climorc.config
        from climorc.utils.run import climorc_env

        mocker.patch.object(climorc.config.settings.cesm, "mods_gh_org", "git@github.com:acme")
        env = climorc_env()
        assert "CLIMORC_CESM_MODS_GH_ORG" not in env

    def test_inherits_os_environ(self, monkeypatch):
        monkeypatch.setenv("SOME_UNRELATED_VAR", "keepme")
        from climorc.utils.run import climorc_env

        assert climorc_env()["SOME_UNRELATED_VAR"] == "keepme"

    def test_extra_vars_merged(self):
        from climorc.utils.run import climorc_env

        env = climorc_env({"PROJECT_ID": "p", "FORCE": "true"})
        assert env["PROJECT_ID"] == "p"
        assert env["FORCE"] == "true"

    def test_none_extras_dropped(self):
        from climorc.utils.run import climorc_env

        assert "MAYBE" not in climorc_env({"MAYBE": None})

    def test_profile_injected_when_set(self, monkeypatch):
        from climorc.config import settings
        from climorc.utils import run as run_mod

        monkeypatch.setattr(settings.aws, "default_profile", "acme-profile")
        assert run_mod.climorc_env()["CLIMORC_AWS_DEFAULT_PROFILE"] == "acme-profile"

    def test_profile_not_forced_when_empty(self, monkeypatch):
        from climorc.config import settings
        from climorc.utils import run as run_mod

        monkeypatch.setattr(settings.aws, "default_profile", "")
        monkeypatch.delenv("CLIMORC_AWS_DEFAULT_PROFILE", raising=False)
        assert "CLIMORC_AWS_DEFAULT_PROFILE" not in run_mod.climorc_env()

    def test_gcp_project_injected_when_set(self, monkeypatch):
        # Bridges settings.gcp.project → CLIMORC_GCP_PROJECT so the Ansible GCP
        # dynamic inventory (gcp_compute.yml `projects` + IAP ProxyCommand) resolves.
        from climorc.config import settings
        from climorc.utils import run as run_mod

        monkeypatch.setattr(settings.gcp, "project", "acme-project")
        assert run_mod.climorc_env()["CLIMORC_GCP_PROJECT"] == "acme-project"

    def test_gcp_project_not_forced_when_empty(self, monkeypatch):
        from climorc.config import settings
        from climorc.utils import run as run_mod

        monkeypatch.setattr(settings.gcp, "project", "")
        monkeypatch.delenv("CLIMORC_GCP_PROJECT", raising=False)
        assert "CLIMORC_GCP_PROJECT" not in run_mod.climorc_env()


class TestRun:
    """run streams a command and enforces exit status."""

    def test_success_returns_completed(self):
        from climorc.utils.run import run

        assert run(["true"]).returncode == 0

    def test_failure_raises(self):
        from climorc.utils.run import run

        with pytest.raises(ClimorcError, match="exit 1"):
            run(["false"])

    def test_check_false_does_not_raise(self):
        from climorc.utils.run import run

        assert run(["false"], check=False).returncode != 0

    def test_cwd_is_used(self, tmp_path):
        from climorc.utils.run import run

        (tmp_path / "hello.txt").write_text("hi")
        # `test -f hello.txt` succeeds only if cwd is tmp_path; raises otherwise.
        run(["test", "-f", "hello.txt"], cwd=tmp_path)

    def test_env_reaches_subprocess(self, tmp_path):
        from climorc.utils.run import climorc_env, run

        env = climorc_env({"MYVAR": "xyz"})
        run(["sh", "-c", "echo $MYVAR > out.txt"], cwd=tmp_path, env=env)
        assert (tmp_path / "out.txt").read_text().strip() == "xyz"


def test_climorc_env_sets_a_shared_terraform_plugin_cache(monkeypatch, tmp_path):
    """Every root shares one provider cache inside the workspace, created on demand."""
    from climorc.utils.run import climorc_env

    monkeypatch.delenv("TF_PLUGIN_CACHE_DIR", raising=False)
    monkeypatch.setenv("CLIMORC_WORKSPACE", str(tmp_path / "ws"))

    cache = climorc_env()["TF_PLUGIN_CACHE_DIR"]

    assert cache == str((tmp_path / "ws" / ".terraform-plugins").resolve())
    assert (tmp_path / "ws" / ".terraform-plugins").is_dir()


def test_climorc_env_keeps_the_operators_plugin_cache(monkeypatch, tmp_path):
    from climorc.utils.run import climorc_env

    monkeypatch.setenv("TF_PLUGIN_CACHE_DIR", str(tmp_path / "mine"))

    assert climorc_env()["TF_PLUGIN_CACHE_DIR"] == str(tmp_path / "mine")


class TestSleepInhibitor:
    """Long commands run under a sleep inhibitor where the platform offers one."""

    @pytest.fixture
    def inhibitor(self, monkeypatch):
        import importlib

        import climorc.utils.run as run_mod

        # conftest stubs _inhibitor for every other test; take the real one back.
        real = importlib.reload(run_mod)._inhibitor
        real.__globals__["_systemd_inhibit_works"].cache_clear()
        monkeypatch.delenv("CLIMORC_NO_INHIBIT", raising=False)
        return real, run_mod

    def test_linux_wraps_in_systemd_inhibit(self, inhibitor, monkeypatch):
        real, mod = inhibitor
        monkeypatch.setattr(mod.sys, "platform", "linux")
        monkeypatch.setattr(mod.shutil, "which", lambda name: f"/usr/bin/{name}")
        monkeypatch.setattr(mod, "_systemd_inhibit_works", lambda: True)
        prefix = real("climorc: terraform")
        assert prefix[0] == "systemd-inhibit" and "--what=sleep:idle" in prefix
        assert "--why=climorc: terraform" in prefix

    def test_linux_without_permission_runs_unwrapped(self, inhibitor, monkeypatch):
        """No polkit grant (some SSH sessions): wrapping would fail the command itself."""
        real, mod = inhibitor
        monkeypatch.setattr(mod.sys, "platform", "linux")
        monkeypatch.setattr(mod.shutil, "which", lambda name: f"/usr/bin/{name}")
        monkeypatch.setattr(mod, "_systemd_inhibit_works", lambda: False)
        assert real("x") == []

    def test_macos_uses_caffeinate(self, inhibitor, monkeypatch):
        real, mod = inhibitor
        monkeypatch.setattr(mod.sys, "platform", "darwin")
        monkeypatch.setattr(mod.shutil, "which", lambda name: "/usr/bin/caffeinate")
        assert real("x")[0] == "caffeinate"

    def test_opt_out(self, inhibitor, monkeypatch):
        real, mod = inhibitor
        monkeypatch.setenv("CLIMORC_NO_INHIBIT", "1")
        monkeypatch.setattr(mod.shutil, "which", lambda name: f"/usr/bin/{name}")
        assert real("x") == []

    def test_no_tool_runs_unwrapped(self, inhibitor, monkeypatch):
        real, mod = inhibitor
        monkeypatch.setattr(mod.shutil, "which", lambda name: None)
        assert real("x") == []

    def test_run_prefixes_the_command(self, mocker):
        import climorc.utils.run as run_mod

        mocker.patch.object(run_mod, "_inhibitor", return_value=["inhibit", "--"])
        sp = mocker.patch.object(run_mod.subprocess, "run")
        sp.return_value.returncode = 0
        run_mod.run(["terraform", "apply"], env={})
        assert sp.call_args.args[0] == ["inhibit", "--", "terraform", "apply"]
