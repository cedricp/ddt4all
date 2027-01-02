"""An ECU can refuse 22F1A0 and still answer 22F18A (tachograph EE): the scan used to crash."""

import pytest

import ddt4all.options as options
from ddt4all.core.ecu.ecu_scanner import EcuScanner


@pytest.mark.parametrize("diag_reply", [":31:NR: Request Out Of Range ", ""])
def test_refused_diagversion_falls_back_to_the_old_method(mocker, monkeypatch, diag_reply):
    replies = {"22F1A0": diag_reply, "22F18A": "62 F1 8A" + " 00" * 10,
               "22F194": "62 F1 94 00 00 00", "22F195": "62 F1 95 00 00 00"}
    device = mocker.MagicMock()
    device.request.side_effect = lambda req, **kwargs: replies[req]
    monkeypatch.setattr(options, "elm", device, raising=False)
    monkeypatch.setattr(options, "simulation_mode", False)
    scanner = mocker.MagicMock()

    assert EcuScanner.identify_new(scanner, "EE", None) is False
    scanner.check_ecu2.assert_not_called()
    scanner._close_uds_session.assert_called_once_with(device)
