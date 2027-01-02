"""The DTCs which do not fit in the first reply of the ECU."""

from types import SimpleNamespace

import pytest

from ddt4all.core.ecu.ecu_data import EcuData
from ddt4all.core.ecu.ecu_request import EcuRequest
from ddt4all.core.ecu.more_dtc import MAX_REQUESTS, more_dtc_command
import ddt4all.options as options
from ddt4all.ui.parameters import param_widget


def read_dtc(monkeypatch, next_replies, firstbyte=3):
    """Commands sent, and DTCs shown"""
    ecu = SimpleNamespace(endianness="Big", data={"DTC": EcuData({"bitscount": 16}, "DTC")})
    ecu.requests = {"ReadDTC": EcuRequest({
        "name": "ReadDTC", "sentbytes": "17FF00", "shiftbytescount": 3,
        "sendbyte_dataitems": {"MoreDTC": {"firstbyte": firstbyte}},
        "receivebyte_dataitems": {"DTC": {"firstbyte": 3}}}, ecu)}
    sent, shown, next_replies = [], [], iter(next_replies)

    def send(command):
        sent.append(command)
        return "57 02 00 01 41 00 02 42" if len(sent) == 1 else next(next_replies)

    monkeypatch.setattr(options, "simulation_mode", True)
    readDTC = param_widget.ParamWidget.readDTC
    readDTC(SimpleNamespace(ecurequestsparser=ecu, sendElm=send, show_dtc=shown.append))
    return sent, [int(line.split(" ")[0]) for line in shown[0].split("</u> : ")[1:]]


@pytest.mark.parametrize("end", ["57 00", "57 00 00", "7F 17 12", "WRONG RESPONSE", "NO DATA", "", None, "BLOCKED",
                                 "57 01 00 03 43", "57 02 00 01 41 00 02 42", "57 01 00 0G 43"])
def test_every_dtc_is_read_then_it_stops(monkeypatch, end):
    sent, dtcs = read_dtc(monkeypatch, ["57 01 00 03 43", end])
    assert sent == ["17FF00", "17FFFF", "17FFFF"]
    assert dtcs == [1, 2, 3]


def test_it_is_not_blocked_without_the_expert_mode(monkeypatch):
    # Issue 1969: "Blocked ELM request : ['17', 'FF', 'FF']"
    sent, _ = read_dtc(monkeypatch, ["57 00"])
    assert all(command[0:2] in options.safe_commands for command in sent)


def test_an_ecu_which_never_stops(monkeypatch):
    sent, dtcs = read_dtc(monkeypatch, ("57 01 01 %02X 43" % number for number in range(200)))
    assert len(sent) == 1 + MAX_REQUESTS
    assert len(dtcs) == 2 + MAX_REQUESTS


def test_same_command_is_not_sent_again(monkeypatch):
    # One ECU file gives the byte which is already FF
    assert read_dtc(monkeypatch, [], firstbyte=2) == (["17FF00"], [1, 2])


def test_request_without_more_dtc():
    assert more_dtc_command(EcuRequest({"name": "R", "sentbytes": "1902AF"}, None)) is None
