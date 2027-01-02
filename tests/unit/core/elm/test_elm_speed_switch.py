"""Switch of an OBDLink to a faster speed (ST SBR)."""

import time

import pytest

from ddt4all.core.elm.elm import ELM
import ddt4all.options as options


class FakeObdLink:
    """Like a real one: OK at the old speed, then the prompt at the new one."""

    def __init__(self, switches=True, alive=True, late_prompt=False, accepts=True):
        self.switches, self.alive, self.late_prompt, self.accepts = switches, alive, late_prompt, accepts
        self.device = self.host = 38400
        self.received = ""
        self.timeouts = 0

    def write(self, data):
        command = data.decode().strip()
        if command.startswith("ST SBR") and not self.accepts:
            self.received += command + "\n?\n>"
        elif command.startswith("ST SBR"):
            self.received += command + "\nOK\n"
            if self.switches:
                self.device = int(command.split()[-1])
        elif self.device == self.host and self.alive:
            if self.late_prompt:
                self.received += ">"
                self.late_prompt = False
            self.received += command + "\nELM327 v1.4b\n\n>"

    def expect(self, pattern, time_out=1):
        end = self.received.find(pattern)
        if end < 0:
            self.timeouts += 1
            answer, self.received = self.received, ""
            return answer + "TIMEOUT"
        answer, self.received = self.received[:end + len(pattern)], self.received[end + len(pattern):]
        return answer

    def change_rate(self, rate):
        self.host = rate

    def clear_input(self):
        self.received = ""

    def close(self):
        pass


@pytest.fixture
def make_elm(monkeypatch):
    monkeypatch.setattr(options, "simulation_mode", False)
    monkeypatch.setattr(options, "port_speed", 38400)
    monkeypatch.setattr(time, "sleep", lambda seconds: None)

    def make(**kwargs):
        elm = ELM.__new__(ELM)
        elm.port = FakeObdLink(**kwargs)
        elm.lf = elm.vf = 0
        return elm
    return make


@pytest.mark.parametrize("late_prompt", [False, True])
def test_switch_without_waiting(make_elm, late_prompt):
    elm = make_elm(late_prompt=late_prompt)
    timeout = elm.portTimeout
    elm.change_device_speed(2000000, "OBDLink")
    assert elm.port.host == elm.port.device == 2000000
    assert elm.port.timeouts == 0  # it waited for 5 seconds
    assert elm.port.received == ""  # otherwise the next answers would be shifted
    assert elm.portTimeout == timeout


def test_the_previous_speed_is_used_if_the_adapter_kept_it(make_elm):
    elm = make_elm(switches=False)
    elm.change_device_speed(2000000, "OBDLink")
    assert elm.port.host == elm.port.device == 38400


@pytest.mark.parametrize("failure", [{"alive": False}, {"accepts": False}])
def test_failure_is_reported(make_elm, failure):
    with pytest.raises(Exception):
        make_elm(**failure).change_device_speed(2000000, "OBDLink")
