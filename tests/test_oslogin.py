"""configure registers the operator's gcloud SSH key with OS Login and hands it to Ansible.

Ansible runs plain ssh, which never offers ~/.ssh/google_compute_engine by itself, so
GCP configure worked only while an SSH agent held that key, and an account that had
never run `gcloud compute ssh` waited out a 30-minute connection timeout.
"""

from pathlib import Path
from unittest.mock import patch

import pytest

from climorc.exceptions import ClimorcError
from climorc.gcp import oslogin


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(oslogin.Path, "home", lambda: tmp_path)
    return tmp_path


class _Proc:
    def __init__(self, returncode=0, stderr=""):
        self.returncode, self.stderr, self.stdout = returncode, stderr, ""


def _fake_run(calls, fail_on=None):
    def run(argv, **_):
        calls.append(argv)
        if argv[0] == "ssh-keygen":
            key = Path(argv[argv.index("-f") + 1])
            key.write_text("private")
            key.with_name(key.name + ".pub").write_text("ssh-rsa AAAA")
        return _Proc(1, "denied") if fail_on and argv[0] == fail_on else _Proc()

    return run


def test_creates_the_key_when_missing_then_registers_it(home):
    calls = []
    with patch("climorc.gcp.oslogin.subprocess.run", side_effect=_fake_run(calls)):
        key = oslogin.ensure_os_login_key("proj")
    assert key == home / ".ssh" / "google_compute_engine"
    assert calls[0][0] == "ssh-keygen"
    assert calls[1][:5] == ["gcloud", "compute", "os-login", "ssh-keys", "add"]
    assert f"--key-file={key}.pub" in calls[1] and "--project=proj" in calls[1]


def test_an_existing_key_is_registered_not_replaced(home):
    key = home / ".ssh" / "google_compute_engine"
    key.parent.mkdir()
    key.write_text("mine")
    key.with_name(key.name + ".pub").write_text("ssh-rsa MINE")
    calls = []
    with patch("climorc.gcp.oslogin.subprocess.run", side_effect=_fake_run(calls)):
        oslogin.ensure_os_login_key("proj")
    assert [c[0] for c in calls] == ["gcloud"]
    assert key.read_text() == "mine"


def test_a_failed_registration_stops_configure(home):
    with (
        patch("climorc.gcp.oslogin.subprocess.run", side_effect=_fake_run([], fail_on="gcloud")),
        pytest.raises(ClimorcError, match="OS Login"),
    ):
        oslogin.ensure_os_login_key("proj")
