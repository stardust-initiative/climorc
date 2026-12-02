"""`climorc gcp partitions` resolves availability once, so rendering stays pure."""

from unittest.mock import patch

from typer.testing import CliRunner

from climorc.app import app

runner = CliRunner()

EUW4B = {"h4d-standard-192", "h3-standard-88", "c2d-highcpu-112", "n2-standard-8"}
USC1B = {"h4d-standard-192", "c2d-highcpu-112", "n2-standard-8"}  # no h3 in this zone


def invoke(offered, *args):
    with (
        patch("climorc.gcp.partitions.check_gcp_authentication"),
        patch("climorc.gcp.partitions.get_gcp_project_id", return_value="proj"),
        patch("climorc.gcp.partitions.gcp_list_machine_types", return_value=offered),
    ):
        return runner.invoke(app, ["gcp", "partitions", "list", *args])


def test_reports_what_the_zone_offers():
    r = invoke(EUW4B, "-z", "europe-west4-b")
    assert r.exit_code == 0
    for fam in ("h4d", "h3", "c2d"):
        assert fam in r.output
    for machine in ("h4d-standard-192", "h3-standard-88", "c2d-highcpu-112"):
        line = next(line for line in r.output.splitlines() if machine in line)
        assert "not offered" not in line
    c4d_line = next(line for line in r.output.splitlines() if "c4d-highcpu-384" in line)
    assert "not offered" in c4d_line


def test_a_family_the_zone_lacks_is_called_out_not_silently_dropped():
    """us-central1-b has no h3. A blueprint comment claimed this for a year; the
    point of the command is that nobody has to trust the comment."""
    r = invoke(USC1B, "-z", "us-central1-b")
    assert r.exit_code == 0
    assert "not offered in this zone" in r.output
    h3_line = next(line for line in r.output.splitlines() if "h3-standard-88" in line)
    assert "not offered" in h3_line


def test_yaml_emits_a_block_the_registry_will_actually_accept():
    """The output has to be *usable*, not merely accurate (#247).

    us-central1-b offers h4d and c2d but no h3, and {h4d, c2d} matches no blueprint
    template. Emitting both -- which this test used to assert -- produced a block that
    `normalize_gcp` rejected, from the command whose whole job is to compose one.
    """
    r = invoke(USC1B, "-z", "us-central1-b", "--yaml")
    assert r.exit_code == 0
    body = r.output
    assert "partitions:" in body
    assert "h4d: {default: true}" in body
    # Never write down a partition the zone cannot provide...
    assert "h3: " not in body
    # ...and never write down a combination no template can wire.
    assert "c2d: {}" not in body
    # But say why it was dropped, so the omission is not mysterious.
    assert "c2d" in body and "no blueprint template covers" in body


def test_yaml_block_round_trips_through_the_registry():
    """The composed block must survive the resolver that rendering uses."""
    import yaml as _yaml

    from climorc import registry

    r = invoke(USC1B, "-z", "us-central1-b", "--yaml")
    assert r.exit_code == 0
    block = "\n".join(line for line in r.output.splitlines() if not line.startswith("#"))
    parsed = _yaml.safe_load(block)
    cfg = registry.normalize_gcp("probe", {"zone": "us-central1-b", **parsed}, prefix="p", project="proj")
    assert cfg["partitions"] == ["h4d"]


def test_yaml_emits_all_three_when_the_zone_supports_the_multi_shape():
    r = invoke(EUW4B, "-z", "europe-west4-b", "--yaml")
    assert r.exit_code == 0
    for fam in ("h4d", "h3", "c2d"):
        assert f"{fam}: " in r.output
    assert "no blueprint template covers" not in r.output


def test_a_zone_with_no_hpc_families_fails_rather_than_emitting_nothing():
    r = invoke({"n2-standard-8"}, "-z", "somewhere-else-a")
    assert r.exit_code != 0


def test_availability_is_not_promised_as_capacity():
    """A type offered in a zone can still be stock-constrained; say so."""
    r = invoke(EUW4B, "-z", "europe-west4-b")
    assert "not capacity" in r.output
