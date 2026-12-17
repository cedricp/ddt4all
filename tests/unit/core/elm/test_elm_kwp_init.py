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
        self.previous_protocol = ""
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
