"""The error popup must show the reason of a failed connection.

options.get_last_error() clears the error when it is read, so reading it once for the log
and again for the popup used to leave the popup without any reason.
"""

import io
from types import SimpleNamespace

import pytest

import ddt4all.main as main_module
import ddt4all.options as options


def failing_device(*args):
    options.elm_failed = True
    options.last_error = "the reason"
    return SimpleNamespace(connect=lambda: False, last_error="the reason")


@pytest.mark.parametrize("adapter, port, device_class", [
    ("J2534", "fake.dll", "J2534Device"),
    ("DOIP", "127.0.0.1:13400", "DoIPDevice"),
])
def test_popup_and_log_show_the_reason(mocker, monkeypatch, tmp_path, adapter, port, device_class):
    for name in ("elm", "elm_failed", "last_error", "port", "simulation_mode", "socket_timeout",
                 "promode", "opt_can2"):
        # restored after the test (some of them only exist once main() has run)
        monkeypatch.setattr(options, name, getattr(options, name, None), raising=False)
    monkeypatch.chdir(tmp_path)  # main() rewrites version.h when run from the repository
    monkeypatch.setattr(main_module, "_", lambda text: text)
    # main() replaces sys.stdout: keep pytest's own stream out of it
    monkeypatch.setattr(main_module, "sys", SimpleNamespace(argv=["ddt4all"], stdout=io.BytesIO()))
    for name in ("build_parser", "load_this", "set_theme_style", "set_socket_timeout", "gui"):
        mocker.patch.object(main_module, name)
    main_module.build_parser.return_value.parse_args.return_value = SimpleNamespace()
    for name in ("get_config_dir", "get_json_dir", "get_logs_dir"):
        mocker.patch.object(main_module, name, return_value=tmp_path)
    mocker.patch.object(main_module.widgets, "QApplication")
    popup = mocker.patch.object(main_module.widgets, "QMessageBox").return_value
    monkeypatch.setattr(main_module, device_class, failing_device)

    dialog = mocker.patch.object(main_module, "MainWindowOptions").return_value
    dialog.configure_mock(mode=1, adapter=adapter, port=port, selectedportspeed=38400, CAN2=False)

    def exec_dialog():
        if dialog.exec_.call_count > 1:
            dialog.mode = 0  # the user closes the dialog after the error
        return 1

    dialog.exec_.side_effect = exec_dialog

    assert main_module.main() == 0
    dialog.logview.append.assert_called_once_with("the reason")
    assert popup.setText.call_args[0][0].endswith("connection failed: the reason")
