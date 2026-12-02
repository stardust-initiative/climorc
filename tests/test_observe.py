"""Tests for climorc.observe — ClickHouse Cloud start/stop cost control.

Network is always mocked; these assert credential resolution, URL/auth
construction, idempotent short-circuiting, and the CLI surface.
"""

import base64
import json
import urllib.error
from unittest.mock import patch

import pytest
import typer
from typer.testing import CliRunner

from climorc import observe
from climorc.app import app
from climorc.config import ObserveSettings

runner = CliRunner()


def _conn():
    return {
        "base": "https://api.clickhouse.cloud/v1",
        "org": "org-uuid",
        "service": "svc-uuid",
        "key_id": "kid",
        "key_secret": "ksecret",
    }


# ---------------------------------------------------------------------------
# Credential resolution
# ---------------------------------------------------------------------------


def test_api_conn_errors_when_credentials_missing():
    with (
        patch.object(observe.settings, "observe", ObserveSettings(_env_file=None)),
        pytest.raises(typer.BadParameter) as exc,
    ):
        observe._api_conn()
    # Names every missing .env var so the user knows what to add.
    for env in observe._REQUIRED.values():
        assert env in str(exc.value)


def test_api_conn_returns_conn_when_set():
    filled = ObserveSettings(
        _env_file=None,
        clickhouse_org_id="org-uuid",
        clickhouse_service_id="svc-uuid",
        clickhouse_api_key_id="kid",
        clickhouse_api_key_secret="ksecret",
    )
    with patch.object(observe.settings, "observe", filled):
        conn = observe._api_conn()
    assert conn["org"] == "org-uuid"
    assert conn["service"] == "svc-uuid"
    assert conn["base"] == "https://api.clickhouse.cloud/v1"


# ---------------------------------------------------------------------------
# URL / auth construction
# ---------------------------------------------------------------------------


def test_service_url():
    assert observe._service_url(_conn()) == "https://api.clickhouse.cloud/v1/organizations/org-uuid/services/svc-uuid"


def test_auth_header_is_basic_key_id_secret():
    header = observe._auth_header(_conn())
    assert header.startswith("Basic ")
    decoded = base64.b64decode(header.split(" ", 1)[1]).decode()
    assert decoded == "kid:ksecret"


# ---------------------------------------------------------------------------
# State transitions
# ---------------------------------------------------------------------------


def test_start_when_stopped_issues_patch_start():
    with (
        patch.object(observe, "_get_state", return_value="stopped"),
        patch.object(observe, "_set_state") as mock_set,
    ):
        observe._toggle(_conn(), "start", up=True)
    mock_set.assert_called_once()
    assert mock_set.call_args[0][1] == "start"


def test_stop_when_running_issues_patch_stop():
    with (
        patch.object(observe, "_get_state", return_value="running"),
        patch.object(observe, "_set_state") as mock_set,
    ):
        observe._toggle(_conn(), "stop", up=False)
    mock_set.assert_called_once()
    assert mock_set.call_args[0][1] == "stop"


def test_start_when_already_running_is_noop():
    with (
        patch.object(observe, "_get_state", return_value="running"),
        patch.object(observe, "_set_state") as mock_set,
    ):
        observe._toggle(_conn(), "start", up=True)
    mock_set.assert_not_called()


def test_stop_when_already_stopped_is_noop():
    with (
        patch.object(observe, "_get_state", return_value="stopped"),
        patch.object(observe, "_set_state") as mock_set,
    ):
        observe._toggle(_conn(), "stop", up=False)
    mock_set.assert_not_called()


def test_toggle_http_error_exits_nonzero():
    err = urllib.error.HTTPError("url", 403, "Forbidden", {}, None)
    with (
        patch.object(observe, "_get_state", side_effect=err),
        pytest.raises(typer.Exit) as exc,
    ):
        observe._toggle(_conn(), "start", up=True)
    assert exc.value.exit_code == 1


# ---------------------------------------------------------------------------
# API request plumbing
# ---------------------------------------------------------------------------


def test_get_state_unwraps_result_envelope():
    with patch.object(observe, "_api_request", return_value={"result": {"state": "idle"}}):
        assert observe._get_state(_conn()) == "idle"


def test_set_state_patches_state_endpoint_with_command_body():
    with patch.object(observe, "_api_request", return_value={}) as mock_req:
        observe._set_state(_conn(), "stop")
    method, url, _conn_arg, body = mock_req.call_args[0]
    assert method == "PATCH"
    assert url.endswith("/services/svc-uuid/state")
    assert body == {"command": "stop"}


def test_api_request_sends_auth_and_json_body():
    class FakeResp:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return b'{"result": {"state": "running"}}'

    with patch("climorc.observe.urllib.request.urlopen", return_value=FakeResp()) as mock_open:
        out = observe._api_request("PATCH", "https://x/state", _conn(), {"command": "start"})
    assert out == {"result": {"state": "running"}}
    request = mock_open.call_args[0][0]
    assert request.method == "PATCH"
    assert request.get_header("Authorization").startswith("Basic ")
    assert json.loads(request.data) == {"command": "start"}


# ---------------------------------------------------------------------------
# CLI surface
# ---------------------------------------------------------------------------


def test_cli_status_prints_state():
    with (
        patch.object(observe, "_api_conn", return_value=_conn()),
        patch.object(observe, "_get_state", return_value="stopped"),
    ):
        result = runner.invoke(app, ["observe", "status"])
    assert result.exit_code == 0
    assert "stopped" in result.output


def test_cli_start_missing_creds_errors():
    with patch.object(observe.settings, "observe", ObserveSettings(_env_file=None)):
        result = runner.invoke(app, ["observe", "start"])
    assert result.exit_code != 0
    assert "CLIMORC_OBSERVE_CLICKHOUSE_API_KEY_ID" in result.output
