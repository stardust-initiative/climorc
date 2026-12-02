"""Start/stop the shared ClickHouse Cloud service — observability cost control.

The whole telemetry + cost stack ships into one ClickHouse Cloud service. Billing
is mostly compute, and the service otherwise runs 24/7 because the always-on OTel
collectors insert continuously (defeating auto-idle). A **stopped** service bills
$0 compute and — unlike an *idle* one — is NOT woken by an incoming query/insert;
it requires an explicit start. The collectors' inserts simply fail and are dropped
while it's stopped, so this is a hard cost cutoff that needs no node-side changes.

Workflow:
  climorc observe start   # BEFORE a long job you want to observe, or a debug session
  climorc observe status  # running | idle | stopped | starting | ...
  climorc observe stop    # when done — ends compute billing

Control is the ClickHouse Cloud control-plane API (/state endpoint), authenticated
with an organization API key read from the repo-root .env (CLIMORC_OBSERVE_* vars).
"""

from __future__ import annotations

import base64
import json
import urllib.error
import urllib.request

import typer

from climorc.config import settings
from climorc.utils.console import console

app = typer.Typer(help="Start/stop the shared ClickHouse Cloud service (observability cost control)")

# attr on ObserveSettings -> the .env var the user must set. API url has a default.
_REQUIRED = {
    "clickhouse_org_id": "CLIMORC_OBSERVE_CLICKHOUSE_ORG_ID",
    "clickhouse_service_id": "CLIMORC_OBSERVE_CLICKHOUSE_SERVICE_ID",
    "clickhouse_api_key_id": "CLIMORC_OBSERVE_CLICKHOUSE_API_KEY_ID",
    "clickhouse_api_key_secret": "CLIMORC_OBSERVE_CLICKHOUSE_API_KEY_SECRET",
}

# ClickHouse Cloud service states that mean compute is up (or on its way up) vs down.
_UP_STATES = {"running", "idle", "starting", "awaking", "provisioning"}
_DOWN_STATES = {"stopped", "stopping"}


def _api_conn() -> dict:
    """Resolve the ClickHouse Cloud API connection from settings/.env.

    Raises a clear BadParameter naming the missing .env vars if the key isn't
    already there.
    """
    obs = settings.observe
    missing = [env for attr, env in _REQUIRED.items() if not getattr(obs, attr)]
    if missing:
        raise typer.BadParameter(
            "Missing ClickHouse Cloud API credentials. Add these to the repo-root .env:\n  "
            + "\n  ".join(f"{env}=..." for env in missing)
            + "\n(Create an organization API key in the ClickHouse Cloud console → API keys.)"
        )
    return {
        "base": obs.clickhouse_api_url.rstrip("/"),
        "org": obs.clickhouse_org_id,
        "service": obs.clickhouse_service_id,
        "key_id": obs.clickhouse_api_key_id,
        "key_secret": obs.clickhouse_api_key_secret,
    }


def _service_url(conn: dict) -> str:
    return f"{conn['base']}/organizations/{conn['org']}/services/{conn['service']}"


def _auth_header(conn: dict) -> str:
    token = base64.b64encode(f"{conn['key_id']}:{conn['key_secret']}".encode()).decode()
    return f"Basic {token}"


def _api_request(method: str, url: str, conn: dict, body: dict | None = None) -> dict:
    """Call the ClickHouse Cloud API over HTTPS (stdlib only). Returns parsed JSON."""
    data = json.dumps(body).encode("utf-8") if body is not None else None
    request = urllib.request.Request(  # noqa: S310 - fixed https ClickHouse Cloud API
        url,
        data=data,
        method=method,
        headers={"Authorization": _auth_header(conn), "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310
        raw = response.read()
    return json.loads(raw) if raw else {}


def _get_state(conn: dict) -> str:
    """Current service state; ClickHouse Cloud wraps the payload under `result`."""
    result = _api_request("GET", _service_url(conn), conn)
    return result.get("result", {}).get("state", "unknown")


def _set_state(conn: dict, command: str) -> dict:
    return _api_request("PATCH", f"{_service_url(conn)}/state", conn, {"command": command})


def _toggle(conn: dict, command: str, up: bool) -> None:
    """Move the service up (start) or down (stop), short-circuiting if already there."""
    already = _UP_STATES if up else _DOWN_STATES
    try:
        state = _get_state(conn)
        if state in already:
            console.print(f"[green]Service already {state} — nothing to do.[/green]")
            return
        _set_state(conn, command)
    except urllib.error.HTTPError as e:
        detail = e.read().decode(errors="replace") if hasattr(e, "read") else ""
        console.print(f"[red]ClickHouse Cloud API error {e.code}: {e.reason}[/red]")
        if detail:
            console.print(f"[dim]{detail}[/dim]")
        raise typer.Exit(1)
    except urllib.error.URLError as e:
        console.print(f"[red]Could not reach ClickHouse Cloud API: {e.reason}[/red]")
        raise typer.Exit(1)
    verb = "start" if up else "stop"
    console.print(
        f"[green]Requested {verb}.[/green] Transitions take ~20–30s; check with [cyan]climorc observe status[/cyan]."
    )


@app.command()
def status() -> None:
    """Show the current ClickHouse Cloud service state."""
    conn = _api_conn()
    try:
        state = _get_state(conn)
    except urllib.error.HTTPError as e:
        console.print(f"[red]ClickHouse Cloud API error {e.code}: {e.reason}[/red]")
        raise typer.Exit(1)
    except urllib.error.URLError as e:
        console.print(f"[red]Could not reach ClickHouse Cloud API: {e.reason}[/red]")
        raise typer.Exit(1)
    console.print(f"ClickHouse service [cyan]{conn['service']}[/cyan]: [bold]{state}[/bold]")


@app.command()
def start() -> None:
    """Start the service so telemetry ingests and Grafana can query.

    Run this BEFORE a long job you want to observe — telemetry emitted while the
    service is stopped is dropped by the collectors after their retry window.
    """
    _toggle(_api_conn(), "start", up=True)


@app.command()
def stop() -> None:
    """Stop the service to end compute billing.

    Collectors keep running; their inserts fail and are dropped. A stopped service
    is NOT woken by queries/inserts — restart it with `climorc observe start`.
    """
    _toggle(_api_conn(), "stop", up=False)
