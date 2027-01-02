import json

import pytest

import ddt4all.options as options

QtCore = pytest.importorskip("PyQt5.QtCore")


class System:
    def __init__(self, languages):
        self.languages = languages

    def system(self):
        return self

    def uiLanguages(self):
        return self.languages


@pytest.fixture
def config(monkeypatch, tmp_path):
    def write(lang, system):
        monkeypatch.setenv("LANG", "en_US")
        monkeypatch.setattr(options, "_system_language", None)
        monkeypatch.setattr(options, "_current_translation", options._current_translation)
        monkeypatch.setattr(options, "configuration", dict(options.configuration))
        monkeypatch.setattr(options, "get_config_dir", lambda: tmp_path)
        monkeypatch.setattr(QtCore, "QLocale", System(system))
        if lang:
            (tmp_path / "config.json").write_text(json.dumps({"lang": lang}), encoding="utf-8")
        return tmp_path / "config.json"
    return write


@pytest.mark.parametrize("system, expected", [
    (["fr-FR", "en-US"], "fr"),
    (["pt-BR"], "pt"),
    (["uk-UA"], "uk_UA"),
    (["zh-Hans-CN"], "zh_CN"),
    (["en-GB", "fr-FR"], "en_US"),
    (["nb-NO", "de-DE"], "de"),
    (["nb-NO"], "en_US"),
    (["C"], "en_US"),
])
def test_default_is_the_language_of_the_system(config, system, expected):
    config("default", system)
    options.load_configuration()

    assert options.current_language() == expected


def test_default_translates_and_survives_another_language(config):
    config("default", ["fr-FR"])
    assert options.translator("ddt4all")("Yes") == "Oui"

    # LANG is now the one of the chosen language, not the one of the system
    config_file = options.get_config_dir() / "config.json"
    config_file.write_text('{"lang": "de"}', encoding="utf-8")
    assert options.translator("ddt4all")("Yes") == "Ja"
    config_file.write_text('{"lang": "default"}', encoding="utf-8")
    assert options.translator("ddt4all")("Yes") == "Oui"


def test_chosen_language_wins_over_the_system(config):
    config("en_US", ["fr-FR"])

    assert options.translator("ddt4all")("Yes") == "Yes"


def test_new_configuration_follows_the_system(config):
    config_file = config(None, ["fr-FR"])
    options.load_configuration()

    assert json.loads(config_file.read_text(encoding="utf-8"))["lang"] == "default"
    assert options.current_language() == "fr"


@pytest.fixture
def qt():
    widgets = pytest.importorskip("PyQt5.QtWidgets")
    # Kept for the next tests: the objects of the theme are deleted with it
    global _app
    _app = widgets.QApplication.instance() or widgets.QApplication([])
    return widgets


def test_language_menu_replaces_the_window_once(config, monkeypatch, qt):
    from ddt4all.ui.main_window import main_widget, utils
    config("default", ["fr-FR"])
    options.translator("ddt4all")
    created = []

    class Window:
        app = vehicles = next_language = paramview = None
        scanning = False
        language_group = qt.QActionGroup(_app)
        replaced = closed = False

        def close(self):
            # It must not disconnect the adapter, which the new window uses
            assert self.replaced and created[0].shown
            self.closed = True

        def deleteLater(self):
            pass

    class NewWindow:
        shown = False

        def __init__(self, app, vehicles, previous):
            self.language, self.previous = options._dynamic_gettext("Yes"), previous
            created.append(self)

        def show(self):
            self.shown = True

    change, check = main_widget.MainWidget.change_language, main_widget.MainWidget.check_language
    scan_project = main_widget.MainWidget.scan_project
    monkeypatch.setattr(main_widget, "MainWidget", NewWindow)
    window = Window()
    for name, code in utils.languages():
        action = window.language_group.addAction(name)
        action.setCheckable(True)
        action.setData(code)
    check(window)
    default = window.language_group.checkedAction()
    assert default.data() == "default" and "(French)" in default.text()
    change(window, default)
    assert not created

    german = next(a for a in window.language_group.actions() if a.data() == "de")

    def scan(project):
        # The language waits for the end of the scan, which uses the window
        change(window, german)
        check(window)
        assert not created and window.language_group.checkedAction() is german and len(window.logview) == 1

    window.logview, window.run_scan, window.change_language = [], scan, lambda action: change(window, action)
    scan_project(window, "ALL")
    assert [(w.language, w.previous) for w in created] == [("Ja", window)]
    assert window.closed
    assert json.loads((options.get_config_dir() / "config.json").read_text(encoding="utf-8"))["lang"] == "de"


def test_ecu_moves_to_another_window_without_sending(config, qt):
    from types import SimpleNamespace
    from ddt4all.ui.parameters.param_widget import ParamWidget
    config("de", ["fr-FR"])
    options.translator("ddt4all")
    view = SimpleNamespace(default_session="After sales (default) [10C0]",
                           sds={"After sales (default) [10C0]": "10C0", "extended [1003]": "1003"})
    shown = []
    window = SimpleNamespace(scrollview=SimpleNamespace(setWidget=shown.append), logview="log",
                             protocolstatus="protocol", infostatus="info")
    ParamWidget.move_to(view, window)

    assert shown == [view]
    assert (view.logview, view.main_protocol_status, view.infobox) == ("log", "protocol", "info")
    assert list(view.sds.items()) == [("After-Sales (Standard) [10C0]", "10C0"), ("extended [1003]", "1003")]


@pytest.mark.parametrize("session, expected", [("Keine", ["2180"]), ("extended", ["1003", "2180"])])
def test_manual_command_without_session_sends_only_the_command(session, expected):
    from types import SimpleNamespace
    pytest.importorskip("PyQt5.QtWidgets")
    from ddt4all.ui.parameters.param_widget import ParamWidget
    sent = []
    view = SimpleNamespace(diagsession=SimpleNamespace(currentText=lambda: session),
                           request_editor_sds={"Keine": "", "extended": "1003"},
                           input=SimpleNamespace(text=lambda: "21 80"),
                           output=SimpleNamespace(setText=lambda text: None),
                           sendElm=lambda request: sent.append(request) or "")
    ParamWidget.send_manual_cmd(view)

    assert sent == expected


def test_plugin_names_are_translated_when_they_are_shown(config, qt):
    from importlib import import_module
    from ddt4all.plugins import PLUGIN_MODULES
    config("de", ["fr-FR"])
    translate = options.translator("ddt4all")
    plugins = [import_module("ddt4all.plugins." + name) for name in PLUGIN_MODULES]

    assert {"Airbag Tools", "Keys", "Macros"} <= {plugin.category for plugin in plugins}
    assert translate("Airbag Tools") == "Airbag-Tools"


@pytest.mark.parametrize("button, adapter", [("usbbutton", "STD_USB"), ("wifibutton", "STD_WIFI"),
                                             ("btbutton", "STD_BT"), ("obdlinkbutton", "OBDLINK"),
                                             ("elsbutton", "ELS27"), ("vlinkerbutton", "VLINKER"),
                                             ("derelekbutton", "DERLEK"), ("vgatebutton", "VGATE")])
def test_options_keep_the_choices_in_another_language(config, monkeypatch, qt, button, adapter):
    from ddt4all.ui.main_window import main_window_options as dialogs
    config("fr", ["fr-FR"])
    options.translator("ddt4all")
    monkeypatch.setattr(dialogs.MainWindowOptions, "rescan_ports", lambda self: None)
    monkeypatch.setattr(dialogs.elm, "detect_usb_device", lambda: None)
    first, second = dialogs.MainWindowOptions(_app), None
    try:
        first._on_ports_found([("COM1", "Port", "", "online"), ("COM3", "USB Serial Port", "", "online")])
        if adapter != "STD_USB":
            getattr(first, button).click()
        first.listview.setCurrentRow(1)
        first.speedcombo.setCurrentIndex(3)
        first.wifiinput.setText("10.0.0.5:35000")
        first.safetycheck.setChecked(True)
        first.safetyCAN2check.setChecked(True)
        second = dialogs.MainWindowOptions(_app)
        second.continue_from(first)

        assert (second.adapter, getattr(second, button).isChecked()) == (adapter, True)
        assert second.ports[second.listview.currentItem().text()][0] == "COM3" and second.listview.count() == 2
        assert second.speedcombo.currentIndex() == 3 and second.wifiinput.text() == "10.0.0.5:35000"
        assert second.safetycheck.isChecked() and second.safetyCAN2check.isChecked()
        assert second.wifiinput.isEnabled() == first.wifiinput.isEnabled()
    finally:
        for dialog in (first, second):
            if dialog:
                dialog.done(0)
