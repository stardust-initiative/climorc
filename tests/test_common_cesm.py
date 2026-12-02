"""Tests for climorc.common.cesm — pure Python logic, no mocking needed."""

import pytest

from climorc.common.cesm import (
    CESM_PE_RECOMMENDATIONS,
    COMPSET_TYPES,
    get_compset_type,
    parse_resolution,
    print_suggest_tasks,
)

# --- parse_resolution ---


@pytest.mark.parametrize(
    "resolution, expected",
    [
        ("f19_g17", ("f19", "g17")),
        ("f09_g17", ("f09", "g17")),
        ("f45_g37", ("f45", "g37")),
        ("f09_g16", ("f09", "g16")),
        ("F19_G17", ("f19", "g17")),  # case insensitive
        ("f19_f19_mg17", ("f19_f19_mg17", "g17")),  # three-part falls through to default
        ("f19", ("f19", "g17")),  # single part defaults ocean to g17
    ],
)
def test_parse_resolution(resolution, expected):
    assert parse_resolution(resolution) == expected


# --- get_compset_type ---


@pytest.mark.parametrize(
    "compset, expected",
    [
        ("B1850", "B"),
        ("FHIST", "F"),
        ("I2000Clm50Sp", "I"),
        ("G1850ECO", "G"),
        ("CTEST", "C"),
        ("S", "S"),
        ("", "B"),  # empty defaults to B
    ],
)
def test_get_compset_type(compset, expected):
    assert get_compset_type(compset) == expected


# --- CESM_PE_RECOMMENDATIONS structure ---


def test_pe_recommendations_keys_are_tuples():
    for key in CESM_PE_RECOMMENDATIONS:
        assert isinstance(key, tuple)
        assert len(key) == 2


def test_pe_recommendations_values_are_four_tuples():
    for key, compset_dict in CESM_PE_RECOMMENDATIONS.items():
        for compset_type, value in compset_dict.items():
            assert compset_type in COMPSET_TYPES, f"Unknown compset type: {compset_type}"
            assert len(value) == 4, f"Expected 4-tuple for {key}/{compset_type}"
            min_n, rec_n, max_n, notes = value
            assert isinstance(min_n, int) and min_n > 0
            assert isinstance(rec_n, int) and rec_n >= min_n
            assert isinstance(max_n, int) and max_n >= rec_n
            assert isinstance(notes, str)


# --- print_suggest_tasks (output check via capsys) ---


def test_print_suggest_tasks_coupled(capsys):
    """B compset should print component layout with per-component NTASKS."""
    print_suggest_tasks(
        compset="B1850",
        resolution="f19_g17",
        nodes=None,
        tasks_per_node=192,
        show_xmlchange=True,
        platform_label="TestPlatform",
    )
    captured = capsys.readouterr().out
    assert "TestPlatform" in captured
    assert "B1850" in captured
    assert "ATM" in captured
    assert "OCN" in captured
    assert "xmlchange" in captured


def test_print_suggest_tasks_non_coupled(capsys):
    """F compset should print simplified layout."""
    print_suggest_tasks(
        compset="FHIST",
        resolution="f09_g17",
        nodes=2,
        tasks_per_node=192,
        show_xmlchange=True,
        platform_label="TestPlatform",
    )
    captured = capsys.readouterr().out
    assert "FHIST" in captured
    assert "NTASKS=384" in captured  # 2 nodes * 192


def test_print_suggest_tasks_no_xmlchange(capsys):
    """With show_xmlchange=False, should not print the 'xmlchange commands:' section header."""
    print_suggest_tasks(
        compset="B1850",
        resolution="f19_g17",
        nodes=1,
        tasks_per_node=192,
        show_xmlchange=False,
        platform_label="TestPlatform",
    )
    captured = capsys.readouterr().out
    assert "xmlchange commands:" not in captured


def test_print_suggest_tasks_unknown_resolution(capsys):
    """Unknown resolution should print default estimate warning."""
    print_suggest_tasks(
        compset="B1850",
        resolution="f01_g01",
        nodes=None,
        tasks_per_node=192,
        show_xmlchange=False,
        platform_label="TestPlatform",
    )
    captured = capsys.readouterr().out
    assert "No specific recommendation" in captured


def test_print_suggest_tasks_with_machine_label(capsys):
    """machine_label should appear in output."""
    print_suggest_tasks(
        compset="FHIST",
        resolution="f19_g17",
        nodes=1,
        tasks_per_node=192,
        show_xmlchange=False,
        platform_label="GCP",
        machine_label="h4d-standard-192",
    )
    captured = capsys.readouterr().out
    assert "h4d-standard-192" in captured
