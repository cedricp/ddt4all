"""The session of the open ECU is kept alive, and opened again after a scan (issue 1989)."""
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

pytest.importorskip("PyQt5.QtWidgets")

from ddt4all.core.elm.constants import negrsp  # noqa: E402
from ddt4all.core.elm.elm import ELM  # noqa: E402
import ddt4all.options as options  # noqa: E402
from ddt4all.ui.main_window.main_widget import MainWidget  # noqa: E402
from ddt4all.ui.parameters.param_widget import ParamWidget  # noqa: E402


@pytest.fixture(autouse=True)
def connected(monkeypatch):
    monkeypatch.setattr(options, "simulation_mode", False)
    monkeypatch.setattr(options, "auto_refresh", False)
    monkeypatch.setattr(options, "elm", MagicMock(is_doip_device=False), raising=False)


def sent_tester_presents(first, accepted, refusal, count=6):
    sent = []

    def send(command, auto):
        sent.append(command)
        return "7E" if command in accepted else refusal

    view = SimpleNamespace(tester_presend_command=first, tester_refused=[], sendElm=send)
    for _ in range(count):
        ParamWidget.tester_send(view)
    return sent


@pytest.mark.parametrize("refusal", ["NR:12:SubFunction Not Supported", "7F 3E 12 ", "7F3E13"])
def test_refused_tester_present_is_replaced(refusal):
    assert sent_tester_presents("3E", ["3E01"], refusal) == ["3E"] + ["3E01"] * 5
    assert sent_tester_presents("3E", ["3E00"], refusal) == ["3E", "3E01"] + ["3E00"] * 4
    assert sent_tester_presents("3E01", ["3E"], refusal) == ["3E01", "3E00"] + ["3E"] * 4


def test_refusal_as_the_adapter_reports_it():
    """Through the real ELM.request(), which changes the text of the refusal."""
    adapter = ELM.__new__(ELM)
    adapter.rsp_cache, adapter.vf, adapter.currentprotocol = {}, 0, "can"
    adapter.cmd = lambda command, delay="0": "7E 01" if command == "3E01" else "NR:12:" + negrsp["12"]
    sent = []

    def send(command, auto):
        sent.append(command)
        return adapter.request(command, cache=False)

    view = SimpleNamespace(tester_presend_command="3E", tester_refused=[], sendElm=send)
    for _ in range(3):
        ParamWidget.tester_send(view)
    assert sent == ["3E", "3E01", "3E01"]


def test_tester_present_of_the_ecu_file_is_kept():
    assert sent_tester_presents("3E02", ["3E02"], "") == ["3E02"] * 6
    # No answer, or closed session: another one would not be better
    assert sent_tester_presents("3E80", [], "") == ["3E80"] * 6
    assert sent_tester_presents("3E", [], "NR:80:NotSupportedInActiveDiagnosticSession") == ["3E"] * 6
    # All of them refused
    assert sent_tester_presents("3E", [], "NR:12:x") == ["3E", "3E01", "3E00", "3E", "3E", "3E"]


def test_session_is_opened_at_every_connection():
    parser = MagicMock(ecu_protocol="CAN", ecu_send_id="7E0", ecu_recv_id="7E8", baudrate=500000)
    view = SimpleNamespace(ecurequestsparser=parser, canline=0, currentsession="", logview=MagicMock(),
                           main_protocol_status=MagicMock(), defaultdiagsessioncommand="10C0")
    view.startDiagnosticSession = lambda: ParamWidget.startDiagnosticSession(view)
    ParamWidget.initELM(view)
    ParamWidget.initELM(view)
    view.startDiagnosticSession()

    assert [call.args for call in options.elm.start_session_can.call_args_list] == [("10C0",), ("10C0",)]


@pytest.mark.parametrize("scanned", [True, False])
def test_open_ecu_during_a_scan(scanned):
    steps = []
    view = SimpleNamespace(pause=lambda: steps.append("pause"), resume=lambda used: steps.append(("resume", used)))
    window = SimpleNamespace(paramview=view, next_language=None, show_screens=lambda: steps.append("screens"),
                             run_scan=lambda project: steps.append(project) or scanned)
    MainWidget.scan_project(window, "X85")
    # A cancelled scan changes nothing
    assert steps == ["pause", "X85", ("resume", scanned)] + (["screens"] if scanned else [])


def test_ecu_replaced_by_the_scan_is_not_connected_again():
    old, window = MagicMock(), SimpleNamespace(next_language=None)
    window.paramview = old
    window.run_scan = lambda project: setattr(window, "paramview", MagicMock()) or True
    MainWidget.scan_project(window, "X85")
    old.resume.assert_not_called()
    window.paramview.resume.assert_not_called()


@pytest.mark.parametrize("refreshing, adapter_used, connected_again, refreshes", [
    (True, False, False, True), (False, False, False, False), (True, True, True, False)])
def test_pause_and_resume(refreshing, adapter_used, connected_again, refreshes):
    view = SimpleNamespace(timer=MagicMock(), tester_timer=MagicMock(), initELM=MagicMock())
    view.timer.isActive.return_value = refreshing
    ParamWidget.pause(view)
    view.timer.stop.assert_called_once_with()
    view.tester_timer.stop.assert_called_once_with()

    ParamWidget.resume(view, adapter_used)
    assert view.initELM.called == connected_again
    assert view.timer.start.called == refreshes
    view.tester_timer.start.assert_called_once_with()
