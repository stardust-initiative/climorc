"""Tests for climorc.doctor — environment preflight + --fix installer."""

import json

import pytest
from typer.testing import CliRunner

from climorc import doctor as doc
from climorc.app import app
from climorc.doctor import Result

runner = CliRunner()


# --- pure helpers ---------------------------------------------------------- #


class TestVersionCompare:
    @pytest.mark.parametrize(
        "have,floor,expected",
        [
            ("1.15.3", "1.15.3", True),
            ("1.15.4", "1.15.3", True),
            ("1.10.0", "1.15.3", False),
            ("1.15", "1.15.3", False),  # padded → 1.15.0 < 1.15.3
            ("2.35.21", "2", True),
            ("1.94.0", "1.94.0", True),
            ("v1.94.0", "1.94.0", True),  # leading v tolerated
        ],
    )
    def test_ver_ge(self, have, floor, expected):
        assert doc.ver_ge(have, floor) is expected


class TestPlatformDetection:
    def test_native_windows(self, mocker):
        mocker.patch("climorc.doctor.platform.system", return_value="Windows")
        mocker.patch("climorc.doctor.platform.machine", return_value="AMD64")
        assert doc.detect_platform() == ("windows", "x86_64", False)

    def test_macos_arm64(self, mocker):
        mocker.patch("climorc.doctor.platform.system", return_value="Darwin")
        mocker.patch("climorc.doctor.platform.machine", return_value="arm64")
        assert doc.detect_platform() == ("macos", "arm64", False)

    def test_wsl_detected(self, mocker):
        mocker.patch("climorc.doctor.platform.system", return_value="Linux")
        mocker.patch("climorc.doctor.platform.machine", return_value="x86_64")
        mocker.patch("climorc.doctor.Path.read_text", return_value="Linux ... microsoft-standard-WSL2 ...")
        assert doc.detect_platform() == ("linux", "x86_64", True)


class TestMinVersionsSource:
    def test_reads_pyproject_table(self):
        mv = doc.min_versions()
        assert mv["gcluster"] == "1.94.0"
        assert mv["packer"] == "1.15.3"
        assert mv["terraform"] == "1.12.2"
        assert mv["node"] == "18.0.0"


class TestInstallCmdsArch:
    def test_ssm_arch_and_os(self):
        assert "mac_arm64" in " ".join(doc.install_cmds("session-manager-plugin", "macos", "arm64"))
        x86_mac = " ".join(doc.install_cmds("session-manager-plugin", "macos", "x86_64"))
        assert "/mac/" in x86_mac and "mac_arm64" not in x86_mac
        assert "ubuntu_arm64" in " ".join(doc.install_cmds("session-manager-plugin", "linux", "arm64"))
        assert "ubuntu_64bit" in " ".join(doc.install_cmds("session-manager-plugin", "linux", "x86_64"))

    def test_gcluster_bundle_arch(self):
        # gcluster release assets use the "mac" OS token (NOT HashiCorp's "darwin").
        assert "linux_arm64" in " ".join(doc.install_cmds("gcluster", "linux", "arm64"))
        assert "linux_amd64" in " ".join(doc.install_cmds("gcluster", "linux", "x86_64"))
        assert "mac_arm64" in " ".join(doc.install_cmds("gcluster", "macos", "arm64"))
        assert "mac_amd64" in " ".join(doc.install_cmds("gcluster", "macos", "x86_64"))
        # HashiCorp tools DO use "darwin" — guard the two tokens don't get conflated again.
        assert "darwin" in " ".join(doc.install_cmds("terraform", "macos", "arm64"))

    def test_gcluster_uses_unmetered_release_redirect(self):
        # Must use the github.com releases/latest/download redirect, NOT the
        # api.github.com endpoint — the API is rate-limited (60/hr per IP) and 403s
        # on shared CI/NAT egress (regression: doctor CI macOS runner).
        cmds = " ".join(doc.install_cmds("gcluster", "macos", "arm64"))
        assert "releases/latest/download/gcluster_bundle_mac_arm64.zip" in cmds
        assert "api.github.com" not in cmds

    def test_aws_zip_arch(self):
        assert "aarch64" in " ".join(doc.install_cmds("aws", "linux", "arm64"))
        assert "x86_64" in " ".join(doc.install_cmds("aws", "linux", "x86_64"))

    def test_venv_deps_use_uv(self):
        assert doc.install_cmds("pcluster", "linux", "x86_64") == ["uv sync"]
        assert doc.install_cmds("ansible", "macos", "arm64") == ["uv sync"]  # a runtime dependency now

    def test_hashicorp_tools_sudo_free_binary(self):
        # terraform/packer install via direct binary download → ~/.local/bin,
        # no apt, no sudo, latest-with-floor-fallback.
        for tool, floor in (("terraform", "1.12.2"), ("packer", "1.15.3")):
            for os_name, hc_os in (("linux", "linux"), ("macos", "darwin")):
                joined = " ".join(doc.install_cmds(tool, os_name, "x86_64"))
                assert "releases.hashicorp.com/" + tool in joined
                assert "checkpoint-api.hashicorp.com" in joined  # resolve latest
                assert floor in joined  # fallback floor
                assert "$HOME/.local/bin" in joined
                assert hc_os in joined
                assert "sudo" not in joined and "apt" not in joined

    def test_sudo_free_where_possible(self):
        # These are all sudo-free now.
        assert "sudo" not in " ".join(doc.install_cmds("node", "linux", "x86_64"))  # nvm
        assert "nvm" in " ".join(doc.install_cmds("node", "linux", "x86_64"))
        assert "sudo" not in " ".join(doc.install_cmds("gcloud", "linux", "x86_64"))  # home installer
        assert "sdk.cloud.google.com" in " ".join(doc.install_cmds("gcloud", "linux", "x86_64"))
        aws_linux = " ".join(doc.install_cmds("aws", "linux", "x86_64"))
        assert "sudo" not in aws_linux and "--install-dir" in aws_linux
        for tool in ("uv", "python", "gcluster", "pcluster", "ansible"):
            assert "sudo" not in " ".join(doc.install_cmds(tool, "linux", "x86_64"))

    def test_remaining_sudo_installs(self):
        # The two that genuinely can't avoid sudo.
        assert "sudo" in " ".join(doc.install_cmds("session-manager-plugin", "linux", "x86_64"))
        assert "sudo" in " ".join(doc.install_cmds("session-manager-plugin", "macos", "arm64"))
        assert "sudo" in " ".join(doc.install_cmds("aws", "macos", "arm64"))  # .pkg


class TestToolClassification:
    def _floors(self):
        return doc.min_versions()

    def test_missing_required_is_fail(self, mocker):
        mocker.patch("climorc.doctor.tool_version", return_value=None)
        c = next(c for c in doc.CHECKS if c.name == "terraform")
        r = doc._check_tool(c, self._floors(), "linux", "x86_64")
        assert r.status == "fail" and r.install

    def test_missing_optional_is_warn(self, mocker):
        mocker.patch("climorc.doctor.pkg_version", return_value=None)
        c = doc.ToolCheck("opt", "shared", "pkg", dist="opt", severity="optional")
        r = doc._check_tool(c, self._floors(), "linux", "x86_64")
        assert r.status == "warn"

    def test_missing_ansible_is_fail(self, mocker):
        """Both clouds configure clusters with it: an install without it cannot deploy."""
        mocker.patch("climorc.doctor.pkg_version", return_value=None)
        c = next(c for c in doc.CHECKS if c.name == "ansible")
        assert c.group == "shared"
        assert doc._check_tool(c, self._floors(), "linux", "x86_64").status == "fail"

    def test_too_old_required_is_fail(self, mocker):
        mocker.patch("climorc.doctor.tool_version", return_value="1.10.0")
        c = next(c for c in doc.CHECKS if c.name == "packer")
        r = doc._check_tool(c, self._floors(), "linux", "x86_64")
        assert r.status == "fail"

    def test_ok_when_above_floor(self, mocker):
        mocker.patch("climorc.doctor.tool_version", return_value="1.20.0")
        c = next(c for c in doc.CHECKS if c.name == "packer")
        r = doc._check_tool(c, self._floors(), "linux", "x86_64")
        assert r.status == "ok"

    def test_aws_v1_is_fail(self, mocker):
        mocker.patch("climorc.doctor.tool_version", return_value="1.29.0")
        c = next(c for c in doc.CHECKS if c.name == "aws")
        r = doc._check_tool(c, self._floors(), "linux", "x86_64")
        assert r.status == "fail"


# --- command (CliRunner) --------------------------------------------------- #


@pytest.fixture
def linux_env(mocker):
    """Patch platform + auth + config so command tests don't touch the real machine."""
    mocker.patch("climorc.doctor.detect_platform", return_value=("linux", "x86_64", False))
    mocker.patch("climorc.doctor._check_aws_auth", return_value=Result("AWS auth", "ok", "profile x"))
    mocker.patch("climorc.doctor._check_gcp_auth", return_value=Result("GCP auth", "ok", "project x"))
    # Default ADC to valid. Without this the check shells out to real gcloud and the
    # suite's result depends on whether the developer's ADC happens to be fresh.
    mocker.patch("climorc.gcp.auth.adc_is_valid", return_value=True)
    mocker.patch("climorc.gcp.auth.adc_bucket_access", return_value="ok")
    mocker.patch("climorc.doctor._check_config", return_value=[Result("CLIMORC_PREFIX", "ok", "acme")])
    # Likewise the Ansible collections: whether the machine running the suite has them
    # installed must not decide the result (CI runners do not).
    mocker.patch("climorc.doctor._check_collections", return_value=Result("Ansible collections", "ok", "7 installed"))
    return mocker


def _all_present(mocker):
    mocker.patch("climorc.doctor.tool_version", return_value="99.0.0")
    mocker.patch("climorc.doctor.pkg_version", return_value="99.0.0")


def test_all_present_exit_0(linux_env):
    _all_present(linux_env)
    result = runner.invoke(app, ["doctor"])
    assert result.exit_code == 0, result.output
    assert "All required checks passed" in result.output


def test_missing_tool_exit_1(linux_env):
    linux_env.patch("climorc.doctor.pkg_version", return_value="99.0.0")
    linux_env.patch(
        "climorc.doctor.tool_version", side_effect=lambda cmd, *a, **k: None if cmd[0] == "gcluster" else "99.0.0"
    )
    result = runner.invoke(app, ["doctor"])
    assert result.exit_code == 1
    assert "gcluster" in result.output and "problem" in result.output


def test_native_windows_hard_fails(mocker):
    mocker.patch("climorc.doctor.detect_platform", return_value=("windows", "x86_64", False))
    result = runner.invoke(app, ["doctor"])
    assert result.exit_code == 1
    assert "not supported on native Windows" in result.output
    assert "Tooling" not in result.output  # skipped the matrix entirely


def test_aws_scope_skips_gcp(linux_env):
    _all_present(linux_env)
    result = runner.invoke(app, ["doctor", "--aws"])
    assert result.exit_code == 0, result.output
    assert "gcloud" not in result.output and "gcluster" not in result.output
    assert "session-manager-plugin" in result.output


def test_json_output(linux_env):
    _all_present(linux_env)
    result = runner.invoke(app, ["doctor", "--json"])
    assert result.exit_code == 0, result.output
    payload = json.loads(result.output)
    assert payload["platform"] == {"os": "linux", "arch": "x86_64", "wsl": False}
    assert "Tooling" in payload["checks"]


def test_wsl_advisory_printed(linux_env):
    linux_env.patch("climorc.doctor.detect_platform", return_value=("linux", "x86_64", True))
    _all_present(linux_env)
    result = runner.invoke(app, ["doctor"])
    assert "WSL detected" in result.output


def test_fix_aborts_on_no_and_does_not_install(linux_env):
    linux_env.patch("climorc.doctor.pkg_version", return_value="99.0.0")
    linux_env.patch(
        "climorc.doctor.tool_version", side_effect=lambda cmd, *a, **k: None if cmd[0] == "packer" else "99.0.0"
    )
    run_install = linux_env.patch("climorc.doctor._run_install")
    result = runner.invoke(app, ["doctor", "--fix"], input="n\n")
    assert result.exit_code != 0
    run_install.assert_not_called()
    assert "will install" in result.output and "packer" in result.output


def test_fix_yes_runs_installer(linux_env):
    linux_env.patch("climorc.doctor.pkg_version", return_value="99.0.0")
    linux_env.patch(
        "climorc.doctor.tool_version", side_effect=lambda cmd, *a, **k: None if cmd[0] == "packer" else "99.0.0"
    )
    run_install = linux_env.patch("climorc.doctor._run_install")
    result = runner.invoke(app, ["doctor", "--fix", "--yes"])
    run_install.assert_called_once()
    # the plan passed to the installer includes packer
    plan = run_install.call_args.args[0]
    assert any(tool == "packer" for tool, _ in plan)
    assert "Re-checking" in result.output


def test_fix_nothing_to_install(linux_env):
    _all_present(linux_env)
    run_install = linux_env.patch("climorc.doctor._run_install")
    result = runner.invoke(app, ["doctor", "--fix"])
    assert result.exit_code == 0
    assert "Nothing to install" in result.output
    run_install.assert_not_called()


# --- single source of truth for the gcluster floor ------------------------- #


class TestSingleSourceFloor:
    def test_deploy_sh_derives_gcluster_floor_from_pyproject(self):
        from pathlib import Path

        root = Path(doc.__file__).resolve().parents[1]
        deploy = (root / "gcp/terraform/cesm-hpc/deploy.sh").read_text()
        # deploy.sh reads the floor from pyproject, not a hardcoded literal.
        assert "grep -E '^gcluster = '" in deploy
        assert 'MIN_GCLUSTER_VERSION="1.94' not in deploy  # no re-hardcoded version
        # and pyproject is the source both sides read.
        assert doc.min_versions()["gcluster"] == "1.94.0"


# --- GCP ADC (#248) -------------------------------------------------------- #


def test_adc_stale_is_reported_even_when_cli_login_is_fine(linux_env):
    """The regression this check exists for.

    `gcloud auth login` valid + ADC expired used to render an all-green doctor, because
    the GCP check only read `gcloud config get-value project`. Packer then failed on an
    `invalid_rapt` dump that never mentioned ADC.
    """
    _all_present(linux_env)
    linux_env.patch("climorc.gcp.auth.adc_is_valid", return_value=False)
    result = runner.invoke(app, ["doctor"])
    assert result.exit_code == 1, result.output
    assert "GCP ADC" in result.output
    assert "gcloud auth application-default login" in result.output


def test_adc_valid_keeps_doctor_green(linux_env):
    _all_present(linux_env)
    linux_env.patch("climorc.gcp.auth.adc_is_valid", return_value=True)
    result = runner.invoke(app, ["doctor"])
    assert result.exit_code == 0, result.output
    assert "All required checks passed" in result.output


def test_gcp_auth_hint_no_longer_carries_the_adc_command(mocker):
    """The two credentials now have two checks, so each hint fixes its own thing."""
    from climorc.doctor import _check_gcp_auth

    mocker.patch("climorc.gcp.auth.check_gcp_authentication", side_effect=RuntimeError("no"))
    r = _check_gcp_auth()
    assert r.status == "fail"
    assert r.hint == "climorc gcp login"


# --- Terraform state access ------------------------------------------------ #


def test_adc_for_the_wrong_account_fails_doctor(linux_env):
    """Fresh ADC for an account without access to the state bucket used to pass doctor."""
    _all_present(linux_env)
    linux_env.patch("climorc.gcp.auth.adc_bucket_access", return_value="denied")
    result = runner.invoke(app, ["doctor"])
    assert result.exit_code == 1, result.output
    assert "Terraform state" in result.output
    assert "wrong account" in result.output


def test_missing_state_bucket_fails_doctor(linux_env):
    _all_present(linux_env)
    linux_env.patch("climorc.gcp.auth.adc_bucket_access", return_value="missing")
    result = runner.invoke(app, ["doctor"])
    assert result.exit_code == 1, result.output
    assert "does not exist" in result.output


def test_state_check_error_is_only_a_warning(linux_env):
    _all_present(linux_env)
    linux_env.patch("climorc.gcp.auth.adc_bucket_access", return_value="error")
    result = runner.invoke(app, ["doctor"])
    assert result.exit_code == 0, result.output


def test_state_check_skipped_when_adc_is_stale(linux_env):
    _all_present(linux_env)
    linux_env.patch("climorc.gcp.auth.adc_is_valid", return_value=False)
    probe = linux_env.patch("climorc.gcp.auth.adc_bucket_access")
    runner.invoke(app, ["doctor"])
    probe.assert_not_called()


@pytest.mark.parametrize(
    ("code", "expected"), [(200, "ok"), (403, "denied"), (401, "denied"), (404, "missing"), (500, "error")]
)
def test_adc_bucket_access_maps_status(mocker, code, expected):
    from climorc.gcp import auth

    mocker.patch("google.auth.default", return_value=(object(), None))
    session = mocker.patch("google.auth.transport.requests.AuthorizedSession")
    session.return_value.get.return_value.status_code = code
    assert auth.adc_bucket_access("b") == expected
    url = session.return_value.get.call_args.args[0]
    assert url.endswith("/b/b/o")


def test_adc_bucket_access_no_credentials_is_error(mocker):
    import google.auth.exceptions

    from climorc.gcp import auth

    mocker.patch("google.auth.default", side_effect=google.auth.exceptions.DefaultCredentialsError("none"))
    assert auth.adc_bucket_access("b") == "error"


# --- gcloud CLI login probe ------------------------------------------------ #


def _gcloud_calls(mocker, project):
    from climorc.gcp import auth

    mocker.patch("climorc.config.settings.gcp.project", project)
    run = mocker.patch("climorc.gcp.auth.subprocess.run")
    run.return_value.returncode = 0
    run.return_value.stdout = "gcloud-default\n"
    auth.check_gcp_authentication()
    return [c.args[0] for c in run.call_args_list]


def test_login_probe_uses_the_configured_project(mocker):
    """Not gcloud's active project, which may be some unrelated one."""
    calls = _gcloud_calls(mocker, "configured-proj")
    assert calls == [
        ["gcloud", "compute", "instances", "list", "--limit=1", "--format=value(name)", "--project=configured-proj"]
    ]


def test_login_probe_falls_back_to_the_gcloud_default(mocker):
    calls = _gcloud_calls(mocker, None)
    assert calls[0] == ["gcloud", "config", "get-value", "project"]
    assert calls[1][-1] == "--project=gcloud-default"


def test_gcp_auth_notes_an_unused_gcloud_default(mocker):
    from climorc.doctor import _check_gcp_auth

    mocker.patch("climorc.gcp.auth.check_gcp_authentication")
    mocker.patch("climorc.gcp.auth.get_gcp_project_id", return_value="climorc-proj")
    mocker.patch("climorc.doctor._gcloud_default_project", return_value="other-proj")
    r = _check_gcp_auth()
    assert r.status == "ok"
    assert "climorc-proj" in r.detail and "other-proj" in r.detail and "not used" in r.detail
