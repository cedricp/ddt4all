"""ECUs sharing the same identifiers at different addresses (UDM / UDM_29b)."""

from types import SimpleNamespace

import pytest

from ddt4all.core.ecu.ecu_ident import EcuIdent
from ddt4all.core.ecu.ecu_scanner import EcuScanner
import ddt4all.options as options


def make_ident(name, addr, version="F01", diagversion="16"):
    return EcuIdent(
        diagversion, "PLASTIC OMNIUM", "9000", version, name, "UDM", name + ".json",
        "CAN", [], addr,
    )


@pytest.fixture
def make_scanner(monkeypatch):
    logview = SimpleNamespace(append=lambda message: None)
    monkeypatch.setattr(options, "main_window", SimpleNamespace(logview=logview))

    def make(targets):
        scanner = EcuScanner.__new__(EcuScanner)
        scanner.ecu_database = SimpleNamespace(targets=targets, addr_group_mapping={})
        scanner.ecus = {}
        scanner.approximate_ecus = {}
        scanner.num_ecu_found = 0
        return scanner

    return make


def identify(scanner, addr, protocol="CAN"):
    return scanner.check_ecu2("16", "PLASTIC OMNIUM", "9000", "F04", None, addr, protocol)


def found(ecus):
    return {ecu.name: ecu.addr for ecu in ecus.values()}


@pytest.mark.parametrize("version, kind", [("F01", "approximate_ecus"), ("F04", "ecus")])
@pytest.mark.parametrize("order", [("D3", "E1"), ("E1", "D3")])
def test_each_address_gets_its_own_file(make_scanner, version, kind, order):
    scanner = make_scanner([make_ident("11b", "D3", version), make_ident("29b", "E1", version)])
    for addr in order:
        assert identify(scanner, addr) is True
    assert found(getattr(scanner, kind)) == {"11b": "D3", "29b": "E1"}
    assert scanner.num_ecu_found == 2


def test_approximate_match_rejects_other_address(make_scanner):
    scanner = make_scanner([make_ident("11b", "D3")])
    assert identify(scanner, "E1") is False
    assert scanner.approximate_ecus == {}


def test_approximate_match_rejects_other_diagversion(make_scanner):
    scanner = make_scanner([make_ident("11b", "D3", diagversion="1")])
    assert identify(scanner, "D3") is False


def test_exact_match_at_other_address_is_only_a_fallback(make_scanner):
    scanner = make_scanner([make_ident("11b", "D3", "F04")])
    assert identify(scanner, "E1") is True
    assert found(scanner.ecus) == {"11b": "E1"}
    # The overwritten address must not hide the database one on a later scan
    assert scanner.ecu_database.targets[0].hasAddress("D3")


def test_doip_approximate_match_has_the_address_too(make_scanner):
    scanner = make_scanner([make_ident("11b", "D3"), make_ident("other", "58")])
    assert identify(scanner, "D3", "DoIP") is True
    assert found(scanner.approximate_ecus) == {"11b": "D3"}
