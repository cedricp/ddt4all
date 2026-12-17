"""Regression tests for the scan of 29-bit ECUs over a WiFi adapter."""

import io

import pytest

import ddt4all.core.elm.elm as elm_module
import ddt4all.options as options
from ddt4all.core.ecu.ecu_scanner import EcuScanner
from ddt4all.core.elm.elm import ELM


class FakePort:
    portType = 1
    connectionStatus = True

    def __init__(self, replies=None):
        self.replies = replies or {}
        self.reconnections = 0
        self.last = ""

    def init_wifi(self, reinit=False):
        self.reconnections += 1

    def write(self, data):
        self.last = data.decode().strip()

    def expect(self, pattern, time_out=1):
        return self.last + "\n" + self.replies.get(self.last, "OK") + "\n\n>"

    def close(self):
        pass


@pytest.fixture
def make_elm(monkeypatch):
    for name, value in (("simulation_mode", False), ("opt_stpx_full", False),
                        ("opt_can2", False), ("cantimeout", 0)):
        monkeypatch.setattr(options, name, value)
    monkeypatch.setattr(elm_module, "dnat", {"01": "740"})
    monkeypatch.setattr(elm_module, "snat", {"01": "760"})
    monkeypatch.setattr(elm_module, "dnat_ext", {"D2": "18DAD2F1"})
    monkeypatch.setattr(elm_module, "snat_ext", {"D2": "18DAF1D2"})

    def make(replies=None):
        elm = ELM.__new__(ELM)
        elm.port = FakePort(replies)
        elm.lf = 0
        elm.vf = io.StringIO()
        elm.rsp_cache = {}
        elm.l1_cache = {}
        elm.ATCFC0 = False
        elm.currentprotocol = ""
        elm.currentaddress = ""
        elm.startSession = ""
        return elm

    return make


@pytest.mark.parametrize("cfc0", [False, True])
@pytest.mark.parametrize("addr, can_id", [("01", "740"), ("D2", "18DAD2F1")])
def test_negative_response_is_logged_with_can_id(make_elm, cfc0, addr, can_id):
    elm = make_elm({"0210C0": "037F1031", "0210C01": "037F1031"})
    elm.ATCFC0 = cfc0
    elm.init_can()
    elm.set_can_addr(addr, {"ecuname": "SCAN"})

    assert elm.start_session_can("10C0") is False  # used to raise KeyError: 'D2'
    assert ";%s;10C0;7F1031;" % can_id in elm.vf.getvalue()


def test_address_change_does_not_reopen_the_socket(make_elm):
    elm = make_elm()
    for addr in ("01", "D2", "01"):
        elm.init_can()
        elm.set_can_addr(addr, {"ecuname": "SCAN"})
    assert elm.port.reconnections == 0


def test_socket_is_reopened_after_a_real_silence(make_elm, monkeypatch):
    elm = make_elm()
    now = [100.0]
    monkeypatch.setattr(options, "dtt4all_time", lambda: now[0])
    elm.init_can()
    now[0] += elm.keepAlive + 1
    elm.init_can()
    assert elm.port.reconnections == 1


@pytest.mark.parametrize("refused", ["22F194", "22F195"])
def test_identify_new_survives_a_refused_identifier(mocker, monkeypatch, refused):
    replies = {"22F1A0": "62 F1 A0 06", "22F18A": "62 F1 8A 42 34 30",
               "22F194": "62 F1 94 31 32", "22F195": "62 F1 95 31 32"}
    replies[refused] = ":31:NR: Request Out Of Range "
    device = mocker.MagicMock()
    device.request.side_effect = lambda req, **kwargs: replies[req]
    monkeypatch.setattr(options, "elm", device, raising=False)
    monkeypatch.setattr(options, "simulation_mode", False)

    assert EcuScanner.identify_new(mocker.MagicMock(), "D2", None) is False
