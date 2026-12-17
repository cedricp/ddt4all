"""Suppliers with non UTF-8 bytes (UCH 26, MIU 59) must reach the database comparison unchanged."""

import pytest

import ddt4all.options as options
from ddt4all.core.ecu.ecu_ident import EcuIdent
from ddt4all.core.ecu.ecu_scanner import EcuScanner

UCH = b"CONTINENTAL AUTOMOTIVE\xde\xdeSWEET400 Renault HighLine 433MHz" + b"\xde" * 8


def ident(supplier):
    return EcuIdent("149", supplier, "143312", "1016", "BCM", "UCH", "bcm.json", "CAN", [], "26")


def scanned_supplier(mocker, monkeypatch, raw):
    replies = {"22F1A0": "62 F1 A0 95", "22F18A": "62 F1 8A " + raw.hex(" ").upper(),
               "22F194": "62 F1 94 31 34 33 33 31 32", "22F195": "62 F1 95 31 30 31 36"}
    device = mocker.MagicMock()
    device.request.side_effect = lambda req, **kwargs: replies[req]
    monkeypatch.setattr(options, "elm", device, raising=False)
    monkeypatch.setattr(options, "simulation_mode", False)
    scanner = mocker.MagicMock()
    assert EcuScanner.identify_new(scanner, "26", None) is True
    return scanner.check_ecu2.call_args[0][1]


@pytest.mark.parametrize("raw", [UCH, b"\xff" * 64], ids=["DE-inside", "all-FF"])
def test_non_utf8_supplier_matches_the_database(mocker, monkeypatch, raw):
    assert len(raw) == 64
    supplier = scanned_supplier(mocker, monkeypatch, raw)
    assert ident(raw.decode("latin-1")).checkWith("149", supplier, "143312", "1016", "26")


def test_ff_padding_does_not_prevent_a_match(mocker, monkeypatch):
    supplier = scanned_supplier(mocker, monkeypatch, b"VDO" + b"\xff" * 10)
    assert ident("VDO").checkWith("149", supplier, "143312", "1016", "26")
    assert ident("VDO").checkApproximate("149", supplier, "143312", "26")
