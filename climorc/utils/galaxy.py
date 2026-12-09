"""The Ansible collections climorc's playbooks need, and installing them.

``ansible-core`` ships no collections, and the playbooks need several: the GCP
inventory is ``google.cloud.gcp_compute``, the AWS one ``amazon.aws.aws_ec2``. They
used to be installed by hand into ``shared/ansible/collections`` inside a climorc
checkout. An installed climorc has no such step, and an inventory plugin that cannot
load leaves Ansible with no hosts: the playbook "succeeds" having configured nothing.

So ``cluster configure`` installs whatever is missing into the user's collections
directory (``~/.ansible/collections``, already on every climorc ``ansible.cfg``
collections_path) before it runs, and ``climorc doctor`` reports and fixes the same.
"""

import os
from pathlib import Path

import yaml

from climorc.utils.console import console
from climorc.utils.paths import own_tool, tool_root
from climorc.utils.run import run

#: Collections pinned for climorc's playbooks (shipped in the wheel).
REQUIREMENTS = Path("shared") / "ansible" / "collections" / "requirements.yml"


def requirements_file() -> Path:
    return tool_root() / REQUIREMENTS


def required() -> list[str]:
    """``namespace.name`` of every collection the playbooks need."""
    data = yaml.safe_load(requirements_file().read_text()) or {}
    return [c["name"] if isinstance(c, dict) else str(c) for c in data.get("collections", [])]


def user_dir() -> Path:
    """Where climorc installs collections: Ansible's own per-user default."""
    return Path.home() / ".ansible" / "collections"


def search_path() -> list[Path]:
    """The directories Ansible looks in, as climorc's ``ansible.cfg`` files list them."""
    paths = [Path(p).expanduser() for p in os.environ.get("ANSIBLE_COLLECTIONS_PATH", "").split(os.pathsep) if p]
    paths += [tool_root() / "shared" / "ansible" / "collections", user_dir(), Path("/usr/share/ansible/collections")]
    return paths


def _installed(name: str) -> bool:
    namespace, _, collection = name.partition(".")
    return any((p / "ansible_collections" / namespace / collection / "MANIFEST.json").is_file() for p in search_path())


def missing() -> list[str]:
    """Required collections found in none of the search directories."""
    return [name for name in required() if not _installed(name)]


def install_cmd() -> list[str]:
    return [
        own_tool("ansible-galaxy"),
        "collection",
        "install",
        "-r",
        str(requirements_file()),
        "-p",
        str(user_dir()),
    ]


def ensure_collections() -> None:
    """Install the required collections when any is missing; a no-op otherwise."""
    absent = missing()
    if not absent:
        return
    console.print(f"[blue]Installing Ansible collections ({', '.join(absent)}) into {user_dir()}...[/blue]")
    run(install_cmd())
