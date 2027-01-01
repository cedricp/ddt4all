"""Plugins must never report a success, or a status, that the ECU did not confirm."""

from importlib import import_module
from types import SimpleNamespace
from unittest.mock import MagicMock

import PyQt5.QtWidgets as widgets
import pytest

import ddt4all.options as options
from ddt4all.core.ecu.ecu_data import EcuData
from ddt4all.core.ecu.ecu_request import EcuRequest
from ddt4all.core.elm.elm import ELM


class FakeELM:
    """The real ELM.request() and its cache, on top of scripted replies."""
    currentprotocol = "can"
    vf = 0
    request = ELM.request

    def __init__(self, *replies):
        self.replies = list(replies)
        self.sent = []
        self.rsp_cache = {}

    def cmd(self, command, serviceDelay="0"):
        self.sent.append(command.replace(" ", ""))
        return self.replies.pop(0)


def make_request(sent, data=None, **items):
    ecu_file = SimpleNamespace(data=data or {}, endianness="Big")
    return EcuRequest(dict({"name": "R", "sentbytes": sent}, **items), ecu_file)


@pytest.fixture
def use_elm(monkeypatch):
    def install(*replies):
        device = FakeELM(*replies)
        monkeypatch.setattr(options, "elm", device, raising=False)
        monkeypatch.setattr(options, "simulation_mode", False)
        return device
    return install


@pytest.mark.parametrize("reply", [
    "NR:33:NR: Security Access Denied", "7F 3B 33", "", "WRONG RESPONSE", "NO DATA", "61 05 00",
])
def test_unconfirmed_request_is_a_failure(use_elm, reply):
    use_elm(reply)
    assert make_request("3B05").send_request() is None


def test_repeated_request_always_reaches_the_ecu(use_elm):
    device = use_elm("7B 05", "NR:22:NR: Conditions Not Correct")
    request = make_request("3B05")
    assert request.send_request() == {}
    assert request.send_request() is None
    assert device.sent == ["3B05", "3B05"]


@pytest.mark.parametrize("value", ["300", "-1", "abc", "nan"])
def test_refused_value_is_never_replaced_by_the_default_bytes(use_elm, value):
    device = use_elm("7B 01")
    data = {"X": EcuData({"bitscount": 8, "scaled": True}, "X")}
    request = make_request("3B0112", data, sendbyte_dataitems={"X": {"firstbyte": 3}})
    with pytest.raises(ValueError):
        request.send_request({"X": value})
    assert device.sent == []
    assert request.send_request({"X": "150"}) == {}
    assert device.sent == ["3B0196"]


def test_ascii_data_keeps_leading_zeros():
    data = EcuData({"bitscount": 16, "bytescount": 2, "bytesascii": True, "byte": True}, "CRC")
    item = SimpleNamespace(firstbyte=3, bitoffset=0, endian="")
    stream = ["3B", "81", "00", "00"]
    data.setValue("\x0a\xf1", stream, item, "Big")
    assert [byte.upper() for byte in stream] == ["3B", "81", "0A", "F1"]


def open_dialog(mocker, module_name, class_name="Virginizer"):
    module = import_module("ddt4all.plugins." + module_name)
    ecu = MagicMock()
    mocker.patch.object(module, "EcuFile", return_value=ecu)
    mocker.patch.object(options, "main_window", MagicMock(), create=True)
    mocker.patch.object(options, "elm", MagicMock())
    mocker.patch.object(options, "simulation_mode", False)
    return getattr(module, class_name)(), ecu


@pytest.mark.parametrize("values", [None, {"crash détecté": None}])
@pytest.mark.parametrize("module_name", ["ab90_reset", "megane3_ab_reset"])
def test_airbag_status_is_unknown_when_not_read(qapp, mocker, module_name, values):
    dialog, ecu = open_dialog(mocker, module_name)
    ecu.requests.__getitem__.return_value.send_request.return_value = values
    dialog.check_virgin_status()
    assert "orange" in dialog.status_check.text()


@pytest.mark.parametrize("current, before, color", [
    ("pas de crash détecté", "pas de crash détecté", "green"),
    ("crash détecté", "pas de crash détecté", "red"),
    ("pas de crash détecté", "crash détecté", "red"),
    ("crash détecté", None, "red"),
    ("pas de crash détecté", None, "orange"),
    (None, "pas de crash détecté", "orange"),
])
def test_megane3_airbag_needs_both_states(qapp, mocker, current, before, color):
    dialog, ecu = open_dialog(mocker, "megane3_ab_reset")
    requests = {name: MagicMock() for name in (
        "Synthèse état UCE", "Synthèse état UCE avant crash", "Start Diagnostic Session")}
    for name, crash in zip(requests, (current, before)):
        requests[name].send_request.return_value = None if crash is None else {"crash détecté": crash}
    ecu.requests = requests
    dialog.check_virgin_status()
    assert color in dialog.status_check.text()


def test_clio3_unread_status_keeps_the_reset_disabled(qapp, mocker):
    dialog, ecu = open_dialog(mocker, "clio3_eps_reset")
    ecu.requests.__getitem__.return_value.send_request.return_value = None
    dialog.check_virgin_status()
    assert "orange" in dialog.status_check.text()
    assert not dialog.virginize_button.isEnabled()


@pytest.mark.parametrize("vin, written", [("vf1br1a0h12345678", True), ("VF1BR1A0H1234567é", False), ("VF1", False)])
def test_clio3_vin_is_written_with_its_crc(qapp, mocker, vin, written):
    from ddt4all.plugins.vin_crc import calc_crc
    dialog, ecu = open_dialog(mocker, "clio3_eps_reset")
    send = ecu.requests.__getitem__.return_value.send_request
    dialog.vin_output.setText(vin)
    dialog.write_vin()
    if not written:
        send.assert_not_called()
        return
    sent = send.call_args[0][0]
    assert sent["VIN"] == vin.upper()
    assert sent["CRC VIN"].encode("latin-1").hex().upper() == calc_crc(vin.upper())


def test_zoe_reset_all_fails_if_one_counter_fails(qapp, mocker):
    dialog, ecu = open_dialog(mocker, "zoe_waterpump_counter_reset")
    ecu.requests.__getitem__.return_value.send_request.side_effect = [None, {}, {}, {}]
    dialog.reset_ecu()
    assert "red" in dialog.status_check.text()


@pytest.mark.parametrize("reply, isk", [
    ("61 AB " + "00 " * 17 + "8D E8 EE 16 79 D3 " + "00 " * 10, "8DE8EE1679D3"),
    (":12:NR: SubFunction Not Supported", ""), ("61 AB 00", ""), ("", ""),
])
def test_card_isk_only_from_a_complete_reply(qapp, mocker, reply, isk):
    dialog, _ecu = open_dialog(mocker, "card_programming", "CardProg")
    dialog.tester_timer.stop()
    options.elm.request.return_value = reply
    assert dialog.get_isk() == isk
