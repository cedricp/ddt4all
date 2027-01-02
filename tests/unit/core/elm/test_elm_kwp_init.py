"""Tests for the KWP2000 init sequence of ELM.set_iso_addr (issue #1969)."""

import pytest

import ddt4all.options as options
from ddt4all.core.elm.elm import ELM

ECU = {"protocol": "KWP2000", "ecuname": "DDCR"}
FB_ERROR = "BUS INIT: FB ERROR"
INIT_OK = "BUS INIT: OK"
INIT_ERROR = "BUS INIT: ...ERROR"


class FakeELM:
    """Records commands and replays scripted AT FI / AT SI responses."""

    def __init__(self, fast, slow=()):
        self.currentprotocol = ""
        self.currentaddress = ""
        self.currentsubprotocol = ""
        self.lf = 0
        self.responses = {"AT FI": list(fast), "AT SI": list(slow)}
        self.cmd_log = []

    def cmd(self, command, serviceDelay="0"):
        self.cmd_log.append(command)
        if command in self.responses:
            return self.responses[command].pop(0)
        return "OK"

    def init_sequence(self):
        prefixes = ("AT SP", "AT IIA", "AT SI", "AT FI")
        return [c for c in self.cmd_log if c.startswith(prefixes)]


FAST = ["AT SP 5", "AT FI"]
SLOW = ["AT SP 4", "AT IIA 7A", "AT SI"]


@pytest.mark.parametrize(
    "opt_si, fast, slow, sequence, success",
    [
        pytest.param(False, [INIT_OK], [], FAST, True, id="fast-ok"),
        pytest.param(False, [FB_ERROR, INIT_OK], [INIT_ERROR],
                     FAST + SLOW + FAST, True, id="fb-error-fast-retry-ok"),
        pytest.param(False, [FB_ERROR], [INIT_OK],
                     FAST + SLOW, True, id="fb-error-slow-ok"),
        pytest.param(False, [FB_ERROR, FB_ERROR], [INIT_ERROR],
                     FAST + SLOW + FAST, False, id="fb-error-retry-fails"),
        pytest.param(False, [INIT_ERROR, INIT_OK], [INIT_ERROR],
                     FAST + SLOW + FAST, True, id="other-error-fast-retry-ok"),
        pytest.param(False, ["NO DATA"], [], FAST, False, id="no-error-no-retry"),
        pytest.param(True, [FB_ERROR], [INIT_ERROR],
                     SLOW + FAST, False, id="slow-already-tried"),
    ],
)
def test_set_iso_addr_init_sequence(mocker, opt_si, fast, slow, sequence, success):
    mocker.patch.object(options, "opt_si", opt_si)
    elm = FakeELM(fast, slow)

    assert ELM.set_iso_addr(elm, "7A", ECU) is success

    assert elm.init_sequence() == sequence
    assert ("81" in elm.cmd_log) is success
    assert elm.currentprotocol == ("iso" if success else "")
    assert "AT AT 1" in elm.cmd_log
    # Some ECUs have key bytes of their own
    assert elm.cmd_log.index("AT KW0") < elm.cmd_log.index(sequence[0])


def test_times_of_the_ecu_file(mocker):
    mocker.patch.object(options, "opt_si", False)
    elm = FakeELM([INIT_OK])
    assert ELM.set_iso_addr(elm, "7A", dict(ECU, requestDelay=300, replyTimeout=1500))
    assert elm.busLoad == 0.3
    assert "AT AT 1" not in elm.cmd_log  # it would shorten the time of the response
    elm = FakeELM([INIT_OK])
    assert ELM.set_iso_addr(elm, "7A", dict(ECU, requestDelay=5, replyTimeout=300))
    assert elm.busLoad == 0
    assert "AT AT 1" in elm.cmd_log


@pytest.fixture
def kline(monkeypatch):
    """A real ELM, connected on the K-line, whose adapter replies from a table."""
    monkeypatch.setattr(options, "simulation_mode", False)
    monkeypatch.setattr(options, "opt_stn_basic", False)
    monkeypatch.setattr(options, "elm_uart_buffer_size", 0x1ff)
    elm = ELM.__new__(ELM)
    elm.port, elm.lf, elm.vf = None, 0, 0
    elm.currentprotocol, elm.currentaddress, elm.rsp_cache = "iso", "7A", {}
    elm.replies, elm.sent = {}, []

    def send_raw(command, until=">"):
        elm.sent.append(command)
        return command + "\n" + elm.replies.get(command, "?") + "\n>"
    elm.send_raw = send_raw
    return elm


def test_previous_session_is_closed_before_the_reset(kline):
    kline.replies["82"] = "C2"
    kline.init_iso()
    assert kline.sent[:2] == ["82", "AT WS"]
    kline.sent.clear()
    kline.init_iso()
    assert "82" not in kline.sent


def test_response_pending_is_not_part_of_the_response(kline):
    kline.replies.update({"2180": "7F 21 78\n61 80 01", "2181": "7F 21 78", "2182": "7F 21 12"})
    assert kline.request("2180", cache=False).strip() == "61 80 01"
    assert kline.request("2181", cache=False).strip() == "7F 21 78"
    assert kline.request("2182", cache=False).strip() == "7F 21 12"


def test_start_session_ignores_the_echo(kline):
    kline.replies.update({"10C0": "50 C0", "1085": "7F 10 12"})
    assert kline.start_session_iso("10C0") is True
    assert kline.start_session_iso("1085") is False


LONG = "3B80" + "11" * 10


def test_long_request_is_explained_when_the_adapter_refuses_it(kline):
    kline.replies["3B800102030405FF"] = "7B 80"
    assert kline.request("3B800102030405FF", cache=False).strip() == "7B 80"
    assert kline.request(LONG, cache=False).startswith("WRONG RESPONSE: ")
    kline.replies[LONG] = "7B 80"  # some adapters accept it
    assert kline.request(LONG, cache=False).strip() == "7B 80"


def test_long_request_with_stn(kline, monkeypatch):
    monkeypatch.setattr(options, "opt_stn_basic", True)
    kline.replies["STPX D:" + LONG] = "7F 3B 78\n7B 80"
    assert kline.request(LONG, cache=False).strip() == "7B 80"

    monkeypatch.setattr(options, "elm_uart_buffer_size", 20)
    kline.replies.update({"STPX L:12": "DATA", LONG: "7B 80"})
    assert kline.request(LONG, cache=False).strip() == "7B 80"
    assert kline.sent[-2:] == ["STPX L:12", LONG]
