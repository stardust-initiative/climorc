"""The SSH key Ansible uses to reach a GCP controller through OS Login.

GCP controllers use OS Login: a key registered on the operator's Google account maps
them to a POSIX user. ``gcloud compute ssh`` creates ``~/.ssh/google_compute_engine``
and registers it on first use, but Ansible runs plain ``ssh``, which offers only the
default ``id_*`` keys and whatever an agent holds. So ``cluster configure`` worked only
while an agent happened to hold the gcloud key, and for an account that had never run
``gcloud compute ssh`` it waited out its 30-minute connection timeout.

:func:`ensure_os_login_key` makes both true before Ansible runs: the key exists and the
active account has it registered.
"""

import subprocess
from pathlib import Path

from climorc.exceptions import ClimorcError


def gcloud_key() -> Path:
    """The private key ``gcloud compute ssh`` uses (and creates) by default."""
    return Path.home() / ".ssh" / "google_compute_engine"


def ensure_os_login_key(project: str) -> Path:
    """Create the gcloud SSH key if needed, register it with OS Login, return its path.

    Registering is idempotent and account-level: it needs no running instance, so it
    is safe to run right after a deploy, before the controller accepts connections.
    """
    key = gcloud_key()
    if not key.is_file():
        key.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        # The same key type and location gcloud itself generates.
        result = subprocess.run(
            ["ssh-keygen", "-t", "rsa", "-b", "3072", "-N", "", "-q", "-f", str(key)],
            capture_output=True,
            text=True,
        )
        if result.returncode != 0:
            raise ClimorcError(f"could not create {key}: {result.stderr.strip()}")
    pub = key.with_name(key.name + ".pub")
    if not pub.is_file():
        raise ClimorcError(f"{key} exists but {pub} does not; recreate the pair with `gcloud compute ssh`")
    # The output is the account's OS Login profile; nothing in it is needed here.
    result = subprocess.run(
        ["gcloud", "compute", "os-login", "ssh-keys", "add", f"--key-file={pub}", f"--project={project}"],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise ClimorcError(f"could not register {pub} with OS Login: {result.stderr.strip()}")
    return key
