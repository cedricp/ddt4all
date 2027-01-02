"""Faults of the ECUs without a ReadDTC request (pull request 1948)."""

from types import SimpleNamespace

import pytest

from ddt4all.core.ecu.device_faults import device_requests, read_device_faults
from ddt4all.core.ecu.ecu_data import EcuData
from ddt4all.core.ecu.ecu_device import EcuDevice
from ddt4all.core.ecu.ecu_request import EcuRequest
import ddt4all.options as options
from ddt4all.ui.parameters import param_widget


@pytest.fixture
def ecu():
    ecu = SimpleNamespace(endianness="Big", requests={}, data={
        "Short": EcuData({"bitscount": 1}, "Short"), "Test": EcuData({}, "Test"),
        "State": EcuData({"lists": {"2": "Deployed"}}, "State")})
    for request in (
            {"name": "Start", "sentbytes": "3101", "receivebyte_dataitems": {"Short": {"firstbyte": 3}, "Test": {"firstbyte": 3}}},
            {"name": "Faults", "sentbytes": "2184", "receivebyte_dataitems": {"Short": {"firstbyte": 3}, "State": {"firstbyte": 4}}}):
        ecu.requests[request["name"]] = EcuRequest(request, ecu)
    ecu.devices = {"Airbag": EcuDevice({
        "name": "Airbag", "dtc": 0, "dtctype": 3, "devicedata": {"Short": "1", "State": "0", "Test": "1"}})}
    return ecu


def test_only_the_reading_requests_are_sent(ecu):
    sent = []
    read_device_faults(ecu, lambda command: sent.append(command) or "61 84 00 00")
    assert sent == ["2184"]  # and never the routine 3101
    del ecu.requests["Faults"]
    assert device_requests(ecu) == {}


@pytest.mark.parametrize("reply, lines, complete", [
    ("61 84 80 02", ["Short", "State"], True), ("61 84 00 02", None, True),
    # No fault can be told from these ones
    ("7F 21 12", None, False), ("WRONG RESPONSE", None, False), ("BLOCKED", None, False), ("61 84", None, False),
    (None, None, False)])
def test_faults(ecu, reply, lines, complete):
    faults, read = read_device_faults(ecu, lambda command: reply)
    assert read is complete
    assert [[name for name, _ in found] for _, found in faults] == ([lines] if lines else [])
    if lines:
        assert dict(faults[0][1])["State"] == "Deployed"


@pytest.mark.parametrize("reply, window, message", [
    ("61 84 80 02", True, None), ("61 84 00 02", False, "No DTC"),
    ("7F 21 12", False, "Invalid response for ReadDTC command")])
def test_read_dtc_shows_the_faults(qapp, monkeypatch, ecu, reply, window, message):
    shown, messages = [], []
    monkeypatch.setattr(options, "simulation_mode", True)
    monkeypatch.setattr(param_widget, "_", lambda text: text)
    monkeypatch.setattr(param_widget.widgets.QDialog, "exec_", lambda self: shown.append(
        (self.findChild(param_widget.ThemeTextEdit).toPlainText(), self.findChildren(param_widget.widgets.QPushButton))))
    monkeypatch.setattr(param_widget.widgets.QMessageBox, "exec_", lambda self: messages.append(self.text()))
    ecu.data["Short"].unit = "<V>"
    widget = param_widget.ParamWidget.__new__(param_widget.ParamWidget)
    param_widget.widgets.QWidget.__init__(widget)
    widget.ecurequestsparser = ecu
    widget.sendElm = lambda command: reply
    widget.readDTC()
    assert messages == ([message] if message else [])
    assert len(shown) == window
    if window:
        text, buttons = shown[0]
        assert "Airbag" in text and "State : Deployed" in text and "<V>" in text
        assert buttons == []  # the file has no request to clear them
    widget.deleteLater()
