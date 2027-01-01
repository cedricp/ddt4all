"""Contents of logs/elm_ddt.txt and logs/ecu_ddt.txt."""

import io

import pytest

import ddt4all.core.elm.elm as elm_module
from ddt4all.core.elm.elm import ELM, format_answer
import ddt4all.options as options


class FakePort:
    """Echoes the commands, like a real adapter."""

    def __init__(self, replies):
        self.replies = replies
        self.command = ""

    def write(self, data):
        self.command = data.decode().strip()

    def expect(self, pattern, time_out=1):
        return "%s\n%s\n\n>" % (self.command, self.replies.get(self.command, "OK"))

    def close(self):
        pass


@pytest.fixture
def make_elm(monkeypatch):
    for name, value in (("simulation_mode", False), ("opt_stpx_full", True), ("opt_caf", False),
                        ("opt_can2", False), ("opt_si", False), ("cantimeout", 0)):
        monkeypatch.setattr(options, name, value)
    monkeypatch.setattr(elm_module, "dnat", {"13": "712"})
    monkeypatch.setattr(elm_module, "snat", {"13": "732"})

    def make(**replies):
        elm = ELM.__new__(ELM)
        elm.port = FakePort(replies.get("replies", {}))
        elm.lf, elm.vf = io.StringIO(), io.StringIO()
        elm.rsp_cache, elm.l1_cache = {}, {}
        return elm
    return make


def ecu_log(elm):
    return [line.split(";")[1:] for line in elm.vf.getvalue().splitlines()]


@pytest.mark.parametrize("stpx", [True, False])
@pytest.mark.parametrize("answer, expected", [
    ("CAN ERROR", ["", "CAN ERROR"]),
    ("NO DATA", ["", "NO DATA"]),
    ("0462F13101", ["62 F1 31 01", ""]),  # its third byte is not an error code
    ("037F2231", ["7F2231", "NR: Request Out Of Range"]),
])
def test_can_request(make_elm, monkeypatch, stpx, answer, expected):
    monkeypatch.setattr(options, "opt_stpx_full", stpx)
    elm = make_elm()
    elm.init_can()
    elm.set_can_addr("13", {"ecuname": "RadNav"})
    elm.port.replies = {command: answer for command in ("STPX D:0322F131", "0322F131", "0322F1311", "STPX D:0322F131,R:1")}
    elm.request("22F131", "62")
    assert ecu_log(elm)[-1][:2] == ["712", "22F131"]
    assert ecu_log(elm)[-1][2] == expected[0]
    assert expected[1].split(":")[-1].strip().lower() in ecu_log(elm)[-1][3].lower()
    assert bool(ecu_log(elm)[-1][3]) == bool(expected[1])
    assert len(ecu_log(elm)) == 1


def test_kwp_request_to_a_missing_ecu(make_elm):
    error = "BUS INIT: FB ERROR"
    elm = make_elm(replies={"AT SI": error, "AT FI": error, "3E00": error})
    elm.init_iso()
    assert elm.set_iso_addr("7A", {"ecuname": "ECM", "protocol": "KWP2000"}) is False
    elm.request("3E00")
    assert ecu_log(elm) == [["7A", "3E00", "", error]]


def test_answers_are_compact(make_elm):
    elm = make_elm(replies={"ATZ": "\n\nELM327 v1.4b"})
    elm.send_raw("ATZ")
    request, response = elm.lf.getvalue().splitlines()
    assert request.endswith("Request: ATZ")
    assert response.endswith("] Response: ELM327 v1.4b")

    assert format_answer("2180", "2180\r\n0: 61 80\r\n1: 01 02\r\n\r\n>") == "0: 61 80\n    1: 01 02"
    assert format_answer("ST SBR 2000000", "ST SBR 2000000\nOK\nTIMEOUT") == "OK\n    TIMEOUT"
    assert format_answer("3E00", "") == "(empty)"
