"""The benchmark must give each command its own answer, in a readable log."""

from unittest.mock import MagicMock

import pytest

import ddt4all.core.elm.elm as elm_module
from ddt4all.core.elm.port import Port
import ddt4all.options as options


class FakeAdapter:
    """Echo, empty lines and prompt of a real adapter, and monitoring until a character is received."""
    hdr = object()
    UNKNOWN = ("ATAMC", "ATSR 01")
    LISTEN = ("ATMA", "ATMR", "ATMT", "ATDM1", "ATMP")
    ANSWERS = {"ATZ": "ELM327 V1.4B", "ATI": "ELM327 V1.4B", "ATRV": "12.1V", "ATPPS": "00:FF N\r\n01:FF N"}

    def __init__(self):
        self.output = ""
        self.listening = False

    def write(self, data):
        text = data.decode() if isinstance(data, bytes) else data
        if self.listening:
            # The interrupting command is lost
            self.listening = False
            self.output += "STOPPED\r\n\r\n>"
            return
        if not text.strip():
            return
        command = text.strip()
        self.output += command + "\r\n"
        if command.startswith(self.LISTEN):
            self.listening = True
            return
        self.output += ("?" if command in self.UNKNOWN else self.ANSWERS.get(command, "OK")) + "\r\n\r\n>"

    def expect(self, pattern, time_out=1):
        answer, found, self.output = self.output.partition(pattern)
        return answer.replace("\r", "\n") + (found or "TIMEOUT")

    def close(self):
        self.hdr = None


@pytest.fixture
def check(monkeypatch, capsys):
    def connect(self, port, speed, adapter):
        self.lf = self.vf = 0
        self.port = FakeAdapter()

    monkeypatch.setattr(elm_module.ELM, "__init__", connect)
    monkeypatch.setattr(elm_module, "_", lambda text: text)
    for name, value in (("elm", None), ("elm_failed", False), ("simulation_mode", False)):
        monkeypatch.setattr(options, name, value)
    logview = MagicMock()
    assert elm_module.elm_checker("COM3", 38400, "STD_USB", logview, MagicMock())
    return capsys.readouterr().out.splitlines(), [call[0][0] for call in logview.append.call_args_list]


def test_each_command_has_its_own_answer(check):
    output, log = check
    status = {line[6:24].strip(): line[24:].split("]")[0].strip("[") for line in output if line[6:8] == "AT"}
    for command, result in status.items():
        expected = "FAIL" if command in FakeAdapter.UNKNOWN else "OK"
        if command.startswith(FakeAdapter.LISTEN):
            expected = "OK/TIMEOUT"
        assert result == expected, command
    assert not any("STOPPED" in line for line in output)
    assert "  v2.0 " not in log and any("ATAMC <font color=red>[FAIL]" in line for line in log)
    assert "Device version: ELM327 V1.4B" in log


def test_log_is_compact(check):
    output, _log = check
    assert "" not in output
    assert "v1.0  ATAL              [OK]" in output
    assert "v1.0  ATRV              [OK]          12.1V" in output
    index = output.index("v1.1  ATPPS             [OK]          00:FF N")
    assert output[index + 1] == " " * 38 + "01:FF N"


def test_adapter_is_closed_once(check, capsys):
    assert check[0].count("ELM reset...") == 1
    options.elm.__del__()
    assert capsys.readouterr().out == ""


def test_timeout_is_not_translated(monkeypatch):
    monkeypatch.setattr(options, "simulation_mode", False)
    port = Port.__new__(Port)
    port.read = lambda: ""
    assert port.expect(">", time_out=0) == "TIMEOUT"
