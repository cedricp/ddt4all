"""Unit tests for EcuIdent case-insensitive identity matching.

Covers the fix for supplier names reported by the vehicle with a different
letter casing than the one stored in the ECU database (e.g. vehicle "LEAR"
vs database "lear", vehicle "Visteon" vs database "visteon").
"""

from ddt4all.core.ecu.ecu_ident import EcuIdent


def make_ident(supplier="LEAR", soft="00A5", version="8300", diagversion="8"):
    return EcuIdent(
        diagversion, supplier, soft, version,
        "Engine ECU", "Engine", "engine.json", "CAN", [], "04",
    )


def test_check_with_matches_case_insensitive_supplier():
    # Vehicle reports lowercase "lear", database stores uppercase "LEAR".
    target = make_ident(supplier="LEAR")
    assert target.checkWith("8", "lear", "00A5", "8300", "04", ignore_case=True) is True


def test_check_with_matches_case_insensitive_soft():
    # Vehicle reports lowercase soft number, database stores uppercase.
    target = make_ident(soft="00A5")
    assert target.checkWith("8", "LEAR", "00a5", "8300", "04", ignore_case=True) is True


def test_check_with_matches_case_insensitive_version():
    # Vehicle reports lowercase version, database stores uppercase.
    target = make_ident(version="AS00")
    assert target.checkWith("8", "LEAR", "00A5", "as00", "04", ignore_case=True) is True


def test_check_with_matches_mixed_case_all_fields():
    target = make_ident(supplier="visteon", soft="00a5", version="8300")
    assert target.checkWith("8", "VISTEON", "00A5", "8300", "04", ignore_case=True) is True


def test_check_with_ignores_surrounding_whitespace_and_case():
    target = make_ident(supplier="  LEAR  ", soft="  00A5  ", version="  8300  ")
    assert target.checkWith("8", "\tlear\n", "00a5", "8300", "04", ignore_case=True) is True


def test_check_with_still_fails_on_different_supplier():
    target = make_ident(supplier="LEAR")
    assert target.checkWith("8", "Visteon", "00A5", "8300", "04", ignore_case=True) is False


def test_check_with_still_fails_on_different_soft():
    target = make_ident(soft="00A5")
    assert target.checkWith("8", "LEAR", "00A6", "8300", "04", ignore_case=True) is False


def test_check_with_prefix_match_is_case_insensitive():
    # Database supplier is a prefix of the vehicle-reported supplier.
    target = make_ident(supplier="LEAR")
    assert target.checkWith("8", "lear_corporation", "00A5", "8300", "04", ignore_case=True) is True


def test_check_approximate_matches_case_insensitive_supplier():
    target = make_ident(supplier="LEAR")
    assert target.checkApproximate("8", "lear", "00A5", "04", ignore_case=True) is True


def test_check_approximate_matches_case_insensitive_soft():
    target = make_ident(soft="00A5")
    assert target.checkApproximate("8", "LEAR", "00a5", "04", ignore_case=True) is True


def test_check_approximate_still_fails_on_different_supplier():
    target = make_ident(supplier="LEAR")
    assert target.checkApproximate("8", "Visteon", "00A5", "04", ignore_case=True) is False


def test_check_approximate_still_fails_on_different_soft():
    target = make_ident(soft="00A5")
    assert target.checkApproximate("8", "LEAR", "00A6", "04", ignore_case=True) is False
