"""UDS identification: the software version (22F195) must not be truncated."""

import pytest

import ddt4all.options as options
from ddt4all.core.ecu.ecu_scanner import EcuScanner


@pytest.mark.parametrize("raw, expected", [
    (b"2019_JUL_31_08H00", "2019_JUL_31_08H00"),  # 17 characters
    (b"_kK9DcvRHEeenKcZMXr-Vww", "_kK9DcvRHEeenKcZMXr-Vww"),
    (b"V" * 32, "V" * 32),
    (b"0402" + b" " * 12, "0402"),
    (b"0402" + b"\x00" * 20, "0402"),
    (b"0402\xff\xff", "0402"),
])
def test_version_is_read_entirely_without_padding(mocker, monkeypatch, raw, expected):
    replies = {"22F1A0": "62 F1 A0 08", "22F18A": "62 F1 8A 56 53 65 41",
               "22F194": "62 F1 94 53 57 35", "22F195": "62 F1 95 " + raw.hex(" ").upper()}
    device = mocker.MagicMock()
    device.request.side_effect = lambda req, **kwargs: replies[req]
    monkeypatch.setattr(options, "elm", device, raising=False)
    monkeypatch.setattr(options, "simulation_mode", False)
    scanner = mocker.MagicMock()

    assert EcuScanner.identify_new(scanner, "DE", None) is True
    scanner.check_ecu2.assert_called_once_with("8", "VSeA", "SW5", expected, None, "DE", "CAN")
