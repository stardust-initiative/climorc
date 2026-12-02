"""Shared shell-snippet builders for mounting object-store buckets on workstations.

Both clouds mount a bucket through a FUSE filesystem (``gcsfuse`` on GCP, ``s3fs``
on AWS) and persist it with an ``/etc/fstab`` ``_netdev`` entry so the OS remounts
it automatically on every boot. These builders centralise that logic so the two
clouds stay consistent and the bash is:

* **idempotent** — re-mounting an already-mounted path is a no-op and the fstab
  entry is never duplicated;
* **resilient** — a missing/inaccessible bucket is logged and skipped rather than
  aborting the caller (``required=False``, used by launch user-data, which runs
  under ``set -e`` and mounts a best-effort default), or surfaced as a hard error
  (``required=True``, used by the on-demand ``ws mount`` command so the CLI fails
  loudly);
* **safe on reboot** — the fstab entry is written only when the live mount
  succeeds, so a dead bucket never leaves an entry that fails at boot.

The blocks are plain bash with no shebang and no ``set -e`` of their own, so they
can be injected into a larger launch script or wrapped standalone for SSH.
"""


def ws_mount_path(user: str, mount_dir: str) -> str:
    """Absolute mount path for a workstation user's bucket mount."""
    return f"/home/{user}/{mount_dir}"


def build_mount_block(
    *,
    bucket: str,
    path: str,
    user: str,
    mount_cmd: str,
    fstab_type: str,
    fstab_opts: str,
    required: bool,
) -> str:
    """Bash that mounts ``bucket`` at ``path`` now and persists it in ``/etc/fstab``.

    ``mount_cmd`` is the live FUSE mount invocation (it may reference ``$WS_UID`` /
    ``$WS_GID``, which this block defines). ``fstab_type``/``fstab_opts`` are the
    fstab fields used for boot-time remount. When ``required`` is true a failed
    mount exits non-zero; otherwise it is logged and skipped.
    """
    if required:
        on_fail = f'echo "ERROR: could not mount {bucket} at {path} (missing or inaccessible?)" >&2\n    exit 1'
    else:
        on_fail = f'echo "WARNING: could not mount {bucket} at {path} (missing or inaccessible?), skipping"'

    # NOTE: the fstab line is written with double quotes so $WS_UID/$WS_GID in
    # fstab_opts expand to concrete numbers at write time. A literal "$WS_UID" in
    # /etc/fstab would make `mount -a` fail on every reboot, silently breaking the
    # "persists across restarts" guarantee.
    return f"""
WS_UID=$(id -u {user})
WS_GID=$(id -g {user})
mkdir -p {path}
chown {user}:{user} {path}
if mountpoint -q {path}; then
    echo "{bucket} already mounted at {path}"
elif {mount_cmd}; then
    echo "Mounted {bucket} at {path}"
    if ! grep -q ' {path} ' /etc/fstab; then
        echo "{bucket} {path} {fstab_type} {fstab_opts} 0 0" >> /etc/fstab
    fi
else
    {on_fail}
fi
"""


def build_unmount_block(*, path: str) -> str:
    """Bash that unmounts ``path`` (if mounted) and removes its ``/etc/fstab`` entry.

    Identical across clouds — both gcsfuse and s3fs are FUSE mounts. Idempotent:
    unmounting a path that isn't mounted, or with no fstab entry, is a no-op.
    """
    return f"""
if mountpoint -q {path}; then
    fusermount -u {path} 2>/dev/null || umount {path}
    echo "Unmounted {path}"
else
    echo "{path} is not mounted"
fi
if grep -q ' {path} ' /etc/fstab; then
    grep -v ' {path} ' /etc/fstab > /etc/fstab.tmp && mv /etc/fstab.tmp /etc/fstab
    echo "Removed {path} from /etc/fstab"
fi
"""
