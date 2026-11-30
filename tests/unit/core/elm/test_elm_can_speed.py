"""Regression tests for CAN speed detection of ECU files with baudrate 10400
(issues #1937 and #1946).

Most CAN ECU files declare a K-line rate (10400), so the bus speed is unknown.
In "CAN Line 1 Auto", 250K must be used only when the ECU really answers at
250K; any other result (whatever error text the adapter prints) falls back to
500K, as before v3.1.4. Laguna 3 (X91) and Clio IV are 500K buses.
"""

import pytest

import ddt4all.options as options
from ddt4all.core.elm.elm import ELM

ECU_CONF = {'idTx': '743', 'idRx': '763', 'ecuname': 'TdB_X91', 'protocol': 'CAN'}


class FakeBusELM(ELM):
    """ELM without serial port: answers 10 C0 only at the bus speed."""

    def __init__(self, bus_speed, wrong_speed_reply="CAN ERROR"):
        self.lf = 0
        self.currentprotocol = ""
        self.currentaddress = ""
        self.canline = 0
        self.can_speed_cache = {}
        self.bus_speed = bus_speed
        self.wrong_speed_reply = wrong_speed_reply
        self.speed = None
        self.rx_filter = None
        self.probes = []
        self.cmd_log = []

    def cmd(self, command, serviceDelay="0"):
        self.cmd_log.append(command)
        if command in ("AT SP 8", "AT SP 9"):
            self.speed = 250
        elif command in ("AT SP 6", "AT SP 7"):
            self.speed = 500
        elif command.startswith("AT CRA "):
            self.rx_filter = command[7:]
        return "OK"

    def send_raw(self, command):
        self.probes.append(self.speed)
        if self.speed == self.bus_speed and self.rx_filter == "763":
            return "0210C0\r50 C0\r\r>"
        return "0210C0\r" + self.wrong_speed_reply + "\r\r>"


@pytest.fixture(autouse=True)
def plain_elm_options(monkeypatch):
    monkeypatch.setattr(options, "opt_can2", False)
    monkeypatch.setattr(options, "cantimeout", 0)
    monkeypatch.setattr(options, "opt_stpx_full", False)


def connect(elm, brp="01"):
    conf = dict(ECU_CONF, brp=brp)
    elm.currentprotocol = ""  # force a new connection
    elm.set_can_addr("51", conf, 0)
    return conf


@pytest.mark.parametrize("error_text", ["CAN ERROR", "BUS ERROR", "<RX ERROR", "BUFFER FULL", "NO DATA", "?"])
def test_500k_bus_falls_back_to_500k_whatever_the_adapter_error(error_text):
    elm = FakeBusELM(500, error_text)
    conf = connect(elm)
    assert elm.speed == 500
    assert conf['brp'] == '0'


def test_250k_bus_stays_at_250k():
    elm = FakeBusELM(250)
    conf = connect(elm)
    assert elm.speed == 250
    assert conf['brp'] == '1'


def test_probe_listens_to_the_ecu_reply_id():
    elm = FakeBusELM(250)
    elm.rx_filter = "7E8"  # left over from a previously opened ECU
    connect(elm)
    assert elm.speed == 250


def test_confirmed_speed_is_cached_and_not_probed_again():
    elm = FakeBusELM(500, "BUS ERROR")
    connect(elm)
    assert elm.probes == [250, 500]
    connect(elm)
    assert elm.probes == [250, 500]  # no new frame sent at the wrong speed
    assert elm.speed == 500


def test_unanswered_speed_is_not_cached():
    elm = FakeBusELM(None, "NO DATA")  # no car / ignition off
    connect(elm)
    assert elm.speed == 500
    assert elm.can_speed_cache == {}


@pytest.mark.parametrize("response, expected", [
    ("0210C0\r50 C0\r\r>", True),
    ("0210C0\r7F 10 22\r\r>", True),
    ("0210C0\rCAN ERROR\r\r>", False),
    ("0210C0\rNO DATA\r\r>", False),
    ("", False),
])
def test_is_can_probe_reply(response, expected):
    assert ELM.is_can_probe_reply(response) is expected
