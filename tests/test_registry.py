"""Derivation rules: what a two-line cluster entry expands into, and when it doesn't."""

import pytest

from climorc import registry, workspace
from climorc.exceptions import ClimorcError


def gcp(alias="alpha", **entry):
    return registry.normalize_gcp(alias, {"zone": "xx-west1-b", **entry}, prefix="acme", project="acme-cloud")


def aws(alias="delta", **entry):
    return registry.normalize_aws(
        alias, {"zone": "xx-north-1b", "compute": "hpc7a.96xlarge", **entry}, prefix="acme", profile="acme"
    )


@pytest.mark.parametrize(
    "region,code",
    [("xx-west1", "xxw1"), ("xx-east1", "xxe1"), ("xx-north-1", "xxn1"), ("asia-east1", "ase1")],
)
def test_region_code(region, code):
    assert registry.region_code(region) == code


def test_region_code_leaves_unrecognised_regions_alone():
    """Better a name climorc admits it cannot shorten than an invented bucket name."""
    assert registry.region_code("onprem") == "onprem"


def test_gcp_entry_derives_names_buckets_and_backends():
    cfg = gcp()
    assert cfg["cluster_name"] == "cesm-xxw1b"
    assert cfg["gcs_bucket"] == "acme-model-data-xxw1"
    assert cfg["backend_prefix"] == "gcp/cesm-hpc/xxw1b"
    assert cfg["gcluster_backend_prefix"] == "gcp/cesm-hpc-gcluster/xxw1b"
    assert cfg["slurm_label"] == "cesmxxw1b"
    assert cfg["subnetwork_name"] == "cesm-xxw1b-controller-subnet"
    assert cfg["config_batch"] is None  # rendered from the partitions, not a file
    assert cfg["environment"] == "prod"


def test_dev_is_inferred_from_the_alias_and_changes_every_derived_name():
    cfg = gcp("alpha-dev")
    assert cfg["dev"] is True
    assert cfg["cluster_name"] == "cesm-xxw1b-dev"
    assert cfg["gcs_bucket"] == "acme-model-data-xxw1-dev"
    assert cfg["slurm_label"] == "cesmxxw1bd"
    assert cfg["backend_prefix"] == "gcp/cesm-hpc/xxw1b-dev"
    assert cfg["max_nodes"]["h4d"] == registry.DEFAULT_MAX_NODES["dev"]["h4d"]


def test_shape_selects_partitions_task_count_and_blueprint():
    multi, single = gcp(), gcp(shape="h4d")
    assert multi["partitions"] == ["h4d", "h3", "c2d"] and multi["blueprint"] == "multi.yaml"
    assert single["partitions"] == ["h4d"] and single["blueprint"] == "h4d.yaml"
    # h4d is the default partition in both shapes: 192 single-threaded cores.
    assert multi["tasks_per_node"] == single["tasks_per_node"] == 192


def test_tasks_per_node_is_physical_cores_not_vcpus():
    """The runbook is the spec: "Partition CPU counts: c2d 56, h3 88, h4d 192".

    CESM places one MPI rank per *physical* core. h4d and h3 have SMT disabled so
    cores == vCPUs, but c2d-highcpu-112 exposes 112 vCPUs over 56 cores — and Slurm
    reports 56 for it. Taking the vCPU count doubles the rank count on any cluster
    whose default partition is c2d, which is exactly the h4d-stockout fallback the
    runbook recommends. Regression guard for issue #223.
    """
    assert registry.TASKS_PER_NODE == {"h4d": 192, "h3": 88, "c2d": 56, "c4d": 192}
    # And it must reach the derived config, not just the table.
    assert gcp(shape="multi", default_partition="c2d")["tasks_per_node"] == 56


def test_every_partition_gets_the_high_resume_timeout_default():
    """1800 s on every partition, not just h4d.

    #208 measured h4d's provisioning tail at 563-576 s, and an h3 node on a fresh
    cluster has been DOWNed by "not resumed by ResumeTimeout(300)" -- so
    the short default is not an h4d problem. Erring high is deliberate: too low
    falsely DOWNs a live node and requeues a running job, too high only delays
    noticing a node that was never coming.
    """
    blueprint = workspace.render_blueprint(gcp())
    for part in ("h4d", "h3", "c2d"):
        assert blueprint["vars"][f"{part}_resume_timeout"] == 1800, part


def test_unknown_shape_is_rejected_by_name():
    with pytest.raises(ClimorcError, match="unknown shape"):
        gcp(shape="gpu")


def test_every_derived_value_can_be_overridden():
    cfg = gcp(
        bucket="legacy-bucket", network="vpc-old", lustre_name="fs1", controller="n2-standard-8", nodes={"h4d": 7}
    )
    assert cfg["gcs_bucket"] == "legacy-bucket"
    assert cfg["network_name"] == "vpc-old"
    assert cfg["lustre_name"] == "fs1"
    assert cfg["controller_machine_type"] == "n2-standard-8"
    assert cfg["max_nodes"]["h4d"] == 7
    # An override for one partition leaves the others at their defaults.
    assert cfg["max_nodes"]["h3"] == registry.DEFAULT_MAX_NODES["prod"]["h3"]


def test_aws_prod_keeps_the_state_key_of_the_running_cluster():
    """Prod state lives under an unsuffixed key; deriving anything else orphans it."""
    assert aws()["backend_key"] == "aws/cesm-hpc/xxn1b/terraform.tfstate"
    assert aws("delta-dev")["backend_key"] == "aws/cesm-hpc/xxn1b-dev/terraform.tfstate"
    # One naming rule on both clouds: cesm-<code><zone-letter>[-dev], no -prod.
    assert aws()["cluster_name"] == "cesm-xxn1b"
    assert aws("delta-dev")["cluster_name"] == "cesm-xxn1b-dev"
    assert aws(cluster_name="cesm-xxn1b-prod")["cluster_name"] == "cesm-xxn1b-prod"


def test_default_alias_matches_the_cluster_name_on_both_clouds():
    assert registry.default_alias("us-central1-a") == "usc1a"
    assert registry.default_alias("eu-north-1b", dev=True) == "eun1b-dev"
    gcp = registry.normalize_gcp(registry.default_alias("xx-west1-b"), {"zone": "xx-west1-b"}, prefix="a", project="p")
    awsc = aws(registry.default_alias("xx-north-1b"))
    assert gcp["cluster_name"] == f"cesm-{gcp['alias']}" and awsc["cluster_name"] == f"cesm-{awsc['alias']}"


def test_aws_tfvars_block_passes_through_verbatim():
    cfg = aws(tfvars={"custom_ami_id": "ami-123", "compute_root_volume_size": 80})
    values = workspace.aws_tfvars(cfg, prefix="acme")
    assert values["custom_ami_id"] == "ami-123"
    assert values["compute_root_volume_size"] == 80
    assert values["cluster_name"] == "cesm-xxn1b"


def test_an_entry_naming_a_deployment_dir_is_left_exactly_as_written():
    """The older schema keeps its hand-maintained directories, derivation skipped."""
    entry = {"zone": "xx-west1-b", "cluster_name": "custom", "deployment_dir": "gcp/tf/deployments/x"}
    cfg = registry.normalize_gcp("alpha", entry, prefix="acme", project="p")
    assert cfg == {"alias": "alpha", "cloud": "gcp", **entry}


def test_an_entry_without_a_zone_is_left_exactly_as_written():
    entry = {"cluster_name": "custom", "region": "xx-west1", "gcs_bucket": "b"}
    cfg = registry.normalize_gcp("alpha", entry, prefix="acme", project="p")
    assert cfg == {"alias": "alpha", "cloud": "gcp", **entry}


def test_hcl_rendering_covers_the_types_tfvars_use():
    assert workspace.hcl("a") == '"a"'
    assert workspace.hcl(True) == "true"
    assert workspace.hcl(5) == "5"
    assert workspace.hcl(["a", "b"]) == '[\n  "a",\n  "b",\n]'


def test_a_map_tfvar_renders_as_an_hcl_object_not_a_quoted_dict():
    # `additional_labels` is map(string); rendering it through the string fallback
    # produced `"{'demo': 'example'}"`, which Terraform rejects at plan time (#263).
    assert workspace.hcl({"demo": "example"}) == '{\n  "demo" = "example"\n}'
    assert workspace.hcl({}) == "{}"


def test_a_nested_collection_is_indented_under_its_key():
    rendered = workspace.hcl({"outer": {"inner": "v"}, "lst": ["x"]})
    assert rendered == '{\n  "outer" = {\n    "inner" = "v"\n  }\n  "lst" = [\n    "x",\n  ]\n}'


def test_an_unset_tfvar_renders_as_null_rather_than_the_string_None():
    # Same fallthrough as the map bug: `tfvars: {foo:}` is None in YAML, and quoting
    # it hands Terraform the literal text "None".
    assert workspace.hcl(None) == "null"


def test_a_map_valued_tfvar_override_survives_into_the_rendered_body():
    body = workspace.tfvars_body({"additional_labels": {"demo": "example"}, "size": 1200})
    assert body == 'additional_labels = {\n  "demo" = "example"\n}\nsize              = 1200\n'


def test_inventory_name_matches_the_ansible_convention():
    assert workspace.inventory_name(gcp("alpha")) == "alpha-prod"
    assert workspace.inventory_name(gcp("alpha-dev")) == "alpha-dev"


def test_user_config_dir_is_searched_so_a_scientist_needs_no_repo(tmp_path, monkeypatch):
    from climorc.utils import paths

    monkeypatch.setenv("CLIMORC_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.delenv("CLIMORC_HOME", raising=False)
    assert paths.user_config_dir() in paths.config_search_path()


def test_named_config_home_is_not_widened_by_the_user_config_dir(tmp_path, monkeypatch):
    """Naming a root means that root: a stray registry elsewhere must not answer."""
    from climorc.utils import paths

    monkeypatch.setenv("CLIMORC_HOME", str(tmp_path))
    assert paths.config_search_path() == (tmp_path.resolve(),)


# --- partitions: declared directly, rather than picked from a closed shape enum -----


def test_partitions_can_be_declared_directly():
    """The point of #224: name the compute you want, don't pick from an enum."""
    as_dict = gcp(partitions={"h4d": {"default": True}, "h3": {}, "c2d": {}})
    as_list = gcp(partitions=["h4d", "h3", "c2d"])
    by_shape = gcp(shape="multi")
    assert as_dict["partitions"] == as_list["partitions"] == by_shape["partitions"]
    # Sugar and direct form must be indistinguishable downstream, or the two grow apart.
    assert as_dict["blueprint"] == by_shape["blueprint"]


def test_shape_remains_as_sugar_so_nothing_must_migrate():
    assert gcp(shape="h4d")["partitions"] == ["h4d"]
    assert gcp(partitions=["h4d"])["blueprint"] == gcp(shape="h4d")["blueprint"]


def test_partition_options_set_the_default_and_the_ceiling():
    cfg = gcp(partitions={"h4d": {"max_nodes": 7}, "h3": {"default": True}, "c2d": {}})
    assert cfg["default_partition"] == "h3"
    # tasks_per_node must follow the DEFAULT partition, not the first declared one.
    assert cfg["tasks_per_node"] == 88
    assert cfg["max_nodes"]["h4d"] == 7
    assert cfg["max_nodes"]["c2d"] == registry.DEFAULT_MAX_NODES["prod"]["c2d"]


def test_an_unknown_family_is_rejected_rather_than_rendered():
    with pytest.raises(ClimorcError, match="unknown GCP machine family"):
        gcp(partitions=["h4d", "gpu"])


def test_a_partition_set_no_template_covers_is_rejected_by_name():
    """Picking a near-miss template would render a cluster missing that compute."""
    with pytest.raises(ClimorcError, match="no blueprint template covers"):
        gcp(partitions=["h4d", "h3"])


def test_declaring_both_partitions_and_shape_is_an_error():
    with pytest.raises(ClimorcError, match="both 'partitions' and 'shape'"):
        gcp(partitions=["h4d"], shape="h4d")


def test_empty_partitions_is_an_error():
    with pytest.raises(ClimorcError, match="empty 'partitions'"):
        gcp(partitions=[])


def _image_families(node) -> list[str]:
    """Every instance_image.family in a blueprint, $(vars.*) resolved."""
    found = []

    def walk(obj):
        if isinstance(obj, dict):
            if "instance_image" in obj:
                found.append(obj["instance_image"]["family"])
            for value in obj.values():
                walk(value)
        elif isinstance(obj, list):
            for value in obj:
                walk(value)

    walk(node["deployment_groups"])
    variables = node["vars"]
    return [variables[f[len("$(vars.") : -1]] if f.startswith("$(vars.") and f.endswith(")") else f for f in found]


@pytest.mark.parametrize("shape,images", [("h4d", 2), ("multi", 4)])
def test_image_family_reaches_every_controller_and_compute_image(shape, images):
    """The configured family must reach every instance_image block, not just the config (#238).

    Both templates hardcoded `cesm-slurm-rocky9`, so a custom family was accepted,
    shown, and then silently ignored at deploy time.
    """
    default = _image_families(workspace.render_blueprint(gcp(shape=shape)))
    assert default == [registry.DEFAULT_GCP_IMAGE_FAMILY] * images

    custom = _image_families(workspace.render_blueprint(gcp(shape=shape, image_family="acme-slurm")))
    assert custom == ["acme-slurm"] * images


def test_image_family_precedence():
    """blueprint_vars > the cluster's own image_family > gcp.image_family > the default."""

    def family(entry, **kwargs):
        cfg = registry.normalize_gcp("alpha", {"zone": "xx-west1-b", **entry}, prefix="a", project="p", **kwargs)
        return workspace.render_blueprint(cfg)["vars"]["cesm_image_family"]

    assert family({}) == registry.DEFAULT_GCP_IMAGE_FAMILY
    assert family({}, image_family="org-wide") == "org-wide"
    assert family({"image_family": "this-cluster"}, image_family="org-wide") == "this-cluster"
    assert (
        family({"image_family": "this-cluster", "blueprint_vars": {"cesm_image_family": "escape-hatch"}})
        == "escape-hatch"
    )


# --- a bad entry is an error message, not a traceback (#247) ---------------- #


def test_bad_partition_set_raises_climorc_error_so_the_cli_can_print_it():
    """app.run() catches ClimorcError only.

    While these raised KeyError, one unusable entry printed a Python traceback — and
    because the registry resolves at import, it did so for commands that never touch
    that cluster, e.g. `climorc clusters list`.
    """
    from climorc.exceptions import ClimorcError as CE

    with pytest.raises(CE) as exc:
        registry.normalize_gcp(
            "probe",
            {"zone": "us-east1-b", "partitions": {"h4d": {}, "c2d": {}}},
            prefix="p",
            project="proj",
        )
    assert "no blueprint template covers" in str(exc.value)
    assert not isinstance(exc.value, KeyError)


def test_registry_errors_are_all_the_catchable_kind():
    """Every rejection path in _resolve_partitions, not just the one we hit."""
    from climorc.exceptions import ClimorcError as CE

    cases = [
        {"zone": "z", "shape": "nonsense"},
        {"zone": "z", "partitions": {"h4d": {}}, "shape": "h4d"},
        {"zone": "z", "partitions": {}},
        {"zone": "z", "partitions": {"gpu": {}}},
        {"zone": "z", "partitions": {"h4d": {}, "c2d": {}}},
    ]
    for entry in cases:
        with pytest.raises(CE):
            registry.normalize_gcp("probe", entry, prefix="p", project="proj")


# --- unknown keys are typos, not silent no-ops (#240) ---------------------- #


def _keys_read_by(*funcs) -> set[str]:
    """The entry keys a function actually reads, straight from its source."""
    import inspect
    import re

    src = "".join(inspect.getsource(f) for f in funcs)
    return {a or b for a, b in re.findall(r'entry\.get\("([a-z_]+)"|entry\["([a-z_]+)"\]', src)}


def test_gcp_allowlist_matches_what_normalize_actually_reads():
    """The allowlist and the code must not drift.

    A key added to normalize_gcp but not here would be rejected as a typo; a key
    removed from the code but left here would go back to silently doing nothing.
    """
    read = _keys_read_by(registry.normalize_gcp, registry._resolve_partitions, registry._dev)
    assert read == set(registry.GCP_ENTRY_KEYS)


def test_aws_allowlist_matches_what_normalize_actually_reads():
    read = _keys_read_by(registry.normalize_aws, registry._resolve_aws_partitions, registry._dev)
    assert read == set(registry.AWS_ENTRY_KEYS)


def test_the_gcs_bucket_typo_is_caught_with_a_suggestion():
    """#240's exact case: `gcs_bucket` is the normalized field name, so it is an easy
    thing to reach for — and it used to be accepted, ignored, and derived over."""
    from climorc.exceptions import ClimorcError as CE

    with pytest.raises(CE) as exc:
        registry.normalize_gcp(
            "example-dev",
            {"zone": "xx-east1-a", "gcs_bucket": "example-explicit-data"},
            prefix="example",
            project="example-project",
        )
    assert "gcs_bucket" in str(exc.value)
    assert "did you mean 'bucket'?" in str(exc.value)


def test_the_supported_spelling_still_wins():
    cfg = registry.normalize_gcp(
        "example-dev",
        {"zone": "xx-east1-a", "bucket": "example-explicit-data"},
        prefix="example",
        project="example-project",
    )
    assert cfg["gcs_bucket"] == "example-explicit-data"


def test_extension_dicts_are_not_rejected():
    """#240 is explicit that tfvars/blueprint_vars must keep taking arbitrary content."""
    cfg = registry.normalize_gcp(
        "example-dev",
        {
            "zone": "xx-east1-a",
            "tfvars": {"anything_at_all": 1},
            "blueprint_vars": {"lustre_size_gib": 18000, "whatever": "x"},
        },
        prefix="example",
        project="example-project",
    )
    assert cfg["tfvars"] == {"anything_at_all": 1}
    assert cfg["blueprint_vars"]["whatever"] == "x"


def test_an_entry_that_opts_out_of_derivation_is_still_passed_through():
    """Explicit entries are the operator's own; validating them would break the contract."""
    cfg = registry.normalize_gcp(
        "legacy",
        {"zone": "xx-east1-a", "deployment_dir": "/somewhere", "anything_goes": True},
        prefix="p",
        project="proj",
    )
    assert cfg["anything_goes"] is True


def test_every_real_registry_entry_passes_validation():
    """A local clusters.yaml beside the checkout must pass the rules climorc ships.

    (The shipped example is covered, filled in, by tests/test_examples.py.)"""
    from pathlib import Path

    import yaml as _yaml

    root = Path(__file__).resolve().parents[1]
    for name in ("clusters.yaml",):
        path = root / name
        if not path.is_file():
            continue
        data = _yaml.safe_load(path.read_text())
        prefix = data.get("prefix", "p")
        for alias, entry in (data.get("gcp", {}).get("clusters") or {}).items():
            registry.normalize_gcp(alias, entry or {}, prefix=prefix, project="proj")
        for alias, entry in (data.get("aws", {}).get("clusters") or {}).items():
            registry.normalize_aws(alias, entry or {}, prefix=prefix, profile="p")
