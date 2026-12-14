"""AWS constants and defaults."""

from climorc.config import settings

# The default cluster's region. When the registry cannot supply one, `...` makes every
# `--region` option that defaults to it required, rather than guessing a region.
AWS_DEFAULT_REGION = settings.aws.default_region or ...
AWS_DEFAULT_PROFILE = settings.aws.default_profile
AWS_DEFAULT_SSH_USER = settings.aws.default_ssh_user
AWS_DEFAULT_KEY_NAME = settings.aws.default_key_name
AWS_WS_INSTANCE_TYPE = settings.aws.ws_instance_type
AWS_WS_TAG_KEY = settings.aws.ws_tag_key
AWS_WS_TAG_VALUE = settings.aws.ws_tag_value


def get_cluster_config(alias: str | None = None) -> dict:
    """Get cluster config for an alias (eu, etc.)."""
    return settings.aws.get_cluster_config(alias)
