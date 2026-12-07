"""climorc's shared SSH config file: one block per host, and migration from old layouts."""

from climorc.aws.ssh import ensure_ssm_ssh_config
from climorc.utils.ssh_config import (
    CLIMORC_SSH_CONFIG_NAME,
    INCLUDE_LINE,
    LEGACY_AWS_MARKER,
    MARKER,
    extract_legacy_aws,
    parse_blocks,
    write_host,
)

#: What climorc <= 0.1.1 appended to ~/.ssh/config for an AWS host.
LEGACY_AWS_BLOCK = f"""
{LEGACY_AWS_MARKER}
Host {{alias}}
    HostName i-{{alias}}
    User ubuntu
    ProxyCommand aws ssm start-session --target %h --document-name AWS-StartSSHSession --region eu-north-1
    StrictHostKeyChecking no
    UserKnownHostsFile /dev/null
"""


def _legacy(alias: str) -> str:
    return LEGACY_AWS_BLOCK.format(alias=alias)


def test_write_host_creates_file_and_include(tmp_path):
    write_host(tmp_path, "h1", ["    HostName 10.0.0.1"])

    own = (tmp_path / CLIMORC_SSH_CONFIG_NAME).read_text()
    assert own == f"{MARKER}\nHost h1\n    HostName 10.0.0.1\n"
    assert (tmp_path / "config").read_text() == f"{INCLUDE_LINE}\n"


def test_write_host_include_goes_first_and_keeps_operator_config(tmp_path):
    (tmp_path / "config").write_text("Host *\n    ForwardAgent no\n")

    write_host(tmp_path, "h1", ["    HostName x"])

    assert (tmp_path / "config").read_text() == f"{INCLUDE_LINE}\n\nHost *\n    ForwardAgent no\n"


def test_write_host_matches_alias_exactly(tmp_path):
    """`Host foo` must not replace `Host foo-dev` (the old AWS writer prefix-matched)."""
    write_host(tmp_path, "foo-dev", ["    HostName dev"])
    write_host(tmp_path, "foo", ["    HostName prod"])
    write_host(tmp_path, "foo", ["    HostName prod2"])

    blocks = parse_blocks((tmp_path / CLIMORC_SSH_CONFIG_NAME).read_text())
    assert blocks == {
        "foo-dev": ["Host foo-dev", "    HostName dev"],
        "foo": ["Host foo", "    HostName prod2"],
    }


def test_legacy_gcp_single_entry_file_is_kept(tmp_path):
    """A climorc_config written by GCP in an older version parses as one block."""
    (tmp_path / CLIMORC_SSH_CONFIG_NAME).write_text(f"{MARKER}\nHost gcp-ws\n    HostName 10.1.2.3\n")

    write_host(tmp_path, "aws-ws", ["    HostName i-1"])

    blocks = parse_blocks((tmp_path / CLIMORC_SSH_CONFIG_NAME).read_text())
    assert list(blocks) == ["gcp-ws", "aws-ws"]


def test_legacy_aws_entries_move_out_of_main_config(tmp_path):
    main = tmp_path / "config"
    main.write_text(
        "Host mine\n    HostName 1.2.3.4" + _legacy("old-a") + _legacy("old-b") + "\nHost after\n    User me\n"
    )

    write_host(tmp_path, "new", ["    HostName i-new"])

    main_text = main.read_text()
    assert LEGACY_AWS_MARKER not in main_text
    assert "old-a" not in main_text and "old-b" not in main_text
    # The operator's own entries, including one after a legacy block, survive.
    assert "Host mine\n    HostName 1.2.3.4\n" in main_text
    assert "Host after\n    User me\n" in main_text
    assert main_text.startswith(f"{INCLUDE_LINE}\n")
    # Every legacy host still resolves, now from climorc's file.
    blocks = parse_blocks((tmp_path / CLIMORC_SSH_CONFIG_NAME).read_text())
    assert list(blocks) == ["old-a", "old-b", "new"]
    assert "    HostName i-old-a" in blocks["old-a"]


def test_legacy_aws_entry_for_the_same_alias_is_replaced(tmp_path):
    (tmp_path / "config").write_text(_legacy("ws"))

    write_host(tmp_path, "ws", ["    HostName i-fresh"])

    assert parse_blocks((tmp_path / CLIMORC_SSH_CONFIG_NAME).read_text()) == {"ws": ["Host ws", "    HostName i-fresh"]}
    assert (tmp_path / "config").read_text() == f"{INCLUDE_LINE}\n"


def test_unmarked_operator_block_is_never_touched(tmp_path):
    text = "Host ws\n    HostName my-own\n"
    rest, found = extract_legacy_aws(text)
    assert rest == text and found == {}


def test_aws_and_gcp_hosts_coexist(tmp_path, monkeypatch, mocker):
    from pathlib import Path

    from climorc.gcp.invoke_ssh import gcp_ensure_iap_ssh_config

    mocker.patch.object(Path, "home", return_value=tmp_path)
    monkeypatch.setattr("climorc.utils.is_wsl", lambda: False)

    ensure_ssm_ssh_config("aws-ws", "i-123", "ubuntu", "eu-north-1", "acme")
    gcp_ensure_iap_ssh_config("gcp-ws", "vm", "proj", "europe-west4-b")
    ensure_ssm_ssh_config("aws-ws", "i-456", "ubuntu", "eu-north-1", "acme")

    blocks = parse_blocks((tmp_path / ".ssh" / CLIMORC_SSH_CONFIG_NAME).read_text())
    assert list(blocks) == ["aws-ws", "gcp-ws"]
    assert "    HostName i-456" in blocks["aws-ws"]
    assert (tmp_path / ".ssh" / "config").read_text().count(INCLUDE_LINE) == 1
