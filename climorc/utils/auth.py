"""Authentication helpers."""

import os


def get_current_user() -> str:
    """Get the current OS user name."""
    try:
        return os.getlogin()
    except OSError:
        import getpass

        return getpass.getuser()
