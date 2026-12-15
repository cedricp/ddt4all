"""ECU identification when the vehicle and the database disagree on casing."""

from types import SimpleNamespace

import pytest

from ddt4all.core.ecu.ecu_ident import EcuIdent
from ddt4all.core.ecu.ecu_scanner import EcuScanner
import ddt4all.options as options


def make_ident(supplier="LEAR", soft="00A5", version="AS00", name="ECU"):
    return EcuIdent(
        "8", supplier, soft, version, name, "Group", name + ".json", "CAN", [], "04",
    )


@pytest.fixture
def scan(monkeypatch):
    logview = SimpleNamespace(append=lambda message: None)
    monkeypatch.setattr(options, "main_window", SimpleNamespace(logview=logview))

    def run(targets, supplier, soft, version):
        scanner = EcuScanner.__new__(EcuScanner)
        scanner.ecu_database = SimpleNamespace(targets=targets, addr_group_mapping={})
        scanner.ecus = {}
        scanner.approximate_ecus = {}
        scanner.num_ecu_found = 0
        found = scanner.check_ecu2("8", supplier, soft, version, None, "04", "CAN")
        assert scanner.num_ecu_found == len(scanner.ecus) + len(scanner.approximate_ecus)
        return (
            found,
            [ecu.name for ecu in scanner.ecus.values()],
            [ecu.name for ecu in scanner.approximate_ecus.values()],
        )

    return run


@pytest.mark.parametrize("reported", [
    ("lear", "00A5", "AS00"),
    ("LEAR", "00a5", "AS00"),
    ("LEAR", "00A5", "as00"),
    (" Lear_Corp ", "00a5", "As00"),
])
def test_casing_is_ignored_only_on_request(reported):
    assert make_ident().checkWith("8", *reported, "04") is False
    assert make_ident().checkWith("8", *reported, "04", ignore_case=True) is True


def test_ignoring_case_still_rejects_different_values():
    ident = make_ident()
    assert ident.checkWith("8", "Visteon", "00A5", "AS00", "04", ignore_case=True) is False
    assert ident.checkWith("8", "LEAR", "00A6", "AS00", "04", ignore_case=True) is False
    assert ident.checkApproximate("8", "Visteon", "00A5", "04", ignore_case=True) is False


@pytest.mark.parametrize("database, reported", [("lear", "LEAR"), ("VISTEON", "Visteon")])
def test_scan_finds_entry_stored_with_another_casing(scan, database, reported):
    targets = [make_ident(supplier=database)]
    assert scan(targets, reported, "00A5", "AS00") == (True, ["ECU"], [])


@pytest.mark.parametrize("reported, expected", [("e2cad", "lower"), ("E2CAD", "upper")])
@pytest.mark.parametrize("reverse", [False, True])
def test_scan_prefers_exact_casing_whatever_the_order(scan, reported, expected, reverse):
    targets = [make_ident("e2cad", name="lower"), make_ident("E2CAD", name="upper")]
    if reverse:
        targets.reverse()
    assert scan(targets, reported, "00A5", "AS00") == (True, [expected], [])


def test_scan_approximate_match_ignores_case(scan):
    targets = [make_ident("lear", version="1000", name="far"),
               make_ident("lear", version="2000", name="near")]
    assert scan(targets, "LEAR", "00A5", "2001") == (True, [], ["near"])


def test_scan_approximate_match_prefers_exact_casing(scan):
    targets = [make_ident("lear", version="2000", name="other_case"),
               make_ident("LEAR", version="1000", name="same_case")]
    assert scan(targets, "LEAR", "00A5", "2001") == (True, [], ["same_case"])


def test_scan_reports_unknown_ecu(scan):
    assert scan([make_ident()], "Visteon", "00A5", "AS00") == (False, [], [])
