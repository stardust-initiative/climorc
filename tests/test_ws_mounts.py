"""Tests for the shared workstation bucket-mount shell-snippet builders."""

from climorc.common.ws_mounts import build_mount_block, build_unmount_block, ws_mount_path


def test_ws_mount_path():
    assert ws_mount_path("ubuntu", "model-data") == "/home/ubuntu/model-data"


def _mount(required):
    return build_mount_block(
        bucket="my-bucket",
        path="/home/ubuntu/my-bucket",
        user="ubuntu",
        mount_cmd="gcsfuse my-bucket /home/ubuntu/my-bucket",
        fstab_type="gcsfuse",
        fstab_opts="implicit_dirs,_netdev",
        required=required,
    )


def test_mount_block_is_idempotent_and_persists():
    block = _mount(required=False)
    # Skips if already mounted (idempotent), and persists via fstab only on success.
    assert "mountpoint -q /home/ubuntu/my-bucket" in block
    assert "elif gcsfuse my-bucket /home/ubuntu/my-bucket; then" in block
    assert "/etc/fstab" in block
    # fstab write is guarded so it can't duplicate an existing entry.
    assert "grep -q ' /home/ubuntu/my-bucket ' /etc/fstab" in block


def test_mount_block_required_is_fatal_on_failure():
    block = _mount(required=True)
    assert "exit 1" in block
    assert "ERROR" in block


def test_mount_block_not_required_is_non_fatal():
    block = _mount(required=False)
    assert "exit 1" not in block
    assert "WARNING" in block
    assert "skipping" in block


def test_mount_block_fstab_opts_expand_at_write_time():
    """The fstab line must use double quotes so $WS_UID/$WS_GID expand to numbers.
    A literal '$WS_UID' in /etc/fstab makes `mount -a` fail on every reboot."""
    block = build_mount_block(
        bucket="b",
        path="/home/ubuntu/b",
        user="ubuntu",
        mount_cmd="s3fs b /home/ubuntu/b",
        fstab_type="fuse.s3fs",
        fstab_opts="uid=$WS_UID,gid=$WS_GID,_netdev",
        required=False,
    )
    # The fstab-writing echo must be double-quoted (vars expand), never single-quoted.
    assert ">> /etc/fstab" in block
    assert "echo '" not in block  # no single-quoted echo that would freeze $WS_UID literally
    assert 'echo "b /home/ubuntu/b fuse.s3fs uid=$WS_UID,gid=$WS_GID,_netdev 0 0"' in block


def test_unmount_block_unmounts_and_cleans_fstab():
    block = build_unmount_block(path="/home/ubuntu/my-bucket")
    assert "fusermount -u /home/ubuntu/my-bucket" in block
    # Removes the fstab entry so it doesn't remount on next boot.
    assert "grep -v ' /home/ubuntu/my-bucket ' /etc/fstab" in block
