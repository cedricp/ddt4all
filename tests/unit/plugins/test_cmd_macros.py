"""Macros of the "DDT2000 command macros" plugin, with a fake ELM."""

from pathlib import Path
from unittest.mock import MagicMock

import pytest

import ddt4all.options as options
from ddt4all.plugins.cmd_macros_lib import cmd_ui

PLUGIN_DIR = str(Path(cmd_ui.__file__).resolve().parent)
INSTALLED = {"can250", "can500", "fast", "init_can", "init_iso", "reset_elm", "slow"}


@pytest.fixture
def dialog(qapp, tmp_path, monkeypatch):
    elm = MagicMock()
    elm.request.side_effect = lambda command, **kwargs: "OK"
    monkeypatch.setattr(options, "elm", elm)
    monkeypatch.setattr(options, "simulation_mode", True)
    window = cmd_ui.MacroRunnerDialog(PLUGIN_DIR)
    window.log_check.setChecked(False)
    window.elm = elm
    window.folder_edit.setText(str(tmp_path))
    return window


def shown(window):
    root = window.macro_tree.invisibleRootItem()
    files = [root.child(i) for i in range(root.childCount())]
    return {f.text(0): {f.child(i).text(0) for i in range(f.childCount())} for f in files}


def run(window, qtbot):
    window.reload_macros()
    tree = window.cmd_tree
    item = next(tree.topLevelItem(i) for i in range(tree.topLevelItemCount())
                if tree.topLevelItem(i).text(0) == "main.cmd")
    tree.setCurrentItem(item)
    window.run_cmd()
    if window.worker is not None:
        qtbot.waitUntil(window.worker.isFinished)
    return [call[0][0] for call in window.elm.request.call_args_list]


def test_installed_macros_stay_with_another_folder(dialog, tmp_path):
    (tmp_path / "dump.txt").write_text("21F0 : 61 F0 00\n$addr = 13\n")
    (tmp_path / "json.txt").write_text("}\n")
    dialog.reload_macros()
    (name, macros), = shown(dialog).items()
    assert name.startswith("init.txt - ") and macros == INSTALLED


def test_macros_of_the_folder_replace_the_installed_ones(dialog, tmp_path, qtbot):
    (tmp_path / "mine.txt").write_text("reset_elm {\n  1103\n}\nread {\n  2180\n}\n")
    (tmp_path / "main.cmd").write_text("reset_elm\nread\nexit\n")
    assert run(dialog, qtbot) == ["1103", "2180"]
    files = shown(dialog)
    assert files["mine.txt"] == {"reset_elm", "read"}
    assert set().union(*files.values()) == INSTALLED | {"read"}
    assert sum(len(macros) for macros in files.values()) == len(INSTALLED) + 1


def test_command_files_use_the_installed_macros(dialog, tmp_path, qtbot):
    """The name of the macro was sent to the ECU."""
    (tmp_path / "json.txt").write_text("}\n")
    (tmp_path / "main.cmd").write_text("$addr = 13\ncan500 # init can macro\nreset_elm\n10C0\nexit\n")
    assert run(dialog, qtbot) == ["at ws", "10C0"]
    assert dialog.elm.set_can_addr.called


def test_included_files(dialog, tmp_path, qtbot):
    (tmp_path / "part.cmd").write_text("2180\n")
    (tmp_path / "main.cmd").write_text("10C0\ninclude part.cmd\nexit\n")
    assert run(dialog, qtbot) == ["10C0", "2180"]


def test_nothing_is_sent_when_an_included_file_is_missing(dialog, tmp_path, qtbot):
    (tmp_path / "main.cmd").write_text("10C0\ninclude missing.cmd\n")
    assert run(dialog, qtbot) == []
    assert "missing.cmd" in dialog.log_view.toPlainText()


def test_the_traffic_goes_to_the_log_of_ddt4all(dialog, tmp_path, qtbot, monkeypatch):
    monkeypatch.setattr("ddt4all.file_manager.get_logs_dir", lambda: tmp_path / "logs")
    monkeypatch.setattr(options, "log", "mylog")
    (tmp_path / "main.cmd").write_text("10C0\nexit\n")
    for logged in (False, True):
        dialog.log_check.setChecked(logged)
        run(dialog, qtbot)
        found = sorted(path.name for path in (tmp_path / "logs").glob("*"))
        assert found == (["ecu_mylog.txt", "elm_mylog.txt"] if logged else [])
    assert all(name in dialog.log_tooltip() for name in found)
